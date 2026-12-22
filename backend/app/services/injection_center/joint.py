"""Compare several at-risk bills against the same factory snapshot.

Search can be bounded. Safety is always checked on the complete factory, for
both calendar origins and both evidenced and standard rates, before an offer.
"""

from collections import defaultdict, deque
from datetime import datetime
from itertools import islice
from typing import NamedTuple

from fastapi import HTTPException

from . import pace, pace_moves
from .delivery import _connected, _copy, _known
from .engine import ordered, plan, require
from .handover import installed
from .planning import queues, replay

MAX_MOVES = 16
MAX_CANDIDATES = 48
WIDTH = 14
MAX_PROBES = 1536
MAX_ROWS = 48000


class Step(NamedTuple):
    oid: str
    mid: str
    before: str = ""

    def move(self):
        return {"ids": [self.oid], "machine": self.mid, "before": self.before}


class Choice(NamedTuple):
    steps: tuple[Step, ...]
    score: tuple


def _projection(cases, totals, steps, scope=None):
    """Never sum independent gains. Replay the whole combination in order."""
    moves = [step.move() for step in steps]
    targets = {step.oid for step in steps}
    results = []
    for data, at, old in cases:
        trial = _copy(data, scope)
        try:
            replay(trial, totals, moves)
        except HTTPException as error:
            if error.status_code != 422:
                raise
            return None
        slots = plan(trial, totals, at)
        baseline = old if scope is None else {i: old[i] for i in scope if i in old}
        if not all(
            _known(trial["orders"][i], slots.get(i)) and not slots[i]["late"]
            for i in targets
        ) or not pace_moves.unchanged_others(trial["orders"], baseline, slots, targets):
            return None
        results.append(slots)
    return results


def _constraints(data, factory, totals, slots, report, held):
    """Any recorded output, including net zero, protects that line from moving."""
    orders = data["orders"]
    unavailable = pace_moves._blocked(data, slots, report["lines"], held)
    unavailable.update(
        orders[i]["machine"] for i in slots if not pace._local(orders[i], factory)
    )
    mounted = [installed(data, mid) for mid in data["machines"]]
    tools = {(s.get("tool") or "").upper() for s in mounted}
    on_machine = {s.get("line") for s in mounted}
    risks, reasons = set(), {}
    for i, s in slots.items():
        row = orders[i]
        warning = report["lines"].get(i, {}).get("estimate", {}).get("warning")
        if (
            row.get("owner") != factory
            or not _known(row, s)
            or not (s["late"] or warning)
        ):
            continue
        risks.add(i)
        if row["status"] == "生产中":
            reasons[i] = "生产中，保留原机"
        elif row.get("locked"):
            reasons[i] = "已锁定"
        elif i in totals:
            reasons[i] = "已有产量记录"
        elif i in on_machine or row["tool"].upper() in tools:
            reasons[i] = "实物已在机"
        elif row["status"] != "已排" or not pace._local(row, factory):
            reasons[i] = "非本厂独立任务"
        elif row["machine"] in unavailable:
            reasons[i] = "本机班产或排期待核"
    return risks, reasons, unavailable


def _selection(selection, eligible):
    if selection is None:
        return None
    require(
        isinstance(selection, list) and 0 < len(selection) <= MAX_MOVES,
        f"请选 1 至 {MAX_MOVES} 条要试排的明细",
    )
    targets = {}
    for item in selection:
        require(
            isinstance(item, dict) and set(item) == {"id", "machine"},
            "请重新选择试排明细",
        )
        i, mid = item["id"], item["machine"]
        require(
            isinstance(i, str) and isinstance(mid, str) and i not in targets,
            "请勿重复选择明细",
        )
        require(i in eligible, "试排条件已变化，请刷新后核对。", 409)
        targets[i] = mid
    return targets


def _windows(case, groups, blocked, candidates):
    # A transfer can empty a queue or free a tail. Use the earliest possible
    # tail as a lower bound; a reserved slot is never assumed available.
    fixed = {}
    for mid, queue in groups.items():
        count = len(queue)
        while count and queue[count - 1]["id"] in candidates:
            count -= 1
        fixed[mid] = queue[:count]
    gaps = pace_moves._openings(case, groups, blocked)
    tails = pace_moves._openings(case, fixed, blocked)
    return sorted([p for p in gaps if p[2]] + [p for p in tails if not p[2]])


def _bill(row):
    return row["owner"], row["bill"]


def _worst(passes, oid):
    return max((slots[oid] for slots in passes), key=lambda s: s["stock"])


def _positions(orders, slots):
    groups = queues({"orders": orders}, slots)
    return {r["id"]: n for q in groups.values() for n, r in enumerate(q, 1)}


class FactoryTrial:
    def __init__(self, view, factory, totals, slots, report, at, held):
        self.data = view
        self.rows = view["orders"]
        self.totals = totals
        self.slots = slots
        self.report = report
        self.risks, self.reasons, blocked = _constraints(
            view, factory, totals, slots, report, held
        )
        self.groups = queues(view, slots)
        self.eligible = self.risks - self.reasons.keys()
        self.blocked = blocked
        # The first pass is the recent-rate handoff, then the draft and
        # standard handoff. Remaining passes include the current minute.
        self.cases = list(pace_moves.scenarios(view, totals, at, report, slots))
        self.original = [case.slots for case in self.cases]
        self.units = defaultdict(list)
        self.unknown = defaultdict(list)
        self.late = defaultdict(dict)
        self.before = {}
        self.components = _connected(view, slots)
        # Cache only within this read. Two alternatives with no common
        # station or physical mold have identical local schedules in every beam.
        self.local_results = {}
        self.partial = False
        self.checked = self.work = 0
        bills = {_bill(self.rows[i]) for i in self.risks}
        for r in ordered(self.rows):
            i, key = r["id"], _bill(r)
            if (
                key not in bills
                or r["status"] == "已归档"
                or totals.get(i, 0) >= r["qty"]
            ):
                continue
            self.units[key].append(i)
            if not pace._local(r, factory) or not all(
                _known(r, s.get(i)) for s in self.original
            ):
                self.unknown[key].append(i)
                continue
            worst = self.before[i] = _worst(self.original, i)
            if worst["late"]:
                self.late[key][i] = worst["late"]
                if i not in self.risks:
                    self.reasons[i] = "按当前时点复算有延期风险"
            elif r["machine"] in blocked:
                self.unknown[key].append(i)
        for i in self.eligible - self.before.keys():
            self.reasons[i] = "交期或时点待核"
        self.eligible.intersection_update(self.before)
        self.openings = _windows(self.cases[0], self.groups, blocked, self.eligible)

    def _benefit(self, changed):
        """A bill is saved only if all its open lines are known and on time."""
        saved = reduced = 0
        for key in {_bill(self.rows[i]) for i in changed}:
            delays = self.late[key]
            remaining = max(
                (d for i, d in delays.items() if i not in changed), default=0
            )
            if not self.unknown[key]:
                saved += int(not remaining and bool(delays))
                reduced += max(delays.values(), default=0) - remaining
        return saved, reduced

    def _score(self, passes, steps):
        ids = {s.oid for s in steps}
        saved, days = self._benefit(ids)
        saving = self._saving(passes, ids)
        arrivals = sorted((_worst(passes, i)["stock"] for i in ids), reverse=True)
        return (
            -saved,
            -len(ids),
            -days,
            -sum(self.before[i]["late"] for i in ids),
            -saving,
            arrivals,
            steps,
        )

    def _saving(self, passes, ids):
        return round(
            min(
                sum(old[i]["setup"] - new[i]["setup"] for i in ids)
                for old, new in zip(self.original, passes, strict=True)
            ),
            2,
        )

    def _candidates(self, selection):
        available = self.eligible if selection is None else set(selection)

        # Process exposed tails first. A second move can then clear the
        # previous job without changing the start time of a protected follower.
        def priority(i):
            row = self.rows[i]
            key = _bill(row)
            return (
                bool(self.unknown[key] or self.late[key].keys() - available),
                len(self.late[key]),
                not row.get("urgent"),
                row["due"],
                row["machine"],
                i,
            )

        stacks = [
            [row["id"] for row in queue if row["id"] in available]
            for queue in self.groups.values()
        ]
        while stacks:
            stacks = [stack for stack in stacks if stack]
            if not stacks:
                return
            yield min(stacks, key=lambda stack: priority(stack[-1])).pop()

    def _options(self, i):
        row = self.rows[i]
        return list(pace_moves._positions_for(row, self.data, self.openings))

    @staticmethod
    def _branches(node, i, options, tails):
        # Try an unclaimed opening first, then test sequential sharing. With
        # many jobs, a fixed left-to-right scan would starve later stations.
        # If C was appended, B placed before C and A must go before B, all
        # three belong to the same opening. Follow the existing insertions
        # back to their fixed anchor, keeping gaps on one machine distinct.
        by_opening = defaultdict(list)
        anchors = {}
        for step in node.steps:
            fixed = anchors.get((step.mid, step.before), step.before)
            anchors[step.mid, step.oid] = fixed
            by_opening[step.mid, fixed].append(step.oid)
        positions = sorted(options[i], key=by_opening.__contains__)
        for mid, anchor in positions:
            yield (*node.steps, Step(i, mid, anchor))
            # A selected job may precede a previous arrival. It may not
            # displace a fixed task, irrespective of the queue order.
            for earlier in reversed(by_opening.get((mid, anchor), ())):
                yield (*node.steps, Step(i, mid, earlier))

        # Sometimes no first move is safe by itself. Follow a candidate
        # occupying the required tail to its own alternatives. Each yielded
        # path (including swaps and longer rotations) is verified as a unit,
        # shares the probe budget, and can be extended with independent jobs.
        if len(node.steps) + 2 > MAX_MOVES:
            return
        paths = deque(
            (Step(i, mid),) for mid, before in positions if not before and mid in tails
        )
        placed = {s.oid for s in node.steps}
        while paths:
            path = paths.popleft()
            other = tails[path[-1].mid]
            if other in placed or any(s.oid == other for s in path):
                continue
            for mid, anchor in options[other]:
                if any(s.mid == mid for s in path):
                    continue
                chain = (*path, Step(other, mid, anchor))
                yield (*node.steps, *chain)
                if (
                    not anchor
                    and mid in tails
                    and len(chain) + len(node.steps) < MAX_MOVES
                ):
                    paths.append(chain)

    def _parts(self, steps):
        """Join the original mold components by every proposed transfer edge."""
        partitions = []
        for index, step in enumerate(steps):
            source = self.rows[step.oid]["machine"]
            keys = {self.components[m] or m for m in (source, step.mid)}
            indices = [index]
            keep = []
            for machines, positions in partitions:
                if keys.isdisjoint(machines):
                    keep.append((machines, positions))
                else:
                    keys.update(machines)
                    indices.extend(positions)
            keep.append((keys, indices))
            partitions = keep
        for keys, indices in partitions:
            yield tuple(steps[i] for i in sorted(indices)), keys

    def _probe(self, steps):
        if self.checked >= MAX_PROBES:
            self.partial = True
            return
        self.checked += 1
        passes = [{} for _ in self.cases]
        for part, keys in self._parts(steps):
            if part not in self.local_results:
                scope = frozenset().union(*(k for k in keys if not isinstance(k, str)))
                if self.work and self.work + len(scope) > MAX_ROWS:
                    self.partial = True
                    return
                self.work += len(scope)
                results = _projection(self.cases, self.totals, part, scope)
                self.local_results[part] = results and [
                    {step.oid: case[step.oid] for step in part} for case in results
                ]
            local = self.local_results[part]
            if not local:
                return False
            for case, values in zip(passes, local, strict=True):
                case.update(values)
        return Choice(steps, self._score(passes, steps))

    def _extend(self, beam, oid, options, tails, budget):
        queue = deque(
            self._branches(node, oid, options, tails)
            for node in beam
            if len(node.steps) < MAX_MOVES
        )
        results = []
        while queue:
            branch = queue.popleft()
            steps = next(branch, None)
            if not steps:
                continue
            if not budget:
                self.partial = True
                break
            candidate = self._probe(steps)
            if candidate is None:
                break
            if candidate:
                results.append(candidate)
            budget -= 1
            queue.append(branch)
        return results

    def search(self, selection):
        """Keep competing assignments alive, including the option to defer a move."""
        candidates = list(islice(self._candidates(selection), MAX_CANDIDATES))
        if selection is None and (
            len(candidates) < len(self.eligible) or len(candidates) > MAX_MOVES
        ):
            self.partial = True
        root = Choice((), (0, 0, 0, 0, 0, [], ()))
        beam = [root]
        options = {i: self._options(i) for i in candidates}
        if selection:
            for i, target in selection.items():
                if target:
                    options[i] = [pos for pos in options[i] if pos[0] == target]
        tails = {
            mid: group[-1]["id"]
            for mid, group in self.groups.items()
            if group and group[-1]["id"] in options
        }
        for j, i in enumerate(candidates):
            # Spend probes across the queue instead of exhausting them on the
            # first flexible job in a large plant.
            budget = max(1, (MAX_PROBES - self.checked) // (len(candidates) - j))
            pending, variants = [], []
            for node in beam:
                included = any(s.oid == i for s in node.steps)
                if included or not selection:
                    variants.append(node)
                if not included:
                    pending.append(node)
            variants.extend(self._extend(pending, i, options, tails, budget))
            variants = list({v.steps: v for v in variants}.values())
            if len(variants) > WIDTH and j + 1 < len(candidates):
                self.partial = True
            beam = sorted(variants, key=lambda v: v.score)[:WIDTH]
            if not beam or self.checked >= MAX_PROBES or self.work >= MAX_ROWS:
                if j + 1 < len(candidates):
                    self.partial = True
                break

        for choice in sorted(beam, key=lambda v: v.score):
            if not choice.steps or (selection and len(choice.steps) != len(selection)):
                continue
            # A connected-component search is a filter, never the final proof.
            result = _projection(self.cases, self.totals, choice.steps)
            if result:
                return choice.steps, result
        return (), self.original

    def _kit(self, key, passes):
        ids, uncertain = self.units[key], self.unknown[key]
        known = [(i, _worst(passes, i)) for i in ids if i in self.before]
        last = max(known, key=lambda pair: pair[1]["stock"], default=None)
        worst = max(known, key=lambda pair: pair[1]["late"], default=None)
        late = worst[1]["late"] if worst else 0
        return {
            "last": last[0] if last and not uncertain else None,
            "stock": last[1]["stock"] if last and not uncertain else None,
            "late": late if late or not uncertain else None,
            "limiting": worst[0] if late else (uncertain[0] if uncertain else None),
        }

    def _bills(self, result, moved):
        bills = []
        for key, ids in self.units.items():
            before = self._kit(key, self.original)
            after = self._kit(key, result)
            changed = [i for i in ids if i in moved]
            # A fixed sibling has the same clock on both sides. Use the same
            # conservative stock date as the kit, not the board's single clock.
            others = []
            if changed:
                unknown = set(self.unknown[key])
                for i in ids:
                    if i not in moved:
                        known = self.before[i] if i not in unknown else {}
                        others.append(
                            {
                                "id": i,
                                "stock": known.get("stock"),
                                "late": known.get("late"),
                            }
                        )
            bills.append(
                {
                    "owner": key[0],
                    "bill": key[1],
                    "count": len(ids),
                    "unknown": len(self.unknown[key]),
                    "before": before,
                    "after": after,
                    "saved": bool(before["late"] and after["late"] == 0),
                    "changed": changed,
                    "others": others,
                    "remaining": [
                        i
                        for i in ids
                        if i not in moved and (i in self.late[key] or i in self.risks)
                    ],
                }
            )
        return sorted(
            bills,
            key=lambda b: (
                not b["saved"],
                not b["changed"],
                -(b["after"]["late"] or 0),
                b["bill"],
            ),
        )

    def _compare(self, steps, result):
        new = _copy(self.data)
        replay(new, self.totals, [s.move() for s in steps])
        old_rank = _positions(self.rows, self.slots)
        new_rank = _positions(new["orders"], self.slots)
        mids = {m for step in steps for m in (self.rows[step.oid]["machine"], step.mid)}
        changes = []
        for step in steps:
            i = step.oid
            before, after = self.before[i], _worst(result, i)
            changes.append(
                {
                    "id": i,
                    "from": self.rows[i]["machine"],
                    "machine": step.mid,
                    "fromRank": old_rank[i],
                    "rank": new_rank[i],
                    "previous": before["stock"],
                    "stock": after["stock"],
                    "late": before["late"],
                    "change": after["change"],
                    "setup": after["setup"],
                    "previousSetup": before["setup"],
                    "prepare": after["prepare"],
                    "end": after["end"],
                }
            )

        # Use one common clock for both timelines. Worst-case arrival dates
        # above can come from different passes and must not be spliced together.
        def track(groups, slots, mid):
            return [
                {"id": i, **{k: slots[i][k] for k in ("prepare", "start", "end")}}
                for row in groups.get(mid, ())
                if (i := row["id"]) in slots
            ]

        planned = queues(new, self.slots)
        lines = [
            {
                "machine": mid,
                "before": track(self.groups, self.slots, mid),
                "after": track(planned, result[1], mid),
            }
            for mid in sorted(mids)
        ]
        return changes, lines

    def preview(self, selection):
        selected = _selection(selection, self.eligible)
        steps, result = self.search(selected)
        moved = {s.oid for s in steps}
        changes, tracks = self._compare(steps, result) if steps else ([], [])
        bills = self._bills(result, moved)
        alternatives = []
        for i in dict.fromkeys(
            [*(s.oid for s in steps), *islice(self._candidates(None), MAX_CANDIDATES)]
        ):
            machines = list(dict.fromkeys(mid for mid, _ in self._options(i)))
            alternatives.append({"id": i, "machines": machines})
        saved = self._saving(result, moved)
        # A clock tick may advance estimates by a minute. Do not retain an
        # offer across a different prep shift, stock day or kit outcome.
        kits = {
            i: [
                b["saved"],
                b["after"]["late"],
                (b["after"]["stock"] or "")[:10],
                b["after"]["last"],
            ]
            for b in bills
            for i in b["changed"]
        }
        offer = [
            {
                "id": s.oid,
                "machine": s.mid,
                "before": s.before,
                "rank": x["rank"],
                "stock": x["stock"][:10],
                "previous": x["previous"][:10],
                "shift": _prep_shift(x["prepare"]),
                "kit": kits[x["id"]],
                "setup": x["setup"],
                "saved": saved,
            }
            for s, x in zip(steps, changes, strict=True)
        ]
        return {
            "through": self.report["through"],
            "at": self.cases[1].at.isoformat(),
            "checked": self.checked,
            "partial": self.partial,
            "limit": MAX_MOVES,
            "bills": bills,
            "changes": changes,
            "untouched": len(self.slots) - len(changes),
            "saved": saved,
            "tracks": tracks,
            "reasons": self.reasons,
            "remainingDays": {
                i: self.before.get(i, {}).get("late")
                for bill in bills
                for i in bill["remaining"]
            },
            "options": alternatives,
            "offer": offer,
        }


def _prep_shift(stamp):
    at = datetime.fromisoformat(stamp)
    return [pace._day(at), "白班" if 8 <= at.hour < 20 else "夜班"]


def remember(prior, request, preview, actor):
    """Reinsert from each original queue's end, then restore sparse ranks."""
    rows = prior["orders"]
    moved = {r["id"] for r in preview["changes"]}
    stations = {track["machine"] for track in preview["tracks"]}
    following, reverse = {}, []
    for row in reversed(ordered(rows)):
        oid, mid = row["id"], row.get("machine")
        if oid in moved:
            reverse.append(Step(oid, mid, following.get(mid, "")).move())
        following[mid] = oid
    return {
        "actor": actor,
        "catalog": request["catalogVersion"],
        "through": preview["through"],
        "reverse": reverse,
        "ranks": {
            i: r["rank"] for i, r in rows.items() if r.get("machine") in stations
        },
        "runAfter": {i: prior["runAfter"].get(i) for i in moved},
        "changes": preview["changes"],
        "saved": sum(b["saved"] for b in preview["bills"]),
    }


def restore_positions(data, restore):
    for i, rank in restore["ranks"].items():
        data["orders"][i]["rank"] = rank
    cutoffs = data.setdefault("runAfter", {})
    for i, original in restore["runAfter"].items():
        if original is None:
            cutoffs.pop(i, None)
        else:
            cutoffs[i] = original
