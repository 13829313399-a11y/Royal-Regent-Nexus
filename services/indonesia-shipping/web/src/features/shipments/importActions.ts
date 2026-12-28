import { type Dictionaries, type Material } from '../../api/client'
import { SHIPMENT_IMPORT_BATCH_LIMIT } from '../../utils/shipmentImportBatch'
import { matchShipmentMaterial } from '../../utils/shipmentImport'
import { toolImportDefaults } from '../../utils/toolImportDefaults'
import { createCartonGroupId } from '../../utils/cartonGroupId'
import { node } from '../orders/controls'
import type { ImportReview } from './importReview'
export async function read(ctx: ImportReview, file: File) {
  const { importContext, setBusy, setLoadImages, setRows, setWarnings, setFileName, api, message, parseFile } = ctx

  if (ctx.busy) return false
  const context = importContext.current
  setBusy(true)
  try {
    const result = await parseFile(file)
    if (!result.rows.length) throw new Error(result.warnings.join('；'))
    const candidates: Material[] = []
    const notices = [...result.warnings]
    let dicts: Dictionaries = { hs: [], suppliers: [], translations: [] }
    try {
      const [tools, dictionaries] = await Promise.all([
        api.get<Material[]>('/materials/tools'),
        api.get<Dictionaries>('/dictionaries'),
      ])
      candidates.push(...tools.data)
      dicts = dictionaries.data
    } catch {
      notices.push('工具库或字典未加载成功，本次仅使用文件资料，请核对')
    }
    const codes = [
      ...new Set(result.rows.map((r) => r.item.material_snapshot.product_code).filter((v): v is string => !!v)),
    ]
    // Bound concurrent requests for large files.
    for (let i = 0; i < codes.length; i += 4)
      await Promise.all(
        codes.slice(i, i + 4).map(async (code) => {
          try {
            const { data } = await api.get<Material[]>('/materials', { params: { code } })
            candidates.push(...data)
          } catch {
            notices.push(`货号 ${code} 的资料库未加载，使用文件资料`)
          }
        }),
      )
    const groupIds = new Map<string, string>()
    const imported = result.rows.map((row) => {
      const matched = matchShipmentMaterial(row.item.material_snapshot, candidates)
      const enriched = toolImportDefaults(matched.material, dicts)
      const item = {
        ...row.item,
        material_snapshot: enriched.material,
        supplier: row.item.supplier || enriched.material.supplier,
        customs_company: row.item.customs_company || enriched.material.customs_company,
      }
      if (item.carton_group) {
        const key = JSON.stringify([item.carton_group, item.supplier || '', item.customs_company || ''])
        if (!groupIds.has(key)) groupIds.set(key, createCartonGroupId())
        item.carton_group = groupIds.get(key)
      }
      return {
        ...row,
        item,
        warnings: [
          ...row.warnings,
          ...enriched.warnings,
          matched.matches === 1
            ? '已匹配资料库；文件值仅保存在本次走货单，不覆盖资料库'
            : matched.matches > 1
              ? '匹配到多条物料，未自动关联；使用文件资料'
              : '未匹配资料库；使用文件资料',
        ],
      }
    })
    // An incomplete/invalid merged carton count must be reviewed manually.
    const bad = new Set(
      imported.filter((r) => r.item.carton_group && !(Number(r.item.cartons) > 0)).map((r) => r.item.carton_group),
    )
    imported.forEach((r) => {
      if (bad.has(r.item.carton_group)) {
        r.item.carton_group = undefined
        r.warnings.push('合并箱数无有效数值，导入后请重新合并')
      }
    })
    if (!context.active) {
      message.warning('走货明细或导入预览已变化，请重新选择文件')
      return false
    }
    ctx.resetReview()
    setLoadImages(() => result.loadImages)
    setRows(imported)
    setWarnings(notices)
    setFileName(file.name)
  } catch (e) {
    message.error(e instanceof Error ? e.message : '读取失败')
  } finally {
    setBusy(false)
  }
  return false
}
export async function confirm(ctx: ImportReview) {
  const {
    importContext,
    setBusy,
    setLoadImages,
    setRows,
    busy,
    selected,
    targets,
    reviewedTargets,
    tooManySelected,
    loadImages,
    linkedTarget,
    onImport,
    message,
    modal,
  } = ctx

  if (busy || !selected.length) return
  if (tooManySelected) {
    message.warning(`本批最多 ${SHIPMENT_IMPORT_BATCH_LIMIT} 行，请选择预览批次或减少勾选`)
    return
  }
  if (targets.some((t) => t < -1)) {
    message.warning('存在重复匹配，请在“导入方式”中指定不同的现有明细或取消勾选待核对行')
    return
  }
  if (selected.some((r) => !linkedTarget(r) && r.item.price != null && !r.item.currency)) {
    message.warning('请补充采购币种后导入')
    return
  }
  const context = importContext.current
  const prepared = loadImages
    ? selected.map((row) => ({
        ...row,
        warnings: [...row.warnings],
        item: { ...row.item, material_snapshot: { ...row.item.material_snapshot } },
      }))
    : selected
  if (loadImages) {
    setBusy(true)
    try {
      await loadImages(prepared)
      if (!context.active) {
        message.warning('走货明细已变化，请重新核对后导入')
        return
      }
      const imageIssues = prepared.flatMap((row, index) => {
        const warnings = row.warnings.slice(selected[index].warnings.length)
        return warnings.length ? [{ row, warnings }] : []
      })
      if (imageIssues.length) {
        const proceed = await new Promise<boolean>((resolve) => {
          modal.confirm({
            title: `${imageIssues.length} 行图片需要核对`,
            content: node(
              'div',
              null,
              node(
                'p',
                null,
                '成功读取图片的行将用 Excel 的全部图片替换旧图。下列行的图片读取不完整或过大，将保留原图，新增行不带图。',
              ),
              node(
                'ul',
                { style: { maxHeight: 280, overflow: 'auto', paddingLeft: 20 } },
                imageIssues.map(({ row, warnings }) =>
                  node('li', { key: row.key }, row.sheet, '第', row.row, '行：', warnings.join('；')),
                ),
              ),
            ),
            okText: '确认导入，异常行保留原图',
            cancelText: '返回核对',
            onOk: () => {
              resolve(true)
            },
            onCancel: () => {
              resolve(false)
            },
          })
        })
        if (!proceed) return
        if (!context.active) {
          message.warning('走货明细已变化，请重新核对后导入')
          return
        }
      }
    } catch (error) {
      message.error(error instanceof Error ? error.message : '读取 Excel 图片失败，请重试')
      return
    } finally {
      setBusy(false)
    }
    if (!context.active) {
      message.warning('走货明细已变化，请重新核对后导入')
      return
    }
  }
  if (
    onImport(
      prepared.map((r) => r.item),
      targets,
      reviewedTargets,
    ) === false
  )
    return
  setLoadImages(undefined)
  setRows(null)
  message.success(
    `已更新 ${targets.filter((t) => t >= 0).length} 行，新增 ${targets.filter((t) => t === -1).length} 行，请点击走货单“保存”`,
  )
}
