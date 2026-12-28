<script setup lang="ts">
import { computed, ref, onMounted } from "vue";
import { threeDPrintingApi } from "@/api/threeDPrinting";
import type { ThreeDMaterial, ThreeDInventory } from "@/types/threeDPrinting";
import LegacyDialog from "../components/LegacyDialog.vue";
import PageControls from "../components/PageControls.vue";
import TdpButton from "../components/TdpButton.vue";
import { Plus, Search, ClipboardPen, Save, TriangleAlert, Warehouse } from "@lucide/vue";
import { useWorkspaceContext } from "../context";
const props = withDefaults(
  defineProps<{ mode?: "materials" | "warehouse" }>(),
  { mode: "materials" },
);
const {
  dashboard,
  canOperate,
  saving,
  materialForm,
  stockInForm,
  submitMaterial,
  submitStockIn,
  archiveMaterial,
  adjustStock,
  money,
  mutate,
  errorMessage,
  listPages,
  collectionError,
  loadPage,
} = useWorkspaceContext();
const query = ref(""),
  dialog = ref(""),
  editId = ref(""),
  revision = ref(1);
const selectedStock = ref<ThreeDInventory>();
const target = ref<number | string>(''), reason = ref('');
function openCount(item: ThreeDInventory) {
  selectedStock.value = { ...item };
  target.value = item.stock_g;
  reason.value = '库存盘点调整';
  errorMessage.value = "";
  dialog.value = "count";
}
async function confirmCount() {
  if (!selectedStock.value || typeof target.value !== 'number' || !reason.value.trim()) return;
  if (await adjustStock(selectedStock.value, target.value, reason.value)) dialog.value = "";
}
const items = computed(
  () =>
    dashboard.value?.materials.filter((m) =>
      (m.name + " " + m.material_type)
        .toLowerCase()
        .includes(query.value.toLowerCase()),
    ) || [],
);
const inventory = computed(
  () =>
    dashboard.value?.inventory.filter((m) =>
      m.material_name.toLowerCase().includes(query.value.toLowerCase()),
    ) || [],
);
const total = computed(
  () => inventory.value.reduce((n, m) => n + m.stock_g, 0) / 1000,
);
onMounted(() => {
  if (props.mode === "warehouse") void loadPage("movements");
});
const movementNames: Record<string, string> = {
  migration_opening: "期初库存",
  legacy_history_only: "历史入库",
  stock_in: "入库",
  manual_adjustment: "盘点调整",
  adjustment: "盘点调整",
  production: "生产扣料",
  production_reversal: "冲销返还",
  record_consumption: "生产扣料",
  record_reversal: "退回",
  migration_adjustment: "迁移调整",
};
function add() {
  editId.value = "";
  Object.assign(materialForm, { name: "", material_type: "", price_per_kg: 0 });
  dialog.value = "material";
}
function edit(m: ThreeDMaterial) {
  editId.value = m.id;
  revision.value = m.revision;
  Object.assign(materialForm, {
    name: m.name,
    material_type: m.material_type,
    price_per_kg: m.price_per_kg,
  });
  dialog.value = "material";
}
async function saveMaterial() {
  if (editId.value)
    await mutate(
      () =>
        threeDPrintingApi.updateMaterial(editId.value, {
          factory_id: "huakang-a",
          ...materialForm,
          revision: revision.value,
        }),
      "材料已更新",
    );
  else await submitMaterial();
  if (!errorMessage.value) dialog.value = "";
}
async function saveStock() {
  await submitStockIn();
  if (!errorMessage.value) dialog.value = "";
}
</script>
<template>
  <section v-if="dashboard" class="space-y-4 tdp-materials">
    <div class="legacy-toolbar">
      <div class="tdp-search-field"><Search :size="16" aria-hidden="true" /><input
        v-model="query" type="search" :aria-label="mode === 'materials' ? '搜索材料名称或类型' : '搜索库存材料'"
        :placeholder="
          mode === 'materials' ? '搜索材料名称 / 类型' : '搜索库存材料'
        "
      /></div><TdpButton
        v-if="canOperate && mode === 'materials'"
        tone="primary"
        @click="add"
      >
        <template #icon><Plus :size="16" /></template>添加材料</TdpButton
      ><TdpButton
        v-if="canOperate && mode === 'warehouse'"
        tone="primary"
        @click="dialog = 'stock'"
      >
        <template #icon><Plus :size="16" /></template>登记入库</TdpButton
      ><span v-if="mode === 'warehouse'"
        class="stock-total"><Warehouse :size="16" aria-hidden="true" />{{ query ? "筛选库存" : "库存合计" }} <b>{{ total.toFixed(2) }} kg</b></span
      >
    </div>
    <div v-if="mode === 'materials'" class="panel-card">
      <div class="legacy-panel-head">
        <h2>材料价格表</h2>
        <span>{{ items.length }} 种材料</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>名称</th>
              <th>类型</th>
              <th>单价（元/kg）</th>
              <th v-if="canOperate">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in items" :key="m.id">
              <td><div class="material-name"><span class="spool-icon" aria-hidden="true" />{{ m.name }}</div></td>
              <td><span class="tag">{{ m.material_type || '—' }}</span></td>
              <td><b>{{ money(m.price_per_kg) }}</b></td>
              <td v-if="canOperate">
                <div class="row-actions">
                  <button @click="edit(m)">编辑</button
                  ><button class="danger" @click="archiveMaterial(m)">
                    删除
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!items.length"><td :colspan="canOperate ? 4 : 3">暂无匹配材料</td></tr>
          </tbody>
        </table>
      </div>
    </div>
    <template v-else
      ><div class="stock-grid">
        <p v-if="!inventory.length" class="panel-card tdp-empty">暂无匹配库存材料</p>
        <article v-for="m in inventory" :key="m.id" class="panel-card stock-bin" :class="{ low: m.is_low }">
          <header><span class="spool-icon" aria-hidden="true"/><h2>{{ m.material_name }}</h2>
            <span v-if="m.is_low" class="stock-warning"><TriangleAlert :size="14" aria-hidden="true"/>库存不足</span>
          </header>
          <div class="stock-measure"><strong>{{ (m.stock_g / 1000).toFixed(2) }} <small>kg</small></strong>
            <TdpButton v-if="canOperate" tone="secondary" :disabled="saving" @click="openCount(m)">
              <template #icon><ClipboardPen :size="15" /></template>盘点调整
            </TdpButton>
          </div>
          <p>{{ m.stock_g }} g　·　预警线 {{ (m.min_stock_g / 1000).toFixed(2) }} kg</p>
        </article>
      </div>
      <div v-if="!collectionError" class="panel-card">
        <div class="legacy-panel-head"><h2>出入库记录</h2><span>仓库全部流水 · 与卷材实测余量分开记账</span></div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>日期</th>
                <th>材料</th>
                <th>类型</th>
                <th>数量(g)</th>
                <th>结存(g)</th>
                <th>供应商</th>
                <th>费用</th>
                <th>备注</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in dashboard.inventory_movements" :key="m.id">
                <td>{{ m.business_date }}</td>
                <td>{{ m.material_name }}</td>
                <td>{{ movementNames[m.movement_type] || m.movement_type }}</td>
                <td><b :class="{ 'stock-in': m.delta_g > 0, 'stock-out': m.delta_g < 0 }">{{ m.delta_g > 0 ? '+' : '' }}{{ m.delta_g }}</b></td>
                <td>{{ m.balance_after_g }}</td>
                <td>{{ m.vendor }}</td>
                <td>{{ money(m.cost) }}</td>
                <td>{{ m.remark }}</td>
              </tr>
              <tr v-if="!dashboard.inventory_movements.length"><td colspan="8">{{ listPages.movements!.busy ? '正在读取流水…' : errorMessage ? '读取失败，请重试' : '暂无库存流水' }}</td></tr>
            </tbody>
          </table>
        </div>
        <PageControls
          :page="listPages.movements!.page"
          :total="listPages.movements!.total"
          :busy="listPages.movements!.busy"
          @change="loadPage('movements', $event)"
        /></div
    ></template>
    <LegacyDialog v-model:error="errorMessage"
      :open="dialog === 'material'"
      :title="editId ? '编辑材料' : '添加材料'"
      @close="!saving && (dialog = '')"
      ><form class="p-4 space-y-4" @submit.prevent="saveMaterial">
        <label>名称<input v-model="materialForm.name" required /></label
        ><label>类型<input v-model="materialForm.material_type" /></label
        ><label
          >单价（元/kg）<input
            v-model.number="materialForm.price_per_kg"
            type="number"
            min="0"
            step="0.01"
            required /></label
        ><TdpButton tone="primary" type="submit" :busy="saving"><template #icon><Save :size="16" /></template>保存</TdpButton>
      </form></LegacyDialog
    >
    <LegacyDialog v-model:error="errorMessage"
      :open="dialog === 'stock'"
      title="登记入库"
      @close="!saving && (dialog = '')"
      ><form class="p-4" @submit.prevent="saveStock">
        <p class="stock-note">保存后将增加所选材料的仓库库存并登记入库流水，数量单位为克。</p>
        <div class="form-grid">
          <label
            >日期<input
              v-model="stockInForm.business_date"
              type="date"
              required /></label
          ><label
            >材料<select v-model="stockInForm.material_name" required>
              <option value="">请选择</option>
              <option
                v-for="m in dashboard.materials"
                :key="m.id"
                :value="m.name"
              >
                {{ m.name }}
              </option>
            </select></label
          ><label
            >数量(g)<input
              v-model.number="stockInForm.amount_g"
              type="number"
              min="0.01"
              step="0.01"
              required /></label
          ><label>供应商<input v-model="stockInForm.vendor" /></label
          ><label
            >费用<input
              v-model.number="stockInForm.cost"
              type="number"
              min="0"
              step="0.01" /></label
          ><label>备注<input v-model="stockInForm.remark" /></label>
        </div>
        <TdpButton class="mt-4" tone="primary" type="submit" :busy="saving"><template #icon><Save :size="16" /></template>保存入库</TdpButton>
      </form></LegacyDialog
    >
    <LegacyDialog v-model:error="errorMessage" :open="dialog === 'count'" title="盘点调整" @close="!saving && (dialog = '')">
      <form v-if="selectedStock && canOperate" class="p-4 space-y-4" @submit.prevent="confirmCount">
        <p class="stock-note">{{ selectedStock.material_name }} · 当前 {{ selectedStock.stock_g }} g。确认后把仓库结存调整为实盘总量并记录差额流水。卷材余量不变。</p>
        <label>实盘总量（g）<input v-model.number="target" type="number" min="0" step="any" required /></label>
        <label>调整原因<input v-model="reason" required /></label>
        <TdpButton type="submit" tone="primary" :busy="saving" :disabled="typeof target !== 'number' || !reason.trim()">确认调整</TdpButton>
      </form>
    </LegacyDialog>
  </section>
</template>
<style scoped>
.material-name, .stock-bin header, .stock-total, .stock-warning, .stock-measure { display: flex; align-items: center; gap: 9px; }
.material-name { width: fit-content; margin-inline: auto; text-align: left; font-weight: 600; min-width: 180px; font-size: 14px; }
.spool-icon {
  width: 28px; height: 22px; position: relative; flex: none; margin-inline: 4px 6px;
  border-radius: 6px; background: #57968d;
  box-shadow: inset 0 2px #b5dbd2, inset 0 5px #87bcb2, inset 0 -4px #2d6365;
}
.spool-icon::before, .spool-icon::after {
  content: ''; position: absolute; top: -4px; left: -3px; width: 11px; height: 30px; border-radius: 50%;
  background: #34535e; box-shadow: inset 3px 0 #719499;
}
.spool-icon::after { left: auto; right: -3px; width: 14px; background: #0c262f; box-shadow: inset 0 0 0 2px #476773,inset 0 0 0 4px #9ec8c4; }
.stock-total { flex-wrap: wrap; font-size: 13px; color: var(--tdp-muted); }
.stock-total b { color: var(--tdp-text); font-size: 17px; }
.stock-grid { display: grid; gap: 14px; grid-template-columns: repeat(auto-fill,minmax(min(310px,100%),1fr)); }
.stock-bin { padding: 16px 18px; }
.stock-bin.low { background: linear-gradient(135deg,#fff9ec,white); border-color: #eed2a3; }
.stock-bin h2 { font-size: 15px; font-weight: 620; overflow-wrap: anywhere; }
.stock-warning { margin-left: auto; gap: 4px; white-space: nowrap; font-size: 12px; font-weight: 650; color: #924408; }
.stock-measure { justify-content: space-between; flex-wrap: wrap; margin-top: 15px; gap: 6px; }
.stock-measure strong { font-size: 26px; letter-spacing: -.025em; }
.stock-measure small { font-size: 15px; font-weight: 500; }
.stock-bin p { font-size: 12px; margin-top: 7px; color: var(--tdp-muted); }
.low strong, .stock-out { color: #984018; }
.stock-in { color: #00715c; }
.stock-grid + .panel-card :deep(.tdp-pagination) { margin: 0; padding: 14px; }
@media (max-width: 780px) {
  .tdp-materials .table-wrap table { min-width: 550px; }
}
</style>
