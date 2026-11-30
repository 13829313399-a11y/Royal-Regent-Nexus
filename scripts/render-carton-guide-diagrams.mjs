import { readFile } from 'node:fs/promises'
import { cartonGuideSections, cartonWarehouseWorkflow } from '../src/features/carton-procurement/usageGuide.ts'
import { cartonSupplierGuideSections, cartonSupplierWorkflow } from '../src/features/carton-procurement/supplierUsageGuide.ts'

async function checkPhotos(sections, workflow, audience, label) {
  const used = new Set()
  for (const section of sections) {
    const photographed = []
    for (const frame of section.images ?? []) {
      if (!frame.src.startsWith('/carton-guide/' + audience + '/') || used.has(frame.src)) throw new Error(label + '截图重用或路径异常：' + frame.src)
      const svg = await readFile(new URL('../public' + frame.src, import.meta.url), 'utf8')
      if (!svg.includes('viewBox="0 0 1440 900"') || !svg.includes('data:image/jpeg;base64,')) throw new Error('缺少 1440×900 截图：' + frame.src)
      const markers = [...svg.matchAll(/data-step="([1-4])"/g)].map(([, step]) => Number(step))
      const captionSteps = [...frame.caption.matchAll(/[①②③④]/g)].map(([mark]) => '①②③④'.indexOf(mark) + 1)
      if (markers.join() !== captionSteps.join()) throw new Error('图注与截图标号不对应：' + frame.src)
      photographed.push(...markers)
      used.add(frame.src)
    }
    if (photographed.join() !== section.steps.map((_, index) => index + 1).join()) throw new Error('章节截图标号不全：' + section.id)
  }
  await readFile(new URL('../public' + workflow.src, import.meta.url))
  console.log(label + '配图通过检查：' + used.size + ' 张脱敏截图和 1 张总览图')
}

await checkPhotos(cartonGuideSections, cartonWarehouseWorkflow, 'warehouse', '仓库')
await checkPhotos(cartonSupplierGuideSections, cartonSupplierWorkflow, 'supplier', '供应商')
