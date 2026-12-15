import { readFile, writeFile } from 'node:fs/promises'
import { cartonGuideSections, cartonDailyChecklist, cartonWarehouseWorkflow } from '../src/features/carton-procurement/usageGuide.ts'
import { cartonSupplierGuideSections, cartonSupplierChecklist, cartonSupplierWorkflow } from '../src/features/carton-procurement/supplierUsageGuide.ts'

function render(title, introduction, image, sections, checklist) {
  const output = [
    '# ' + title, '', introduction, '',
    '![' + title + '操作顺序](../../public/carton-guide/' + image + ')', '',
    '配图来自 1440×900 脱敏模拟库。按图中编号找入口，办理前核对实际厂区和权限。', '',
  ]
  let group
  for (const section of sections) {
    if (group !== section.group) {
      group = section.group
      output.push('## ' + group, '')
    }
    output.push('### ' + section.number + ' ' + section.title, '',
      '**' + section.group + ' · 位置：' + section.entry + '**', '', section.summary, '')
    if (section.image) output.push('![' + section.image.alt + '](' + section.image.src.replace('/carton-guide/', '../../public/carton-guide/') + ')', '', section.image.caption, '')
    section.steps.forEach((step, i) => output.push((i + 1) + '. ' + step))
    output.push('')
    if (section.table) {
      output.push('| ' + section.table.columns.join(' | ') + ' |',
        '| ' + section.table.columns.map(() => '---').join(' | ') + ' |')
      section.table.rows.forEach(row => output.push('| ' + row.join(' | ') + ' |'))
      output.push('')
    }
    output.push('**完成后检查：** ' + section.result, '', '**操作时留意：**', '')
    section.reminders.forEach(reminder => output.push('- ' + reminder))
    output.push('')
    if (section.id === 'monthly' || section.id === 'supplier-monthly') {
      output.push('**异议提醒**　微信沟通后可以直接核对并确认，无需补录异议。已在系统提交异议时，点「查看异议并核对」先看提醒。点「前往核对」查明细，核实后点「已核实，确认全月对账」发起新版，核对说明选填。详见[异议核对与重新确认](纸箱月结与供应商对账方案.md#异议核对与重新确认)。', '')
    }
    for (const frame of section.images ?? []) {
      output.push('![' + frame.alt + '](' + frame.src.replace('/carton-guide/', '../../public/carton-guide/') + ')', '', frame.caption, '')
    }
  }
  output.push('## 每天收尾检查', '', '勾选仅用于自查，不会修改业务记录。', '')
  checklist.forEach(item => output.push('- [ ] ' + item))
  output.push('')
  return output.join('\n')
}

const documents = [
  ['纸箱模块使用教程.md', render('纸箱模块使用教程',
    '从每天日常工作开始，跟着图中的红框编号找入口。月底核实单价、退货贷项和退款，再由仓库主管与东康授权人员分别确认全月对账，双方均可先确认。内部成本锁账单独办理。页面顶部「使用教程」提供搜索、直达和打印。供应商请看[供应商协同使用教程](纸箱供应商协同使用教程.md)。',
    cartonWarehouseWorkflow.src.replace('/carton-guide/', ''), cartonGuideSections, cartonDailyChecklist)],
  ['纸箱供应商协同使用教程.md', render('纸箱供应商协同使用教程',
    '先选目的厂区，按当前采购版本接单，登记真实发货后查仓库验收。月底核对送退货、退款和应结金额。东康授权人员和仓库主管均可先确认，另一方核实后确认或提出异议。页面右上角「使用教程」提供搜索、直达和打印。仓管请看[纸箱模块使用教程](纸箱模块使用教程.md)。',
    cartonSupplierWorkflow.src.replace('/carton-guide/', ''), cartonSupplierGuideSections, cartonSupplierChecklist)],
]
for (const [name, content] of documents) {
  if (process.argv.includes('--warehouse') && name !== '纸箱模块使用教程.md') continue
  if (process.argv.includes('--supplier') && name !== '纸箱供应商协同使用教程.md') continue
  const url = new URL('../docs/business/' + name, import.meta.url)
  if (process.argv.includes('--check')) {
    if (await readFile(url, 'utf8') !== content) throw new Error(name + ' 与页面教程内容不一致，请运行 node scripts/sync-carton-usage-guides.mjs')
  } else await writeFile(url, content, 'utf8')
  console.log(name + (process.argv.includes('--check') ? '：内容一致' : '：已同步'))
}
