import {
  computed,
  nextTick,
  onBeforeUnmount,
  ref,
  shallowRef,
  watch,
} from "vue";
import type { PlanningApi } from "@/api/injectionPlanning";
import { failure } from "./dailyTypes";
import { fromInput, shanghaiDateTime } from "./assistTypes";
import type {
  Comparison,
  Mode,
  Point,
  Run,
  ScopeData,
  SolveInput,
  Strategy,
  VariantData,
} from "./optimizerTypes";

import { running } from "./optimizerTypes";
export type OptimizerEvents = {
  dirty: [v: boolean];
  saving: [v: boolean];
  draft: [id: string, demand?: string];
};
export function useOptimizerWorkspace(
  props: Readonly<{ api: PlanningApi; actions: string[] }>,
  emit: {
    <K extends keyof OptimizerEvents>(
      name: K,
      ...args: OptimizerEvents[K]
    ): void;
  },
) {
  const writer = computed(() => props.actions.includes("plan_write"));
  const mode = ref<Mode>("incremental"),
    scope = shallowRef<ScopeData>(),
    data = shallowRef<VariantData>();
  const run = shallowRef<Run>(),
    compare = shallowRef<Comparison>(),
    strategy = ref<Strategy>("stable");
  const descriptions: Record<Mode, string> = {
    incremental: "将新单插入已选资源，保留既有队列。",
    urgent: "指定急单，核对提前与被推迟的工单。",
    breakdown: "指定故障机与停机时窗，查看连带影响。",
    global: "在明确勾选的订单、机台和时窗内比较整体顺序。",
  };
  const search = ref(""),
    query = ref(""),
    pool = ref<"all" | "new" | "fixed">("all"),
    page = ref(0);
  const picked = ref<string[]>([]),
    machines = ref<string[]>([]),
    urgent = ref<string[]>([]),
    whole = ref(false);
  const now = Date.now(),
    start = ref(shanghaiDateTime(new Date(now)).slice(0, 10) + "T00:00"),
    end = ref(
      shanghaiDateTime(new Date(now + 7 * 86400000)).slice(0, 10) + "T23:59",
    );
  const failed = ref(""),
    faultStart = ref(start.value),
    faultEnd = ref(shanghaiDateTime(new Date(now + 86400000)));
  const plan = ref(""),
    reference = ref(""),
    budget = ref(60),
    seed = ref(0),
    shadow = ref(""),
    advanced = ref(false);
  const revision = ref(0),
    sourceBusy = ref(false),
    sourceError = ref(""),
    opError = ref(""),
    notice = ref("");
  const busy = ref(""),
    collapsed = ref(false),
    selectedRow = ref(""),
    group = ref<"differences" | "unplaced" | "blockers">("differences");
  const partial = ref(false),
    subset = ref<string[]>([]),
    priorityException = ref(false),
    reason = ref(""),
    consent = ref(false),
    detailPage = ref(0),
    comparePage = ref(0);
  const history = ref<
      {
        id: string;
        state: string;
        created_at: string;
        stage: string;
        mode: Mode;
        machines: number;
        orders: number | null;
        revision: number;
      }[]
    >([]),
    historyOpen = ref(false);
  const receiptButton = ref<HTMLButtonElement>()
  const scopeToggle = ref<HTMLButtonElement>(),
    historyTrigger = ref<HTMLButtonElement>();
  async function toggleScope() {
    collapsed.value = !collapsed.value;
    await nextTick();
    scopeToggle.value?.focus();
  }
  async function closeHistory() {
    historyOpen.value = false;
    await nextTick();
    historyTrigger.value?.focus();
  }
  const draft = ref(""),
    draftFocus = ref(""),
    lastRequest = ref(""),
    retryOp = ref(""),
    lastChoice = ref(""),
    acceptOp = ref("");
  const runId = ref(""),
    timer = ref(0);
  let sourceGen = 0,
    pollGen = 0,
    detailGen = 0,
    operationGen = 0,
    alive = true;
  const lane = computed(() =>
    compare.value ? compare.value.differences : (data.value?.differences ?? []),
  );
  const detail = computed(() =>
    (run.value ? lane.value : scope.value?.overview)?.find(
      (r) => r.demand_id === selectedRow.value,
    ),
  );
  const pointTime = (p: Point | null, key: "end" | "stock_in" | "slack") => {
    if (!p) return null;
    const scenario = (
      {
        end: "scenario_end",
        stock_in: "scenario_stock_in",
        slack: "scenario_slack",
      } as const
    )[key];
    return scenario in p ? p[scenario] : p[key];
  };
  const option = computed(() =>
    run.value?.variants.find((v) => v.id === strategy.value),
  );
  const displayedMetrics = computed(
    () => compare.value?.metrics ?? option.value?.metrics,
  );
  const epoch = computed(
    () => run.value?.basis?.factory_revision ?? scope.value?.revision,
  );
  const bounds = shallowRef<{
    total: number;
    fixed: number;
    eligible: number;
    orders: {
      id: string;
      code: string;
      machine: string | null;
      sequence: number | null;
      reason: string | null;
    }[];
  }>();
  const rangePage = ref(0);
  watch(
    [
      mode,
      machines,
      picked,
      urgent,
      whole,
      start,
      end,
      failed,
      faultStart,
      faultEnd,
      plan,
      reference,
      shadow,
      revision,
    ],
    () => {
      bounds.value = undefined;
      rangePage.value = 0;
    },
  );
  async function inspectBounds(offset = 0) {
    if (busy.value) return;
    opError.value = "";
    busy.value = "scope";
    try {
      const payload = keyBody();
      if (!payload) return;
      const res = await props.api.post<NonNullable<typeof bounds.value>>(
        "/optimizer/scope/preview?offset=" + offset * 20 + "&limit=20",
        { ...payload, operation_id: "read-only-scope" },
      );
      if (alive) {
        bounds.value = res;
        rangePage.value = offset;
      }
    } catch (e) {
      if (alive) opError.value = errorMessage(e);
    } finally {
      if (alive) busy.value = "";
    }
  }
  const active = computed(() => running(run.value?.state));
  const issues = computed(() =>
    group.value === "blockers"
      ? (compare.value?.blockers ?? data.value?.blockers ?? [])
      : (data.value?.unplaced ?? []),
  );
  const displayedCount = computed(() =>
    group.value === "differences"
      ? (compare.value?.differences_count ?? data.value?.differences_count ?? 0)
      : group.value === "blockers"
        ? (compare.value?.blockers_count ?? data.value?.blockers_count ?? 0)
        : (data.value?.unplaced_count ?? 0),
  );
  const lockedInputs = computed(() => active.value || Boolean(busy.value));
  const basisText = computed(() =>
    scope.value?.plan.id
      ? (scope.value.plan.status === "published" ? "正式计划" : "手工草稿") +
        " v" +
        scope.value.plan.version
      : "暂无正式计划",
  );
  const selectedCount = computed(() =>
    whole.value ? "范围内全部" : String(picked.value.length),
  );
  function changed(ids: string[], id: string) {
    return ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id];
  }
  function clearCompare() {
    ++operationGen;
    compare.value = undefined;
    consent.value = false;
    acceptOp.value = "";
    lastChoice.value = "";
    comparePage.value = 0;
    busy.value = "";
  }
  function toggleOrder(id: string) {
    picked.value = changed(picked.value, id);
    urgent.value = urgent.value.filter((d) => picked.value.includes(d));
    whole.value = false;
  }
  function pickMode(value: Mode) {
    mode.value = value;
    if (value === "urgent" && !urgent.value.length && picked.value.length === 1)
      urgent.value = [...picked.value];
  }
  function searchNow() {
    page.value = 0;
    query.value = search.value.trim();
    revision.value++;
  }
  watch([plan, pool], () => {
    page.value = 0;
  });
  async function readScope() {
    const n = ++sourceGen;
    sourceBusy.value = true;
    sourceError.value = "";
    try {
      const result = await props.api.get<ScopeData>("/optimizer/scope", {
        ...(plan.value ? { plan_id: plan.value } : {}),
        search: query.value,
        pool: pool.value,
        offset: page.value * 30,
        limit: 30,
      });
      if (!alive || n !== sourceGen) return;
      scope.value = result;
      if (!selectedRow.value)
        selectedRow.value = result.overview[0]?.demand_id ?? "";
    } catch (e) {
      if (alive && n === sourceGen) {
        sourceError.value = failure(e);
        scope.value = undefined;
      }
    } finally {
      if (alive && n === sourceGen) sourceBusy.value = false;
    }
  }
  watch([() => props.api, plan, query, pool, page, revision], readScope, {
    immediate: true,
  });
  function keyBody(): Omit<SolveInput, "operation_id"> | undefined {
    if (!scope.value) return;
    if (!machines.value.length || (!whole.value && !picked.value.length))
      throw Error("请选择可调整的订单和机台。");
    if (!start.value || !end.value || start.value >= end.value)
      throw Error("请选择有效的起止时窗。");
    if (mode.value === "urgent" && !urgent.value.length)
      throw Error("请在订单范围里标记至少一笔急单。");
    if (
      mode.value === "breakdown" &&
      (!machines.value.includes(failed.value) ||
        !faultStart.value ||
        !faultEnd.value)
    )
      throw Error("请选择已纳入范围的故障机台和停机时窗。");
    return {
      mode: mode.value,
      machine_ids: [...machines.value],
      demand_ids: whole.value ? [] : [...picked.value],
      all_in_range: whole.value,
      urgent_ids: mode.value === "urgent" ? [...urgent.value] : [],
      start: fromInput(start.value),
      end: fromInput(end.value),
      expected_revision: scope.value.revision,
      seed: seed.value,
      budget_seconds: budget.value,
      plan_id: plan.value || null,
      reference_plan_id: reference.value || null,
      failed_machine_id: mode.value === "breakdown" ? failed.value : null,
      fault:
        mode.value === "breakdown"
          ? {
              start: fromInput(faultStart.value),
              end: fromInput(faultEnd.value),
            }
          : null,
      as_of: shadow.value ? fromInput(shadow.value) : null,
    };
  }
  function retryReads() {
    revision.value++;
    if (runId.value) {
      releasePoll();
      void poll(++pollGen);
      if (run.value?.variants.length) void readDetail();
    }
  }
  function releasePoll() {
    window.clearTimeout(timer.value);
    ++pollGen;
  }
  function openRun(id: string) {
    if (busy.value === "accept" || !discardChoiceEdits()) return;
    clearCompare();
    releasePoll();
    ++detailGen;
    runId.value = id;
    run.value = undefined;
    data.value = undefined;
    draft.value = "";
    notice.value = "";
    opError.value = "";
    reason.value = "";
    historyOpen.value = false;
    partial.value = false;
    subset.value = [];
    detailPage.value = 0;
    group.value = "differences";
    void poll(++pollGen);
  }
  async function poll(n: number) {
    try {
      const result = await props.api.get<Run>("/optimizer/jobs/" + runId.value);
      if (!alive || n !== pollGen) return;
      if (!run.value) readInput(result.input);
      const first = !run.value?.variants.length;
      run.value = result;
      opError.value = "";
      if (running(result.state)) {
        timer.value = window.setTimeout(() => void poll(n), 750);
      } else if (first && result.variants.length) {
        strategy.value =
          result.variants.find((v) => v.applicable)?.id ??
          result.variants[0]!.id;
        void readDetail();
      }
    } catch (e) {
      if (alive && n === pollGen) opError.value = failure(e);
    }
  }
  function errorMessage(e: unknown) {
    return e instanceof Error && !("response" in e) ? e.message : failure(e);
  }
  async function launch() {
    if (!writer.value || lockedInputs.value) return;
    busy.value = "solve";
    opError.value = "";
    notice.value = "";
    try {
      const body = keyBody();
      if (!body) return;
      const key = JSON.stringify(body);
      if (lastRequest.value !== key || !retryOp.value) {
        retryOp.value = crypto.randomUUID();
        lastRequest.value = key;
      }
      const response = await props.api.post<{ id: string }>("/optimizer/jobs", {
        ...body,
        operation_id: retryOp.value,
      });
      if (!alive) return;
      retryOp.value = "";
      openRun(response.id);
    } catch (e) {
      if (alive) opError.value = errorMessage(e);
    } finally {
      if (alive) busy.value = "";
    }
  }
  async function replaySnapshot() {
    if (
      !writer.value ||
      busy.value ||
      !run.value?.snapshot_id ||
      !discardChoiceEdits()
    )
      return;
    const id = run.value.id;
    busy.value = "replay";
    opError.value = "";
    try {
      const res = await props.api.post<{ id: string }>(
        "/optimizer/jobs/" + id + "/replay",
        { operation_id: crypto.randomUUID() },
      );
      if (alive) openRun(res.id);
    } catch (e) {
      if (alive) opError.value = failure(e);
    } finally {
      if (alive) busy.value = "";
    }
  }
  async function stop(discard = false) {
    if (!run.value || busy.value || (discard && !discardChoiceEdits())) return;
    busy.value = "stop";
    opError.value = "";
    try {
      await props.api.post(
        "/optimizer/jobs/" + run.value.id + (discard ? "/discard" : "/cancel"),
        {},
      );
      if (alive) {
        clearCompare();
        releasePoll();
        data.value = undefined;
        void poll(++pollGen);
      }
    } catch (e) {
      if (alive) opError.value = failure(e);
    } finally {
      if (alive) busy.value = "";
    }
  }
  async function showHistory() {
    if (busy.value === "accept") return;
    historyOpen.value = !historyOpen.value;
    if (!historyOpen.value) return;
    try {
      const res = await props.api.get<{ data: typeof history.value }>(
        "/optimizer/jobs",
      );
      if (alive) history.value = res.data;
    } catch (e) {
      if (alive) opError.value = failure(e);
    }
  }
  async function readDetail() {
    if (!run.value?.variants.length) return;
    const n = ++detailGen;
    data.value = undefined;
    try {
      const res = await props.api.get<VariantData>(
        "/optimizer/jobs/" + run.value.id + "/variants/" + strategy.value,
        { offset: detailPage.value * 32, limit: 32 },
      );
      if (!alive || n !== detailGen) return;
      data.value = res;
      if (!res.differences.some((r) => r.demand_id === selectedRow.value))
        selectedRow.value = res.differences[0]?.demand_id ?? "";
      if (!res.differences_count && group.value === "differences")
        group.value = res.blockers_count ? "blockers" : "unplaced";
    } catch (e) {
      if (alive && n === detailGen) opError.value = failure(e);
    }
  }
  function discardChoiceEdits() {
    if (
      reason.value.trim() &&
      !window.confirm("放弃当前方案的调整依据并切换？")
    )
      return false;
    reason.value = "";
    return true;
  }
  function choose(id: Strategy) {
    if (busy.value || id === strategy.value || !discardChoiceEdits()) return;
    clearCompare();
    strategy.value = id;
    partial.value = false;
    subset.value = [];
    detailPage.value = 0;
    group.value = "differences";
    void readDetail();
  }
  function changeSubset(id: string, event: Event) {
    const checkbox = event.target as HTMLInputElement;
    if (busy.value || !discardChoiceEdits()) {
      checkbox.checked = subset.value.includes(id);
      return;
    }
    clearCompare();
    subset.value = changed(subset.value, id);
    partial.value = true;
  }
  function flipPartial() {
    if (busy.value || !discardChoiceEdits()) return;
    clearCompare();
    partial.value = !partial.value;
    subset.value = [];
  }
  function turnPage(direction: number) {
    if (compare.value && group.value !== "unplaced") {
      comparePage.value += direction;
      void checkSelection(true);
    } else {
      detailPage.value += direction;
      void readDetail();
    }
  }
  function choice() {
    return {
      variant: strategy.value,
      selected: partial.value ? [...subset.value].sort() : null,
    };
  }
  async function checkSelection(paging = false) {
    if (
      !run.value ||
      !option.value?.applicable ||
      !writer.value ||
      run.value.stale ||
      (partial.value && !subset.value.length)
    )
      return;
    if (!paging) {
      clearCompare();
      comparePage.value = 0;
    }
    const n = ++operationGen;
    busy.value = "compare";
    opError.value = "";
    try {
      const checked = await props.api.post<Comparison>(
        "/optimizer/jobs/" +
          run.value.id +
          "/compare?offset=" +
          comparePage.value * 32 +
          "&limit=32",
        choice(),
      );
      if (!alive || n !== operationGen) return;
      if (compare.value?.token !== checked.token) {
        priorityException.value = false;
        consent.value = false;
        acceptOp.value = "";
      }
      compare.value = checked;
      group.value = checked.blockers.length ? "blockers" : "differences";
      selectedRow.value = checked.differences[0]?.demand_id ?? "";
    } catch (e) {
      if (alive && n === operationGen) {
        opError.value = failure(e);
        compare.value = undefined;
        consent.value = false;
      }
    } finally {
      if (alive && n === operationGen) busy.value = "";
    }
  }
  async function accept() {
    if (
      !consent.value ||
      !reason.value.trim() ||
      !run.value ||
      !compare.value?.applicable ||
      (!!compare.value?.priority_conflicts_count && !priorityException.value) ||
      !writer.value ||
      busy.value
    )
      return;
    const n = ++operationGen;
    busy.value = "accept";
    opError.value = "";
    emit("saving", true);
    try {
      const c = choice(),
        key = JSON.stringify([
          run.value.id,
          c,
          compare.value.token,
          priorityException.value,
          reason.value,
        ]);
      if (lastChoice.value !== key || !acceptOp.value) {
        lastChoice.value = key;
        acceptOp.value = crypto.randomUUID();
      }
      const res = await props.api.post<{
        id: string;
        version: number;
        accepted?: { id: string; code: string }[];
        accepted_count?: number;
        linked_count?: number;
      }>("/optimizer/jobs/" + run.value.id + "/accept", {
        choice: c,
        token: compare.value.token,
        ...(compare.value.priority_conflicts_count && priorityException.value ? {priority_decision: "urgent_before_spray"} : {}),
        operation_id: acceptOp.value,
        expected_revision: run.value.input.expected_revision,
        reason: reason.value.trim(),
      });
      if (!alive || n !== operationGen) return;
      const accepted =
        res.accepted ??
        compare.value.differences
          .filter((d) => d.direct ?? d.selected)
          .map((d) => ({ id: d.demand_id, code: d.code }));
      draft.value = res.id;
      draftFocus.value = accepted[0]?.id ?? "";
      notice.value =
        "已生成手工排程草稿 v" +
        res.version +
        " · 直接接受 " +
        (res.accepted_count ?? accepted.length) +
        " 单 " +
        accepted
          .slice(0, 3)
          .map((d) => d.code)
          .join("、") +
        " · 连带 " +
        (res.linked_count ??
          Math.max(0, compare.value.differences_count - accepted.length)) +
        " 单";
      selectedRow.value = draftFocus.value;
      void nextTick(()=>receiptButton.value?.focus());
      reason.value = "";
      consent.value = false;
      revision.value++;
      emit("dirty", false);
      void poll(pollGen);
    } catch (e) {
      if (alive && n === operationGen) {
        opError.value = failure(e);
        if (
          (e as { response?: { status?: number } }).response?.status === 409
        ) {
          clearCompare();
          revision.value++;
          void poll(pollGen);
        }
      }
    } finally {
      if (alive) {
        emit("saving", false);
        if (n === operationGen) busy.value = "";
      }
    }
  }
  function leaveResult() {
    if (busy.value || !discardChoiceEdits()) return;
    releasePoll();
    clearCompare();
    run.value = undefined;
    runId.value = "";
    data.value = undefined;
    draft.value = "";
    selectedRow.value = scope.value?.overview[0]?.demand_id ?? "";
    reason.value = "";
  }
  function readInput(input: SolveInput) {
    mode.value = input.mode;
    machines.value = [...input.machine_ids];
    picked.value = [...input.demand_ids];
    whole.value = input.all_in_range;
    urgent.value = [...input.urgent_ids];
    start.value = shanghaiDateTime(input.start);
    end.value = shanghaiDateTime(input.end);
    failed.value = input.failed_machine_id ?? "";
    if (input.fault) {
      faultStart.value = shanghaiDateTime(input.fault.start);
      faultEnd.value = shanghaiDateTime(input.fault.end);
    }
    plan.value = input.plan_id ?? "";
    reference.value = input.reference_plan_id ?? "";
    budget.value = input.budget_seconds;
    seed.value = input.seed;
    shadow.value = input.as_of ? shanghaiDateTime(input.as_of) : "";
  }
  function repeat() {
    const input = run.value?.input;
    if (busy.value || !input || !discardChoiceEdits()) return;
    readInput(input);
    shadow.value = "";
    leaveResult();
    revision.value++;
    notice.value = "已载入本次范围，可按当前现场重新求解。";
  }
  watch([reason, consent], () =>
    emit("dirty", !!(reason.value.trim() || consent.value)),
  );
  onBeforeUnmount(() => {
    alive = false;
    releasePoll();
    ++sourceGen;
    ++detailGen;
    ++operationGen;
  });

  return {
    scope,
    run,
    data,
    compare,
    strategy,
    writer,
    mode,
    descriptions,
    search,
    pool,
    page,
    picked,
    machines,
    urgent,
    whole,
    start,
    end,
    failed,
    faultStart,
    faultEnd,
    plan,
    reference,
    budget,
    seed,
    shadow,
    advanced,
    sourceBusy,
    sourceError,
    opError,
    notice,
    busy,
    collapsed,
    selectedRow,
    group,
    partial,
    subset,
    reason,
    priorityException,
    consent,
    detailPage,
    comparePage,
    history,
    historyOpen,
    draft,
    draftFocus,
    runId,
    receiptButton,scopeToggle,
    historyTrigger,
    option,
    displayedMetrics,
    epoch,
    lane,
    detail,
    active,
    issues,
    displayedCount,
    lockedInputs,
    basisText,
    selectedCount,
    bounds,
    rangePage,
    inspectBounds,
    changed,
    toggleOrder,
    pickMode,
    searchNow,
    openRun,
    launch,
    stop,
    showHistory,
    choose,
    changeSubset,
    flipPartial,
    turnPage,
    checkSelection,
    accept,
    leaveResult,
    repeat,
    replaySnapshot,
    toggleScope,
    closeHistory,
    retryReads,
    pointTime,
  };
}
