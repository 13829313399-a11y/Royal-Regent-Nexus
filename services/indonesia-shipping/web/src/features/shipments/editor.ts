import { loadShipmentDetail, loadShipmentMaterials } from '../../utils/shipmentDetailLoad'
import { shipmentLoadError, type ShipmentLoadStage } from '../../utils/shipmentLoadError'
import dayjs from 'dayjs'
import { type Material } from '../../api/client'
import { shipmentDeclarationSaveError } from '../../utils/shipmentDeclarationSaveValidation'
import { type ShipmentDetail, type ShipmentSummary, type ShipmentContext } from './types'
export function openCreate(ctx: ShipmentContext) {
  if (ctx.readOnly) return
  const {
    setEditing,
    setCreating,
    setEditorLoad,
    setEditorDirty,
    setMatMap,
    setDirtyMatIds,
    editorLoadState,
    editorSession,
    form,
    resetSheetUndo,
    setItems,
  } = ctx

  const session = ++editorSession.current
  ctx.setEditorLoadError('')
  editorLoadState.current = 'ready'
  setEditorLoad('ready')
  setCreating(true)
  setEditing({ id: 0, status: 'draft', rate: 0.93, container_count: 1 })
  resetSheetUndo()
  setItems([], false)
  setMatMap(new Map())
  setDirtyMatIds(new Set())
  setEditorDirty(false)
  form.resetFields()
  if (editorSession.current === session)
    form.setFieldsValue({
      status: 'draft',
      rate: 0.93,
      container_count: 1,
      ship_date: dayjs().format('YYYY-MM-DD'),
    })
}

export async function openEdit(ctx: ShipmentContext, s: ShipmentSummary) {
  const {
    setEditing,
    setCreating,
    setEditorLoad,
    setEditorDirty,
    setMatMap,
    setDirtyMatIds,
    editorLoadState,
    editorSession,
    form,
    message,
    api,
    resetSheetUndo,
    setItems,
  } = ctx

  const session = ++editorSession.current
  ctx.setEditorLoadError('')
  editorLoadState.current = 'loading'
  setEditorLoad('loading')
  setCreating(false)
  setEditing(s)
  resetSheetUndo()
  form.resetFields()
  setItems([], false)
  setMatMap(new Map())
  setDirtyMatIds(new Set())
  setEditorDirty(false)
  const current = () => editorSession.current === session
  let stage: ShipmentLoadStage = 'detail'
  try {
    const data = await loadShipmentDetail<ShipmentDetail>(
      params => api.get(`/shipments/${s.id}`, { params }), s.id, current,
    )
    if (!data || !current()) return
    if (!Array.isArray(data.items)) throw new Error('走货详情响应不完整，请重试')
    stage = 'parse'
    const its = data.items.map((item) => ({
      ...item,
      material_snapshot:
        typeof item.material_snapshot === 'string' ? JSON.parse(item.material_snapshot) : item.material_snapshot,
    }))
    const ids = [
      ...new Set(
        its
          .filter((item) => !item.material_snapshot)
          .map((item) => item.material_id)
          .filter((id): id is number => id != null && id > 0),
      ),
    ]
    stage = 'metadata'
    const materials = await loadShipmentMaterials<Material>(ids,
      batch => api.get('/materials/by-ids', { params: { ids: batch.join(',') } }), current)
    if (!materials || !current()) return
    stage = 'parse'
    // Publish the detail and metadata together: no half-loaded editable table.
    setMatMap(new Map(materials.map((material) => [material.id!, material])))
    form.setFieldsValue({
      customer: data.customer,
      container_no: data.container_no,
      container_count: data.container_count,
      ship_date: data.ship_date ? dayjs(data.ship_date).format('YYYY-MM-DD') : '',
      load_date: data.load_date ? dayjs(data.load_date).format('YYYY-MM-DD') : '',
      bl_no: data.bl_no,
      rate: data.rate,
      status: data.status,
    })
    setItems(its, false)
    setEditorDirty(false)
    editorLoadState.current = 'ready'
    setEditorLoad('ready')
  } catch (e: any) {
    if (editorSession.current !== session) return
    editorLoadState.current = 'error'
    setEditorLoad('error')
    const detail = shipmentLoadError(e, stage)
    ctx.setEditorLoadError(detail)
    message.error(detail)
  }
}

export async function save(ctx: ShipmentContext, closeAfterSave = false): Promise<boolean> {
  const {
    editing,
    setEditing,
    creating,
    setCreating,
    setSaving,
    sheetEditing,
    setEditorDirty,
    dirtyMatIds,
    setDirtyMatIds,
    editorLoadState,
    savePending,
    unacknowledgedSave,
    writtenMaterials,
    editorSession,
    sheetWritePending,
    formRevision,
    sheetRevision,
    form,
    message,
    api,
    matMap,
    items,
    num,
    resetSheetUndo,
    load,
    effectiveWeighingQty,
    closeEditor,
  } = ctx

  if (ctx.readOnly) return false
  if (savePending.current != null) {
    message.info('正在保存，请完成后再继续')
    return false
  }
  if (editorLoadState.current !== 'ready') {
    message.info('明细尚未完整加载，请加载成功后再保存')
    return false
  }
  if (sheetEditing || sheetWritePending.current) {
    message.info('数量正在校验，请完成后再保存')
    return false
  }
  const session = editorSession.current
  const original = { ...sheetRevision.current }
  const originalFormRevision = formRevision.current
  const sameSession = () => editorSession.current === session
  const unchanged = () =>
    sameSession() &&
    sheetRevision.current.rawItems === original.rawItems &&
    sheetRevision.current.matMap === original.matMap &&
    formRevision.current === originalFormRevision
  savePending.current = session
  setSaving(true)
  let createResultUnknown = false
  try {
    const v = await form.validateFields()
    if (!unchanged()) {
      message.info('资料已变化，本次尚未保存，请重新核对后保存')
      return false
    }
    const priceError = shipmentDeclarationSaveError(items)
    if (priceError) {
      message.error(priceError)
      return false
    }
    // 空字符串日期 → null，否则后端 DateTime? 绑定失败 400
    const dOrNull = (x: any) => (x ? x : null)
    const cleanItems = items.map((it) => ({
      ...it,
      _rowKey: undefined,
      material_id: it.material_snapshot ? (it.material_snapshot.id ?? null) : it.material_id,
      material_snapshot: it.material_snapshot ? matMap.get(it.material_id!) : undefined,
      weighing_qty: effectiveWeighingQty(it, matMap.get(it.material_id!)),
      po_date: dOrNull(it.po_date),
      contract_date: dOrNull(it.contract_date),
      invoice_date: dOrNull(it.invoice_date),
    }))
    const body = {
      customer: v.customer ?? '',
      container_no: v.container_no ?? '',
      container_count: v.container_count ?? 1,
      ship_date: v.ship_date || null,
      load_date: v.load_date || null,
      bl_no: v.bl_no ?? '',
      rate: v.rate ?? 0.93,
      status: v.status ?? 'draft',
      items: cleanItems,
    }
    let savedShipmentId = editing?.id
    if (creating) {
      unacknowledgedSave.current = true
      createResultUnknown = true
      const { data } = await api.post<{ id: number }>('/shipments', body)
      savedShipmentId = data.id
      createResultUnknown = false
      if (!sameSession()) {
        load()
        return true
      }
      // Keep the new server ID even if later material writes fail, so retry
      // updates this shipment instead of creating a second one.
      setEditing((prev) => ({ ...(prev ?? {}), id: data.id }))
      setCreating(false)
    } else if (editing) {
      unacknowledgedSave.current = true
      await api.put(`/shipments/${editing.id}`, body)
    } else {
      return false
    }
    if (!sameSession()) {
      load()
      return true
    }
    if (!unchanged()) {
      message.info('部分内容已保存，后续修改和撤回历史仍保留；撤回后需再次保存')
      load()
      return false
    }
    // 写回货号库：被改过尺寸/毛净重/单位的物料
    let dimensionsFailed = false
    if (dirtyMatIds.size) {
      await Promise.all(
        [...dirtyMatIds].map((id) => {
          if (id < 0) return Promise.resolve()
          const m = matMap.get(id)
          if (!m) {
            dimensionsFailed = true
            return Promise.resolve()
          }
          const dimensions = {
            length: num(m.length),
            width: num(m.width),
            height: num(m.height),
            weight_per_carton: num(m.weight_per_carton),
            gross_per_pc: num(m.gross_per_pc),
            net_per_pc: num(m.net_per_pc),
            unit_kg: m.unit_kg || 'KGM',
          }
          // A rejected response does not prove the server did not write. Keep
          // the exact undo target pending until a complete explicit save.
          writtenMaterials.current.set(id, structuredClone({ ...m, ...dimensions }))
          return api.put(`/materials/${id}/dims`, dimensions).catch(() => {
            dimensionsFailed = true
          })
        }),
      )
    }
    if (!sameSession()) {
      load()
      return true
    }
    if (!unchanged() || dimensionsFailed) {
      message.info(
        dimensionsFailed
          ? '部分内容已保存，物料资料尚未完整写回；撤回后需再次保存，请重试'
          : '部分内容已保存，后续修改和撤回历史仍保留；撤回后需再次保存',
      )
      load()
      return false
    }
    if (items.some(item => Number(item.purchase_basis_id) > 0)) {
      const refreshed = await ctx.readPurchaseBasis(items, savedShipmentId)
      if (!unchanged()) {
        load()
        return false
      }
      ctx.setItems(refreshed, false)
    }
    setEditing((prev) =>
      prev
        ? {
            ...prev,
            customer: v.customer ?? '',
            container_no: v.container_no ?? '',
            status: v.status ?? 'draft',
          }
        : prev,
    )
    if (dirtyMatIds.size) setDirtyMatIds(new Set())
    resetSheetUndo()
    setEditorDirty(false)
    message.success(creating ? '已新建' : '已更新')
    if (closeAfterSave) closeEditor()
    load()
    return true
  } catch (error: any) {
    if (createResultUnknown && sameSession() && !error?.response)
      message.info('新建请求结果尚未确认，请先在列表核对后再保存；当前内容和撤回历史已保留。')
    /* 拦截器已提示 */
    return false
  } finally {
    if (savePending.current === session) savePending.current = null
    setSaving(false)
  }
}

export function closeEditor(ctx: ShipmentContext) {
  const {
    setEditing,
    setCreating,
    setEditorLoad,
    setDrawerFull,
    setEditorDirty,
    editorLoadState,
    editorSession,
    resetSheetUndo,
    closeOutboundLink,
  } = ctx

  resetSheetUndo()
  editorSession.current++
  editorLoadState.current = 'ready'
  setEditorLoad('ready')
  closeOutboundLink()
  setEditing(null)
  setCreating(false)
  setDrawerFull(false)
  setEditorDirty(false)
}

export function requestCloseEditor(ctx: ShipmentContext) {
  const { editorDirty, savePending, sheetWritePending, message, save, closeEditor } = ctx

  if (savePending.current != null) {
    message.info('正在保存，请完成后再关闭')
    return
  }
  if (sheetWritePending.current) {
    message.info('数量正在校验，请完成后再关闭')
    return
  }
  if (!editorDirty) {
    closeEditor()
    return
  }
  ctx.prompt.confirm({
    title: '保存后退出？',
    content: '当前有未保存的修改，请先保存，避免本次修改丢失。',
    okText: '保存并退出',
    cancelText: '继续编辑',
    onOk: async () => {
      const ok = await save(true)
      if (!ok) return Promise.reject()
    },
  })
}

export function requestDiscardChanges(ctx: ShipmentContext) {
  const { editing, creating, editorDirty, savePending, sheetWritePending, message, openEdit, closeEditor } = ctx

  if (savePending.current != null) {
    message.info('正在保存，请完成后再取消修改')
    return
  }
  if (sheetWritePending.current) {
    message.info('数量正在校验，请完成后再取消修改')
    return
  }
  if (!editorDirty) {
    message.info('当前没有未保存的修改')
    return
  }
  ctx.prompt.confirm({
    title: '取消本次修改？',
    content: creating
      ? '这张新走货单尚未保存，取消后将关闭。'
      : '将放弃本次尚未保存的内容，并恢复上一次保存的数据。',
    okText: '确认取消修改',
    cancelText: '继续编辑',
    onOk: async () => {
      if (creating) {
        closeEditor()
        return
      }
      if (editing) await openEdit(editing)
    },
  })
}

export async function del(ctx: ShipmentContext, id: number) {
  if (ctx.readOnly) return
  const { message, api, load } = ctx

  try {
    await api.delete(`/shipments/${id}`)
    message.success('已删除')
    load()
  } catch {
    /* 拦截器已提示 */
  }
}

export async function delSelected(ctx: ShipmentContext) {
  if (ctx.readOnly) return
  const { setLoading, selKeys, setSelKeys, message, api, load } = ctx

  if (!selKeys.length) return
  setLoading(true)
  const fails: string[] = []
  let ok = 0
  for (const k of selKeys) {
    try {
      await api.delete(`/shipments/${k}`)
      ok++
    } catch (e: any) {
      fails.push(`#${k}: ${e?.response?.data?.error ?? e?.message ?? '失败'}`)
    }
  }
  setLoading(false)
  setSelKeys([])
  if (fails.length)
    ctx.prompt.warning({ title: `成功 ${ok} 条，失败 ${fails.length} 条`, content: fails.join('\n') })
  else message.success(`已删除 ${ok} 条`)
  load()
}
