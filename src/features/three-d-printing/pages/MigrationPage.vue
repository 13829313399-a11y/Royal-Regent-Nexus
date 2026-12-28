<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { http, getApiErrorMessage } from "@/lib/http";
import PageControls from "../components/PageControls.vue";
import TdpButton from "../components/TdpButton.vue";
import { Download, ShieldCheck, ChevronRight } from "@lucide/vue";
import { chinaTime } from "../printerPresentation";
const statusNames: Record<string, string> = {
  analyzed: '已分析', dry_run: '预演', importing: '导入中', imported: '已导入', reconciled: '已对账', completed: '已完成',
  failed: '失败', rolled_back: '已回滚', pending: '待处理', updated: '已更新', skipped: '已跳过', conflict: '冲突',
};
interface Batch {
  id: string;
  status: string;
  source_sha256: string;
  started_at: string;
}
interface Row {
  id: string;
  entity_type: string;
  legacy_id: string;
  target_id: string;
  status: string;
  error_code: string;
  attempt_count: number;
}
interface Reconciliation {
  passed: boolean | null;
  expected_counts: Record<string, number>;
  actual_counts: Record<string, number>;
  issue_count: number;
}
const batches = ref<Batch[]>([]),
  page = ref(1),
  total = ref(0),
  error = ref(""),
  selected = ref(""),
  busy = ref(false);
const batch = ref<unknown>(),
  reconciliation = ref<Reconciliation>(),
  rows = ref<Row[]>([]),
  rowPage = ref(1),
  rowTotal = ref(0),
  status = ref("");
const counts = computed(() =>
  Array.from(
    new Set([
      ...Object.keys(reconciliation.value?.expected_counts ?? {}),
      ...Object.keys(reconciliation.value?.actual_counts ?? {}),
    ]),
  ),
);
const params = { factory_id: "huakang-a" };
const listing = ref(false), rowsBusy = ref(false);
let rowVersion = 0, disposed = false;
onBeforeUnmount(() => { disposed = true; rowVersion++; });
async function load(value = 1) {
  if (listing.value || busy.value) return;
  listing.value = true;
  error.value = "";
  try {
    const { data } = await http.get("/three-d-printing/migration-batches", {
      params: { ...params, page: value, page_size: 50 },
    });
    rowVersion++;
    rowsBusy.value = false;
    reconciliation.value = undefined;
    selected.value = "";
    batches.value = data.items;
    total.value = data.total;
    page.value = value;
  } catch (e) {
    error.value = getApiErrorMessage(e);
  } finally { listing.value = false; }
}
async function loadRows(value = 1) {
  const token = ++rowVersion;
  rowsBusy.value = true;
  rows.value = [];
  error.value = "";
  try {
    const { data } = await http.get(
      `/three-d-printing/migration-batches/${selected.value}/rows`,
      {
        params: { ...params, page: value, page_size: 50, status: status.value },
      },
    );
    if (token !== rowVersion) return;
    rows.value = data.items;
    rowTotal.value = data.total;
    rowPage.value = value;
  } catch (e) {
    if (token === rowVersion) error.value = getApiErrorMessage(e);
  } finally {
    if (token === rowVersion) rowsBusy.value = false;
  }
}
async function inspect(id: string) {
  busy.value = true;
  error.value = "";
  try {
    rowVersion++;
    status.value = "";
    reconciliation.value = undefined;
    rows.value = [];
    selected.value = id;
    const [a, b] = await Promise.all([
      http.get(`/three-d-printing/migration-batches/${id}`, { params }),
      http.get(`/three-d-printing/migration-batches/${id}/reconciliation`, {
        params,
      }),
    ]);
    if (disposed) return;
    batch.value = a.data;
    reconciliation.value = b.data;
    await loadRows();
  } catch (e) {
    error.value = getApiErrorMessage(e);
  } finally {
    busy.value = false;
  }
}
function download(content: string, type: string, extension: string) {
  const url = URL.createObjectURL(new Blob(["\ufeff" + content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `migration-${selected.value}.${extension}`;
  a.click();
  URL.revokeObjectURL(url);
}
function csv() {
  const cell = (value: unknown) =>
    `"${String(value ?? "")
      .replace(/^[=+@-]/, "'$&")
      .replaceAll('"', '""')}"`;
  download(
    [
      ["项目", "源数量", "目标数量", "结果"],
      ...counts.value.map((k) => [
        k,
        reconciliation.value?.expected_counts[k],
        reconciliation.value?.actual_counts[k],
        reconciliation.value?.expected_counts[k] ===
        reconciliation.value?.actual_counts[k]
          ? "一致"
          : "差异",
      ]),
    ]
      .map((r) => r.map(cell).join(","))
      .join("\r\n"),
    "text/csv",
    "csv",
  );
}
async function report() {
  if (busy.value || !reconciliation.value) return;
  busy.value = true;
  error.value = "";
  try {
    const all: Row[] = [];
    let current = 1;
    let count = 0;
    do {
      const { data } = await http.get(
        `/three-d-printing/migration-batches/${selected.value}/rows`,
        { params: { ...params, page: current, page_size: 100 } },
      );
      if (disposed) return;
      if (!data.items.length && all.length < data.total)
        throw new Error("批次正在变化，请稍后重新下载");
      all.push(...data.items);
      count = data.total;
      current++;
    } while (all.length < count);
    download(
      JSON.stringify(
        { batch: batch.value, reconciliation: reconciliation.value, rows: all },
        null,
        2,
      ),
      "application/json",
      "json",
    );
  } catch (e) {
    error.value = getApiErrorMessage(e);
  } finally {
    busy.value = false;
  }
}
onMounted(() => load());
</script>
<template>
  <section class="panel-card migration-log">
    <header>
      <ShieldCheck :size="27" aria-hidden="true" />
      <div><h2>迁移批次与对账</h2>
        <p>管理员只读 · 查看历史批次、数量差异与行级结果，下载报告不会触发迁移。</p>
      </div>
    </header>
    <p v-if="error" role="alert" class="legacy-error">{{ error }}</p>
    <PageControls :page="page" :total="total" :busy="listing || busy" @change="load" />
    <button
      v-for="item in batches"
      :key="item.id"
      class="batch-line" :aria-expanded="item.id === selected && !!reconciliation"
      :disabled="busy || listing"
      @click="inspect(item.id)"
    >
      <span :title="item.started_at">{{ chinaTime(item.started_at, true) }} 北京时间</span>
      <strong :title="item.status">{{ statusNames[item.status] ?? item.status }}</strong><small>SHA-256 · {{ item.source_sha256 }}</small>
      <ChevronRight :size="16" aria-hidden="true"/>
    </button>
    <p v-if="listing || busy" role="status" class="tdp-empty">正在读取批次数据…</p>
    <p v-else-if="!batches.length && !error" class="tdp-empty">暂无迁移批次</p>
    <div v-if="reconciliation" class="mt-6 space-y-4">
      <p
        class="rounded-lg p-3"
        :class="
          reconciliation.passed === true
            ? 'bg-emerald-50 text-emerald-800'
            : 'bg-amber-50 text-amber-900'
        "
      >
        {{
          reconciliation.passed === true
            ? "对账通过"
            : reconciliation.passed === false
              ? "对账有差异"
              : "尚未对账"
        }}
        · {{ reconciliation.issue_count }}项问题
      </p>
      <div class="flex flex-wrap gap-2">
        <TdpButton tone="secondary" :busy="busy" @click="report"><template #icon><Download :size="16" /></template>下载完整报告 JSON</TdpButton>
        <TdpButton tone="secondary" :disabled="busy" @click="csv"><template #icon><Download :size="16" /></template>下载数量对账 CSV</TdpButton>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>项目</th>
              <th>源数量</th>
              <th>目标数量</th>
              <th>结果</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="key in counts" :key="key">
              <td>{{ key }}</td>
              <td>{{ reconciliation.expected_counts[key] ?? "缺失" }}</td>
              <td>{{ reconciliation.actual_counts[key] ?? "缺失" }}</td>
              <td
                :class="
                  reconciliation.expected_counts[key] ===
                  reconciliation.actual_counts[key]
                    ? 'text-emerald-700'
                    : 'text-rose-700'
                "
              >
                {{
                  reconciliation.expected_counts[key] ===
                  reconciliation.actual_counts[key]
                    ? "一致"
                    : "差异"
                }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="row-heading">
        <h3 class="font-bold">行级结果与错误</h3>
        <select v-model="status" aria-label="迁移行状态" @change="loadRows()">
          <option value="">全部</option>
          <option value="pending">待处理</option>
          <option value="imported">已导入</option>
          <option value="updated">已更新</option>
          <option value="skipped">已跳过</option>
          <option value="failed">失败</option>
          <option value="conflict">冲突</option>
          <option value="reconciled">已对账</option>
        </select>
      </div>
      <PageControls :page="rowPage" :total="rowTotal" :busy="rowsBusy || busy" @change="loadRows" />
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>类型</th>
              <th>旧ID</th>
              <th>新ID</th>
              <th>状态</th>
              <th>错误</th>
              <th>尝试次数</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.id">
              <td>{{ row.entity_type }}</td>
              <td>{{ row.legacy_id }}</td>
              <td>{{ row.target_id }}</td>
              <td :title="row.status">{{ statusNames[row.status] ?? row.status }}</td>
              <td class="text-rose-700">{{ row.error_code }}</td>
              <td>{{ row.attempt_count }}</td>
            </tr>
            <tr v-if="!rows.length && !error"><td colspan="6">{{ rowsBusy ? '正在读取…' : '暂无匹配的行级结果' }}</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>
<style scoped>
.migration-log { padding: 20px; }
.migration-log header, .row-heading { display: flex; align-items: center; gap: 12px; }
.migration-log header { background: #e9f6f2; color: #155950; border-radius: 13px; padding: 17px; }
.migration-log h2 { font-size: 18px; font-weight: 650; }
.migration-log p { font-size: 13px; margin-top: 5px; }
.row-heading { flex-wrap: wrap; }
.row-heading select { width: auto; min-width: 130px; }
.batch-line { display: flex; align-items: center; gap: 8px 17px; flex-wrap: wrap; padding: 15px; border: 1px solid var(--border); border-radius: 12px; font-size: 14px; width: 100%; text-align: left; margin-top: 8px; }
.batch-line small { overflow-wrap: anywhere; font-family: monospace; font-size: 12px; color: var(--tdp-muted); }
.batch-line svg { margin-left: auto; }
.batch-line[aria-expanded=true], .batch-line:hover { border-color: var(--primary); background: #f3fbf9; }
.batch-line[aria-expanded=true] svg { transform: rotate(90deg); }
.migration-log table { min-width: 520px; }
</style>
