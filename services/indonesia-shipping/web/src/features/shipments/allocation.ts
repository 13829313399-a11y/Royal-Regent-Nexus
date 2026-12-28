import { type Material } from '../../api/client'
import { toolShipmentFields } from '../../utils/toolShipment'
import { createCartonGroupId } from '../../utils/cartonGroupId'
import { unlinkShipmentOutbound } from '../../utils/shipmentOutboundLink'
import { orderOutboundByShipmentImport } from '../../utils/shipmentOutboundOrder'
import { linkShipmentOutboundBatches, replaceShipmentOutboundBatches } from '../../utils/shipmentOutboundBatchLink'
import { planOutboundPull } from '../../utils/shipmentOutboundRemaining'
import { type ShipmentItem, type OutByMat, type ShipmentContext } from './types'
export async function pullFromSchedule(ctx: ShipmentContext) {
  const {
    schedRows,
    setSchedPickerOpen,
    schedPickerSel,
    setSchedPickerSel,
    message,
    items,
    buildMatToPo,
    makeItem,
    loadMatsByCodes,
    appendItems,
    applyPartition,
  } = ctx

  if (!schedPickerSel.length) {
    message.warning('请先勾选排期行')
    return
  }
  const picked = schedPickerSel.map((k) => schedRows[Number(k)]).filter(Boolean)
  if (!picked.length) return
  const matToPo = await buildMatToPo()
  const matsByCode = await loadMatsByCodes(picked.map((p) => p.code))
  const newItems: ShipmentItem[] = []
  for (const sched of picked) {
    const mats = matsByCode.get(sched.code ?? '') ?? []
    for (const m of mats) {
      const usage = Number(m.usage_qty ?? 1) || 1
      const qty = (Number(sched.qty) || 0) * usage
      newItems.push(
        makeItem(m, qty, { poInfo: m.id ? matToPo.get(m.id) : undefined, productUse: sched.productName ?? '' }),
      )
    }
  }
  appendItems(newItems)
  applyPartition([...items, ...newItems])
  setSchedPickerOpen(false)
  setSchedPickerSel([])
  message.success(`已从 ${picked.length} 条排期拉出 ${newItems.length} 条物料明细`)
}

export async function loadOutbound(ctx: ShipmentContext, shipmentId?: number) {
  const { setOutRows, setOutLoading, outRequest, api } = ctx

  const request = ++outRequest.current
  setOutLoading(true)
  setOutRows([])
  try {
    const { data } = await api.get<OutByMat[]>('/outbound/allocatable', {
      params: shipmentId ? { shipment_id: shipmentId } : {},
    })
    if (request === outRequest.current) setOutRows(Array.isArray(data) ? data : [])
  } catch {
    if (request === outRequest.current) setOutRows([])
  } finally {
    if (request === outRequest.current) setOutLoading(false)
  }
}

export function closeOutboundLink(ctx: ShipmentContext) {
  const {
    setLinkRowKey,
    setLinkRows,
    setLinkSelected,
    setLinkQuantities,
    setLinkConfirmed,
    setLinkBusy,
    linkRequest,
  } = ctx

  linkRequest.current++
  setLinkRowKey(null)
  setLinkRows([])
  setLinkSelected([])
  setLinkQuantities({})
  setLinkConfirmed(false)
  setLinkBusy(false)
}

function canChangeLink(ctx: ShipmentContext) {
  return !ctx.readOnly && !ctx.saving && !ctx.sheetEditing && !ctx.sheetWritePending.current && ctx.editorLoadState.current === 'ready'
}

export function requestCancelOutboundLink(ctx: ShipmentContext, row: ShipmentItem) {
  if (!canChangeLink(ctx) || !row.outbound_id) return
  const revision = { ...ctx.sheetRevision.current }
  ctx.prompt.confirm({
    title: `解除 OUT-${row.outbound_id} / ${row.po_no || '未填 PO'} 关联？`,
    content: '保留本笔数量、重量和装箱资料。清除 OUT/PO、采购单价及计费基准，采购金额归零，保存走货单后释放占用。',
    okText: '解除关联',
    cancelText: '继续保留',
    onOk: () => {
      if (!canChangeLink(ctx)) return
      const current = ctx.sheetRevision.current
      if (current.session !== revision.session || current.rawItems !== revision.rawItems || current.matMap !== revision.matMap) {
        ctx.message.error('明细已变化，请重新核对后取消关联')
        return
      }
      try {
        ctx.setItems(unlinkShipmentOutbound(ctx.items, row._rowKey!))
        ctx.setEditorDirty(true)
        ctx.message.success('已解除本笔 OUT/PO 关联，明细和装箱资料保留。请保存走货单后释放占用')
      } catch (error) {
        ctx.message.error(error instanceof Error ? error.message : '取消关联失败')
      }
    },
  })
}

export async function openOutboundLink(ctx: ShipmentContext, row: ShipmentItem) {
  if (!canChangeLink(ctx)) return
  const {
    editing,
    setLinkRowKey,
    setLinkRows,
    setLinkFilter,
    setLinkSelected,
    setLinkQuantities,
    setLinkConfirmed,
    setLinkBusy,
    linkRequest,
    api,
    matMap,
  } = ctx

  const request = ++linkRequest.current
  setLinkRowKey(row._rowKey!)
  setLinkRows([])
  setLinkSelected([])
  setLinkQuantities({})
  setLinkConfirmed(false)
  setLinkBusy(true)
  const material = matMap.get(row.material_id!)
  setLinkFilter(
    row.material_snapshot && !row.material_snapshot.id ? material?.product_code || material?.name_zh || '' : '',
  )
  try {
    const { data } = await api.get<OutByMat[]>('/outbound/allocatable', {
      params: editing?.id ? { shipment_id: editing.id } : {},
    })
    if (request === linkRequest.current) {
      const rows = Array.isArray(data) ? data : []
      setLinkRows(rows)
      if (row.outbound_id && rows.some(source => source.outbound_id === row.outbound_id)) {
        setLinkSelected([row.outbound_id])
        setLinkQuantities({ [row.outbound_id]: row.qty ?? null })
      }
    }
  } catch {
    /* API interceptor reports failure; stale candidates have been cleared. */
  } finally {
    if (request === linkRequest.current) setLinkBusy(false)
  }
}

export async function confirmOutboundLink(ctx: ShipmentContext) {
  const {
    editing,
    setEditorDirty,
    linkRowKey,
    linkRows,
    setLinkRows,
    linkSelected,
    linkQuantities,
    linkConfirmed,
    setLinkConfirmed,
    linkBusy,
    setLinkBusy,
    setMatMap,
    linkRequest,
    sheetRevision,
    message,
    api,
    setItems,
    applyPartition,
    closeOutboundLink,
  } = ctx

  if (!canChangeLink(ctx) || linkRowKey == null || !linkSelected.length || !linkConfirmed || linkBusy) return
  const request = linkRequest.current
  const revision = { ...sheetRevision.current }
  setLinkBusy(true)
  try {
    // Re-read balance at confirmation; the server checks again under lock on Save.
    const { data } = await api.get<OutByMat[]>('/outbound/allocatable', {
      params: editing?.id ? { shipment_id: editing.id } : {},
    })
    const sources = linkSelected.map((id) => {
      const source = data.find((r) => r.outbound_id === id)
      if (!source?.material_id) throw new Error(`OUT-${id} 已不可分配或缺少物料，请重新选择`)
      return source
    })
    if (new Set(sources.map((source) => source.material_id)).size !== 1)
      throw new Error('只能关联同一物料 ID 的多个出库批次')
    const { data: materials } = await api.get<Material[]>('/materials/by-ids', {
      params: { ids: String(sources[0].material_id) },
    })
    const material = materials.find((m) => m.id === sources[0].material_id)
    if (!material) throw new Error('出库对应物料不存在，请刷新重试')
    if (request !== linkRequest.current) return
    if (
      revision.session !== sheetRevision.current.session ||
      revision.rawItems !== sheetRevision.current.rawItems ||
      revision.matMap !== sheetRevision.current.matMap
    )
      throw new Error('明细已变化，请重新核对后关联')
    if (
      sources.some((source) => {
        const previous = linkRows.find((r) => r.outbound_id === source.outbound_id)
        return (
          !previous ||
          [
            'material_id',
            'po_no',
            'po_date',
            'supplier',
            'price',
            'currency',
            'purchase_unit',
            'purchase_charge_ratio',
            'purchase_basis_id',
            'purchase_charge_limit',
            'customs_company',
            'code',
            'name_zh',
            'spec',
          ].some((key) => previous[key as keyof OutByMat] !== source[key as keyof OutByMat])
        )
      })
    ) {
      setLinkRows(data)
      setLinkConfirmed(false)
      throw new Error('出库资料已更新，请核对后重新确认')
    }
    setLinkRows(data)
    const original = revision.rawItems.find((r) => r._rowKey === linkRowKey)
    if (!original || !canChangeLink(ctx)) throw new Error('明细已变化，请重新核对后关联')
    const next = (original.outbound_id ? replaceShipmentOutboundBatches : linkShipmentOutboundBatches)(
      revision.rawItems,
      linkRowKey,
      sources.map((source) => ({ source, qty: linkQuantities[source.outbound_id] ?? 0 })),
      material,
      revision.matMap,
      createCartonGroupId(),
    )
    setItems(next)
    setMatMap((current) => {
      const map = new Map(current)
      if (original.material_snapshot) map.delete(original.material_id!)
      else if (!map.has(material.id!)) map.set(material.id!, material)
      return map
    })
    setEditorDirty(true)
    applyPartition(next)
    closeOutboundLink()
    message.success(`已${original.outbound_id ? '更换' : '关联'} ${sources.length} 笔出库，装箱资料已保留，请保存走货单`)
  } catch (error: any) {
    if (request === linkRequest.current) message.error(error?.message || '关联失败，请重试')
  } finally {
    if (request === linkRequest.current) setLinkBusy(false)
  }
}

export async function loadProductCodes(ctx: ShipmentContext) {
  const { setProductCodes, api } = ctx

  try {
    const { data } = await api.get<{ code: string }[]>('/products')
    setProductCodes((data || []).map((p) => p.code).filter(Boolean))
  } catch {}
}

export function closeOutboundPicker(ctx: ShipmentContext) {
  const { setOutOpen, setOutSel, setOutLoading, setOutPulling, outRequest, outPullPending } = ctx

  outRequest.current++
  outPullPending.current = null
  setOutPulling(false)
  setOutOpen(false)
  setOutSel([])
  setOutLoading(false)
}

export async function pullFromOutbound(ctx: ShipmentContext) {
  const {
    editing,
    setOutRows,
    setOutOpen,
    setOutSel,
    outLoading,
    setOutPulling,
    outRequest,
    outPullPending,
    sheetRevision,
    message,
    api,
    items,
    selectedOutIds,
    buildMatToPo,
    makeItem,
    appendItems,
    applyPartition,
  } = ctx

  if (outPullPending.current != null || outLoading) return
  const selected = selectedOutIds.map(Number)
  if (!selected.length) {
    message.warning('请先勾选出库物料')
    return
  }
  const original = { ...sheetRevision.current }
  const request = ++outRequest.current
  const unchanged = () =>
    request === outRequest.current &&
    original.session === sheetRevision.current.session &&
    original.rawItems === sheetRevision.current.rawItems &&
    original.matMap === sheetRevision.current.matMap
  outPullPending.current = request
  setOutPulling(true)
  try {
    const { data } = await api.get<OutByMat[]>('/outbound/allocatable', {
      params: editing?.id ? { shipment_id: editing.id } : {},
    })
    if (!unchanged()) return
    const sources = orderOutboundByShipmentImport(Array.isArray(data) ? data : [], original.rawItems, original.matMap)
    setOutRows(sources)
    const picked = planOutboundPull(sources, original.rawItems, selected)
    const [matToPo, materialResponse] = await Promise.all([
      picked.some((row) => !row.po_no) ? buildMatToPo() : Promise.resolve(new Map()),
      api.get<any[]>('/materials/by-ids', {
        params: { ids: [...new Set(picked.map((row) => row.material_id))].join(',') },
      }),
    ])
    if (!unchanged()) return
    const newItems = picked.map((o) => {
      const m = materialResponse.data.find((x) => String(x.id) === String(o.material_id))
      if (!m) throw new Error(`OUT-${o.outbound_id} 的物料资料不可用，请刷新后重试`)
      const poInfo = {
        po: { po_no: o.po_no, order_date: o.po_date, supplier: o.supplier },
        it: {
          price: o.price,
          currency: o.currency,
          purchase_unit: o.purchase_unit,
          purchase_charge_ratio: o.purchase_charge_ratio,
          purchase_basis_id: o.purchase_basis_id,
          purchase_charge_limit: o.purchase_charge_limit,
        },
      }
      return makeItem(m, o.remaining_qty, {
        poInfo: o.po_no ? poInfo : m.id ? matToPo.get(m.id) : undefined,
        poNo: o.po_no || undefined,
        outboundId: o.outbound_id,
      })
    })
    appendItems(newItems)
    applyPartition([...items, ...newItems])
    setOutOpen(false)
    setOutSel([])
    message.success(`已从出库拉出 ${newItems.length} 条物料明细`)
  } catch (error: any) {
    message.error(error?.response?.data?.error || error?.message || '拉入失败，请重试')
  } finally {
    if (outPullPending.current === request) {
      outPullPending.current = null
      setOutPulling(false)
    }
  }
}

export async function loadManMats(ctx: ShipmentContext, code: string) {
  const { setManCode, setManMats, setManSel, api } = ctx

  setManCode(code)
  setManSel([])
  if (!code) {
    setManMats([])
    return
  }
  try {
    const { data } = await api.get<any[]>('/materials', { params: { code } })
    setManMats(Array.isArray(data) ? data.filter((m) => m.active !== false) : [])
  } catch {
    setManMats([])
  }
}

export async function pullManual(ctx: ShipmentContext) {
  const {
    outLoading,
    setManOpen,
    manMats,
    manSel,
    setManSel,
    message,
    items,
    outByMat,
    buildMatToPo,
    makeItem,
    appendItems,
    applyPartition,
  } = ctx

  if (outLoading) {
    message.info('正在读取出库量，请稍候再添加')
    return
  }
  const picked = manSel.map((k) => manMats.find((m) => String(m.id) === String(k))).filter(Boolean)
  if (!picked.length) {
    message.warning('请先勾选物料')
    return
  }
  const matToPo = await buildMatToPo()
  const newItems = picked.map((m: any) =>
    makeItem(m, m.id != null ? (outByMat.get(m.id) ?? 0) : 0, { poInfo: m.id ? matToPo.get(m.id) : undefined }),
  )
  appendItems(newItems)
  applyPartition([...items, ...newItems])
  setManOpen(false)
  setManSel([])
  message.success(`已添加 ${newItems.length} 条物料明细`)
}

export async function openTools(ctx: ShipmentContext) {
  const { setToolOpen, setToolLoading, setToolRows, setToolQuery, setToolSel, api } = ctx

  setToolOpen(true)
  setToolSel([])
  setToolQuery('')
  setToolRows([])
  setToolLoading(true)
  try {
    const { data } = await api.get<Material[]>('/materials/tools')
    setToolRows((data || []).filter((m) => m.active !== false && m.id != null))
  } finally {
    setToolLoading(false)
  }
}

export function pullTools(ctx: ShipmentContext) {
  const { setToolOpen, toolRows, toolSel, setToolSel, message, items, makeItem, appendItems } = ctx

  const picked = toolRows.filter((m) => toolSel.includes(m.id!) && !items.some((it) => it.material_id === m.id))
  if (!picked.length) {
    message.warning('请勾选尚未添加的工具')
    return
  }
  if (picked.some((m) => m.purchase_price != null && !m.purchase_currency)) {
    message.warning('所选工具有采购单价但缺少币种，请先在工具库补充')
    return
  }
  const newItems = picked.map((m) => ({ ...makeItem(m, 0), ...toolShipmentFields(m) }))
  appendItems(newItems)
  setToolOpen(false)
  setToolSel([])
  message.success(`已添加 ${newItems.length} 条工具，请填写本次送货数量和装箱资料`)
}
