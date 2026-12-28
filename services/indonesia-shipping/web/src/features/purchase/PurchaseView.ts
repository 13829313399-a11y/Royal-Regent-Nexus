import dayjs from 'dayjs'
import { computed, Fragment, ref, onMounted, watch as watchState, type VNodeChild } from 'vue'
import { api, type Dictionaries, type Material } from '../../api/client'
import { useNavigationDraft } from '../../auth/navigationState'
import { getSessionGeneration } from '../../auth/permissions'
import { validateExportSession } from '../../auth/validateExportSession'
import { toast } from '../../components/ui/toast'
import { nexusBase } from '../../deployment'
import {
  type PoEntity,
  poCorrectHsyNumber,
  poDetermineEntity,
  poGenContractNo,
  poLineCurrency,
} from '../../utils/poNumber'
import {
  buildPurchaseContractWorkbook,
  combinePurchaseContracts,
  downloadPurchaseContractWorkbook,
} from '../../utils/purchaseContractWorkbook'
import { type PurchaseCustomerProduct } from '../../utils/purchaseCustomer'
import { purchaseItemCodes, resolvePurchaseCustoms } from '../../utils/purchaseCustoms'
import { autoLinkPurchaseMaterials, planPurchaseNetWeight } from '../../utils/purchaseNetWeight'
import {
  purchaseLineDeliveryDate,
  purchaseLineSourceKey,
  purchaseOrderNumbers,
} from '../../utils/purchaseOrderMerge'
import { receiptEditLimit } from '../../utils/purchaseReceipt'
import { linkPurchaseLine } from '../../utils/purchaseScheduleLink'
import { schedulePurchasePlaced } from '../../utils/scheduleLineStatus'
import { normalizeToolCurrency } from '../../utils/toolPrice'
import { pickScheduleRows, purchaseScheduleMaterialGroups } from '../../utils/purchaseMaterialSelection'
import { ChoiceField, node, orderPrompt, Stack, StatusTag, TextField } from '../orders/controls'
import { useLoadState } from '../orders/loadState'
import { createContract } from './contract'
import { createPurchaseList } from './list'
import { createOrderMerge } from './orderMerge'
import { printContractSheet } from './printContract'
import { FillablePurchaseCell } from './PurchaseDetails'
import {
  applyAutoSpoilage,
  applyMaterialChanges,
  applyQuotePrices,
  foreignPrice,
  isHsyOrder,
  hsyLine,
  ordersForExport,
  purchaseSnapshot,
  materialChanges,
  patchPoItem,
  restoreSavedSpoilage,
  type PoDetail,
  type PoItem,
  type PoSummary,
  type PurchaseItemRow,
  type QuoteRow,
  type SchedRow,
} from './PurchaseDomain'
import { createPurchaseSave } from './purchaseSave'
import { PurchaseState } from './PurchaseState'
import { createReceipts } from './receipts'
import { createSelection } from './selection'
import { createSupplierReply } from './supplierReply'
export function usePurchaseWorkspace() {
  const state = PurchaseState()
  const fetchState = useLoadState()
  let purchaseSession = 0
  let originalPurchase: ReturnType<typeof purchaseSnapshot> | null = null
  const opening = ref(false)
  const saving = ref(false)
  const confirmDiscard = ref(false)
  const hsy = computed(() => isHsyOrder(state.form.getFieldValue('po_no')))
  watchState(hsy, (enabled) => {
    if (enabled)
      state.setItems((current) => {
        const lines = current.map((line) => hsyLine(line, state.form.getFieldValue('po_no')))
        return lines.some((line, i) => line !== current[i]) ? lines : current
      })
  })
  const materialGroupsCache = computed(() => {
    const { materialSelection } = state
    return (
      materialSelection?.schedules &&
      purchaseScheduleMaterialGroups(materialSelection.schedules, materialSelection.mode !== 'separate')
    )
  })
  const filteredCache = computed(() => {
    const { rows, filter, statusFilter, dateRange } = state
    return (() =>
      rows.filter((r) => {
        if (statusFilter && r.status !== statusFilter) return false
        if (dateRange[0] || dateRange[1]) {
          const d = r.order_date ? dayjs(r.order_date) : null
          if (!d) return false
          if (dateRange[0] && d.isBefore(dayjs(dateRange[0]), 'day')) return false
          if (dateRange[1] && d.isAfter(dayjs(dateRange[1]), 'day')) return false
        }
        if (!filter) return true
        const s = filter.toLowerCase()
        return ((r.po_no || '') + (r.supplier || '') + (r.notes || '')).toLowerCase().includes(s)
      }))()
  })
  const filteredItemsCache = computed(() => {
    const { itemRows, filter, statusFilter, dateRange } = state
    return (() =>
      itemRows.filter((r) => {
        if (statusFilter && r.status !== statusFilter) return false
        if (dateRange[0] || dateRange[1]) {
          const d = r.order_date ? dayjs(r.order_date) : null
          if (!d) return false
          if (dateRange[0] && d.isBefore(dayjs(dateRange[0]), 'day')) return false
          if (dateRange[1] && d.isAfter(dayjs(dateRange[1]), 'day')) return false
        }
        if (!filter) return true
        const s = filter.toLowerCase()
        return [
          r.po_no,
          r.supplier,
          r.product_code,
          r.material_name,
          r.spec,
          r.notes,
          r.po_notes,
          r.receipt_summary,
        ]
          .join(' ')
          .toLowerCase()
          .includes(s)
      }))()
  })
  const itemsByPoCache = computed(() => {
    const { itemRows } = state
    return (() => {
      const map = new Map<number, PurchaseItemRow[]>()
      for (const item of itemRows) map.set(item.po_id, [...(map.get(item.po_id) || []), item])
      return map
    })()
  })
  const visiblePurchaseOrdersCache = computed(() => {
    const { rows, filter, statusFilter, dateRange } = state
    const filteredItems = filteredItemsCache.value
    return (() => {
      const matchedPoIds = new Set(filteredItems.map((x) => x.po_id))
      return rows.filter((po) => {
        if (statusFilter && po.status !== statusFilter) return false
        if (dateRange[0] || dateRange[1]) {
          const d = po.order_date ? dayjs(po.order_date) : null
          if (!d) return false
          if (dateRange[0] && d.isBefore(dayjs(dateRange[0]), 'day')) return false
          if (dateRange[1] && d.isAfter(dayjs(dateRange[1]), 'day')) return false
        }
        if (!filter) return true
        const header = `${po.po_no || ''} ${po.supplier || ''} ${po.notes || ''}`.toLowerCase()
        return header.includes(filter.toLowerCase()) || matchedPoIds.has(po.id)
      })
    })()
  })
  const statsByStatusCache = computed(() => {
    const { rows } = state
    return (() => {
      const m = new Map<string, number>()
      for (const r of rows) m.set(r.status || 'draft', (m.get(r.status || 'draft') ?? 0) + 1)
      return m
    })()
  })
  const view = computed(() => {
    const {
      rows,
      itemRows,
      statusFilter,
      dateRange,
      statsOpen,
      loading,
      editing,
      creating,
      items,
      mergeUndo,
      mergeOpen,
      mergeSel,
      applyDeliveryDateAll,
      drawerFull,
      schedRows,
      productCodes,
      purchaseProducts,
      schedPickerOpen,
      lineScheduleLink,
      lineLinkRows,
      lineLinkLoading,
      lineLinkSelection,
      lineLinkSearch,
      lineLinkRevision,
      materialSelection,
      schedPickerFilter,
      schedCustomer,
      pickerSelKeys,
      placedSet,
      manualPlacedSet,
      hidePlaced,
      receiptItem,
      receiptRows,
      receiptLoading,
      editingReceipt,
      receiptEditSaving,
      bulkReceiptPo,
      supplierReplySavingIds,
      bulkReceiptQty,
      bulkReceiptSpareQty,
      bulkReceiptDate,
      bulkReceiptBatch,
      bulkReceiptNotes,
      poSelKeys,
      mergeOrdersOpen,
      mergeTarget,
      mergingOrders,
      exportingContracts,
      setRows,
      setItemRows,
      setFilter,
      setStatusFilter,
      setDateRange,
      setStatsOpen,
      setLoading,
      setEditing,
      setCreating,
      setItems,
      setMergeUndo,
      setMergeOpen,
      setMergeSel,
      setApplyDeliveryDateAll,
      setDrawerFull,
      setSchedRows,
      setProductCodes,
      setPurchaseProducts,
      setSchedPickerOpen,
      setLineScheduleLink,
      setLineLinkRows,
      setLineLinkLoading,
      setLineLinkSelection,
      setLineLinkSearch,
      setLineLinkRevision,
      setMaterialSelection,
      setSchedPickerFilter,
      setSchedCustomer,
      setPickerSelKeys,
      setPlacedSet,
      setManualPlacedSet,
      setHidePlaced,
      setReceiptItem,
      setReceiptRows,
      setReceiptLoading,
      setEditingReceipt,
      setReceiptEditSaving,
      setBulkReceiptPo,
      setSupplierReplySavingIds,
      setBulkReceiptQty,
      setBulkReceiptSpareQty,
      setBulkReceiptDate,
      setBulkReceiptBatch,
      setBulkReceiptNotes,
      setPoSelKeys,
      setMergeOrdersOpen,
      setMergeTarget,
      setMergingOrders,
      setExportingContracts,
      form,
      receiptForm,
      receiptEditForm,
      receiptSession,
      receiptEditOperation,
      supplierReplyPending,
    } = state
    const message = toast
    const deliveryDate = form.getFieldValue('delivery_date')
    const materialGroups = materialGroupsCache.value
    const hsyOrder = hsy.value
    const isSchedulePlaced = (r: SchedRow) => schedulePurchasePlaced(r, placedSet, manualPlacedSet)
    const receiptEditMax = receiptEditLimit(
      Number(receiptItem?.purchase_qty ?? receiptItem?.qty ?? 0),
      Number(receiptItem?.received_qty ?? 0),
      Number(editingReceipt?.qty ?? 0),
    )
    const load = fetchState.wrap(createPurchaseList({ api, setRows, setItemRows, setLoading }))
    async function loadProductCodes() {
      try {
        const { data } = await api.get<PurchaseCustomerProduct[]>('/products', {
          params: { includeInactive: true },
        })
        setProductCodes((data || []).map((p) => p.code || '').filter(Boolean))
        setPurchaseProducts(data || [])
      } catch {}
    }
    const resolveProductCode = (code?: string): string => {
      const c = (code || '').trim()
      if (!c || productCodes.includes(c)) return c
      if (c.includes('/')) return c // 斜杠组合是完整货号，不能降级匹配前缀。
      const noTail = c.replace(/[A-Za-z]+$/, '')
      if (noTail && productCodes.includes(noTail)) return noTail
      const digits = (c.match(/^\d+/) || [])[0]
      if (digits && productCodes.includes(digits)) return digits
      const pre = productCodes.find((k) => k && c.startsWith(k))
      return pre || c
    }
    async function loadLatestSchedule() {
      try {
        const { data } = await api.get<{ raw_rows?: string }>('/schedules/latest')
        const parsed = data.raw_rows ? JSON.parse(data.raw_rows) : []
        setSchedRows(Array.isArray(parsed) ? parsed : [])
      } catch {}
    }
    async function loadPlaced() {
      const set = new Set<string>()
      try {
        const { data } = await api.get<{ tomy_po?: string; product_code?: string }[]>('/purchase/placed-keys')
        for (const x of data) {
          const pos = String(x.tomy_po || '')
            .split(/\s*[;；]\s*/)
            .map((s) => s.trim())
            .filter(Boolean)
          const codes = purchaseItemCodes(x.product_code, productCodes)
          for (const po of pos) for (const c of codes) set.add(`${po}|${c}`)
        }
      } catch {}
      setPlacedSet(set)
      try {
        const { data } = await api.get<string[]>('/schedules/placed-manual')
        setManualPlacedSet(new Set(Array.isArray(data) ? data : []))
      } catch {}
    }
    function pickFromSchedule(r: SchedRow, index: number) {
      const picks = pickScheduleRows(r, index, schedRows, pickerSelKeys)
      setMaterialSelection({ mode: 'append', schedules: picks })
    }
    async function openLineScheduleLink(index: number) {
      const original = items[index]
      if (!original?.product_code?.trim()) {
        message.warning('请先填写该行货号')
        return
      }
      setLineScheduleLink({ index, original })
      setLineLinkSelection(null)
      setLineLinkSearch('')
      setLineLinkRows([])
      setLineLinkRevision('')
      setLineLinkLoading(true)
      try {
        const { data } = await api.get<{
          raw_rows?: string | SchedRow[]
          schedules: { customer: string; week_label?: string }[]
        }>('/schedules/latest')
        const parsed = typeof data.raw_rows === 'string' ? JSON.parse(data.raw_rows) : data.raw_rows
        if (!Array.isArray(parsed)) throw new Error('排期数据格式无效')
        setLineLinkRows(parsed)
        setLineLinkRevision(data.schedules.map((s) => `${s.customer} ${s.week_label || ''}`).join(' / '))
      } catch {
        message.error('排期加载失败，请关闭后重试')
      } finally {
        setLineLinkLoading(false)
      }
    }
    function applyLineScheduleLink() {
      if (!lineScheduleLink || lineLinkSelection == null) return
      const { index, original } = lineScheduleLink
      if (items[index] !== original) {
        message.warning('明细已变化，请重新打开关联排期')
        return
      }
      try {
        const linked = linkPurchaseLine(
          original,
          lineLinkRows[lineLinkSelection],
          lineLinkRows,
          items,
          String(form.getFieldValue('po_no') || ''),
          purchaseProducts,
          resolveProductCode,
        )
        setItems((current) => current.map((item, i) => (i === index ? linked : item)))
        setMergeUndo(null)
        setLineScheduleLink(null)
        message.success('已关联排期并带入走货期，数量和单价未改变；请保存采购单')
      } catch (error) {
        message.warning((error as Error).message)
      }
    }
    function selectedSchedRows(): SchedRow[] {
      return pickerSelKeys.map((k) => schedRows[Number(k)]).filter(Boolean)
    }
    function mergeIntoCurrentPo() {
      const picks = selectedSchedRows()
      if (!picks.length) {
        message.warning('请先勾选排期行')
        return
      }
      setMaterialSelection({ mode: 'append', schedules: picks })
    }
    function askPurchaseEntity(hsyCount = 0, contractNo?: string): Promise<PoEntity | null> {
      let entity: PoEntity | undefined
      return new Promise((resolve) => {
        orderPrompt.confirm({
          title: contractNo
            ? `采购单 ${contractNo} 无法识别买方，请确认本次合同主体`
            : hsyCount ? `已自动分出 ${hsyCount} 条华胜益物料，请选择其余物料的下单主体` : '选择下单主体',
          content: node(ChoiceField, {
            'aria-label': '下单主体',
            placeholder: '请选择实业、全球或华胜益',
            style: { width: '100%' },
            options: [
              { value: 'HD_INDUSTRY', label: '实业（美元）' },
              { value: 'HD_GLOBAL', label: '全球（美元）' },
              { value: 'HSY', label: '华胜益（人民币）' },
            ],
            onChange: (value: PoEntity) => {
              entity = value
            },
          }),
          okText: contractNo ? '确认主体' : '下一步',
          cancelText: contractNo ? '取消' : '返回选料',
          onOk: () => {
            if (!entity) {
              message.warning('请选择下单主体')
              return Promise.reject(new Error('请选择下单主体'))
            }
            resolve(entity)
          },
          onCancel: () => resolve(null),
        })
      })
    }
    function askWcode(): string | null {
      const last = (localStorage.getItem(`${nexusBase() || 'standalone'}:po_wcode`) || '').toUpperCase()
      const w = window.prompt(
        '本批 PO 的下单车间代号（用于编号，如 HS=兴信 / HD=华登 / HB=华登B / HK=华康）：',
        last,
      )
      if (w === null) return null
      const v = w.trim().toUpperCase()
      if (!v) {
        message.warning('车间代号不能为空')
        return null
      }
      localStorage.setItem(`${nexusBase() || 'standalone'}:po_wcode`, v)
      return v
    }
    function confirmBatchOrder(
      suppliers: string[],
      orderCount: number,
      materialCount: number,
      hsyCount: number,
    ): Promise<string | null> {
      let wcode = (localStorage.getItem(`${nexusBase() || 'standalone'}:po_wcode`) || '').toUpperCase()
      return new Promise((resolve) => {
        orderPrompt.confirm({
          title: `确认批量下单：${orderCount} 张草稿采购单`,
          content: node(
            Stack,
            { direction: 'vertical', style: { width: '100%' } },
            node(
              'div',
              null,
              '已选',
              materialCount,
              ' 条物料，',
              suppliers.length,
              ' 家供应商：',
              suppliers.join('、'),
              '。未勾选的物料不会下单。',
            ),
            node('div', null, '不同客户、采购来源和供应商会分别生成采购单，编号沿用现有主体流水。'),
            hsyCount > 0 && node('div', null, `其中 ${hsyCount} 条物料使用华胜益采购单（人民币）。`),
            hsyCount < materialCount &&
              node('div', null, '下单车间代号（HS=兴信 / HD=华登 / HB=华登B / HK=华康）'),
            hsyCount < materialCount &&
              node(TextField, {
                'aria-label': '批量下单车间代号',
                defaultValue: wcode,
                onChange: (e) => {
                  wcode = e.target.value
                },
              }),
          ),
          okText: '确认生成',
          cancelText: '返回勾选',
          onOk: () => {
            if (hsyCount === materialCount) {
              resolve('')
              return
            }
            const value = wcode.trim().toUpperCase()
            if (!value) {
              message.warning('车间代号不能为空')
              return Promise.reject(new Error('车间代号不能为空'))
            }
            localStorage.setItem(`${nexusBase() || 'standalone'}:po_wcode`, value)
            resolve(value)
          },
          onCancel: () => resolve(null),
        })
      })
    }
    function createSeparatePos() {
      const picks = selectedSchedRows()
      if (!picks.length) {
        message.warning('请先勾选排期行')
        return
      }
      setMaterialSelection({ mode: 'separate', schedules: picks })
    }
    function closePurchase() {
      if (saving.value) return
      purchaseSession++
      originalPurchase = null
      confirmDiscard.value = false
      opening.value = false
      setEditing(null)
      setCreating(false)
      setDrawerFull(false)
    }
    function requestClosePurchase() {
      if (saving.value || confirmDiscard.value) return
      const saved = originalPurchase
      if (saved) {
        const current = purchaseSnapshot(form.getFieldsValue(), state.items)
        if (
          state.applyDeliveryDateAll ||
          current.lines !== saved.lines ||
          current.header.some((v, i) => v !== saved.header[i])
        ) {
          confirmDiscard.value = true
          orderPrompt.confirm({
            title: '采购单尚未保存',
            content: '关闭将丢失本次未保存的更改，确定放弃吗？',
            okText: '放弃更改',
            cancelText: '继续编辑',
            onOk: closePurchase,
            onCancel: () => {
              confirmDiscard.value = false
            },
          })
          return
        }
      }
      closePurchase()
    }
    async function savePurchase() {
      if (saving.value || opening.value || confirmDiscard.value) return
      saving.value = true
      try {
        const saved = await save()
        if (saved) {
          form.setFieldsValue({ po_no: saved.header.po_no })
          originalPurchase = purchaseSnapshot(saved.header, saved.lines)
        }
      } finally {
        saving.value = false
      }
    }
    function openCreate() {
      if (saving.value || confirmDiscard.value) return
      purchaseSession++
      opening.value = false
      setApplyDeliveryDateAll(false)
      setCreating(true)
      setEditing({ id: 0, status: 'draft' })
      setItems([])
      setMergeUndo(null)
      form.resetFields()
      form.setFieldsValue({ status: 'draft', order_date: dayjs().format('YYYY-MM-DD') })
      originalPurchase = purchaseSnapshot(form.getFieldsValue(), [])
    }
    function promptMaterialSync(poItems: PoItem[], materials: Map<number, Material>) {
      const changes = materialChanges(poItems, materials)
      if (!changes.length) {
        message.info('已与货号库一致，没有需要同步的资料')
        return
      }
      const affected = new Set(changes.map((change) => change.index)).size
      orderPrompt.confirm({
        title: `货号库有更新：${affected} 行、${changes.length} 项差异`,
        width: 760,
        okText: '同步这些资料',
        cancelText: '保持采购单原值',
        content: node(
          Fragment,
          null,
          node(
            'p',
            null,
            '只同步名称、类别、规格、走货单位及单件净重；用量、订单量、单价、金额、损耗与入库记录均保持原值。确认后仍需点击“保存”才会写入采购单。',
          ),
          node(
            'div',
            { style: { maxHeight: 320, overflow: 'auto' } },
            changes.map((change, i) =>
              node(
                'div',
                { key: i, style: { padding: '4px 0', borderBottom: '1px solid #eee' } },
                '第 ',
                change.index + 1,
                ' 行 ·',
                change.label,
                '：',
                change.before == null || change.before === '' ? '空' : String(change.before),
                ' →',
                change.after === '' ? '空' : String(change.after),
              ),
            ),
          ),
        ),
        onOk: () => {
          setItems((current) => applyMaterialChanges(current, changes))
          message.success('已在当前采购单中更新资料，请点击保存以生效')
        },
      })
    }
    async function checkMaterialSync() {
      try {
        const materials = await loadPurchaseMaterials(items)
        if (!materials.size && items.some((item) => item.material_id != null)) {
          message.warning('未找到关联的货号库物料，请核对货号及物料关联')
          return
        }
        promptMaterialSync(items, materials)
      } catch (e: any) {
        message.error('检查货号库失败：' + (e?.message ?? e))
      }
    }
    async function correctHsyNumber() {
      if (!editing?.id || creating) return
      const id = editing.id
      const session = purchaseSession
      const readPlan = async () => {
        const [{ data: detail }, { data: all }, { data: dictionaries }] = await Promise.all([
          api.get<PoDetail>(`/purchase/${id}`),
          api.get<PoSummary[]>('/purchase'),
          api.get<Dictionaries>('/dictionaries'),
        ])
        const savedItems = detail.items || []
        const linked = await loadPurchaseMaterials(savedItems)
        const fallbackCodes = [
          ...new Set(
            savedItems.flatMap((item) =>
              item.material_id == null ||
              !linked.has(Number(item.material_id)) ||
              purchaseItemCodes(
                item.product_code,
                [...linked.values()].map((m) => m.product_code),
              ).length > 1
                ? [item.product_code?.trim() || '', ...purchaseItemCodes(item.product_code, productCodes)].filter(
                    Boolean,
                  )
                : [],
            ),
          ),
        ]
        const fallbackMaterials = (
          await Promise.all(
            fallbackCodes.map((code) =>
              api.get<Material[]>('/materials', { params: { code } }).then((r) => r.data),
            ),
          )
        ).flat()
        const materials = [...new Map([...linked.values(), ...fallbackMaterials].map((m) => [m.id, m])).values()]
        const evidence = resolvePurchaseCustoms(
          savedItems,
          detail.supplier || '',
          materials,
          dictionaries.suppliers || [],
        )
        const oldNo = detail.po_no || ''
        const newNo = isHsyOrder(oldNo)
          ? oldNo.trim()
          : poCorrectHsyNumber(
              oldNo,
              evidence.map((row) => row.company),
              purchaseOrderNumbers(all),
            )
        const confirmedPrices = savedItems
          .filter(foreignPrice)
          .map(({ id, price, currency }) => ({ id, price, currency }))
        return {
          oldNo,
          newNo,
          evidence,
          confirmedPrices,
          needsCurrency: savedItems.some((it) => it.currency !== '¥'),
        }
      }
      try {
        const plan = await readPlan()
        if (purchaseSession !== session) return
        if (plan.oldNo === plan.newNo && !plan.needsCurrency) {
          message.info('当前已是华胜益编号，无需修改')
          return
        }
        orderPrompt.confirm({
          title: '修正华胜益编号及人民币币种',
          okText: plan.confirmedPrices.length ? '确认原单价为人民币并修正' : '确认修正',
          cancelText: '取消',
          content: node(
            Fragment,
            null,
            node(
              'p',
              null,
              plan.oldNo === plan.newNo ? `保留编号 ${plan.oldNo}` : `${plan.oldNo} → ${plan.newNo}`,
            ),
            node(
              'div',
              { style: { maxHeight: 180, overflow: 'auto' } },
              plan.evidence.map((row, i) => node('p', { key: i }, row.source, '：', row.company)),
            ),
            node(
              'p',
              null,
              '将已保存明细的币种统一为人民币。仅更新编号和币种，保留单价数值及入库记录。其他未保存编辑不会写入。',
            ),
            plan.confirmedPrices.length > 0 &&
              node(
                'p',
                { role: 'alert', style: { color: '#c75b13' } },
                '原单价标为外币，系统不会换算汇率。仅在确认下列数值实际为人民币时继续。',
                plan.confirmedPrices.map((x) => `明细 ${x.id}（${x.currency} ${x.price}）`).join('、'),
              ),
          ),
          onOk: async () => {
            try {
              const latest = await readPlan()
              if (purchaseSession !== session) return
              if (
                latest.oldNo !== plan.oldNo ||
                latest.newNo !== plan.newNo ||
                JSON.stringify(latest.confirmedPrices) !== JSON.stringify(plan.confirmedPrices) ||
                JSON.stringify(latest.evidence) !== JSON.stringify(plan.evidence)
              ) {
                throw new Error('订单、报关资料或可用编号已变化，请取消后重新检查')
              }
              await api.patch(`/purchase/${id}`, {
                po_no: plan.newNo,
                expected_po_no: plan.oldNo,
                confirmed_hsy_prices: plan.confirmedPrices,
              })
              if (purchaseSession !== session) {
                load()
                return
              }
              form.setFieldsValue({ po_no: plan.newNo })
              setMergeUndo(null)
              setItems((current) =>
                current.map((line) =>
                  plan.confirmedPrices.some(
                    (x) => x.id === line.id && x.price === line.price && x.currency === line.currency,
                  )
                    ? { ...line, currency: '¥' }
                    : hsyLine(line),
                ),
              )
              // 单独更正已保存的编号时，其他未保存的编辑仍需提醒。
              if (originalPurchase) {
                originalPurchase.header[0] = plan.newNo
                originalPurchase.lines = JSON.stringify(
                  (JSON.parse(originalPurchase.lines) as PoItem[]).map((line) => ({
                    ...line,
                    currency: '¥',
                  })),
                )
              }
              setEditing((current) => (current?.id === id ? { ...current, po_no: plan.newNo } : current))
              message.success(`已同步华胜益编号及人民币币种：${plan.newNo}`)
              load()
            } catch (e: any) {
              message.error(e?.message || '编号修改失败')
              throw e
            }
          },
        })
      } catch (e: any) {
        message.error(e?.message || '无法检查采购单编号')
      }
    }
    async function openEdit(p: PoSummary) {
      if (saving.value || confirmDiscard.value) return
      const session = ++purchaseSession
      opening.value = true
      originalPurchase = null
      setApplyDeliveryDateAll(false)
      setCreating(false)
      setEditing(p)
      form.resetFields()
      setItems([])
      setMergeUndo(null)
      try {
        const { data } = await api.get<PoDetail>(`/purchase/${p.id}`)
        if (session !== purchaseSession) return
        setEditing(data)
        form.setFieldsValue({
          po_no: data.po_no,
          supplier: data.supplier,
          status: data.status,
          order_date: data.order_date ? dayjs(data.order_date).format('YYYY-MM-DD') : '',
          delivery_date: data.delivery_date ? dayjs(data.delivery_date).format('YYYY-MM-DD') : '',
          notes: data.notes,
        })
        let rawItems = Array.isArray(data.items) ? data.items : []
        // 货号库无法读取时仍可打开采购单，保留已经保存的订单原值。
        let materials = new Map<number, Material>()
        try {
          const candidates = await loadPurchaseMaterialCandidates(rawItems)
          if (session !== purchaseSession) return
          const associated = autoLinkPurchaseMaterials(
            rawItems,
            candidates.materials,
            data.supplier || '',
            candidates.profiles,
          )
          rawItems = associated.items
          materials = new Map(candidates.materials.map((m) => [Number(m.id), m]))
          if (associated.linked) message.info(`已自动补齐 ${associated.linked} 行物料关联，请保存采购单`)
          if (associated.issues.length) message.warning('部分物料暂未关联，可点击“回填净重”查看逐行原因')
        } catch {
          if (session !== purchaseSession) return
          message.warning('货号库暂时无法读取，保留采购单原值；请稍后重试关联')
        }
        const openedItems = rawItems.map((it) => {
          const mat = it.material_id == null ? undefined : materials.get(Number(it.material_id))
          const wasLegacyUnitLayout = !it.ship_unit && !!mat?.unit_kg && it.purchase_unit === mat.unit_kg
          const schedule = schedRows.find(
            (s) =>
              purchaseItemCodes(it.product_code, productCodes).includes(String(s.code || '')) &&
              (!it.tomy_po ||
                String(it.tomy_po)
                  .split(/\s*[;，]\s*/)
                  .includes(String(s.orderNo || ''))),
          )
          return restoreSavedSpoilage(
            {
              ...it,
              purchase_unit: wasLegacyUnitLayout ? '个' : it.purchase_unit || '个',
              ship_unit: it.ship_unit || 'PCE',
              net_per_pc: Number(it.net_per_pc) || 0,
              eta: it.eta || schedule?.eta || '',
            },
            (data.status || 'draft') === 'draft',
          )
        })
        originalPurchase = purchaseSnapshot(form.getFieldsValue(), openedItems)
        const lines = isHsyOrder(data.po_no) ? openedItems.map((line) => hsyLine(line, data.po_no)) : openedItems
        setItems(lines)
        if (lines.some((line, i) => line !== openedItems[i]))
          message.info('已将华胜益明细调整为人民币，请核对报价后保存')
        if (
          openedItems.some(
            (item, index) =>
              item.purchase_qty !== rawItems[index].purchase_qty && rawItems[index].purchase_qty != null,
          )
        )
          message.info('未入库草稿的采购量已四舍五入为整数，请核对金额后保存')
        if (materials.size && materialChanges(openedItems, materials).length) promptMaterialSync(lines, materials)
      } catch (e: any) {
        if (session !== purchaseSession) return
        closePurchase()
        message.error('加载详情失败: ' + (e?.message ?? e))
      } finally {
        if (session === purchaseSession) opening.value = false
      }
    }
    const selectedOrders = rows.filter((po) => poSelKeys.includes(po.id))
    async function delSelected() {
      if (!poSelKeys.length) return
      setLoading(true)
      const fails: string[] = []
      let ok = 0
      for (const k of poSelKeys) {
        try {
          await api.delete(`/purchase/${k}`)
          ok++
        } catch (e: any) {
          fails.push(`#${k}: ${e?.response?.data?.error ?? e?.message ?? '失败'}`)
        }
      }
      setLoading(false)
      setPoSelKeys([])
      if (fails.length)
        orderPrompt.warning({ title: `成功 ${ok} 条，失败 ${fails.length} 条`, content: fails.join('\n') })
      else message.success(`已删除 ${ok} 条`)
      load()
    }
    async function wipeAll() {
      setLoading(true)
      let ok = 0,
        fail = 0
      for (const r of rows) {
        try {
          await api.delete(`/purchase/${r.id}`)
          ok++
        } catch {
          fail++
        }
      }
      setLoading(false)
      message.success(`已清空 ${ok} 张 PO${fail ? ` · 失败 ${fail}` : ''}`)
      load()
    }
    async function renumberAll() {
      const wcode = askWcode()
      if (wcode === null) return
      setLoading(true)
      try {
        // 拉每张 PO 的详情拿到 customs_company（从 po_items[0] 反查物料）
        const dets = await Promise.all(
          rows.map((p) =>
            api
              .get<PoDetail>(`/purchase/${p.id}`)
              .then((r) => r.data)
              .catch(() => null),
          ),
        )
        // 按现有 supplier 分批；customs_company 取第一行物料的 customs（需要查物料）
        // 简化：直接用 supplier，customs_company 留空（除非该 PO notes 含华胜益等）
        const existingNos: string[] = rows.flatMap((po) => po.merged_po_numbers || [])
        let renamed = 0,
          failed = 0
        for (let i = 0; i < rows.length; i++) {
          const po = rows[i]
          const det = dets[i]
          if (!det) {
            failed++
            continue
          }
          // 推断 customs_company
          let customs = ''
          const firstItem = det.items?.[0]
          if (firstItem?.material_id && firstItem?.product_code) {
            try {
              const { data } = await api.get<any[]>('/materials', {
                params: { code: firstItem.product_code },
              })
              const m = (data || []).find((x) => x.id === firstItem.material_id)
              if (m?.customs_company) customs = m.customs_company
            } catch {}
          }
          const entity = poDetermineEntity(po.supplier, customs, undefined)
          const newNo = poGenContractNo(existingNos, entity, wcode)
          existingNos.push(newNo)
          if (newNo === po.po_no && !(isHsyOrder(newNo) && det.items?.some((line) => line.currency !== '¥')))
            continue
          try {
            await api.patch(`/purchase/${po.id}`, { po_no: newNo, expected_po_no: det.po_no })
            renamed++
          } catch {
            failed++
          }
        }
        message.success(`已重编号 ${renamed} 张${failed ? ` · 失败 ${failed}` : ''}`)
        load()
      } finally {
        setLoading(false)
      }
    }
    async function loadExportOrders(orders: PoSummary[]) {
      const details: PoDetail[] = []
      // 限制并发数。Promise.all 按输入顺序返回，不因响应先后打乱单号。
      for (let i = 0; i < orders.length; i += 6) {
        const batch = orders.slice(i, i + 6)
        const loaded = await Promise.all(
          batch.map((order) =>
            api
              .get<PoDetail>(`/purchase/${order.id}`)
              .then((r) => r.data)
              .catch(() => null),
          ),
        )
        for (const [index, data] of loaded.entries()) {
          const order = batch[index]
          if (!data || data.id !== order.id || data.po_no !== order.po_no || !Array.isArray(data.items)) {
            message.error(`采购单 ${order.po_no || order.id} 无法读取或单号已变化，未生成文件，请刷新重试`)
            return null
          }
          details.push(data)
        }
      }
      return details
    }
    async function exportFiltered() {
      const exportGeneration = getSessionGeneration()
      if (!filtered.length) {
        message.warning('当前没有可导出的 PO')
        return
      }
      const XLSX = await import('xlsx')
      const details = await loadExportOrders(ordersForExport(filtered))
      if (!details) return
      const flat: any[] = []
      for (const po of details) {
        const items = po.items ?? []
        if (!items.length) {
          flat.push({
            PO号: po.po_no,
            供应商: po.supplier,
            状态: po.status,
            下单日期: po.order_date,
            备注: po.notes,
          })
          continue
        }
        for (const it of items) {
          flat.push({
            PO号: po.po_no,
            来源采购单: it.source_po_no || '',
            原下单日期: it.source_order_date?.slice(0, 10) || '',
            交货日期: purchaseLineDeliveryDate(it, po.delivery_date),
            供应商: po.supplier,
            状态: po.status,
            下单日期: po.order_date,
            货号: it.product_code,
            物料ID: it.material_id,
            数量: it.qty,
            单价: it.price,
            币种: it.currency,
            小计: (it.qty ?? 0) * (it.price ?? 0),
            PO备注: po.notes,
            行备注: it.notes,
          })
        }
      }
      const ws = XLSX.utils.json_to_sheet(flat)
      const wb = XLSX.utils.book_new()
      XLSX.utils.book_append_sheet(wb, ws, '采购订单')
      if (!(await validateExportSession(exportGeneration))) return
      XLSX.writeFile(wb, `采购订单_${dayjs().format('YYYY-MM-DD')}.xlsx`)
      message.success(`已导出 ${filtered.length} 张 PO · ${flat.length} 行明细`)
    }
    async function exportSingle() {
      const exportGeneration = getSessionGeneration()
      if (!editing?.id) {
        message.warning('请先打开 / 保存一张 PO')
        return
      }
      try {
        const XLSX = await import('xlsx-js-style')
        const contract = await buildContractSheet()
        if (!contract) return
        const { ws, poNo, supplier } = contract
        const wb = XLSX.utils.book_new()
        XLSX.utils.book_append_sheet(wb, ws, '购销合同')
        const blob = await buildPurchaseContractWorkbook(wb)
        if (!(await validateExportSession(exportGeneration))) return
        downloadPurchaseContractWorkbook(blob, `${poNo}_${supplier}_购销合同.xlsx`)
        message.success('已导出购销合同')
      } catch (error) {
        message.error(error instanceof Error ? error.message : '导出失败，请确认订单及物料数据可读取后重试')
      }
    }
    async function exportContractsByEntity() {
      const exportGeneration = getSessionGeneration()
      if (!filtered.length) {
        message.warning('当前筛选没有可导出的采购订单')
        return
      }
      setExportingContracts(true)
      try {
        const contracts = []
        const details = await loadExportOrders(ordersForExport(filtered))
        if (!details) return
        for (const data of details) {
          const contract = await buildContractSheet(data)
          if (!contract) return
          contracts.push(contract)
        }
        const wb = combinePurchaseContracts(contracts)
        const blob = await buildPurchaseContractWorkbook(wb)
        if (!(await validateExportSession(exportGeneration))) return
        downloadPurchaseContractWorkbook(blob, `采购合同_按主体_${dayjs().format('YYYY-MM-DD')}.xlsx`)
        message.success(`已导出 ${contracts.length} 张订单，分为 ${wb.SheetNames.length} 个采购主体工作表`)
      } catch (error) {
        message.error(`合并导出失败，未生成文件：${error instanceof Error ? error.message : '请重试'}`)
      } finally {
        setExportingContracts(false)
      }
    }
    function patchItem(i: number, k: keyof PoItem, v: any) {
      setItems((its) => its.map((it, idx) => (idx === i ? patchPoItem(it, k, v) : it)))
    }
    function fillItemDown(sourceIndex: number, targetIndex: number, field: keyof PoItem) {
      if (
        !Number.isInteger(sourceIndex) ||
        sourceIndex < 0 ||
        targetIndex <= sourceIndex ||
        targetIndex >= items.length
      ) {
        message.warning('请把复制点向下拖动到目标行')
        return
      }
      setItems((current) => {
        const value = current[sourceIndex]?.[field]
        return current.map((item, index) => {
          if (index <= sourceIndex || index > targetIndex || (field === 'ship_unit' && item.material_id))
            return item
          return patchPoItem(item, field, value)
        })
      })
      message.success(`已向下复制 ${targetIndex - sourceIndex} 行`)
    }
    function fillable(i: number, field: keyof PoItem, control: VNodeChild) {
      return node(
        FillablePurchaseCell,
        {
          rowIndex: i,
          field: field,
          onFill: fillItemDown,
          onFillToEnd: (sourceIndex: number, sourceField: keyof PoItem) =>
            fillItemDown(sourceIndex, items.length - 1, sourceField),
        },
        control,
      )
    }
    function addItem() {
      const poNo = String(form.getFieldValue('po_no') || '')
      const cur = poLineCurrency(poNo)
      setItems((its) => [
        ...its,
        {
          product_code: '',
          qty: 0,
          price: 0,
          currency: cur,
          usage_qty: 1,
          ordered_qty: 0,
          material_qty: 0,
          spoilage_qty: 0,
          purchase_qty: 0,
          purchase_unit: '个',
          ship_unit: 'PCE',
          net_per_pc: 0,
          eta: '',
        },
      ])
    }
    function delItem(i: number) {
      setItems((its) => its.filter((_, idx) => idx !== i))
    }
    function mergeSameName() {
      if (items.length < 2) {
        message.warning('需要至少 2 行才能合并')
        return
      }
      setMergeSel(items.map((_, i) => i)) // 默认全选
      setMergeOpen(true)
    }
    function doMergeSelected() {
      const sel = new Set(mergeSel.map(Number))
      if (sel.size < 2) {
        message.warning('至少勾选 2 行')
        return
      }
      if (hsyOrder && items.some((line, i) => sel.has(i) && foreignPrice(line))) {
        message.warning('勾选的明细含未核对的外币单价，请先套用人民币报价或修正币种')
        return
      }
      const splitSet = (s: string | undefined, sep: RegExp) =>
        new Set(
          String(s || '')
            .split(sep)
            .map((x) => x.trim())
            .filter(Boolean),
        )
      const groups = new Map<string, PoItem[]>()
      const order: string[] = []
      items.forEach((it, idx) => {
        if (!sel.has(idx)) return
        const k =
          (it.material_name || '').trim() + '||' + (it.spec || '').trim() + '||' + purchaseLineSourceKey(it)
        if (!groups.has(k)) {
          groups.set(k, [])
          order.push(k)
        }
        groups.get(k)!.push(it)
      })
      const mergedByKey = new Map<string, PoItem>()
      for (const k of order) {
        const rows = groups.get(k)!
        if (rows.length < 2) continue
        const base: PoItem = { ...rows[0] }
        let qq = 0,
          oq = 0,
          mq = 0,
          sp = 0,
          pq = 0
        const codes = new Set<string>(),
          tps = new Set<string>()
        for (const it of rows) {
          qq += it.qty || 0
          oq += it.ordered_qty || 0
          mq += it.material_qty || 0
          sp += it.spoilage_qty || 0
          pq += it.purchase_qty || 0
          purchaseItemCodes(it.product_code, productCodes).forEach((x) => codes.add(x))
          splitSet(it.tomy_po, /\s*[;；]\s*/).forEach((x) => tps.add(x))
        }
        base.qty = qq
        base.ordered_qty = oq
        base.material_qty = mq
        base.spoilage_qty = sp
        base.purchase_qty = pq
        base.product_code = [...codes].join(' / ')
        base.tomy_po = [...tps].join('; ')
        mergedByKey.set(k, applyAutoSpoilage(base))
      }
      if (!mergedByKey.size) {
        message.warning('勾选的行里没有 (物料名+规格) 相同的，无可合并')
        return
      }
      setMergeUndo(items) // 快照供"取消合并"
      const newItems: PoItem[] = []
      const inserted = new Set<string>()
      items.forEach((it, idx) => {
        if (!sel.has(idx)) {
          newItems.push(it)
          return
        }
        const k =
          (it.material_name || '').trim() + '||' + (it.spec || '').trim() + '||' + purchaseLineSourceKey(it)
        if (mergedByKey.has(k)) {
          if (!inserted.has(k)) {
            newItems.push(mergedByKey.get(k)!)
            inserted.add(k)
          }
        } else newItems.push(it)
      })
      setItems(newItems)
      setMergeOpen(false)
      message.success('已合并勾选的同名行')
    }
    function undoMerge() {
      if (!mergeUndo) return
      setItems(mergeUndo)
      setMergeUndo(null)
      message.success('已还原合并前的明细')
    }
    // 套用报价：先匹配供应商、完整物料名和规格，再按「具体货号 → 共用 → 空白旧报价」
    // 确定货号组，按采购数量选择阶梯价。
    async function applyQuotes() {
      const session = purchaseSession
      const poNo = form.getFieldValue('po_no')
      const supplier = (form.getFieldValue('supplier') as string) ?? ''
      if (!supplier) {
        message.warning('请先填供应商')
        return
      }
      try {
        const { data: quotes } = await api.get<QuoteRow[]>('/quotes/blob')
        if (purchaseSession !== session) return
        if (
          poNo !== form.getFieldValue('po_no') ||
          supplier !== form.getFieldValue('supplier') ||
          items !== state.items ||
          saving.value
        ) {
          message.warning('采购单已变化，请重新套用报价')
          return
        }
        const hsy = isHsyOrder(poNo)
        const candidates = (Array.isArray(quotes) ? quotes : []).filter(
          (q) => !hsy || normalizeToolCurrency(q.currency || '¥') === 'CNY',
        )
        const source = hsy ? items.map((line) => ({ ...line, currency: '¥' })) : items
        const priced = applyQuotePrices(source, candidates, supplier, true, productCodes)
        if (hsy)
          priced.items = priced.items.map((line, i) =>
            line === source[i] ? hsyLine(items[i], poNo) : { ...line, currency: '¥' },
          )
        setItems(priced.items)
        message.success(`已套用报价：${priced.hit}/${items.length} 行`)
      } catch {
        /* 拦截器已提示 */
      }
    }
    async function backfillNetWeight() {
      if (!items.length) {
        message.info('请先添加采购明细')
        return
      }
      const snapshot = items
      const supplier = String(form.getFieldValue('supplier') || '')
      try {
        const candidates = await loadPurchaseMaterialCandidates(snapshot)
        const plan = planPurchaseNetWeight(snapshot, candidates.materials, supplier, candidates.profiles)
        const ready = plan.filter((row) => row.ready)
        const content = node(
          Fragment,
          null,
          node(
            'p',
            null,
            '仅回填当前采购单的物料关联、单件净重（kg/件）及走货单位，不修改货号库、数量或单价；确认后仍需保存采购单。',
          ),
          node(
            'div',
            { style: { maxHeight: 360, overflow: 'auto' } },
            plan.map((row) =>
              node(
                'div',
                { key: row.index, style: { padding: 8, borderBottom: '1px solid #eee' } },
                node(
                  'b',
                  null,
                  '第',
                  row.index + 1,
                  ' 行 ·',
                  row.original.product_code,
                  ' ·',
                  row.original.material_name || '未命名物料',
                ),
                node(
                  'div',
                  null,
                  row.ready
                    ? node(
                        Fragment,
                        null,
                        node(StatusTag, { color: 'green' }, '可回填'),
                        row.matchedBy,
                        '；单件净重',
                        row.original.net_per_pc || 0,
                        ' →',
                        row.next.net_per_pc,
                        ' kg/件；走货单位',
                        row.next.ship_unit,
                      )
                    : node(
                        Fragment,
                        null,
                        node(StatusTag, { color: 'orange' }, '未回填'),
                        row.reason,
                        '（本行保持原值）',
                      ),
                ),
              ),
            ),
          ),
        )
        if (!ready.length) {
          orderPrompt.warning({ title: '没有可回填的净重，请核对以下明细', width: 800, content })
          return
        }
        orderPrompt.confirm({
          title: `净重回填核对：可回填 ${ready.length}/${snapshot.length} 行`,
          width: 800,
          okText: `回填 ${ready.length} 行`,
          cancelText: '取消',
          content,
          onOk: () => {
            setItems((current) =>
              current.map((item, index) => {
                const row = plan[index]
                return row?.ready && item === row.original ? row.next : item
              }),
            )
            setMergeUndo(null)
            message.info('已应用回填；核对期间发生变化的行保持原值，请检查后保存采购单')
          },
        })
      } catch (error: any) {
        message.error('净重资料加载失败，未回填，请重试：' + (error?.message || error))
      }
    }
    const filtered = filteredCache.value
    const filteredItems = filteredItemsCache.value
    const itemsByPo = itemsByPoCache.value
    const visiblePurchaseOrders = visiblePurchaseOrdersCache.value
    const statsByStatus = statsByStatusCache.value
    const totalItems = (() => items.reduce((s, it) => s + (it.qty ?? 0) * (it.price ?? 0), 0))()
    async function printContract() {
      const generation = getSessionGeneration()
      try {
        const contract = await buildContractSheet()
        if (!contract) return
        await printContractSheet(contract.ws, () => validateExportSession(generation))
      } catch (error) {
        message.error(error instanceof Error ? error.message : '打印采购合同失败')
      }
    }
    const { loadPurchaseMaterials, loadPurchaseMaterialCandidates, save } = createPurchaseSave({
      message,
      editing,
      setEditing,
      creating,
      setCreating,
      items,
      setItems,
      form,
      applyDeliveryDateAll,
      setApplyDeliveryDateAll,
      productCodes,
      load,
      api,
    })
    const { changeWholeDeliveryDate, openOrderMerge, mergeOrders } = createOrderMerge({
      message,
      setItems,
      setApplyDeliveryDateAll,
      load,
      setPoSelKeys,
      setMergeOrdersOpen,
      mergeTarget,
      setMergeTarget,
      mergingOrders,
      setMergingOrders,
      selectedOrders,
      api,
    })
    const { setSupplierReply } = createSupplierReply({
      message,
      supplierReplyPending,
      setSupplierReplySavingIds,
      load,
      api,
    })
    const {
      closeReceipt,
      openReceipt,
      saveReceipt,
      editReceipt,
      saveReceiptEdit,
      deleteReceipt,
      openBulkReceipt,
      saveBulkReceipt,
    } = createReceipts({
      message,
      itemRows,
      receiptItem,
      setReceiptItem,
      receiptRows,
      setReceiptRows,
      setReceiptLoading,
      receiptForm,
      editingReceipt,
      setEditingReceipt,
      setReceiptEditSaving,
      receiptEditForm,
      receiptSession,
      receiptEditOperation,
      bulkReceiptPo,
      setBulkReceiptPo,
      bulkReceiptQty,
      setBulkReceiptQty,
      bulkReceiptSpareQty,
      setBulkReceiptSpareQty,
      bulkReceiptDate,
      setBulkReceiptDate,
      bulkReceiptBatch,
      setBulkReceiptBatch,
      bulkReceiptNotes,
      setBulkReceiptNotes,
      load,
      itemsByPo,
      api,
    })
    const { confirmMaterials, generateBySupplier } = createSelection({
      message,
      rows,
      creating,
      items,
      setItems,
      setMergeUndo,
      form,
      materialGroups,
      askWcode,
      askPurchaseEntity,
      requestClosePurchase,
      schedRows,
      productCodes,
      purchaseProducts,
      setSchedPickerOpen,
      materialSelection,
      setPickerSelKeys,
      load,
      resolveProductCode,
      confirmBatchOrder,
      api,
    })
    const { buildContractSheet } = createContract({
      editing,
      items,
      form,
      askContractEntity: (poNo) => askPurchaseEntity(0, poNo),
      resolveProductCode,
      loadPurchaseMaterials,
      api,
    })
    return {
      readError: fetchState.error.value,
      retry: () => load().catch(() => undefined),
      visiblePurchaseOrders,
      filteredItems,
      setFilter,
      statusFilter,
      setStatusFilter,
      rows,
      statsByStatus,
      dateRange,
      setDateRange,
      setStatsOpen,
      exportFiltered,
      exportingContracts,
      exportContractsByEntity,
      poSelKeys,
      openOrderMerge,
      delSelected,
      renumberAll,
      wipeAll,
      openCreate,
      load,
      loading,
      setPoSelKeys,
      itemsByPo,
      supplierReplySavingIds,
      setSupplierReply,
      openReceipt,
      openEdit,
      openBulkReceipt,
      mergeOrdersOpen,
      mergingOrders,
      mergeOrders,
      setMergeOrdersOpen,
      mergeTarget,
      setMergeTarget,
      selectedOrders,
      editing,
      drawerFull,
      creating,
      setEditing,
      setCreating,
      setDrawerFull,
      setSchedPickerOpen,
      setMaterialSelection,
      checkMaterialSync,
      correctHsyNumber,
      mergeSameName,
      undoMerge,
      mergeUndo,
      applyQuotes,
      backfillNetWeight,
      exportSingle,
      printContract,
      save: savePurchase,
      requestClosePurchase,
      saving: saving.value,
      opening: opening.value,
      hsyOrder,
      form,
      changeWholeDeliveryDate,
      deliveryDate,
      items,
      totalItems,
      addItem,
      fillable,
      patchItem,
      openLineScheduleLink,
      delItem,
      materialSelection,
      productCodes,
      materialGroups,
      resolveProductCode,
      confirmMaterials,
      generateBySupplier,
      bulkReceiptPo,
      setBulkReceiptPo,
      saveBulkReceipt,
      bulkReceiptDate,
      setBulkReceiptDate,
      bulkReceiptBatch,
      setBulkReceiptBatch,
      bulkReceiptNotes,
      setBulkReceiptNotes,
      setBulkReceiptQty,
      setBulkReceiptSpareQty,
      bulkReceiptQty,
      bulkReceiptSpareQty,
      receiptItem,
      closeReceipt,
      saveReceipt,
      receiptForm,
      receiptLoading,
      receiptRows,
      editReceipt,
      deleteReceipt,
      editingReceipt,
      receiptEditSaving,
      setEditingReceipt,
      saveReceiptEdit,
      receiptEditMax,
      receiptEditForm,
      schedPickerOpen,
      pickerSelKeys,
      setPickerSelKeys,
      schedCustomer,
      schedRows,
      setSchedCustomer,
      setSchedPickerFilter,
      hidePlaced,
      setHidePlaced,
      selectedSchedRows,
      mergeIntoCurrentPo,
      createSeparatePos,
      isSchedulePlaced,
      schedPickerFilter,
      pickFromSchedule,
      lineScheduleLink,
      lineLinkLoading,
      setLineScheduleLink,
      applyLineScheduleLink,
      lineLinkSelection,
      lineLinkRevision,
      lineLinkSearch,
      setLineLinkSearch,
      setLineLinkSelection,
      lineLinkRows,
      statsOpen,
      filtered,
      mergeOpen,
      setMergeOpen,
      doMergeSelected,
      mergeSel,
      setMergeSel,
      loadProductCodes,
      loadLatestSchedule,
      loadPlaced,
    }
  })
  onMounted(() => {
    void view.value.retry()
    void view.value.loadLatestSchedule()
    void view.value.loadProductCodes()
  })
  watchState(
    () => state.productCodes,
    () => {
      void view.value.loadPlaced()
    },
    { immediate: true },
  )
  useNavigationDraft(
    () => {
      const { editing, creating, receiptItem, editingReceipt, bulkReceiptPo } = view.value
      return (
        editing !== null || creating || receiptItem !== null || editingReceipt !== null || bulkReceiptPo !== null
      )
    },
    () => {
      const { receiptEditSaving, supplierReplySavingIds } = view.value
      return saving.value || receiptEditSaving || supplierReplySavingIds.size > 0
    },
  )
  return view
}
export type PurchaseWorkspace = ReturnType<typeof usePurchaseWorkspace>['value']
