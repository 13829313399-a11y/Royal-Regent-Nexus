import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createMemoryHistory, createRouter } from "vue-router";
import ReadinessDesk from "@/features/injection-planning/ReadinessDesk.vue";
import type { PlanningApi } from "@/api/injectionPlanning";

const fixture = (key: string, version: number) => ({
  id: "machine/" + key,
  domain: "machine",
  impact: "engineering",
  code: key,
  version,
  status: "pending",
  reasons: ["待原始机台实测"],
  evidence: [],
  source: { kind: "master", type: "machine", id: key },
});
const one = fixture("DESIGN-A", 1),
  two = fixture("DESIGN-B", 1);
const page = (items = [one, two]) => ({
  revision: 7,
  checked_at: "2026-11-25T12:00:00Z",
  total: items.length,
  items,
  domains: [
    {
      id: "machine",
      label: "机台能力",
      pending: items.length,
      total: items.length,
    },
  ],
});
function later<T = unknown>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}
let wrapper: VueWrapper | undefined;
afterEach(() => {
  wrapper?.unmount();
  wrapper = undefined;
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

async function workspace(
  get: (path: string, args: Record<string, unknown>) => unknown,
  post = vi.fn(),
) {
  const path = "/production/injection-scheduling";
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path, component: { template: "<div/>" } }],
  });
  await router.push({ path, query: { factory: "huaxing", view: "readiness" } });
  wrapper = mount(ReadinessDesk, {
    attachTo: document.body,
    props: {
      identity: "test-huaxing-engineer",
      factoryLabel: "华兴",
      templateAvailable: true,
      api: { get, post, fieldTemplate: vi.fn() } as unknown as PlanningApi,
      actions: ["read", "master_write"],
    },
    global: { plugins: [router] },
  });
  await flushPromises();
  return wrapper;
}

describe("独立复核 · 资料来源与在途操作", () => {
  it("接管准备显示当前厂区，只提供已登记的现场模板", async () => {
    const w = await workspace(() => page());
    expect(w.get(".field-download").text()).toContain("现场填写模板");
    await w.setProps({ factoryLabel: "华康 A", templateAvailable: false });
    expect(w.get(".field-context").text()).toContain("华康 A");
    expect(w.find(".field-download").exists()).toBe(false);
  });

  it.each([
    ["计划表", "I", "M"],
    ["Sheet1", "J", "N"],
  ])("按 %s 实际列显示已投影的零和未提供的单号", async (sheet, order, total) => {
    const w = await workspace((url) =>
      url === "/readiness"
        ? page([one])
        : {
            item: one,
            rows: [{
              sheet, row_no: 8, evidence_columns: [order, total], visible_evidence_columns: [total],
              cells: { [total]: { v: "0" } }, mapped: {}, shifts: [],
            }],
          },
    );
    await w.get("tbody button").trigger("click");
    await flushPromises();
    const keys = w.get(".field-proof").findAll(".field-key").map(node => node.text());
    expect(keys).toContain(order + "8当前映射或权限未提供");
    expect(keys).toContain(total + "80");
  });

  it("A 的旧来源响应晚于 B，不覆盖已读取的 B 来源", async () => {
    const late = later();
    const w = await workspace((url, args) =>
      url === "/readiness"
        ? page()
        : args.key === one.id
          ? late.promise
          : { item: two, versions: [] },
    );
    const rows = w.findAll("tbody button");
    await rows[0]!.trigger("click");
    await rows[1]!.trigger("click");
    await flushPromises();
    late.resolve({
      item: one,
      versions: [
        {
          status: "confirmed",
          version: 99,
          effective_from: "2026-01-01T00:00:00Z",
        },
      ],
    });
    await flushPromises();
    expect(w.get(".field-proof h3").text()).toBe(two.code);
    expect(w.get(".field-proof").text()).not.toContain("v99");
  });

  it("同一资料在清单和证据读取之间完成新修订时清楚核对新版本或提示重新读取", async () => {
    const changed = {
      ...one,
      version: 2,
      status: "checked",
      reasons: [],
      evidence: ["新版本已核设备胶量"],
    };
    const w = await workspace((url) =>
      url === "/readiness"
        ? page([one])
        : {
            item: changed,
            versions: [
              {
                status: "confirmed",
                version: 2,
                effective_from: "2026-11-25T00:00:00Z",
              },
            ],
          },
    );
    await w.get("tbody button").trigger("click");
    await flushPromises();
    const proof = w.get(".field-proof");
    const link = proof.find("a");
    if (link.exists()) {
      expect(link.attributes("href")).toContain("ver=2");
      expect(proof.text()).toContain("新版本已核设备胶量");
      expect(proof.text()).not.toContain("待原始机台实测");
    } else {
      expect(proof.text()).toMatch(/重新|已变更|已更新/);
    }
  });

  it("读完批量结果后改筛选范围，迟到的批量复核不能把原范围面板放回", async () => {
    const late = later();
    const w = await workspace(
      () => page(),
      vi.fn(() => late.promise),
    );
    await w.get("tbody input").setValue(true);
    await w.get(".field-listhead button").trigger("click");
    await w.get('select[aria-label="资料状态"]').setValue("checked");
    await flushPromises();
    late.resolve({ revision: 7, items: [one], signature: "a".repeat(64) });
    await flushPromises();
    expect(w.find(".field-proof").exists()).toBe(false);
  });

  it("保存已发出时不接受对本笔依据的编辑；完成后回执保留动作身份", async () => {
    const late = later();
    const post = vi.fn((path: string) =>
      path.endsWith("/recheck")
        ? Promise.resolve({
            revision: 7,
            items: [one],
            signature: "a".repeat(64),
          })
        : late.promise,
    );
    const w = await workspace(() => page([one]), post);
    await w.get("tbody input").setValue(true);
    await w.get(".field-listhead button").trigger("click");
    await flushPromises();
    const reason = w.get("textarea");
    await reason.setValue("独立组件演练依据");
    await w.get(".field-proof .field-primary").trigger("click");
    await flushPromises();
    expect(post.mock.calls.at(-1)?.[0]).toBe("/readiness/reviews");
    const control = reason.element as HTMLTextAreaElement;
    expect(control.disabled || control.readOnly).toBe(true);
    late.resolve({ revision: 8, operation_id: "design-local-receipt" });
    await flushPromises();
    expect(w.text()).toContain("design-l");
  });
});
