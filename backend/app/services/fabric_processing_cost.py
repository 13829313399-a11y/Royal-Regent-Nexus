"""Value the exact remaining fractions of processed fabric against order charges.

Raw money and the physical quantities charged at each processing step travel
separately. A late quote prices just those fractions, including bin transfers
and repairs, without editing any historical receipt or issuing stock again.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext

from app.services.fabric_fees import active_actions, fee_lines
from app.services.fabric_subcontract_attribution import decimal, text

ZERO = Decimal(0)
CENT = Decimal("0.01")


def valued_shares(batch):
    cost = batch.get("processing_cost")
    return cost["shares"] if cost else batch["subcontract_attribution"]["shares"]


def prices(lines):
    """Amount, physical denominator and unresolved component by receipt."""
    result = {}
    uncertain = set()
    for row in lines:
        key = row["receipt_id"]
        if row["kind"] == "MINIMUM":
            if row["amount"] is None:
                uncertain.add((row["order_id"], row["output_id"]))
            elif key in result:
                result[key]["amount"] += decimal(row["amount"])
                result[key]["minimum"] = decimal(row["amount"])
        else:
            result[key] = dict(amount=decimal(row["amount"]), quantity=decimal(row["physical_quantity"]),
                               pending="加工费待核价" if row["amount"] is None else "",
                               output=(row["order_id"], row["output_id"]), price_date=row.get("price_date"))
    for item in result.values():
        if item["output"] in uncertain:
            item["pending"] = "最低消费差额待核"
    return result


def rates_for(entries):
    result = prices(fee_lines(entries))
    for order_id in {row['data']['order_id'] for row in entries.values()
                     if row['kind'] == 'SUB_ACTION' and row['data']['kind'] == 'CLOSE'}:
        for row in active_actions(entries, order_id).values():
            if row['kind'] != 'CLOSE':
                continue
            for receipt_id, adjustment in row.get('raw_cost_adjustments', {}).items():
                if receipt_id in result:
                    result[receipt_id]['raw_delta'] = adjustment
    return result


def order_costs(view, charges):
    """Whole-order cost is based on original physical receipts, not current stock."""
    groups = defaultdict(list)
    for event in view['events']:
        if event['kind'] == 'RECEIVE' and not event['voided'] and not event.get('rework_id'):
            groups[event['output_id']].append(event)
    output = []
    with localcontext() as ctx:
        ctx.prec = 60
        for line in view['outputs']:
            rows = groups.get(line['id'], ())
            if not rows:
                continue
            quantity = sum((decimal(row['quantity']) for row in rows), ZERO)
            raw = defaultdict(Decimal)
            pending = False
            for row in rows:
                shares = row.get('attribution', {}).get('shares', ())
                pending |= not shares or any(part['unpriced'] or part.get('processing_units') for part in shares)
                for part in shares:
                    for code, amount in part['amounts'].items():
                        raw[code] += decimal(amount)
            fees = ZERO
            for charge in charges:
                if charge['output_id'] == line['id']:
                    pending |= charge['amount'] is None
                    fees += decimal(charge['amount'])
            totals = raw.copy()
            totals['CNY'] += fees
            if len(totals) > 1 and not fees and not raw.get('CNY'):
                del totals['CNY']
            currency = next(iter(totals)) if len(totals) == 1 else ''
            avg = ((totals[currency] / quantity).quantize(CENT, rounding=ROUND_HALF_UP)
                   if currency and not pending and quantity else None)
            output.append(dict(output_id=line['id'], item_name=line['item_name'], quantity=text(quantity),
                unit=line['unit'], currency=currency, average=text(avg) if avg is not None else None,
                totals={code:text(amount.quantize(CENT, rounding=ROUND_HALF_UP)) for code, amount in totals.items()},
                pending=pending))
    return output


def expensed_delta(source, before, after, stock, identifiers, later):
    """The two amount-only components that belong to fractions no longer on hand."""
    old, new = before or {}, after or {}
    minimum = new.get('minimum', ZERO) - old.get('minimum', ZERO)
    a, b = old.get('raw_delta', {}), new.get('raw_delta', {})
    loss = {code: decimal(b.get(code)) - decimal(a.get(code)) for code in a.keys() | b.keys()}
    if not (minimum or any(loss.values())) or not source:
        return {}, {}
    denominator = (new or old)['quantity']
    if not denominator:
        return {}, {}
    with localcontext() as ctx:
        ctx.prec = 60
        by_owner = defaultdict(Decimal)
        for part in source['data'].get('subcontract_attribution', {}).get('shares', ()):
            by_owner[part['customer_name']] += decimal(part['quantity'])
        for identifier in identifiers:
            for part in stock[identifier].get('subcontract_attribution', {}).get('shares', ()):
                by_owner[part['customer_name']] -= decimal(part.get('processing_units', {}).get(source['id']))
        # Stock is replayed in registration order. Undo subsequent periods'
        # signed movements to count only what was consumed at the posting date.
        for owner, delta in later.items():
            by_owner[owner] += delta
        used = {owner: amount/denominator for owner, amount in by_owner.items() if amount > 0}
        return ({(owner, 'CNY'): weight*minimum for owner, weight in used.items()} if minimum else {},
                {(owner, code): weight*delta for owner, weight in used.items() for code, delta in loss.items() if delta})


def materialize(batch, rates):
    shares = batch.get("subcontract_attribution", {}).get("shares", ())
    batch.pop("processing_cost", None)
    if not any(part.get("processing_units") for part in shares):
        return
    with localcontext() as ctx:
        ctx.prec = 60
        raw = defaultdict(Decimal)
        fees = ZERO
        valued, pending = [], {}
        for share in shares:
            amounts = dict(share["amounts"])
            for code, value in amounts.items():
                raw[code] += decimal(value)
            charge = ZERO
            unpriced = share["unpriced"]
            if unpriced:
                pending["原料成本待核"] = None
            for key, units in share.get("processing_units", {}).items():
                if not decimal(units):
                    continue
                rate = rates.get(key)
                if rate:
                    charge += decimal(units) * rate["amount"] / rate["quantity"]
                    for code, adjustment in rate.get("raw_delta", {}).items():
                        delta = decimal(units) * decimal(adjustment) / rate["quantity"]
                        raw[code] += delta
                        amounts[code] = text(decimal(amounts.get(code)) + delta)
                if not rate or rate["pending"]:
                    pending[rate["pending"] if rate else "加工费待核价"] = None
                    unpriced = True
            if charge:
                amounts["CNY"] = text(decimal(amounts.get("CNY")) + charge)
            fees += charge
            valued.append({**share, "amounts": amounts, "unpriced": unpriced})
        totals = raw.copy()
        if fees or not totals:
            totals["CNY"] += fees
        currency = next(iter(totals)) if len(totals) == 1 else ""
        unit_price = None
        if currency and not pending and decimal(batch["quantity"]):
            unit_price = text((totals[currency] / decimal(batch["quantity"])).quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP))
        batch["processing_cost"] = dict(
            shares=valued, currency=currency, unit_price=unit_price, pending="、".join(pending),
            raw={code: text(amount.quantize(CENT, rounding=ROUND_HALF_UP)) for code, amount in raw.items()},
            fee=text(fees.quantize(CENT, rounding=ROUND_HALF_UP)) if not pending or fees else None,
            totals={code: text(amount.quantize(CENT, rounding=ROUND_HALF_UP)) for code, amount in totals.items()})


class ProcessingCosts:
    def __init__(self):
        self.orders = {}
        self.rates = {}
        self.holders = defaultdict(set)
        self.order_receipts = defaultdict(set)

    def post(self, entry, stock, entries, observer):
        # For a stock snapshot all fees can be joined in one pass at the end.
        # The amount journal also needs each change in its own accounting period.
        if not observer:
            return
        body, kind, key = entry["data"], entry["kind"], entry["id"]
        if kind == "SUB_ORDER" and body.get("fee_version"):
            self.orders[body["id"]] = {key: entry}
        if kind in ("SUB_ACTION", "SUB_PRICE") and body["order_id"] in self.orders:
            order = self.orders[body["order_id"]]
            order[key] = entry
            if kind == "SUB_PRICE" or body.get("kind") in ("RECEIVE", "CLOSE", "VOID"):
                updated = rates_for(order)
                # A backdated receipt may change the minimum or rounding of a later receipt.
                # Apply each change no earlier than both the trigger and the affected stock.
                trigger = entries[body['stock_id']] if body.get('kind') == 'RECEIVE' else entry
                by_posting = defaultdict(list)
                prior_sources = self.order_receipts[body["order_id"]]
                self.order_receipts[body["order_id"]] = set(updated)
                for source in sorted(prior_sources | updated.keys()):
                    rate = updated.get(source)
                    previous = self.rates.get(source)
                    if previous == rate:
                        continue
                    receipt = entries[source]
                    later = (receipt['accounting_month'], receipt['business_date']) > (
                        trigger['accounting_month'], trigger['business_date'])
                    by_posting[receipt['id'] if later else trigger['id']].append((source, previous, rate))
                for posting in sorted((entries[key] for key in by_posting),
                                      key=lambda row: (row['accounting_month'], row['business_date'], row['sequence'])):
                    changed = set()
                    offset = defaultdict(lambda: defaultdict(Decimal))
                    for source, previous, rate in by_posting[posting['id']]:
                        held = self.holders[source]
                        later = observer.reprice_later(source, posting, previous, rate, offset)
                        minimum, loss = expensed_delta(entries[source], previous, rate, stock, held, later)
                        if minimum or loss:
                            observer.processing_expensed(posting, entries[source], minimum, loss)
                        if rate:
                            self.rates[source] = rate
                        else:
                            self.rates.pop(source, None)
                        changed.update(held)
                    if changed:
                        for identifier in changed:
                            materialize(stock[identifier], self.rates)
                        observer.processing(entry, changed, stock, posting, offset)
            return
        original = entries.get(body.get("original_id"), {}).get("data", {}) if kind == "CORRECTION" else {}
        for identifier in {key, body.get("batch_id"), body.get("original_id"), original.get("batch_id")}:
            batch = stock.get(identifier)
            if batch and batch.get("subcontract_attribution"):
                for share in batch["subcontract_attribution"]["shares"]:
                    for source in share.get("processing_units", ()):
                        self.holders[source].add(identifier)
                materialize(batch, self.rates)

    def finish(self, stock, entries, observer):
        from app.services import fabric_customer_inventory as inventory
        if not observer:
            self.rates = rates_for(entries)
        rows = []
        for batch in stock.values():
            if not batch.get("subcontract_attribution"):
                continue
            materialize(batch, self.rates)
            if not batch.get("processing_cost"):
                continue
            root = stock[batch.get("order_root_batch_id") or batch["original_batch_id"]]
            rows.extend(inventory.stock_rows(batch, root, {}))
        # Reuse the customer ledger’s voucher-level penny allocation across bins.
        inventory.round_attributed_amounts(rows)
        totals = defaultdict(lambda: defaultdict(Decimal))
        for row in rows:
            if row["amount"] is not None:
                totals[row["batch_id"]][row["currency"]] += decimal(row["amount"])
        for identifier, amounts in totals.items():
            cost = stock[identifier]["processing_cost"]
            cost["totals"] = {code: text(amount) for code, amount in amounts.items()}
