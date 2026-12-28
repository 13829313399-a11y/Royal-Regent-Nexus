import { isShipmentCountUnit } from '../../utils/shipmentDeclaration'
import { Fragment } from 'vue'
import { node, Stack, Action, OrderGrid, NumberField, ChoiceField, EditDialog, InlineNotice } from '../orders/controls'
import ShipmentImportSource from '../../components/ShipmentImportSource.vue'
import ShipmentImages from '../../components/ShipmentImages.vue'
import { shipmentImages } from '../../utils/shipmentImages'
import { SHIPMENT_IMPORT_BATCH_LIMIT } from '../../utils/shipmentImportBatch'
import { FieldDescriptions } from './importDetails'
import { shipmentGrossPerPc, shipmentWeightQuantity, shipmentNetTotalKg } from '../../utils/shipmentWeight'
import { IMPORT_PAGE_SIZE, type useImportReview } from './importReview'
const currencies = ['¥', 'US$', 'HK$', 'IDR'].map((value) => ({ value, label: value }))
export const importTargetLabel = (target: number, linked: boolean) =>
  target === -1
    ? '新增'
    : target === -2
      ? '待核对：重复匹配'
      : `更新已有第 ${target + 1} 行${linked ? '（保留出库）' : ''}`
export function ImportReviewTable({ review }: { review: ReturnType<typeof useImportReview> }) {
  const {
    busy,
    rows,
    setRows,
    selected,
    tooManySelected,
    pendingCount,
    page,
    warnings,
    fileName,
    setLoadImages,
    targetByKey,
    linkedTarget,
    preview,
    displayItem,
    change,
    confirm,
  } = review
  return rows === null
    ? null
    : node(
        EditDialog,
        {
          title: `导入走货资料 — ${fileName}`,
          open: rows !== null,
          width: '95vw',
          loading: busy,
          closable: !busy,
          maskClosable: !busy,
          keyboard: !busy,
          onCancel: () => {
            if (!busy) {
              setRows(null)
              setLoadImages(undefined)
            }
          },
          confirmLoading: busy,
          cancelButtonProps: { disabled: busy },
          onOk: confirm,
          okText: '确认导入（按原表顺序）',
          okButtonProps: { disabled: !selected.length || tooManySelected },
        },
        node(InlineNotice, {
          type: 'info',
          showIcon: true,
          message:
            '支持新版清溪表：按列名识别，不依赖固定位置。主明细所有字段及公式缓存值保存在“原表资料”，合同、发票、汇总等配套表不重复导成物料。按货号、中文名、规格、供应商匹配当前明细；唯一匹配更新有值字段，空白保留原值，无匹配则新增，所选行按原表顺序排列。已关联出库行仅更新装箱和报关资料，原出库关联、数量重量、申报单位及采购来源/单价保持不变。重复匹配请在“导入方式”中指定更新对象，同一现有行只能被更新一次。不改资料库或整柜设置，发票价格按系统规则重算。',
        }),
        warnings.length > 0 && node(InlineNotice, { type: 'warning', message: warnings.join('；') }),
        tooManySelected && node(InlineNotice, {
          type: 'warning',
          message: `已选 ${selected.length} 行，本批最多 ${SHIPMENT_IMPORT_BATCH_LIMIT} 行，请选择预览批次或减少勾选`,
        }),
        preview.error && node(InlineNotice, { type: 'warning', message: preview.error }),
        node(
          Stack,
          { style: { margin: '12px 0' }, wrap: true },
          node('span', null, `识别 ${rows.length} 行，已选 ${selected.length} 行`),
          pendingCount > 0 && node(Action, {
            size: 'small',
            onClick: review.jumpPending,
          }, `定位待核对行（${pendingCount}）`),
          rows.length > SHIPMENT_IMPORT_BATCH_LIMIT && node(ChoiceField, {
            placeholder: '选择预览批次',
            style: { width: 250 },
            value: null,
            options: review.batches.map((keys, index) => ({
              value: index,
              label: `第 ${index + 1} 批 · ${keys.length} 行${keys.length > SHIPMENT_IMPORT_BATCH_LIMIT ? '（共箱组过大，需核对）' : ''}`,
              disabled: keys.length > SHIPMENT_IMPORT_BATCH_LIMIT,
            })),
            onChange: review.selectBatch,
          }),
          node('select', {
            class: 'order-input',
            multiple: true,
            size: 2,
            name: 'shipment-import-sheets',
            style: { minWidth: 220, height: 'auto' },
            'aria-label': '选择工作表',
            onChange: (event: Event) => {
              const sheets = new Set(Array.from((event.target as HTMLSelectElement).selectedOptions, option => option.value))
              setRows(current => current!.map(r => ({ ...r, selected: sheets.has(r.sheet) })))
            },
          }, [...new Set(rows.map(r => r.sheet))].map(sheet =>
            node('option', { value: sheet, selected: selected.some(r => r.sheet === sheet) }, sheet),
          )),
          node(ChoiceField, {
            placeholder: '空白币种统一设置',
            style: { width: 190 },
            value: null,
            options: currencies,
            onChange: (currency) =>
              setRows((current) =>
                current!.map((r) => ({
                  ...r,
                  item: { ...r.item, currency: r.item.currency || currency || undefined },
                })),
              ),
          }),
        ),
        node(OrderGrid, {
          rowKey: 'key',
          dataSource: rows.slice((page - 1) * IMPORT_PAGE_SIZE, page * IMPORT_PAGE_SIZE),
          size: 'small',
          pagination: { current: page, total: rows.length, pageSize: IMPORT_PAGE_SIZE, onChange: review.setPage },
          scroll: { x: 1700, y: 430 },
          rowSelection: {
            selectedRowKeys: selected.map(r => r.key),
            onChange: review.selectRows,
          },
          expandable: {
            expandedRowRender: (r) =>
              node(
                Fragment,
                null,
                node(FieldDescriptions, {
                  size: 'small',
                  column: 3,
                  items: [
                    { key: 'spec', label: '规格', children: displayItem(r).material_snapshot.spec || '—' },
                    { key: 'en', label: '英文名', children: displayItem(r).material_snapshot.name_en || '—' },
                    {
                      key: 'hs',
                      label: 'HS 中 / 印尼',
                      children: `${displayItem(r).material_snapshot.hs_cn || '—'} / ${displayItem(r).material_snapshot.hs_id || '—'}`,
                    },
                    { key: 'qpc', label: '每箱数量', children: displayItem(r).qty_per_carton || '—' },
                    {
                      key: 'box',
                      label: '箱号 / 卡板',
                      children: `${displayItem(r).carton_no || '—'} / ${displayItem(r).pallet || '—'}`,
                    },
                    {
                      key: 'dim',
                      label: '长 / 宽 / 高 cm',
                      children: [
                        displayItem(r).material_snapshot.length,
                        displayItem(r).material_snapshot.width,
                        displayItem(r).material_snapshot.height,
                      ]
                        .map((v) => v ?? '—')
                        .join(' / '),
                    },
                    {
                      key: 'weights',
                      label: '毛重 / 净重 kg',
                      children: [
                        shipmentGrossPerPc(
                          displayItem(r).material_snapshot.weight_per_carton,
                          displayItem(r).weighing_qty,
                        ) * shipmentWeightQuantity(displayItem(r).material_snapshot.name_zh, displayItem(r).qty),
                        shipmentNetTotalKg(displayItem(r), displayItem(r).material_snapshot),
                      ]
                        .map((v) => v.toFixed(2))
                        .join(' / '),
                    },
                    {
                      key: 'department',
                      label: '使用部门',
                      children: displayItem(r).material_snapshot.department || '—',
                    },
                    {
                      key: 'source',
                      label: '完整源字段',
                      children: node(ShipmentImportSource, {
                        source: displayItem(r).material_snapshot.import_source,
                      }),
                    },
                    { key: 'date', label: '采购日期', children: displayItem(r).po_date || '—' },
                    {
                      key: 'contract',
                      label: '合同 / 日期',
                      children: `${displayItem(r).contract_no || '—'} / ${displayItem(r).contract_date || '—'}`,
                    },
                    {
                      key: 'invoice',
                      label: '发票 / 日期',
                      children: `${displayItem(r).invoice_no || '—'} / ${displayItem(r).invoice_date || '—'}`,
                    },
                  ],
                }),
                r.warnings.map((w, i) => node('div', { key: i }, w)),
              ),
          },
          columns: [
            {
              title: '导入方式',
              width: 220,
              render: (_, r) => {
                const target = targetByKey.get(r.key)
                if (target == null) return r.selected ? '请分批导入' : '未勾选'
                const label = importTargetLabel(target, !!linkedTarget(r))
                const candidates = review.candidates(r)
                if (candidates.length <= 1) return label
                return node(Stack, { direction: 'vertical' },
                  node('span', null, label),
                  node(ChoiceField, {
                    placeholder: '选择要更新的现有明细',
                    allowClear: true,
                    style: { width: 200 },
                    value: review.reviewed.get(r.key) ?? null,
                    options: candidates.map(index => {
                      const row = review.matching[index]
                      return {
                        value: index,
                        label: `第 ${index + 1} 行 · ${row.outbound_id ? 'OUT-' + row.outbound_id : '未关联'} · ${row.po_no || '无 PO'} · 数量 ${row.qty ?? '—'} · ${row.cartons ?? 0} 箱 · ${row.carton_no || row.pallet || '无箱号/卡板'}`,
                      }
                    }),
                    onChange: value => review.chooseTarget(r.key, value),
                  }),
                )
              },
            },
            { title: '来源', render: (_, r) => `${r.sheet} 第${r.row}行`, width: 180 },
            {
              title: '图片',
              width: 60,
              render: (_, r) => node(ShipmentImages, { images: shipmentImages(displayItem(r).material_snapshot) }),
            },
            {
              title: '货号 / 物料',
              width: 230,
              render: (_, r) =>
                node(
                  Fragment,
                  null,
                  displayItem(r).material_snapshot.product_code,
                  node('br', null),
                  displayItem(r).material_snapshot.name_zh,
                ),
            },
            {
              title: '供应商 / 报关公司',
              width: 220,
              render: (_, r) =>
                node(
                  Fragment,
                  null,
                  displayItem(r).supplier,
                  node('br', null),
                  displayItem(r).customs_company || '未填',
                ),
            },
            {
              title: '送货数量',
              width: 110,
              render: (_, r) =>
                node(NumberField, {
                  min: 0,
                  readOnly: !!linkedTarget(r),
                  title: linkedTarget(r) ? '保留原出库分配数量' : undefined,
                  value: linkedTarget(r) ? linkedTarget(r)!.qty : displayItem(r).qty,
                  onChange: (v) => change(r.key, { qty: v ?? undefined }),
                  style: { width: '100%' },
                }),
            },
            {
              title: '申报数量 / 单位',
              width: 130,
              render: (_, r) =>
                node(
                  Fragment,
                  null,
                  node(NumberField, {
                    min: 0,
                    readOnly: !!linkedTarget(r) || isShipmentCountUnit(displayItem(r).material_snapshot.unit_kg),
                    title: linkedTarget(r) ? '保留原申报数量及单位' : undefined,
                    value: linkedTarget(r) ? linkedTarget(r)!.kg : displayItem(r).kg,
                    onChange: (v) => change(r.key, { kg: v ?? undefined }),
                    style: { width: '100%' },
                  }),
                  displayItem(r).material_snapshot.unit_kg,
                ),
            },
            {
              title: '箱数',
              width: 90,
              render: (_, r) =>
                node(Fragment, null, displayItem(r).cartons ?? '—', displayItem(r).carton_group ? '（共箱）' : ''),
            },
            {
              title: '采购单价 / 币种',
              width: 140,
              render: (_, r) =>
                node(
                  Fragment,
                  null,
                  (linkedTarget(r) ? linkedTarget(r)!.price : displayItem(r).price) ?? '—',
                  node(ChoiceField, {
                    style: { width: '100%' },
                    disabled: !!linkedTarget(r),
                    value: linkedTarget(r) ? linkedTarget(r)!.currency : displayItem(r).currency,
                    options: currencies,
                    onChange: (currency) => change(r.key, { currency }),
                  }),
                ),
            },
            {
              title: '采购单号',
              width: 150,
              render: (_, r) => (linkedTarget(r) ? linkedTarget(r)!.po_no : displayItem(r).po_no) || '—',
            },
            { title: '核对提示', width: 230, render: (_, r) => r.warnings.join('；') },
          ],
        }),
      )
}
