<script setup lang="ts">
import { computed } from 'vue'
import {
  Ship,
  Container,
  FilePlus2,
  RefreshCw,
  Search,
  Trash2,
  ClipboardCheck,
  Download,
  Maximize2,
  Minimize2,
  RotateCcw,
  Save,
  PackageOpen,
  Boxes,
  Wrench,
  CalendarDays,
  Plus,
  Combine,
  Split,
  Eye,
  Pencil,
} from '@lucide/vue'
import { useShipmentWorkspace } from '../features/shipments/workspace'
import { STATUS, type ShipmentSummary } from '../features/shipments/types'
import { editorPolicy } from '../features/shipments/editorPolicy'
import {
  MergeCartons,
  SchedulePicker,
  OutboundLink,
  OutboundPull,
  ToolPicker,
  ProductPicker,
  ValidationReport,
} from '../features/shipments/dialogs'
import { OrderPrompts } from '../features/orders/prompts'
import { shipmentUsesDeclarationPrice } from '../utils/shipmentPurchase'
import { shipmentDateOnly } from '../utils/shipmentDates'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoButton from '../components/ui/IndoButton.vue'
import IndoBadge from '../components/ui/IndoBadge.vue'
import IndoDrawer from '../components/ui/IndoDrawer.vue'
import IndoSkeleton from '../components/ui/IndoSkeleton.vue'
import IndoDirectoryTable from '../components/ui/IndoDirectoryTable.vue'
import ImportTemplateDownload from '../components/ImportTemplateDownload.vue'
import ShipmentLoadNotice from '../components/ShipmentLoadNotice.vue'
import ShipmentImport from '../components/ShipmentImport.vue'
import ShipmentSheetTable from '../components/ShipmentSheetTable.vue'
import { askConfirm } from '../components/ui/confirm'
import '../styles/shipments.css'
const vm = useShipmentWorkspace(),
  policy = computed(() => editorPolicy(vm)),
  form = vm.form
const tones = ['slate', 'teal', 'amber', 'emerald'] as const
const status = (key?: string) => STATUS.find((s) => s.value === key) ?? STATUS[0]
const metrics = computed(() => [
  ['明细行', vm.consolidatedItems.length, '行'],
  ['送货数量', vm.tot.qty.toFixed(2), ''],
  ['净重合计', vm.tot.net.toFixed(2), 'kg'],
  ['毛重总重', vm.tot.gross.toFixed(2), 'kg'],
  ['总箱数', vm.tot.cartons, '箱'],
  ['总 CBM', vm.tot.cbm.toFixed(4), 'm³'],
  ['采购金额', vm.tot.amount.toFixed(2), ''],
])
const customers = computed(() => [...new Set(['RRI', 'RRM', ...vm.customers])])
function openSchedulePicker() {
  void vm.loadLatestSchedule()
  vm.setSchedPickerOpen(true)
}
function headerChange(e: Event) {
  const el = e.target as HTMLInputElement
  if (!el.name || !policy.value.canWrite) return
  form.setFieldValue(el.name, el.type === 'number' ? (el.value === '' ? undefined : el.valueAsNumber) : el.value)
  vm.formRevision.current++
  if (el.name === 'customer') vm.customerRevision.current++
  vm.setEditorDirty(true)
}
function check(id: number, on: boolean) {
  vm.setSelKeys(on ? [...new Set([...vm.selKeys, id])] : vm.selKeys.filter((k) => k !== id))
}
async function remove(row?: ShipmentSummary) {
  if (vm.readOnly || (!row && !vm.selKeys.length)) return
  if (
    await askConfirm({
      title: row ? '删除该走货单？' : '批量删除选中的 ' + vm.selKeys.length + ' 票？',
      description: '删除后无法在走货目录恢复，请先核对集装箱号和厂区。',
      confirmLabel: '确认删除',
    })
  )
    row ? await vm.del(row.id) : await vm.delSelected()
}
function outbound() {
  vm.setOutSel([])
  void vm.loadOutbound(vm.editing?.id || undefined)
  vm.setOutOpen(true)
}
function products() {
  vm.setManOpen(true)
  void vm.loadProductCodes()
  void vm.loadOutbound(vm.editing?.id || undefined)
  if (!vm.manMats.length) void vm.loadManMats(vm.manCode)
}
</script>
<template>
  <section class="directory-page orders-page shipments-page" data-business-actions>
    <IndoPageHeader
      :icon="Ship"
      title="走货明细"
      eyebrow="CONTAINER DISPATCH"
      subtitle="按客户与装运阶段核对每票货柜，打开明细办理出库分配、装箱和报关。"
    >
      <template #actions>
        <IndoButton v-if="!vm.readOnly" @click="vm.openCreate">
          <FilePlus2 :size="16" />
          新建走货
        </IndoButton>
        <IndoButton variant="outline" @click="vm.load">
          <RefreshCw :size="15" />
          刷新
        </IndoButton>
      </template>
    </IndoPageHeader>
    <aside v-if="vm.readOnly" class="ship-readonly">只读权限 · 可查看明细、运行核对和导出报关文件</aside>
    <IndoSkeleton v-if="vm.loading" label="正在读取发运态势" :rows="1" />
    <div v-else-if="!vm.listError" class="dispatch-band" aria-label="集装箱发运态势">
      <div class="dispatch-count">
        <Container :size="23" />
        <div>
          <small>集装箱发运</small>
          <b>
            {{ vm.rows.length }}
            <em>票</em>
          </b>
        </div>
      </div>
      <div class="dispatch-distribution">
        <div class="dispatch-labels">
          <span v-for="(st, i) in STATUS" :key="st.value" :data-phase="i">
            <i></i>
            {{ st.label }}
            <b>{{ vm.statsByStatus.get(st.value) || 0 }}</b>
          </span>
        </div>
        <div class="dispatch-track" aria-hidden="true">
          <i
            v-for="(st, i) in STATUS"
            :key="st.value"
            :data-phase="i"
            :style="{
              width: (vm.rows.length ? ((vm.statsByStatus.get(st.value) || 0) * 100) / vm.rows.length : 0) + '%',
            }"
          ></i>
        </div>
      </div>
    </div>
    <nav class="ship-customer-tabs" aria-label="客户快选">
      <button type="button" :aria-pressed="!vm.customerFilter" @click="vm.setCustomerFilter('')">
        全部 ({{ vm.rows.length }})
      </button>
      <button
        v-for="[name, count] in vm.customerStats"
        :key="name"
        type="button"
        :aria-pressed="vm.customerFilter === name"
        @click="vm.setCustomerFilter(name)"
      >
        {{ name }} ({{ count }})
      </button>
    </nav>
    <div class="ship-filters">
      <label class="ship-search">
        <Search :size="15" />
        <input
          id="shipments-search"
          name="shipments-search"
          type="search"
          aria-label="搜索客户、集装箱或封号"
          placeholder="搜索客户、集装箱或封号"
          :value="vm.filter"
          @input="vm.setFilter(($event.target as HTMLInputElement).value)"
        />
      </label>
      <select
        id="shipments-status"
        name="shipments-status"
        aria-label="发运状态"
        :value="vm.statusFilter"
        @change="vm.setStatusFilter(($event.target as HTMLSelectElement).value)"
      >
        <option value="">全部状态</option>
        <option v-for="v in STATUS" :key="v.value" :value="v.value">{{ v.label }}</option>
      </select>
      <ImportTemplateDownload kind="shipments" size="small" />
      <IndoButton v-if="!vm.readOnly" size="sm" variant="ghost" :disabled="!vm.selKeys.length" @click="remove()">
        <Trash2 :size="14" />
        批量删除 ({{ vm.selKeys.length }})
      </IndoButton>
    </div>
    <IndoDirectoryTable
      label="集装箱发运目录"
      :rows="vm.filtered"
      :row-key="(r) => r.id"
      :loading="vm.loading"
      :error="vm.listError"
      empty="暂无符合条件的走货单"
      @retry="vm.load"
    >
      <template #head="{ visible }">
        <tr>
          <th v-if="!vm.readOnly">
            <input
              name="shipments-select-all"
              type="checkbox"
              aria-label="选择本页走货单"
              :checked="!!visible.length && visible.every((r) => vm.selKeys.includes(r.id))"
              @change="visible.forEach((r) => check(r.id, ($event.target as HTMLInputElement).checked))"
            />
          </th>
          <th
            v-for="col in [
              '客户',
              '集装箱号',
              '箱数',
              '封号',
              '汇率',
              '截关日期',
              '装柜时间',
              '状态',
              '行数',
              '操作',
            ]"
            :key="col"
          >
            {{ col }}
          </th>
        </tr>
      </template>
      <template #default="{ row }">
        <tr>
          <td v-if="!vm.readOnly">
            <input
              name="shipments-selected"
              type="checkbox"
              :aria-label="'选择 ' + row.container_no"
              :checked="vm.selKeys.includes(row.id)"
              @change="check(row.id, ($event.target as HTMLInputElement).checked)"
            />
          </td>
          <td>{{ row.customer }}</td>
          <td>
            <strong>{{ row.container_no }}</strong>
          </td>
          <td class="ship-numeric">{{ row.container_count }}</td>
          <td>{{ row.bl_no }}</td>
          <td class="ship-numeric">{{ Number(row.rate ?? 0).toFixed(4) }}</td>
          <td>{{ shipmentDateOnly(row.ship_date) }}</td>
          <td>{{ shipmentDateOnly(row.load_date) }}</td>
          <td>
            <IndoBadge :tone="tones[STATUS.indexOf(status(row.status))]">{{ status(row.status).label }}</IndoBadge>
          </td>
          <td class="ship-numeric">{{ row.item_count }}</td>
          <td>
            <div class="sheet-actions">
              <button type="button" class="data-link" @click="vm.openEdit(row)">
                <component :is="vm.readOnly ? Eye : Pencil" :size="13" />
                {{ vm.readOnly ? '查看' : '编辑' }}
              </button>
              <button
                v-if="!vm.readOnly"
                type="button"
                class="ship-delete"
                aria-label="删除走货单"
                @click="remove(row)"
              >
                <Trash2 :size="14" />
              </button>
            </div>
          </td>
        </tr>
      </template>
    </IndoDirectoryTable>
    <IndoDrawer
      :open="!!vm.editing"
      side="right"
      size="wide"
      :fullscreen="vm.drawerFull"
      managed-fullscreen
      :title="
        vm.creating
          ? '新建走货'
          : (vm.readOnly ? '查看' : '编辑') + '走货 #' + vm.editing?.id + ' · ' + (vm.editing?.container_no || '')
      "
      @update:open="!$event && vm.requestCloseEditor()"
    >
      <template #extra>
        <IndoButton size="sm" variant="outline" :disabled="policy.checkDisabled" @click="vm.runValidation">
          <ClipboardCheck :size="14" />
          运行核对
        </IndoButton>
        <IndoButton
          size="sm"
          variant="outline"
          :disabled="policy.exportDisabled"
          :loading="vm.exporting"
          @click="vm.exportShipmentExcel"
        >
          <Download :size="14" />
          导出报关明细
        </IndoButton>
        <IndoButton size="sm" variant="ghost" @click="vm.setDrawerFull(!vm.drawerFull)">
          <component :is="vm.drawerFull ? Minimize2 : Maximize2" :size="14" />
          {{ vm.drawerFull ? '退出全屏' : '全屏' }}
        </IndoButton>
        <IndoButton
          v-if="!vm.readOnly"
          size="sm"
          variant="ghost"
          :disabled="policy.discardDisabled"
          @click="vm.requestDiscardChanges"
        >
          <RotateCcw :size="14" />
          取消修改
        </IndoButton>
        <IndoButton
          v-if="!vm.readOnly"
          size="sm"
          :disabled="policy.saveDisabled"
          :loading="policy.saveBusy"
          @click="vm.save()"
        >
          <Save :size="14" />
          保存
        </IndoButton>
      </template>
      <ShipmentLoadNotice :detail="vm.editorLoadError" :state="vm.editorLoad" @retry="vm.editing && vm.openEdit(vm.editing)" />
      <template v-if="vm.editorLoad === 'ready' && vm.editing">
        <p v-if="vm.sheetEditing" role="status">正在校验数量，请稍候再继续编辑…</p>
        <div class="shipment-editor" :inert="policy.inert">
          <fieldset class="ship-header-fields" :disabled="!policy.canWrite" @input="headerChange">
            <legend>整柜资料</legend>
            <label>
              客户／合同发票主体
              <input name="customer" list="ship-customers" :value="form.values.customer" />
              <datalist id="ship-customers"><option v-for="v in customers" :key="v" :value="v" /></datalist>
            </label>
            <label>
              集装箱号
              <input name="container_no" placeholder="例如 BMOU1234567" :value="form.values.container_no" />
            </label>
            <label>
              箱数
              <input type="number" name="container_count" min="1" :value="form.values.container_count" />
            </label>
            <label>
              封号
              <input name="bl_no" :value="form.values.bl_no" />
            </label>
            <label>
              汇率
              <input name="rate" type="number" min="0" step=".0001" :value="form.values.rate" />
            </label>
            <label>
              状态
              <select name="status" :value="form.values.status">
                <option v-for="st in STATUS" :key="st.value" :value="st.value">{{ st.label }}</option>
              </select>
            </label>
            <label>
              截关日期
              <input name="ship_date" type="date" :value="form.values.ship_date" />
            </label>
            <label>
              装柜时间
              <input name="load_date" type="date" :value="form.values.load_date" />
            </label>
          </fieldset>
          <dl class="ship-totals" aria-label="走货明细七项汇总">
            <div v-for="[key, val, unit] in metrics" :key="key">
              <dt>{{ key }}</dt>
              <dd>
                {{ val }}
                <small>{{ unit }}</small>
              </dd>
            </div>
          </dl>
          <div v-if="!vm.readOnly" class="ship-command">
            <IndoButton size="sm" @click="outbound">
              <PackageOpen :size="15" />
              从出库精确分配
            </IndoButton>
            <IndoButton size="sm" variant="outline" @click="products">
              <Boxes :size="14" />
              按货号选物料
            </IndoButton>
            <IndoButton size="sm" variant="outline" @click="vm.openTools">
              <Wrench :size="14" />
              从工具库选择
            </IndoButton>
            <IndoButton size="sm" variant="outline" @click="openSchedulePicker">
              <CalendarDays :size="14" />
              从排期勾选
            </IndoButton>
            <IndoButton size="sm" variant="soft" @click="vm.addItem">
              <Plus :size="14" />
              加一行
            </IndoButton>
            <ImportTemplateDownload kind="shipments" size="small" />
            <ShipmentImport :existing="vm.items" :materials="vm.matMap" :on-import="vm.runImport" />
            <IndoButton
              size="sm"
              variant="ghost"
              :disabled="vm.cartonSelection.length < 2"
              @click="vm.requestMergeCartons"
            >
              <Combine :size="14" />
              合并箱数
            </IndoButton>
            <IndoButton
              size="sm"
              variant="ghost"
              :disabled="!vm.cartonSelection.length"
              @click="vm.unmergeCartons"
            >
              <Split :size="14" />
              取消合并
            </IndoButton>
          </div>
          <aside class="ship-hints" aria-label="装箱与申报说明">
            <span v-if="vm.showConsolidated">
              同柜相同物料已合并。数量和重量显示汇总，各批次保留原采购单号、日期和出库分配。
            </span>
            <span v-if="vm.consolidatedItems.some((x) => x.packing_source)">
              装箱补量保留原数量、重量和箱数，仅原装箱明细可修改包装资料。
            </span>
            <span
              v-if="vm.items.some((x) => !shipmentUsesDeclarationPrice(x) && (x.purchase_charge_ratio ?? 1) < 1)"
            >
              备品不收费。实际数量和重量含备品，采购金额按正常入库占比计算。
            </span>
            <span v-if="vm.items.some((x) => x.material_snapshot)">
              仅当全部来源均为 Excel 导入行时可编辑中国／印尼 HS。修改仅保存在本票。
            </span>
            <span>申报单位 PCE 为件、SET 为套、KGM 为公斤、TNE 为吨。毛重和净重始终以 kg 显示。</span>
          </aside>
          <ShipmentSheetTable :key="vm.editorSession.current" :workspace="vm" :full="vm.drawerFull" />
        </div>
      </template>
    </IndoDrawer>
    <MergeCartons :workspace="vm" />
    <SchedulePicker :workspace="vm" />
    <OutboundLink :workspace="vm" />
    <OutboundPull :workspace="vm" />
    <ToolPicker :workspace="vm" />
    <ProductPicker :workspace="vm" />
    <ValidationReport :workspace="vm" />
    <OrderPrompts />
  </section>
</template>
