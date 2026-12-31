<script setup lang="ts">
import RecordImagePreview from "../components/RecordImagePreview.vue";
import RecordImagePicker from "../components/RecordImagePicker.vue";
import QuoteEditor from "../components/QuoteEditor.vue";
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import ProductPicker from "../components/ProductPicker.vue";
import PageControls from "../components/PageControls.vue";
import LegacyPrinterGrid from "../components/LegacyPrinterGrid.vue";
import LegacyDialog from "../components/LegacyDialog.vue";
import TdpButton from '../components/TdpButton.vue';
import { ArrowDownToLine, ArrowLeft, ArrowUpToLine, CalendarDays, CircleAlert, CircleCheck, Download, Moon, Pencil, Play, Search, Trash2, Plus, Columns3, Coins, PackageOpen } from '@lucide/vue';
import { useWorkspaceContext } from "../context";
import { useRecordNumberEdges } from "../composables/useRecordNumberEdges";
import { BUSINESS_TIME_ZONE, parseBusinessTimestamp } from "@/lib/dateTime";
import type {
  ThreeDDashboard,
  ThreeDProductionRecord,
} from "@/types/threeDPrinting";
const {
  dashboard,
  saving,
  canOperate,
  canUploadImage,
  errorMessage,
  pendingRecordImage,
  recordImageUrl,
  recordProductImageUrl,
  recordImageRetry,
  canReadAudit,
  canExport,
  recordForm,
  recordCostSnapshot,
  listPages,
  recordSearchAllDates,
  loadPage,
  dateFrom,
  dateTo,
  loadRecordDay,
  loadDashboard,
  retryCollection,
  matchingRecords,
  collectionError,
  refreshError,
  updating,
  todayText,
  chooseRecordProduct,
  resetRecordForm,
  editRecord,
  submitRecord,
  removeRecord,
  toggleDayOff,
  exportWorkbook,
  money,
  Save,
} = useWorkspaceContext();
const views = [
  { id: 'production', label: '生产', icon: PackageOpen },
  { id: 'costs', label: '费用', icon: Coins },
  { id: 'full', label: '完整列', icon: Columns3 },
] as const;
const view = ref<(typeof views)[number]['id']>('full');
const quickJump = ref<HTMLButtonElement>();
const results = ref<HTMLElement>();
function jumpTo(target?: HTMLElement) {
  if (!target) return;
  target.focus({ preventScroll: true });
  target.scrollIntoView?.({ block: 'start', behavior: 'instant' });
}
const production = computed(() => view.value !== 'costs');
const costs = computed(() => view.value !== 'production');
const selection = ref('');
// Paint the visible rows before laying out the rest of a dense first page.
// Later edits, searches and column switches always use the complete page.
const initialRows = 16;
const firstPaint = ref(true);
let frame = 0;
const rows = computed(() => {
  const all = dashboard.value?.records ?? [];
  return firstPaint.value ? all.slice(0, initialRows) : all;
});
const recordScroll = useRecordNumberEdges([rows, view, canOperate]);
// The dashboard can arrive well before the requested page of records.
watch(matchingRecords, ready => {
  if (!ready || !firstPaint.value || frame) return;
  if ((dashboard.value?.records.length ?? 0) <= initialRows) {
    firstPaint.value = false;
    return;
  }
  frame = requestAnimationFrame(() => {
    frame = requestAnimationFrame(() => { firstPaint.value = false; });
  });
}, { immediate: true });
onBeforeUnmount(() => { if (frame) cancelAnimationFrame(frame); });
const preview = ref('');
const previewOpen = ref(false);
function showImage(src: string) {
  preview.value = src;
  previewOpen.value = true;
}
watch(() => dashboard.value?.records, rows => {
  if (!rows?.some(r => r.id === selection.value)) selection.value = '';
});
const day = ref(todayText()),
  showForm = ref(false);
const loadingDay = ref(false);
const imagePicker = ref<InstanceType<typeof RecordImagePicker>>();
function closeForm() { if (!saving.value) showForm.value = false; }
function afterFormClose() { if (!showForm.value) pendingRecordImage.value = null; }
const displayedRecordImage = computed(() => recordImageUrl.value || (recordForm.product_id ? recordProductImageUrl.value || dashboard.value?.products.find(p => p.id === recordForm.product_id)?.image_url || "" : ""));
const keyword = ref(listPages.records!.q);
const searchAllDates = ref(true);
const searching = computed(
  () => recordSearchAllDates.value || !!listPages.records!.q,
);
const datePending = computed(() => !recordSearchAllDates.value && day.value !== dateFrom.value);
const readError = computed(() => collectionError.value || (searching.value ? "" : refreshError.value));
// User requests should reveal their result below the expanded fleet. A short
// loading placeholder can clamp the scroll position until the table renders.
async function revealRequest(request: Promise<unknown>) {
  const target = results.value;
  jumpTo(target);
  await request;
  await nextTick();
  if (target && document.activeElement === target) {
    const top = target.getBoundingClientRect().top;
    if (top > 0 && top < window.innerHeight)
      target.scrollIntoView?.({ block: 'start', behavior: 'instant' });
  }
}
function retryRead() {
  return revealRequest(collectionError.value ? retryCollection() : loadDashboard());
}
const stats = computed(
  () =>
    (dashboard.value?.summary.legacyDisplay ||
      dashboard.value?.summary ||
      {}) as ThreeDDashboard["summary"],
);
async function loadDay() {
  if (!day.value || loadingDay.value) return;
  loadingDay.value = true;
  keyword.value = "";
  try { await revealRequest(loadRecordDay(day.value)); }
  finally { loadingDay.value = false; }
}
async function searchRecords() {
  if (!searchAllDates.value && !keyword.value.trim()) return loadDay();
  listPages.records!.q = keyword.value.trim();
  recordSearchAllDates.value = searchAllDates.value;
  dateFrom.value = day.value;
  dateTo.value = day.value;
  await revealRequest(loadPage("records", 1));
}
function add() {
  resetRecordForm();
  recordForm.business_date = day.value;
  showForm.value = true;
}
function edit(r: ThreeDProductionRecord) {
  selection.value = r.id;
  editRecord(r);
  recordForm.history_only_correction = !!r.legacy_id;
  showForm.value = true;
}
async function save() {
  recordForm.reason ||= recordForm.id ? "编辑生产记录" : "新增生产记录";
  if (await submitRecord()) showForm.value = false;
}
async function dayOff() {
  recordForm.business_date = day.value;
  await toggleDayOff();
}
const statusNames: Record<string, string> = {
  running: "生产",
  done: "完成",
  fault: "故障",
  idle: "空闲",
};
const recordStatusIcons = { running: Play, done: CircleCheck, fault: CircleAlert, idle: Moon };
const amount = (r: ThreeDProductionRecord, key: string) =>
  r.frozen_totals[key] == null ? "—" : money(r.frozen_totals[key]);
const image = (r: ThreeDProductionRecord) =>
  r.record_image_url ||
  r.product_image_url ||
  dashboard.value?.products.find((p) => p.id === r.product_id)?.image_url;
const workshopClock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: BUSINESS_TIME_ZONE, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
function time(s?: string) {
  const stamp = parseBusinessTimestamp(s);
  return stamp === null ? "—" : workshopClock.format(stamp);
}
</script>
<template>
  <section v-if="dashboard" class="tdp-records">
    <div class="record-tools panel-card">
    <form class="legacy-toolbar tdp-record-toolbar" @submit.prevent="loadDay">
      <label for="tdp-record-date">日期</label>
      <input id="tdp-record-date" v-model="day" type="date" aria-label="生产日期" required /><TdpButton tone="soft" type="submit" class="tdp-day-action" :busy="loadingDay">
        <template #icon><CalendarDays :size="16" /></template>{{ loadingDay ? '加载中…' : '加载' }}
      </TdpButton><TdpButton
        v-if="canOperate"
        tone="primary"
        :disabled="!day"
        @click="add"
      >
        <template #icon><Plus :size="16" /></template>添加记录</TdpButton><TdpButton
        v-if="canExport"
        tone="secondary"
        :busy="saving"
        :disabled="!day"
        @click="exportWorkbook(day, day)"
      >
        <template #icon><Download :size="16" /></template>{{ searching ? "导出所选日期 Excel" : "导出 Excel" }}</TdpButton><TdpButton
        v-if="canOperate"
        tone="secondary"
        class="ml-auto"
        :busy="saving"
        :disabled="!day || datePending || !!readError || !matchingRecords"
        @click="dayOff"
      >
        <template #icon><Moon :size="16" /></template>
        {{
          dashboard.day_off_dates.includes(day) ? "恢复生产日" : "标记为休息日"
        }}
      </TdpButton>
    </form>
    <form
      class="legacy-toolbar"
      aria-label="打印记录搜索"
      @submit.prevent="searchRecords"
    >
      <div class="tdp-search-field"><Search :size="16" aria-hidden="true" /><input
        v-model="keyword"
        type="search"
        aria-label="打印记录产品关键词"
        placeholder="搜索产品名称或打印文件名"
        maxlength="200"
        class="min-w-0 flex-1"
      /></div>
      <label class="tdp-search-scope"
        ><input v-model="searchAllDates" type="checkbox" />搜索全部历史</label
      >
      <TdpButton tone="soft" type="submit" class="tdp-search-action" :busy="listPages.records!.busy" :disabled="!day && !searchAllDates">
        <template #icon><Search :size="16" /></template>{{ listPages.records!.busy ? '查询中…' : '搜索记录' }}
      </TdpButton>
      <TdpButton
        v-if="searching"
        tone="secondary"
        :busy="loadingDay"
        @click="loadDay"
      >
        <template #icon><ArrowLeft :size="16" /></template>返回当日记录
      </TdpButton>
      <span class="basis-full text-sm text-muted-foreground"
        ><span class="record-search-help">可按产品名称或打印文件名搜索。</span><template v-if="recordSearchAllDates && canExport">Excel 仅导出所选日期 {{ day }}。</template><template v-else>{{ searchAllDates ? "取消勾选可限定所选日期。" : "仅查询所选日期。" }}</template></span
      >
    </form>
    </div>
    <LegacyPrinterGrid summary>
      <template #jump>
        <button ref="quickJump" type="button" class="record-jump" @click="jumpTo(results)">
          <ArrowDownToLine :size="15" aria-hidden="true" />跳到打印记录
        </button>
      </template>
    </LegacyPrinterGrid>
    <section ref="results" class="record-results" tabindex="-1" aria-label="打印记录">
    <p v-if="readError" class="legacy-error list-read-error" role="alert">
      {{ recordSearchAllDates ? "全部历史" : dateFrom }}{{ listPages.records!.q ? " · " + listPages.records!.q : "" }}
      读取失败，未显示旧结果。{{ readError }}
      <button type="button" :disabled="updating" @click="retryRead">{{ updating ? '重新读取中…' : '重试读取' }}</button>
      <button type="button" class="record-jump" @click="jumpTo(quickJump)">返回机台速查</button>
    </p>
    <p v-else-if="!matchingRecords" class="panel-card tdp-empty" role="status">正在读取生产记录…</p>
    <div v-else class="panel-card record-list">
      <p v-if="datePending" class="date-notice" role="status">
        当前列表仍为 {{ dateFrom }}，{{ day ? '请点击“加载”查看 ' + day + ' 的记录。' : '请选择有效日期。' }}
      </p>
      <div class="legacy-panel-head">
        <h2>
          <template v-if="searching"
            >{{ recordSearchAllDates ? "全部历史" : dateFrom }} · 打印记录<span
              v-if="listPages.records!.q"
            >
              · {{ listPages.records!.q }}</span
            ></template
          >
          <template v-else
            >{{ dateFrom
            }}{{
              dashboard.day_off_dates.includes(dateFrom) ? "（休息日）" : ""
            }}</template
          >
        </h2>
        <span v-if="!searching"
          >产值：{{ money(stats.revenue) }} | 支出：{{
            money(stats.totalCost)
          }}
          | 结余：{{ money(stats.balance) }}</span
        >
        <span v-else>找到 {{ listPages.records!.total }} 条记录</span>
        <button type="button" class="record-jump" @click="jumpTo(quickJump)">
          <ArrowUpToLine :size="15" aria-hidden="true"/>返回机台速查
        </button>
        <div class="tdp-switch" role="group" aria-label="记录列视图">
          <button v-for="item in views" :key="item.id" type="button"
            :aria-pressed="item.id === view" @click="view = item.id">
            <component :is="item.icon" :size="15" aria-hidden="true" />{{ item.label }}
          </button>
        </div>
      </div>
      <PageControls
        v-if="listPages.records!.total > 50"
        :page="listPages.records!.page"
        :total="listPages.records!.total"
        :busy="listPages.records!.busy"
        @change="loadPage('records', $event)"
      />
      <div ref="recordScroll" class="table-wrap record-scroll" role="region" tabindex="0" aria-label="生产记录明细">
        <table class="legacy-record-table" :data-view="view" :aria-busy="listPages.records!.busy">
          <thead>
            <tr>
              <th class="record-number" scope="col">序号</th>
              <th class="record-machine">机台</th>
              <th class="record-product">产品</th>
              <th v-if="searching || view === 'full'">生产日期</th>
              <th v-if="view === 'full'">机型</th>
              <th>图片</th><th>状态</th>
              <th v-if="production">客户</th>
              <th>材料</th>
              <th v-if="production" class="numeric">料重(g)</th>
              <th class="numeric">数量</th>
              <th v-if="production" class="numeric">耗时(h)</th>
              <template v-if="costs">
                <th class="numeric">材料成本</th><th class="numeric">电费</th>
                <th class="numeric">人工</th><th class="numeric">设计费</th><th class="numeric">报价</th>
              </template>
              <th class="record-remark">备注</th>
              <th v-if="view === 'full'" class="record-created">入库时间</th>
              <th v-if="canOperate" class="record-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(r, index) in rows" :key="r.id" :class="{ 'row-selected': r.id === selection }" @click="selection = r.id">
              <td class="record-number">{{ (listPages.records!.page - 1) * 50 + index + 1 }}</td>
              <td class="record-machine"><b>#{{ r.machine_no }}</b></td>
              <td class="record-product">
                <button type="button" :aria-pressed="selection === r.id" @click="selection = r.id">
                  <span v-if="r.auto_record" class="tag auto">自动</span>{{ r.product_name || r.gcode_file || "—" }}
                </button>
              </td>
              <td v-if="searching || view === 'full'" class="whitespace-nowrap">{{ r.business_date }}</td>
              <td v-if="view === 'full'">{{ dashboard.printers.find(p => p.machine_no === r.machine_no)?.model || "—" }}</td>
              <td>
                <button v-if="image(r)" type="button" class="record-photo" :aria-label="'查看图片 · ' + (r.product_name || r.gcode_file)" @click="showImage(image(r)!)">
                  <img :src="image(r)" :alt="r.product_name" loading="lazy" class="record-image" />
                </button>
                <span v-else>—</span>
              </td>
              <td>
                <span v-if="r.reconciliation_status === 'pending' || (r.source_system === 'cloud-connector' && r.run_status === 'unknown')" class="tag tdp-record-status tdp-record-status--pending">
                  <CircleAlert :size="13" aria-hidden="true" />待核对
                </span>
                <span v-else class="tag tdp-record-status" :class="`tdp-record-status--${r.status}`">
                  <component :is="recordStatusIcons[r.status as keyof typeof recordStatusIcons] || CircleAlert" :size="13" aria-hidden="true" />{{ statusNames[r.status] || r.status }}
                </span>
              </td>
              <td v-if="production">{{ r.customer || "—" }}</td>
              <td>{{ r.material_name || "—" }}</td>
              <td v-if="production" class="numeric"><span>{{ r.weight_g ?? "—" }}</span></td>
              <td class="numeric"><span>{{ r.quantity ?? '—' }}</span></td>
              <td v-if="production" class="numeric"><span>{{ r.duration_hours ?? "—" }}</span></td>
              <template v-if="costs">
                <td class="numeric"><span>{{ amount(r, "materialCost") }}</span></td>
                <td class="numeric"><span>{{ amount(r, "electricityCost") }}</span></td>
                <td class="numeric"><span>{{ amount(r, "laborCost") }}</span></td>
                <td class="numeric"><span>{{ money(r.design_fee) }}</span></td>
                <td class="numeric"><b>{{ amount(r, "revenue") }}</b></td>
              </template>
              <td class="record-remark">{{ r.remark || "—" }}</td>
              <td v-if="view === 'full'" class="record-created">{{ time(r.created_at || r.print_start_at) }}</td>
              <td v-if="canOperate" class="record-actions">
                <div class="row-actions">
                  <button type="button" :disabled="saving || datePending" @click="edit(r)"><Pencil :size="13" aria-hidden="true" />编辑</button>
                  <button type="button" class="danger" :disabled="saving || datePending" @click="removeRecord(r)"><Trash2 :size="13" aria-hidden="true" />删除</button>
                </div>
              </td>
            </tr>
            <tr v-if="!dashboard.records.length">
              <td colspan="20" class="tdp-record-empty" role="status">
                {{ listPages.records!.busy || loadingDay ? '正在读取记录…' : errorMessage ? '读取失败，请重试。' : searching
                    ? "没有找到匹配记录，请更换关键词或搜索全部历史。"
                    : canOperate ? "当天暂无记录，可点击“添加记录”开始。" : "当天暂无记录。" }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <RecordImagePreview :src="preview" :open="previewOpen" @close="previewOpen = false" @after-close="preview = ''" />
      <PageControls
        :page="listPages.records!.page"
        :total="listPages.records!.total"
        :busy="listPages.records!.busy"
        @change="loadPage('records', $event)"
      />
    </div>
    </section>
    <LegacyDialog v-model:error="errorMessage"
      class="record-editor-dialog"
      :open="showForm"
      :title="recordForm.id ? '编辑生产记录' : '添加生产记录'"
      @close="closeForm" @after-close="afterFormClose" @paste="imagePicker?.pasteImage($event)"
    >
      <form v-if="canOperate" class="record-editor" @submit.prevent="save">
        <div class="record-editor-content">
          <p class="editor-intro">填写生产信息，粘贴现场图片，报价自动计算。</p>
          <fieldset :disabled="saving" class="record-editor-fields">
            <div class="record-top-grid">
              <div class="record-main-fields">
                <section class="record-form-section" aria-label="生产信息">
                  <h3>生产信息</h3>
                  <div class="record-fields three-columns">
                    <label>日期<input v-model="recordForm.business_date" required type="date" /></label>
                    <label>机号<input v-model.number="recordForm.machine_no" required min="1" max="100" type="number" /></label>
                    <label>状态<select v-model="recordForm.status"><option value="running">生产</option><option value="done">已完成</option><option value="idle">空闲</option><option value="fault">故障</option></select></label>
                  </div>
                </section>
                <section class="record-form-section" aria-label="产品与用料">
                  <h3>产品与用料</h3>
                  <div class="record-fields">
                    <div class="full-width product-picker-field"><span>关联产品</span><ProductPicker v-model="recordForm.product_id" @selected="chooseRecordProduct" /></div>
                    <label>产品名称<input v-model="recordForm.product_name" maxlength="255" placeholder="输入本次打印的产品" /></label>
                    <label>客户<input v-model="recordForm.customer" maxlength="255" placeholder="选填" /></label>
                    <label class="full-width">材料<input v-model="recordForm.material_name" list="record-material-options" maxlength="255" placeholder="选择已登记材料或输入名称" /></label>
                    <datalist id="record-material-options"><option v-for="material in dashboard?.materials || []" :key="material.id" :value="material.name">{{ material.price_per_kg }} 元/kg</option></datalist>
                  </div>
                  <div class="record-fields three-columns measures">
                    <label>单件重量(g)<input v-model.number="recordForm.weight_g" min="0" step="0.01" type="number" /></label>
                    <label>单件时间(h)<input v-model.number="recordForm.duration_hours" min="0" step="0.01" type="number" /></label>
                    <label>数量<input v-model.number="recordForm.quantity" min="0" type="number" /></label>
                  </div>
                </section>
              </div>
              <RecordImagePicker ref="imagePicker" v-model="pendingRecordImage" :existing-url="displayedRecordImage"
                :inherited="!recordImageUrl" :allowed="canUploadImage" :disabled="saving || !!recordImageRetry" />
            </div>
            <section class="record-form-section record-pricing" aria-label="费用与报价">
              <div class="pricing-header"><h3>费用与报价</h3><label>设计费（元）<input v-model.number="recordForm.design_fee" min="0" step="0.01" type="number" /></label></div>
              <QuoteEditor v-model="recordForm.quoted_price" :existing="!!recordForm.id" :settings="dashboard?.settings" :materials="dashboard?.materials || []" :snapshot="recordCostSnapshot"
                :input="{ material: recordForm.material_name, weight: recordForm.weight_g, hours: recordForm.duration_hours, quantity: recordForm.quantity, designFee: recordForm.design_fee }" />
            </section>
            <section class="record-form-section" aria-label="补充信息">
              <h3>补充信息</h3>
              <label>备注<textarea v-model="recordForm.remark" maxlength="4000" rows="2" placeholder="记录工艺要求、异常情况或交接事项（选填）" /></label>
              <details class="record-additional"><summary>修改说明与库存选项</summary>
                <label>备注说明<input v-model="recordForm.reason" :required="recordForm.allow_negative_stock" maxlength="1000" /></label>
                <label v-if="canReadAudit" class="stock-option"><input v-model="recordForm.allow_negative_stock" type="checkbox" />主管明确批准本次负库存</label>
              </details>
            </section>
          </fieldset>
        </div>
        <footer class="record-editor-footer">
          <span>{{ pendingRecordImage ? '1 张图片待上传，保存后生效' : '确认信息后保存本条生产记录' }}</span>
          <TdpButton tone="secondary" :disabled="saving" @click="closeForm">取消</TdpButton>
          <TdpButton tone="primary" type="submit" class="tdp-save-action" :busy="saving"><template #icon><Save class="size-4" /></template>{{ saving ? '保存中…' : '保存记录' }}</TdpButton>
        </footer>
      </form>
    </LegacyDialog>
  </section>
</template>
<style>
.record-editor-dialog.legacy-dialog { width:min(1040px,96vw); max-height:92dvh; overflow:hidden; }
.record-editor-dialog.legacy-dialog[open] { display:flex; flex-direction:column; }
.record-editor-dialog > header { flex-shrink:0; padding:18px 24px; background:var(--card); }
.record-editor-dialog .legacy-dialog-body { display:flex; flex-direction:column; min-height:0; padding:0; overflow:hidden; }
.record-editor { display:flex; flex-direction:column; min-height:0; }
.record-editor-content { padding:22px 24px 24px; overflow-y:auto; min-height:0; }
.record-editor .editor-intro { color:var(--muted-foreground); font-size:13px; margin:0 0 20px; }
.record-editor-fields { min-width:0; border:0; padding:0; margin:0; }
.record-top-grid { display:grid; grid-template-columns:minmax(0,1.7fr) minmax(250px,1fr); gap:24px; align-items:start; }
.record-form-section h3 { font-size:14px; font-weight:650; color:var(--foreground); margin:0 0 14px; }
.record-form-section + .record-form-section { margin-top:22px; }
.record-fields { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px; }
.record-fields.three-columns { grid-template-columns:repeat(3,minmax(0,1fr)); }
.record-fields .full-width { grid-column:1/-1; }
.record-fields .product-picker-field { font-size:12px; font-weight:600; color:var(--muted-foreground); }
.record-fields .product-picker { margin-top:6px; }
.record-fields label { min-width:0; }
.record-editor input, .record-editor select { min-width:0; height:40px; }
.record-fields.measures { margin-top:14px; }
.record-pricing { border-top:1px solid var(--border); margin-top:24px; padding-top:20px; }
.pricing-header { display:flex; align-items:center; justify-content:space-between; gap:16px; margin-bottom:12px; }
.pricing-header h3 { margin:0; }
.pricing-header label { display:flex; align-items:center; gap:10px; }
.pricing-header input { width:112px; margin:0; }
.record-editor textarea { display:block; width:100%; margin-top:6px; padding:10px 12px; border:1px solid var(--input); background:var(--card); border-radius:8px; color:var(--foreground); font-family:inherit; font-size:13px; font-weight:400; line-height:1.6; resize:vertical; }
.record-editor textarea:focus { outline:2px solid var(--ring); outline-offset:1px; }
.record-additional { margin-top:14px; font-size:12px; color:var(--muted-foreground); }
.record-additional summary { cursor:pointer; margin-bottom:10px; }
.record-editor .stock-option { display:flex; align-items:center; gap:8px; margin-top:10px; }
.record-editor input[type=checkbox] { height:16px; width:16px; margin:0; }
.record-editor-footer { display:flex; flex-shrink:0; align-items:center; justify-content:flex-end; gap:10px; border-top:1px solid var(--border); padding:14px 24px; background:var(--card); }
.record-editor-footer > span { margin-right:auto; font-size:12px; color:var(--muted-foreground); }
@media(max-width:700px) {
  .record-editor-dialog.legacy-dialog { width:calc(100vw - 16px); max-height:96dvh; }
  .record-editor-content { padding:16px; }
  .record-top-grid { grid-template-columns:minmax(0,1fr); gap:18px; }
  .record-main-fields > .record-form-section:first-child .three-columns { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .record-main-fields > .record-form-section:first-child .three-columns > label:first-child { grid-column:1/-1; }
  .record-top-grid .photo-zone { min-height:150px; aspect-ratio:2; }
  .record-editor-footer { padding:12px 16px; flex-wrap:wrap; }
  .record-editor-footer > span { flex-basis:100%; }
  .record-fields.three-columns { gap:10px; }
}
</style>
<style src="../styles/records.css"></style>
