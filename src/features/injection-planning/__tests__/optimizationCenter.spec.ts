import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import type { PlanningApi } from "@/api/injectionPlanning";
import OptimizationCenter from "@/features/injection-planning/OptimizationCenter.vue";
import type {
  Comparison,
  Difference,
  Metrics,
  Point,
  Run,
  ScopeData,
  VariantData,
} from "@/features/injection-planning/optimizerTypes";

const t = (n: number) => `2026-11-26T${String(n).padStart(2, "0")}:00:00+08:00`;
const metrics: Metrics = {
  jobs: 2,
  unknown: 0,
  late: 2,
  late_days: 3.25,
  urgent_late: 1,
  urgent_late_days: 0.75,
  setup_minutes: 40,
  setup_unknown: 0,
  mold_unknown: 0,
  color_unknown: 0,
  rank_unknown: 0,
  spray_conflicts: 0,
  queue_gap_minutes: 0,
  excess_machine_a: 0,
  mold_changes: 1,
  color_changes: 0,
  color_reversals: 0,
  material_changes: 0,
  changed: 1,
};
const before: Point = {
  machine_id: "A",
  machine: "甲机",
  sequence: 1,
  locked: false,
  start: t(6),
  end: t(9),
  stock_in: t(12),
  due: null,
  slack: "3",
  setup_minutes: "10",
};
const difference: Difference = {
  demand_id: "stub-order",
  code: "HX-009",
  selected: true,
  outside: false,
  before,
  after: {
    ...before,
    machine_id: "B",
    machine: "乙机",
    sequence: 2,
    start: t(7),
    end: t(10),
  },
};
const source: ScopeData = {
  factory_id: "huaxing",
  revision: 19,
  as_of: t(5),
  published: "official",
  plan: { id: "official", status: "published", version: 3, reason: "合成基线" },
  plans: [],
  machines: [
    { id: "A", code: "甲机" },
    { id: "B", code: "乙机" },
  ],
  orders: [],
  total: 0,
  fixed_count: 0,
  overview: [],
  objectives: [],
  rules: "H01-H10",
  algorithm: "synthetic",
};
const run: Run = {
  id: "run-one",
  state: "completed",
  stage: "本次已复验",
  progress: 100,
  stale: false,
  created_at: t(5),
  input: {
    mode: "urgent",
    machine_ids: ["A", "B"],
    demand_ids: ["stub-order"],
    urgent_ids: ["stub-order"],
    all_in_range: false,
    start: t(5),
    end: t(19),
    expected_revision: 19,
    operation_id: "only-a-test",
    budget_seconds: 60,
    seed: 0,
  },
  basis: { factory_revision: 19, as_of: t(5), plan_version: 3 },
  baseline: metrics,
  variants: ["stable", "delivery"].map((id) => ({
    id: id as "stable" | "delivery",
    feasible: true,
    applicable: true,
    metrics,
    moves_count: 1,
    differences_count: 1,
    blockers_count: 0,
    unplaced_count: 0,
  })),
};
const proposal: VariantData = {
  differences: [difference],
  differences_count: 1,
  blockers: [],
  blockers_count: 0,
  unplaced: [],
  unplaced_count: 0,
  moves: [{ demand_id: difference.demand_id }],
  moves_count: 1,
};
const comparison: Comparison = {
  token: "a".repeat(64),
  applicable: true,
  changed: 1,
  differences: [difference],
  blockers: [],
  differences_count: 1,
  blockers_count: 0,
  metrics: { ...metrics, late_days: 6.375, setup_minutes: 87.5 },
};
let wrapper: VueWrapper | undefined;
afterEach(() => {
  wrapper?.unmount();
  vi.restoreAllMocks();
});

async function arrange(
  failDetail = false,
  accepted?: Promise<{ id: string; version: number }>,
) {
  let detailCalls = 0;
  const api = {
    get: vi.fn(async (path: string) => {
      if (path.endsWith("/scope")) return source;
      if (path === "/optimizer/jobs")
        return {
          data: [
            {
              ...run,
              mode: run.input.mode,
              machines: 2,
              orders: 1,
              revision: 19,
            },
          ],
        };
      if (path.includes("/variants/")) {
        ++detailCalls;
        if (failDetail && detailCalls === 1) throw Error("读取方案时网络中断");
        return proposal;
      }
      if (path === "/optimizer/jobs/run-one") return run;
      throw Error("Unexpected read " + path);
    }),
    post: vi.fn(async (path: string) => {
      if (path.includes("/compare")) return comparison;
      if (path.endsWith("/accept") && accepted) return accepted;
      throw Error("Unexpected write " + path);
    }),
  };
  wrapper = mount(OptimizationCenter, {
    props: { api: api as unknown as PlanningApi, actions: ["plan_write"] },
  });
  const w = wrapper;
  const click = async (text: string) => {
    const go = w.findAll("button").find((x) => x.text().includes(text));
    expect(go, `button ${text}`).toBeDefined();
    await go!.trigger("click");
    await flushPromises();
  };
  await flushPromises();
  await click("试算记录");
  const stored = w
    .get(".opt-history")
    .findAll("button")
    .find((b) => b.text().includes("已完成"));
  expect(stored).toBeDefined();
  await stored!.trigger("click");
  await flushPromises();
  return { w, click, api, detailCalls: () => detailCalls };
}

describe("方案交互回归 · 试算选择与恢复", () => {
  it("读取区段失败后使用页面的重新读取恢复同一方案及作业", async () => {
    const { w, click, detailCalls } = await arrange(true);
    expect(w.find("[role=alert]").exists()).toBe(true);
    await click("重新读取");
    expect(detailCalls()).toBeGreaterThan(1);
    expect(w.text()).toContain("HX-009");
  });

  it("本人刚填的签认依据，在改看另一方案时不会自动沿用到另一个方案的签认输入", async () => {
    const { w, click } = await arrange();
    await click("重算并核对");
    const proof = () =>
      w
        .findAll("label")
        .find((l) => l.text().includes("调整依据"))
        ?.find("input");
    expect(proof()?.exists()).toBe(true);
    await proof()!.setValue("仅适用于队列稳定方案的合成依据");
    vi.spyOn(window, "confirm").mockReturnValue(true);
    await click("交期优先方案");
    await click("重算并核对");
    expect((proof()!.element as HTMLInputElement).value).toBe("");
  });

  it("部分接受复验以该组合的全厂延期和准备分钟指导签认", async () => {
    const { w, click } = await arrange();
    await click("选择部分变更");
    const item = w.findAll("label").find((l) => l.text().includes("HX-009"));
    expect(item).toBeDefined();
    await item!.get("input").setValue(true);
    await click("重算并核对所选");
    expect(w.text()).toContain("6.375");
    expect(w.text()).toContain("87.5");
  });

  it("急单场景给出优先订单自身的已知延期量，让排期员与全体延期区分", async () => {
    const { w } = await arrange();
    expect(w.text()).toMatch(/急单.{0,8}(延|逾)期/);
    expect(w.text()).toContain("0.75");
    expect(w.text()).toContain("3.25");
  });

  it("拒绝丢弃签认依据时，发生原生 change 的部分选单勾选也回到原值", async () => {
    const { w, click } = await arrange();
    await click("选择部分变更");
    const item = () =>
      w
        .findAll("label")
        .find((l) => l.text().includes("HX-009"))!
        .get("input");
    await item().setValue(true);
    await click("重算并核对所选");
    const proof = w
      .findAll("label")
      .find((l) => l.text().includes("调整依据"))!
      .get("input");
    await proof.setValue("只签认 HX-009");
    vi.spyOn(window, "confirm").mockReturnValue(false);
    await item().setValue(false);
    await flushPromises();
    expect((item().element as HTMLInputElement).checked).toBe(true);
    expect((proof.element as HTMLInputElement).value).toBe("只签认 HX-009");
  });

  it("已填依据后点返回选单，拒绝丢弃可继续当前核对", async () => {
    const { w, click } = await arrange();
    await click("重算并核对");
    const proof = () =>
      w
        .findAll("label")
        .find((l) => l.text().includes("调整依据"))
        ?.find("input");
    await proof()!.setValue("继续当前核对");
    vi.spyOn(window, "confirm").mockReturnValue(false);
    await click("返回选单");
    expect(proof()?.exists()).toBe(true);
    expect((proof()!.element as HTMLInputElement).value).toBe("继续当前核对");
  });

  it("生成草稿在途时切方案尝试不能丢失事务返回的唯一草稿", async () => {
    let finish!: (receipt: { id: string; version: number }) => void;
    const accepted = new Promise<{ id: string; version: number }>((resolve) => {
      finish = resolve;
    });
    const { w, click, api } = await arrange(false, accepted);
    await click("重算并核对");
    const proof = w
      .findAll("label")
      .find((l) => l.text().includes("调整依据"))!
      .get("input");
    await proof.setValue("明确签认稳定方案");
    await w.get(".opt-confirm input[type=checkbox]").setValue(true);
    await click("生成 P2 草稿");
    vi.spyOn(window, "confirm").mockReturnValue(true);
    try {
      await click("交期优先方案");
    } finally {
      finish({ id: "real-response-1", version: 4 });
      await flushPromises();
    }
    expect(
      api.post.mock.calls.filter(([path]) => path.endsWith("/accept")),
    ).toHaveLength(1);
    expect(w.text()).toContain("已生成手工排程草稿 v4");
    expect(
      w.findAll("button").some((b) => b.text().includes("打开 P2 草稿")),
    ).toBe(true);
  });
});
