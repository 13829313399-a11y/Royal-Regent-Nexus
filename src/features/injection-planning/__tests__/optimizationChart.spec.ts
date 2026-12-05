import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import OptimizationChart from "@/features/injection-planning/OptimizationChart.vue";
import type {
  Difference,
  Point,
} from "@/features/injection-planning/optimizerTypes";

const at = (hour: number) =>
  `2026-11-26T${String(hour).padStart(2, "0")}:00:00+08:00`;
const standard: Point = {
  machine: "合成 A 机",
  machine_id: "machine-a",
  sequence: 1,
  locked: false,
  start: at(8),
  end: at(10),
  stock_in: null,
  due: null,
  slack: null,
};
const alternate: Point = {
  ...standard,
  machine_id: "machine-b",
  machine: "合成 B 机",
  sequence: 2,
};
const makeRow = (after: Point | null): Difference => ({
  demand_id: "synthetic-id",
  code: "合成工单 09",
  selected: true,
  outside: false,
  before: standard,
  after,
});
function open(after: Point | null) {
  return mount(OptimizationChart, {
    props: { rows: [makeRow(after)], active: "" },
  });
}
function labels(row: ReturnType<typeof open>) {
  return row
    .find("button")
    .findAll("[title], [aria-label], time")
    .map((item) =>
      [item.attributes("title"), item.attributes("aria-label"), item.text()]
        .filter(Boolean)
        .join(" "),
    );
}

describe("故障与时间来源 · 比较时间轴", () => {
  it("同单选中发出稳定需求身份，原机与目标机都可读", async () => {
    const row = open(alternate);
    const order = row.get("button");
    expect(order.text()).toContain("合成 A 机");
    expect(order.text()).toContain("合成 B 机");
    await order.trigger("click");
    expect(row.emitted("select")).toEqual([["synthetic-id"]]);
  });

  it("故障假设的时段提示与所画的晚开和晚完工一致", () => {
    const after = {
      ...alternate,
      scenario_start: at(11),
      scenario_end: at(13),
    };
    const row = open(after);
    const description = labels(row).join("\n");
    expect(description).toContain("11:00");
    expect(description).toContain("13:00");
  });

  it("故障假设明确无结束时间时，在保留正式基线的行里能读到所缺时段", () => {
    const after = { ...alternate, scenario_start: at(11), scenario_end: null };
    const row = open(after);
    expect(row.get("button").text() + labels(row).join(" ")).toMatch(
      /待核|未释放|缺少.*时段|尚无.*时段/,
    );
  });
});
