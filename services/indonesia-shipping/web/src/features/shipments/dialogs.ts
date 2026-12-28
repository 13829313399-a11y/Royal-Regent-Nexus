import { isPaperRope } from '../../utils/shipmentWeight'
import dayjs from 'dayjs'
import { Fragment } from 'vue'
import {
  node,
  Stack,
  OrderGrid,
  Action,
  SearchField,
  NumberField,
  ChoiceField,
  CheckField,
  EditDialog,
  ConfirmAction,
  Text,
  Paragraph,
} from '../orders/controls'
import { type ShipmentContext } from './types'
import { remainingOutboundQuantity } from '../../utils/shipmentOutboundLink'
export function MergeCartons({ workspace }: { workspace: ShipmentContext }) {
  const { mergeOpen, setMergeOpen, sharedCartons, setSharedCartons, mergeCartons } = workspace
  return mergeOpen
    ? node(
        EditDialog,
        {
          open: mergeOpen,
          title: '合并箱数',
          onCancel: () => setMergeOpen(false),
          onOk: mergeCartons,
          okButtonProps: { disabled: !sharedCartons || !Number.isInteger(sharedCartons) || sharedCartons < 1 },
        },
        node(Paragraph, null, '所选明细共用以下箱数，仅计算一次。物料数量、价格、重量等仍各自保留。'),
        node(NumberField, {
          min: 1,
          precision: 0,
          value: sharedCartons,
          onChange: setSharedCartons,
          addonBefore: '合计箱数',
        }),
      )
    : null
}
export function SchedulePicker({ workspace }: { workspace: ShipmentContext }) {
  const {
    schedRows,
    schedPickerOpen,
    setSchedPickerOpen,
    schedPickerFilter,
    setSchedPickerFilter,
    schedPickerSel,
    setSchedPickerSel,
    pullFromSchedule,
  } = workspace
  return schedPickerOpen
    ? node(
        EditDialog,
        {
          open: schedPickerOpen,
          title: `从排期勾选拉物料（共 ${schedRows.length} 行 · 已选 ${schedPickerSel.length}）`,
          width: '80vw',
          onCancel: () => {
            setSchedPickerOpen(false)
            setSchedPickerSel([])
          },
          footer: null,
          destroyOnClose: true,
        },
        node(
          Stack,
          { style: { marginBottom: 8 }, wrap: true },
          node(SearchField, {
            allowClear: true,
            placeholder: '搜索 货号/品名/TOMY PO/第三客户',
            style: { width: 320 },
            onSearch: setSchedPickerFilter,
            onChange: (e) => !e.target.value && setSchedPickerFilter(''),
          }),
          node(
            ConfirmAction,
            {
              title: `按勾选的 ${schedPickerSel.length} 行排期 → 自动拉该货号下所有物料明细`,
              onConfirm: pullFromSchedule,
              disabled: !schedPickerSel.length,
            },
            node(Action, { type: 'primary', disabled: !schedPickerSel.length }, '拉物料到本走货'),
          ),
          node(
            Text,
            { type: 'secondary', style: { fontSize: 12 } },
            '数量 = 排期 qty × 用量；总重 = 数量 × 净重/件；箱数 = ceil(数量 / 件箱)；自动套最近一张 PO 的供应商/单价',
          ),
        ),
        node(OrderGrid, {
          rowKey: (r) => String(r._i),
          size: 'small',
          rowSelection: { selectedRowKeys: schedPickerSel, onChange: (k) => setSchedPickerSel(k) },
          dataSource: schedRows
            .map((r, i) => ({ ...r, _i: i }))
            .filter((r) => {
              if (!schedPickerFilter) return true
              const s = schedPickerFilter.toLowerCase()
              return ((r.code || '') + (r.productName || '') + (r.orderNo || '') + (r.endCustomer || ''))
                .toLowerCase()
                .includes(s)
            }),
          pagination: { pageSize: 30 },
          scroll: { x: 1200, y: 480 },
          columns: [
            { title: '来源', dataIndex: 'source', width: 70 },
            { title: '国家', dataIndex: 'country', width: 80 },
            { title: '货号', dataIndex: 'code', width: 100 },
            { title: '品名', dataIndex: 'productName', width: 200, ellipsis: true },
            { title: 'TOMY PO', dataIndex: 'orderNo', width: 130 },
            { title: 'CUST PO', dataIndex: 'customerPO', width: 130 },
            { title: '数量', dataIndex: 'qty', width: 90, align: 'right' },
            {
              title: '单价USD',
              dataIndex: 'unitPrice',
              width: 90,
              align: 'right',
              render: (v) => (v ? Number(v).toFixed(3) : ''),
            },
            { title: 'PO走货期', dataIndex: 'eta', width: 110 },
          ],
        }),
      )
    : null
}
export function OutboundLink({ workspace }: { workspace: ShipmentContext }) {
  const {
    linkRowKey,
    linkRows,
    linkFilter,
    setLinkFilter,
    linkSelected,
    setLinkSelected,
    linkQuantities,
    setLinkQuantities,
    linkConfirmed,
    setLinkConfirmed,
    linkBusy,
    message,
    matMap,
    items,
    closeOutboundLink,
    confirmOutboundLink,
  } = workspace
  const replacing = items.some(row => row._rowKey === linkRowKey && row.outbound_id)
  return linkRowKey != null
    ? node(
        EditDialog,
        {
          open: linkRowKey != null,
          title: replacing ? '更换当前明细的出库批次（保留装箱资料）' : '给当前明细关联出库（支持同物料多批次）',
          width: '90vw',
          onCancel: closeOutboundLink,
          onOk: confirmOutboundLink,
          okText: replacing ? '确认更换批次' : '确认物料并关联',
          cancelText: '取消',
          okButtonProps: { loading: linkBusy, disabled: !linkSelected.length || !linkConfirmed || linkBusy },
          destroyOnClose: true,
        },
        (() => {
          const row = items.find((r) => r._rowKey === linkRowKey)
          const m = row ? matMap.get(row.material_id!) : undefined
          const knownId = row?.material_snapshot?.id || (!row?.material_snapshot ? row?.material_id : undefined)
          const selectedMaterialId = linkRows.find((source) => source.outbound_id === linkSelected[0])?.material_id
          const allocated = Number(
            linkSelected.reduce((sum, id) => sum + Number(linkQuantities[id] || 0), 0).toFixed(4),
          )
          return node(
            Fragment,
            null,
            node(
              Paragraph,
              null,
              '当前明细：',
              m?.product_code || '未填货号',
              '/',
              m?.name_zh || '未填物料',
              '/',
              m?.spec || '无规格',
              '；送货数量：',
              row?.qty ?? 0,
              row?.purchase_unit || (isPaperRope(m?.name_zh) ? '米' : '个'),
            ),
            node(
              Paragraph,
              { type: 'secondary' },
              '可多选同一物料的出库批次，并填写各批次分配数量。已有数量和重量保持不变；数量为空时按分配合计带入。装箱资料保留，采购单号、单价和备品计费比例按各批次保留，保存后生效。',
            ),
            row?.material_snapshot &&
              node(
                Paragraph,
                { type: 'warning' },
                '这是导入资料：请先确认下方所选物料与当前行一致。确认后绑定真实物料 ID，导入的装箱资料仍保留在本单，不写回物料库。',
              ),
            node(SearchField, {
              allowClear: true,
              disabled: linkBusy,
              value: linkFilter,
              placeholder: '搜索货号 / 名称 / 规格 / PO；可清空搜索查看候选',
              style: { width: 480, maxWidth: '100%', marginBottom: 12 },
              onChange: (e) => setLinkFilter(e.target.value),
            }),
            node(
              Paragraph,
              null,
              '已选',
              linkSelected.length,
              '个批次，分配合计：',
              allocated,
              '；',
              Number(row?.qty) > 0 ? `应分配：${row!.qty}` : '将按分配合计带入送货数量',
            ),
            node(OrderGrid, {
              size: 'small',
              loading: linkBusy,
              rowKey: 'outbound_id',
              scroll: { x: 1250, y: 350 },
              pagination: { pageSize: 10 },
              locale: {
                emptyText: '暂无符合条件的可分配出库。请核对搜索条件，或先在出库页面完成对应物料的出库。',
              },
              dataSource: linkRows.filter(
                (r) =>
                  (!knownId || knownId < 0 || r.material_id === knownId) &&
                  [r.code, r.name_zh, r.spec, r.po_no, String(r.outbound_id)]
                    .join(' ')
                    .toLowerCase()
                    .includes(linkFilter.trim().toLowerCase()),
              ),
              rowSelection: {
                type: 'checkbox',
                selectedRowKeys: linkSelected,
                preserveSelectedRowKeys: true,
                hideSelectAll: true,
                onChange: (keys) => {
                  const ids = keys.map(Number)
                  const currentMaterialId = linkRows.find((source) => source.outbound_id === ids[0])?.material_id
                  if (
                    ids.some(
                      (id) =>
                        linkRows.find((source) => source.outbound_id === id)?.material_id !== currentMaterialId,
                    )
                  ) {
                    message.warning('只能选择同一物料的出库批次')
                    return
                  }
                  const quantities: Record<number, number | null> = {}
                  let used = ids
                    .filter((id) => linkSelected.includes(id))
                    .reduce((sum, id) => sum + Number(linkQuantities[id] || 0), 0)
                  for (const id of ids) {
                    const source = linkRows.find((source) => source.outbound_id === id)!
                    const remaining = remainingOutboundQuantity(items, linkRowKey!, source)
                    const qty = linkSelected.includes(id)
                      ? linkQuantities[id]
                      : Number(row?.qty) > 0
                        ? Math.max(0, Math.min(remaining, Number(row!.qty) - used))
                        : remaining
                    quantities[id] = qty ?? null
                    if (!linkSelected.includes(id)) used += Number(qty || 0)
                  }
                  setLinkSelected(ids)
                  setLinkQuantities(quantities)
                  setLinkConfirmed(false)
                },
                getCheckboxProps: (r) => ({
                  disabled:
                    linkBusy ||
                    !r.material_id ||
                    (selectedMaterialId != null && r.material_id !== selectedMaterialId) ||
                    remainingOutboundQuantity(items, linkRowKey!, r) <= 0,
                }),
              },
              columns: [
                { title: '出库记录', dataIndex: 'outbound_id', render: (v) => `OUT-${v}` },
                { title: '物料 ID', dataIndex: 'material_id' },
                { title: '货号', dataIndex: 'code' },
                { title: '采购物料名称', dataIndex: 'name_zh' },
                { title: '采购规格', dataIndex: 'spec' },
                { title: 'PO', dataIndex: 'po_no' },
                { title: '供应商', dataIndex: 'supplier' },
                { title: '出库日期', dataIndex: 'out_date', render: (v) => v?.slice(0, 10) },
                { title: '本行可分配', render: (_, r) => remainingOutboundQuantity(items, linkRowKey!, r) },
                {
                  title: '本次分配数量',
                  width: 150,
                  render: (_, r) =>
                    node(NumberField, {
                      'aria-label': `OUT-${r.outbound_id} 分配数量`,
                      min: 0,
                      max: remainingOutboundQuantity(items, linkRowKey!, r),
                      precision: 4,
                      value: linkQuantities[r.outbound_id],
                      disabled: linkBusy || !linkSelected.includes(r.outbound_id),
                      onChange: (value) => {
                        setLinkQuantities((current) => ({ ...current, [r.outbound_id]: value }))
                        setLinkConfirmed(false)
                      },
                    }),
                },
                {
                  title: '数量单位',
                  dataIndex: 'purchase_unit',
                  render: (v, r) => v || (isPaperRope(r.name_zh) ? '米' : '个'),
                },
                { title: '采购单价', dataIndex: 'price' },
                { title: '币种', dataIndex: 'currency' },
              ],
            }),
            node(
              Paragraph,
              { type: 'secondary' },
              '可分配量已扣除其他柜及本柜其他明细的占用。各批次均须填写大于 0 的数量，合计须与已有送货数量一致；不同供应商、报关公司或币种请分别关联。',
            ),
            node(
              CheckField,
              {
                checked: linkConfirmed,
                disabled: !linkSelected.length || linkBusy,
                onChange: (e) => setLinkConfirmed(e.target.checked),
              },
              '已核对所选批次的物料、规格、数量单位、分配数量及 PO',
            ),
          )
        })(),
      )
    : null
}
export function OutboundPull({ workspace }: { workspace: ShipmentContext }) {
  const {
    outOpen,
    outFilter,
    setOutFilter,
    setOutSel,
    outLoading,
    outPulling,
    outCandidates,
    selectedOutIds,
    closeOutboundPicker,
    pullFromOutbound,
  } = workspace
  return outOpen
    ? node(
        EditDialog,
        {
          open: outOpen,
          title: `从出库精确分配到本柜（共 ${outLoading ? 0 : outCandidates.length} 笔 · 已选 ${selectedOutIds.length}）`,
          width: '90vw',
          onCancel: closeOutboundPicker,
          footer: null,
          destroyOnClose: true,
        },
        node(
          Stack,
          { style: { marginBottom: 8 }, wrap: true },
          node(SearchField, {
            allowClear: true,
            placeholder: '搜索 货号/物料/PO',
            style: { width: 320 },
            onSearch: setOutFilter,
            onChange: (e) => !e.target.value && setOutFilter(''),
          }),
          node(
            Action,
            {
              type: 'primary',
              loading: outPulling,
              disabled: !selectedOutIds.length || outLoading,
              onClick: pullFromOutbound,
            },
            '拉物料到本走货',
          ),
          node(
            Text,
            { type: 'secondary', style: { fontSize: 12 } },
            '仅显示尚有剩余的出库，已扣除本柜已拉入的数量（含未保存明细）；全部拉入后自动隐藏，部分拉入只带入剩余量。',
          ),
        ),
        node(OrderGrid, {
          rowKey: (r) => String(r.outbound_id),
          size: 'small',
          loading: outLoading || outPulling,
          locale: { emptyText: '暂无剩余可拉入的出库；已全部分配的记录自动隐藏' },
          rowSelection: {
            selectedRowKeys: selectedOutIds,
            onChange: (k) => setOutSel(k),
            getCheckboxProps: () => ({ disabled: outLoading || outPulling }),
          },
          dataSource: outCandidates.filter((r) => {
            if (!outFilter) return true
            const s = outFilter.toLowerCase()
            return ((r.code || '') + (r.name_zh || '') + (r.spec || '') + (r.po_no || ''))
              .toLowerCase()
              .includes(s)
          }),
          pagination: { pageSize: 30 },
          scroll: { x: 1100, y: 480 },
          columns: [
            { title: '出库记录', dataIndex: 'outbound_id', width: 95, render: (v) => `OUT-${v}` },
            { title: '货号', dataIndex: 'code', width: 120 },
            { title: '物料', dataIndex: 'name_zh', width: 220, ellipsis: true },
            {
              title: '规格',
              dataIndex: 'spec',
              width: 160,
              ellipsis: true,
              render: (v) => v || node(Text, { type: 'secondary' }, '—'),
            },
            {
              title: '本次出库',
              dataIndex: 'outbound_qty',
              width: 110,
              align: 'right',
              render: (v) => Number(v ?? 0).toFixed(2),
            },
            {
              title: '本柜已拉入',
              dataIndex: 'allocated_in_editor',
              width: 120,
              align: 'right',
              render: (v) => Number(v ?? 0).toLocaleString('en-US', { maximumFractionDigits: 4 }),
            },
            {
              title: '剩余可拉入',
              dataIndex: 'remaining_qty',
              width: 120,
              align: 'right',
              render: (v) =>
                node(
                  Text,
                  { strong: true, type: 'success' },
                  Number(v ?? 0).toLocaleString('en-US', { maximumFractionDigits: 4 }),
                ),
            },
            { title: 'PO号', dataIndex: 'po_no', width: 180, ellipsis: true },
            {
              title: '出库日期',
              dataIndex: 'out_date',
              width: 120,
              render: (v) => (v ? dayjs(v).format('YYYY-MM-DD') : ''),
            },
          ],
        }),
      )
    : null
}
export function ToolPicker({ workspace }: { workspace: ShipmentContext }) {
  const {
    toolOpen,
    setToolOpen,
    toolLoading,
    toolRows,
    toolQuery,
    setToolQuery,
    toolSel,
    setToolSel,
    items,
    pullTools,
  } = workspace
  return toolOpen
    ? node(
        EditDialog,
        {
          open: toolOpen,
          title: '从工具库选择',
          width: 1000,
          onCancel: () => setToolOpen(false),
          onOk: pullTools,
          okText: '添加到走货明细',
          okButtonProps: { disabled: toolLoading || !toolSel.length },
        },
        node(
          Paragraph,
          { type: 'secondary' },
          '直接带入工具资料、采购单价和币种，不关联采购或出库、不扣库存。请填写本次数量，核实装箱资料和发票单价后导出。',
        ),
        node(SearchField, {
          allowClear: true,
          placeholder: '搜索供应商 / 名称 / 规格 / 关联货号',
          value: toolQuery,
          onChange: (e) => setToolQuery(e.target.value),
          style: { marginBottom: 12 },
        }),
        node(OrderGrid, {
          rowKey: (m) => m.id!,
          loading: toolLoading,
          size: 'small',
          dataSource: toolRows.filter((m) =>
            [m.supplier, m.name_zh, m.spec, m.related_product_code].some((v) =>
              (v || '').toLowerCase().includes(toolQuery.trim().toLowerCase()),
            ),
          ),
          rowSelection: {
            selectedRowKeys: toolSel,
            onChange: setToolSel,
            preserveSelectedRowKeys: true,
            getCheckboxProps: (m) => ({ disabled: items.some((it) => it.material_id === m.id) }),
          },
          pagination: { pageSize: 20 },
          scroll: { x: 900, y: 420 },
          columns: [
            { title: '供应商', dataIndex: 'supplier' },
            { title: '名称', dataIndex: 'name_zh' },
            { title: '类别', dataIndex: 'tool_kind' },
            { title: '规格', dataIndex: 'spec' },
            { title: '关联货号', dataIndex: 'related_product_code' },
            { title: '单位', dataIndex: 'unit_kg' },
            { title: '采购单价', dataIndex: 'purchase_price' },
            { title: '币种', dataIndex: 'purchase_currency' },
          ],
        }),
      )
    : null
}
export function ProductPicker({ workspace }: { workspace: ShipmentContext }) {
  const {
    outLoading,
    manOpen,
    setManOpen,
    manCode,
    manMats,
    manSel,
    setManSel,
    productCodes,
    outByMat,
    loadManMats,
    pullManual,
  } = workspace
  return manOpen
    ? node(
        EditDialog,
        {
          open: manOpen,
          title: `按货号选物料（已选 ${manSel.length}）`,
          width: '70vw',
          onCancel: () => {
            setManOpen(false)
            setManSel([])
          },
          footer: null,
          destroyOnClose: true,
        },
        node(
          Stack,
          { style: { marginBottom: 8 }, wrap: true },
          node('span', null, '货号：'),
          node(ChoiceField, {
            showSearch: true,
            value: manCode || undefined,
            placeholder: '选择或输入货号',
            style: { width: 240 },
            options: productCodes.map((c) => ({ value: c, label: c })),
            onChange: (v) => loadManMats(v),
            filterOption: (input, opt) =>
              (opt?.value?.toString() ?? '').toLowerCase().includes(input.toLowerCase()),
          }),
          node(
            Action,
            { type: 'primary', disabled: !manSel.length || outLoading, loading: outLoading, onClick: pullManual },
            '添加选中物料',
          ),
          node(
            Text,
            { type: 'secondary', style: { fontSize: 12 } },
            '有出库记录的物料自动带入出库量，否则数量=0 待填',
          ),
        ),
        node(OrderGrid, {
          rowKey: (r) => String(r.id),
          size: 'small',
          rowSelection: { selectedRowKeys: manSel, onChange: (k) => setManSel(k) },
          dataSource: manMats,
          pagination: { pageSize: 30 },
          scroll: { x: 800, y: 460 },
          columns: [
            { title: '物料ID', dataIndex: 'id', width: 90, align: 'right' },
            { title: '中文名', dataIndex: 'name_zh', width: 200, ellipsis: true },
            { title: '规格', dataIndex: 'spec', width: 160, ellipsis: true },
            { title: '类别', dataIndex: 'category', width: 110 },
            {
              title: '出库量',
              width: 100,
              align: 'right',
              render: (_v, r) =>
                r.id != null && outByMat.has(r.id)
                  ? Number(outByMat.get(r.id)).toFixed(2)
                  : node('span', { style: { color: '#bbb' } }, '—'),
            },
            { title: '供应商', dataIndex: 'supplier', width: 160, ellipsis: true },
          ],
        }),
      )
    : null
}
export function ValidationReport({ workspace }: { workspace: ShipmentContext }) {
  const { valOpen, setValOpen, valReport } = workspace
  return valOpen
    ? node(
        EditDialog,
        {
          open: valOpen,
          title: '数据核对报告',
          width: 680,
          onCancel: () => setValOpen(false),
          footer: node(Action, { onClick: () => setValOpen(false) }, '关闭'),
        },
        node(
          'div',
          { style: { marginBottom: 10 } },
          '待修正问题：',
          node('b', { style: { color: '#cf1322' } }, valReport.hard.length),
          '警告：',
          node('b', { style: { color: '#b8860b' } }, valReport.warn.length),
          node('span', { style: { marginLeft: 10 } }, '以上问题不阻止导出，正式报关前请核实'),
        ),
        valReport.hard.length > 0 &&
          node(
            'div',
            { style: { marginBottom: 10 } },
            node(
              'div',
              { style: { color: '#cf1322', fontWeight: 600, marginBottom: 4 } },
              '待修正问题（不阻止导出）',
            ),
            node(
              'ul',
              { style: { margin: 0, paddingLeft: 20, color: '#cf1322', maxHeight: 200, overflow: 'auto' } },
              valReport.hard.map((s, i) => node('li', { key: i, style: { fontSize: 13 } }, s)),
            ),
          ),
        valReport.warn.length > 0 &&
          node(
            'div',
            null,
            node('div', { style: { color: '#b8860b', fontWeight: 600, marginBottom: 4 } }, '警告（不阻止导出）'),
            node(
              'ul',
              { style: { margin: 0, paddingLeft: 20, color: '#b8860b', maxHeight: 200, overflow: 'auto' } },
              valReport.warn.map((s, i) => node('li', { key: i, style: { fontSize: 13 } }, s)),
            ),
          ),
      )
    : null
}
