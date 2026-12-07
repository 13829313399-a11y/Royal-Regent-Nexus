<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import {
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  Download,
  FileSearch,
  ListFilter,
  RefreshCw,
  Search,
  X,
} from "@lucide/vue";
import { useRoute, RouterLink } from "vue-router";
import { shanghaiTime } from "./display";
import type { PlanningApi } from "@/api/injectionPlanning";

type Row = {
  id: string;
  domain: string;
  impact: string;
  code: string;
  status: "checked" | "pending";
  version: number | null;
  reasons: string[];
  evidence: string[];
  source: {
    kind: string;
    sheet?: string;
    number?: number;
    batch?: string;
    type?: string;
    id?: string;
  };
};
type Page = {
  checked_at: string;
  revision: number;
  total: number;
  domains: { id: string; label: string; pending: number; total: number }[];
  items: Row[];
};
type Origin = {
  item: Row;
  rows?: {
    sheet: string;
    row_no: number;
    evidence_columns?: string[];
    visible_evidence_columns?: string[];
    cells: Record<string, { v?: unknown; formula_type?: string }>;
    mapped: Record<string, { field: string; source: string; value: unknown }>;
    shifts: { date: string; shift: string; value: string | null }[];
  }[];
  versions?: {
    version: number;
    status: string;
    effective_from: string;
    effective_until?: string;
  }[];
};
type Check = { revision: number; signature: string; items: Row[] };
const props = defineProps<{
  api: PlanningApi;
  actions: string[];
  identity: string;
  factoryLabel: string;
  templateAvailable: boolean;
}>();
const emit = defineEmits<{ dirty: [boolean]; saving: [boolean] }>();
const route = useRoute(),
  proofHead = ref<HTMLElement>(),
  feedback = ref<HTMLElement>(),
  lastTrigger = ref<HTMLElement>();
function allowDiscard() {
  return (
    !busy.value &&
    (!reason.value.trim() || window.confirm("放弃这笔尚未保存的核对依据？"))
  );
}
function sourceLocation(r: Row) {
  const s = r.source;
  if (s.kind === "master" && props.actions.includes("read"))
    return {
      path: route.path,
      query: {
        factory: route.query.factory,
        view: "master",
        kind: s.type,
        source: s.id,
        ver: r.version || undefined,
      },
    };
  if (s.kind === "imports" && props.actions.includes("import_preview"))
    return {
      path: route.path,
      query: {
        factory: route.query.factory,
        view: "imports",
        batch: s.batch,
        row: (s as { row?: string }).row,
      },
    };
  return undefined;
}
const divisions: Record<string, string> = {
  engineering: "工程能力",
  planning: "排期计算",
  execution: "生产执行",
  takeover: "数据交接",
};
const sourceTypes: Record<string, string> = {
  master: "版本化主档",
  imports: "Excel 原始凭据",
  ledger: "期初与班次对账",
  plan: "订单资料",
};
const shortSource = (r: Row) =>
  r.source.batch ? "批 " + r.source.batch.slice(0, 8) : "";
const statusLabel = (v: string) => (v === "checked" ? "资料齐备" : "待核实");
const versionLabel: Record<string, string> = {
  confirmed: "已确认",
  review_required: "待核实",
  inactive: "已停用",
};
const prior = window.history.state?.fieldReadiness;
const saved =
  prior?.identity === props.identity && prior?.factory === route.query.factory
    ? prior
    : undefined;
const domain = ref<string>(saved?.domain || ""),
  impact = ref<string>(saved?.impact || ""),
  status = ref<string>(saved?.status ?? "pending");
const query = ref<string>(saved?.search || ""),
  search = ref(query.value),
  offset = ref<number>(saved?.offset || 0),
  pageSize = 40;
let returnTo: string | undefined = saved?.key;
function rememberPosition() {
  const state = {
    identity: props.identity,
    factory: route.query.factory,
    domain: domain.value,
    impact: impact.value,
    status: status.value,
    search: search.value,
    offset: offset.value,
    key: focused.value?.id,
  };
  window.history.replaceState(
    { ...window.history.state, fieldReadiness: state },
    "",
  );
}
const page = ref<Page>(),
  loading = ref(false),
  error = ref(""),
  panelError = ref(""),
  notice = ref("");
const selected = ref<string[]>([]),
  focused = ref<Row>(),
  origin = ref<Origin>(),
  busy = ref(""),
  checking = ref(false),
  check = ref<Check>(),
  reason = ref(""),
  operation = ref("");
let requestId = 0,
  sourceRequest = 0,
  checkRequest = 0;
const labels = computed(() =>
  Object.fromEntries((page.value?.domains ?? []).map((x) => [x.id, x.label])),
);
const unresolved = computed(() =>
  (page.value?.domains ?? []).reduce((n, x) => n + x.pending, 0),
);
const all = computed(() =>
  (page.value?.domains ?? []).reduce((n, x) => n + x.total, 0),
);
function explain(e: unknown) {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response
    ?.data?.detail;
  return typeof detail === "string" ? detail : "暂时无法读取核对资料，请重试。";
}
function clearCheck() {
  checkRequest++;
  checking.value = false;
  check.value = undefined;
  reason.value = "";
  operation.value = "";
  panelError.value = "";
}
function clearContext() {
  selected.value = [];
  focused.value = undefined;
  origin.value = undefined;
  sourceRequest++;
  clearCheck();
}
async function refresh() {
  const id = ++requestId;
  loading.value = true;
  error.value = "";
  clearContext();
  try {
    const data = await props.api.get<Page>("/readiness", {
      domain: domain.value,
      impact: impact.value,
      status: status.value,
      q: search.value,
      offset: offset.value,
      limit: pageSize,
    });
    if (id === requestId) {
      page.value = data;
      const target = returnTo && data.items.find((r) => r.id === returnTo);
      returnTo = undefined;
      if (target) {
        await nextTick();
        const trigger = document.getElementById("ready-" + target.id);
        if (trigger) lastTrigger.value = trigger;
        void inspect(target);
      }
    }
  } catch (e) {
    if (id === requestId) {
      error.value = explain(e);
      page.value = undefined;
    }
  } finally {
    if (id === requestId) loading.value = false;
  }
}
watch([domain, impact, status, search], () => {
  if (offset.value) offset.value = 0;
  else void refresh();
});
watch(offset, refresh);
watch(
  () => props.api,
  () => {
    page.value = undefined;
    void refresh();
  },
  { immediate: true },
);
watch(busy, () => emit("saving", busy.value === "review"));
watch(reason, () => emit("dirty", !!reason.value.trim()));
onBeforeUnmount(() => {
  requestId++;
  sourceRequest++;
  checkRequest++;
  emit("dirty", false);
});
function toggle(id: string, event: Event) {
  if (!allowDiscard()) {
    (event.target as HTMLInputElement).checked = selected.value.includes(id);
    return;
  }
  selected.value = selected.value.includes(id)
    ? selected.value.filter((v) => v !== id)
    : [...selected.value, id];
  clearCheck();
  notice.value = "";
}
async function inspect(row: Row, trigger?: Event) {
  if (!allowDiscard()) return;
  if (trigger?.currentTarget instanceof HTMLElement)
    lastTrigger.value = trigger.currentTarget;
  const id = ++sourceRequest;
  clearCheck();
  focused.value = row;
  origin.value = undefined;
  panelError.value = "";
  notice.value = "";
  await nextTick();
  proofHead.value?.focus();
  try {
    const value = await props.api.get<Origin>("/readiness/evidence", {
      key: row.id,
    });
    if (id === sourceRequest) {
      origin.value = value;
      focused.value = value.item;
    }
  } catch (e) {
    if (id === sourceRequest) panelError.value = explain(e);
  }
}
async function recheck(event: Event) {
  if (!allowDiscard()) return;
  lastTrigger.value = event.currentTarget as HTMLElement;
  focused.value = undefined;
  origin.value = undefined;
  sourceRequest++;
  clearCheck();
  const id = ++checkRequest;
  checking.value = true;
  notice.value = "";
  await nextTick();
  proofHead.value?.focus();
  try {
    const result = await props.api.post<Check>("/readiness/recheck", {
      ids: [...selected.value],
    });
    if (id === checkRequest) {
      check.value = result;
      operation.value = crypto.randomUUID();
    }
  } catch (e) {
    if (id === checkRequest) panelError.value = explain(e);
  } finally {
    if (id === checkRequest) checking.value = false;
  }
}
const canRecord = computed(() =>
  check.value?.items.every((r) =>
    (r.domain === "source"
      ? ["import_preview"]
      : r.domain === "opening"
        ? ["opening_correct", "import_confirm"]
        : r.domain === "orders"
          ? ["plan_write", "master_write"]
          : ["calendar", "capacity"].includes(r.domain)
            ? ["master_write", "settings_write"]
            : ["master_write"]
    ).some((a) => props.actions.includes(a)),
  ),
);
async function record() {
  if (!check.value || !canRecord.value || !reason.value.trim() || busy.value)
    return;
  const frozen = check.value;
  busy.value = "review";
  panelError.value = "";
  try {
    const receipt = await props.api.post<{
      revision: number;
      operation_id: string;
    }>("/readiness/reviews", {
      operation_id: operation.value,
      expected_revision: frozen.revision,
      signature: frozen.signature,
      ids: frozen.items.map((r) => r.id),
      reason: reason.value.trim(),
    });
    notice.value =
      "核对记录已保存 · 修订 " +
      receipt.revision +
      " · " +
      receipt.operation_id.slice(0, 8);
    await refresh();
    await nextTick();
    feedback.value?.focus();
  } catch (e) {
    panelError.value = explain(e);
  } finally {
    busy.value = "";
  }
}
async function download() {
  busy.value = "template";
  panelError.value = "";
  try {
    await props.api.fieldTemplate();
    notice.value = "现场资料模板已送交浏览器下载";
  } catch (e) {
    notice.value = explain(e);
  } finally {
    busy.value = "";
  }
}
function dismiss() {
  if (!allowDiscard()) return;
  const key = focused.value?.id;
  sourceRequest++;
  clearCheck();
  focused.value = undefined;
  origin.value = undefined;
  void nextTick(() => {
    const target =
      (key && document.getElementById("ready-" + key)) || lastTrigger.value;
    target?.focus();
  });
}
function runSearch() {
  if (allowDiscard()) search.value = query.value.trim();
}
function filterPick(which: "impact" | "status", e: Event) {
  const field = which === "impact" ? impact : status,
    select = e.target as HTMLSelectElement;
  if (allowDiscard()) field.value = select.value;
  else select.value = field.value;
}
function changeDomain(id: string) {
  if (allowDiscard()) domain.value = id;
}
</script>
<template>
  <section
    class="field-ready"
    @keydown.esc="(focused || check || panelError) && dismiss()"
    aria-labelledby="field-title"
  >
    <header class="field-head">
      <div>
        <span class="field-context"><i />{{ factoryLabel }} · 接管准备</span>
        <h2 id="field-title">现场资料就绪</h2>
      </div>
      <div class="field-summary">
        <span
          ><b>{{ page ? unresolved : "—" }}</b> 待核实</span
        ><span
          ><b>{{ page ? all - unresolved : "—" }}</b> 资料齐备</span
        >
      </div>
      <button v-if="templateAvailable" class="field-download" :disabled="!!busy" @click="download">
        <Download :size="16" />现场填写模板
      </button>
    </header>
    <div class="field-caution">
      <ClipboardCheck :size="16" /><span>正式接管待现场确认</span
      ><span>需要最新原件、签认的机组范围及交班截止时刻。</span>
    </div>
    <div class="field-body">
      <nav class="field-domains" aria-label="资料分类">
        <h3>核对范围</h3>
        <button :aria-pressed="!domain" @click="changeDomain('')">
          全部资料<strong>{{ page ? unresolved : "—" }}</strong>
        </button>
        <button
          v-for="d in page?.domains"
          :key="d.id"
          :aria-pressed="domain === d.id"
          @click="changeDomain(d.id)"
        >
          {{ d.label }}<strong>{{ d.pending }}</strong>
        </button>
      </nav>
      <div class="field-register">
        <div class="field-tools">
          <form role="search" @submit.prevent="runSearch">
            <Search :size="15" /><input
              v-model="query"
              aria-label="查资料或待核原因"
              placeholder="查编号、原表行或待核原因"
              maxlength="120"
            /><button>查询</button>
          </form>
          <label
            ><ListFilter :size="14" /><select
              :value="impact"
              @change="filterPick('impact', $event)"
              aria-label="影响范围"
            >
              <option value="">全部影响范围</option>
              <option v-for="(label, id) in divisions" :key="id" :value="id">
                {{ label }}
              </option>
            </select></label
          >
          <select
            :value="status"
            @change="filterPick('status', $event)"
            aria-label="资料状态"
          >
            <option value="pending">待核实</option>
            <option value="checked">资料齐备</option>
            <option value="">全部状态</option>
          </select>
          <button
            aria-label="刷新核对清单"
            @click="allowDiscard() && refresh()"
          >
            <RefreshCw :size="15" />
          </button>
        </div>
        <div class="field-listhead">
          <h3>
            {{ labels[domain] || "全部资料" }}
            <small>{{ page?.total ?? "—" }} 项</small>
          </h3>
          <button
            class="field-primary"
            :disabled="!selected.length || loading || !!busy || checking"
            @click="recheck"
          >
            <CheckCheck :size="15" />批量核对{{
              selected.length ? " · " + selected.length : ""
            }}
          </button>
        </div>
        <div v-if="notice" ref="feedback" tabindex="-1" role="status" class="field-notice">{{ notice }}</div>
        <div v-if="error" role="alert" class="field-empty">
          {{ error }} <button @click="refresh">重新载入</button>
        </div>
        <div v-else-if="loading" class="field-empty" role="status">
          正在核对本厂来源与版本…
        </div>
        <div v-else-if="!page?.items.length" class="field-empty">
          当前筛选下没有核对项。
        </div>
        <div v-else class="field-scroll">
          <table>
            <thead>
              <tr>
                <th aria-label="选择"></th>
                <th>资料 / 来源</th>
                <th>核对依据</th>
                <th>影响范围</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="r in page.items"
                :key="r.id"
                :class="{
                  chosen: focused?.id === r.id || selected.includes(r.id),
                }"
              >
                <td>
                  <input
                    type="checkbox"
                    :aria-label="'选择 ' + r.code + ' ' + shortSource(r)"
                    :checked="selected.includes(r.id)"
                    :disabled="!!busy"
                    @change="toggle(r.id, $event)"
                  />
                </td>
                <td>
                  <button
                    :id="'ready-' + r.id"
                    class="field-link"
                    @click="inspect(r, $event)"
                  >
                    {{ r.code }}</button
                  ><small
                    >{{ labels[r.domain] }}
                    <span v-if="shortSource(r)">{{ shortSource(r) }}</span
                    ><template v-if="r.version">
                      · v{{ r.version }}</template
                    ></small
                  >
                </td>
                <td>
                  {{ r.reasons[0] || r.evidence[0] || "当前核查项齐备" }}
                  <small v-if="r.reasons.length > 1"
                    >另 {{ r.reasons.length - 1 }} 项</small
                  >
                </td>
                <td>{{ divisions[r.impact] }}</td>
                <td>
                  <span class="field-state" :class="r.status">{{
                    statusLabel(r.status)
                  }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <footer class="field-page">
          <span v-if="page" class="field-clock"
            >修订 {{ page.revision }} ·
            {{ shanghaiTime(page.checked_at) }}</span
          ><span v-if="page && !loading"
            >{{ page?.total ? offset + 1 : 0 }}–{{
              Math.min(offset + pageSize, page?.total ?? 0)
            }}
            / {{ page?.total ?? 0 }}</span
          >
          <button
            :disabled="!offset || loading"
            aria-label="上一页"
            @click="allowDiscard() && (offset -= pageSize)"
          >
            <ChevronLeft :size="16" /></button
          ><button
            :disabled="offset + pageSize >= (page?.total ?? 0) || loading"
            aria-label="下一页"
            @click="allowDiscard() && (offset += pageSize)"
          >
            <ChevronRight :size="16" />
          </button>
        </footer>
      </div>
      <aside
        v-if="focused || check || checking || panelError"
        class="field-proof"
        aria-label="现场核对证据"
      >
        <header ref="proofHead" tabindex="-1">
          <span
            ><FileSearch :size="16" />{{
              focused ? "来源定位" : "批量核对"
            }}</span
          ><button
            aria-label="关闭证据面板"
            :disabled="!!busy"
            @click="dismiss"
          >
            <X :size="16" />
          </button>
        </header>
        <p v-if="panelError" role="alert">
          {{ panelError }}
          <button v-if="focused" @click="inspect(focused)">重试</button>
        </p>
        <template v-if="focused"
          ><h3>{{ focused.code }}</h3>
          <p>
            {{ sourceTypes[focused.source.kind] }} ·
            {{ statusLabel(focused.status) }}
          </p>
          <ul>
            <li v-for="x in focused.reasons" :key="x">{{ x }}</li>
            <li v-for="x in focused.evidence" :key="x">{{ x }}</li>
          </ul>
          <small v-if="!origin && !panelError" role="status"
            >正在读取来源凭据…</small
          >
          <template v-if="origin"
            ><RouterLink
              v-if="sourceLocation(focused)"
              class="field-link"
              @click="rememberPosition"
              :to="sourceLocation(focused)!"
              >{{
                focused.source.kind === "master"
                  ? "打开来源档案"
                  : "打开来源批次"
              }}
              →</RouterLink
            >
            <div v-if="focused.source.batch" class="field-key">
              来源批次 <code>{{ focused.source.batch }}</code>
            </div>
            <div
              v-for="v in origin.versions"
              :key="v.version"
              class="field-key"
            >
              <b>v{{ v.version }} · {{ versionLabel[v.status] || v.status }}</b
              ><small>生效 {{ shanghaiTime(v.effective_from) }}</small>
            </div>
            <div v-for="row in origin.rows" :key="row.row_no">
              <h4>{{ row.sheet }} · 第 {{ row.row_no }} 行</h4>
              <div v-for="col in row.evidence_columns" :key="col" class="field-key">
                <b>{{ col }}{{ row.row_no }}</b
                ><span>{{
                  row.cells[col]?.v ??
                  (row.visible_evidence_columns?.includes(col)
                    ? "未登记"
                    : "当前映射或权限未提供")
                }}</span>
              </div>
              <details>
                <summary>查看可见原格与班次</summary>
                <div v-for="(v, k) in row.cells" :key="k" class="field-key">
                  <code>{{ k }}{{ row.row_no }}</code
                  >{{ v.v ?? "未登记" }}
                </div>
                <div v-for="(s, i) in row.shifts" :key="i" class="field-key">
                  {{ s.date }} {{ s.shift }} <b>{{ s.value ?? "未登记" }}</b>
                </div>
              </details>
            </div></template
          ></template
        >
        <p v-if="checking" role="status">正在按当前修订重新核对…</p>
        <template v-if="check"
          ><h3>复核 {{ check.items.length }} 项</h3>
          <p>厂区修订 {{ check.revision }}</p>
          <ul>
            <li v-for="r in check.items" :key="r.id">
              {{ r.code }} {{ shortSource(r) }} · {{ statusLabel(r.status) }}
            </li>
          </ul>
          <template v-if="canRecord"
            ><label
              >现场核对记录<textarea
                v-model="reason"
                :disabled="busy === 'review'"
                maxlength="600"
                placeholder="填写现场所见、凭据编号和待跟进事项"
              />
            </label>
            <p>记录将保留核对结果，实际参数仍由对应业务资料确认。</p>
            <button
              class="field-primary"
              :disabled="!reason.trim() || !!busy"
              @click="record"
            >
              保存核对记录
            </button></template
          >
          <p v-else>当前岗位可查看这批资料的核对结果。</p></template
        >
      </aside>
    </div>
  </section>
</template>
<style scoped src="./readiness.css"></style>
