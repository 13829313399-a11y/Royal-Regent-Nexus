import { describe, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import DaySettings from "../DaySettings.vue";
import ProductionActions from "../ProductionActions.vue";
import ShopFloor from "../ShopFloor.vue";
import type { Detail } from "../dailyTypes";
import { usePlanCommand } from "../usePlanCommand";
import { shown } from "../dailyTypes";
import type { PlanningApi } from "@/api/injectionPlanning";

describe("日计划字段和工作指令", () => {
  it("保留已报零、未登记、预测缺失和跨年上海时间", () => {
    expect(shown(0, "day_shots")).toBe("0");
    expect(shown(null, "night_shots")).toBe("未登记");
    expect(shown(null, "end")).toBe("暂无预测");
    expect(shown("2026-12-31T17:00:00Z", "end")).toMatch(/2027/);
  });
  it("精确数值筛选将零按服务端约定传为文本", async () => {
    HTMLDialogElement.prototype.showModal = vi.fn();
    const panel = mount(DaySettings, {
      props: {
        mode: "filters",
        field: "day_shots",
        columns: [
          {
            key: "day_shots",
            label: "白班",
            type: "number",
            unit: "啤",
            source: "实绩",
          },
        ],
        layout: [],
        views: [],
        error: "",
        query: {
          search: "",
          exact: true,
          filters: [],
          descending: false,
          offset: 0,
          limit: 100,
        },
      },
    });
    await flushPromises();
    await panel.get('input[aria-label="条件值 1"]').setValue("0");
    await panel
      .findAll("button")
      .find((b) => b.text() === "应用筛选")!
      .trigger("click");
    expect(panel.emitted("apply")?.[0]?.[0]).toEqual([
      { field: "day_shots", op: "eq", values: ["0"] },
    ]);
    panel.unmount();
  });
  it("切换质量结论时保留被取消的依据，确认放弃后才清空", async () => {
    const api = { post: vi.fn() } as unknown as PlanningApi;
    const panel = mount(ProductionActions, {
      props: {
        actions: ["quality_confirm"],
        api,
        detail: { reports: [] } as unknown as Detail,
      },
    });
    const confirm = vi
      .spyOn(window, "confirm")
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    try {
      const operation = panel.get("select");
      const evidence = panel.get("textarea");
      await evidence.setValue("签板单 SYN-02");
      await operation.setValue("sample_fail");
      expect(operation.element.value).toBe("sample_pass");
      expect(evidence.element.value).toBe("签板单 SYN-02");
      await operation.setValue("sample_fail");
      expect(operation.element.value).toBe("sample_fail");
      expect(evidence.element.value).toBe("");
      expect(panel.get("button").element.disabled).toBe(true);
      expect(api.post).not.toHaveBeenCalled();
    } finally {
      confirm.mockRestore();
      panel.unmount();
    }
  });
  it("大屏按实测可用空间分页，所有已发布队列项可逐页遍历", async () => {
    let width = 1856;
    let height = 840;
    const bounds = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockImplementation(() => new DOMRect(0, 0, width, height));
    const group = (machine: string, count: number) => ({
      machine,
      queue: Array.from({ length: count }, (_, i) => ({
        sequence: i + 1,
        order_no: machine + "-" + (i + 1),
        actual: "queued",
        ready: true,
      })),
    });
    const api = {
      get: vi.fn().mockResolvedValue({
        as_of: new Date().toISOString(),
        factory_id: "huaxing",
        revision: 1,
        published: "SYN-V1",
        groups: [group("A", 26), group("B", 1)],
      }),
    } as unknown as PlanningApi;
    const panel = mount(ShopFloor, { props: { api } });
    try {
      await flushPromises();
      expect(panel.findAll("article")).toHaveLength(4);
      expect(panel.findAll(".job-reference")).toHaveLength(16);
      const next = () => panel.findAll("footer button")[1]!.trigger("click");
      await next();
      expect(panel.findAll(".job-reference")).toHaveLength(11);
      expect(panel.text()).toContain("A-26");
      expect(panel.text()).toContain("B-1");
      width = 310;
      height = 320;
      window.dispatchEvent(new Event("resize"));
      await flushPromises();
      const seen = new Set<string>();
      for (let i = 0; i < 27; i++) {
        expect(panel.findAll("article li")).toHaveLength(1);
        seen.add(panel.get(".job-reference").text());
        await next();
      }
      expect(seen.size).toBe(27);
    } finally {
      panel.unmount();
      bounds.mockRestore();
    }
  });
  it("写入已提交而响应断开时读取本人回执", async () => {
    const api = {
      post: vi.fn().mockRejectedValue(new Error("connection closed")),
      get: vi.fn().mockImplementation(async (path: string) => ({
        operation_id: path.split("/").pop(),
      })),
    } as unknown as PlanningApi;
    const cmd = usePlanCommand(api);
    const result = await cmd.send("/execution/SYN", {
      event: "start",
      reason: "合成",
      expected_revision: 1,
    });
    expect(api.post).toHaveBeenCalledTimes(1);
    expect(api.get).toHaveBeenCalledWith("/commands/" + result!.operation_id);
  });
});
