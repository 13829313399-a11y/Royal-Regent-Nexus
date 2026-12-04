import { mkdir, readFile, writeFile } from 'node:fs/promises'
import {
  fabricGuideChapters, fabricGuideChecklist, fabricGuideChecklistNote, fabricGuideChecklistTitle,
  fabricGuideIntro, fabricGuidePhotoNote, fabricGuideTitle, fabricGuideWorkflow,
} from '../src/features/warehouse-operations/fabricUsageGuide.ts'

const localImage = src => '../../public' + src
const escapeXml = text => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')

function renderMarkdown() {
  const workflow = fabricGuideWorkflow
  const output = [
    '# ' + fabricGuideTitle, '', fabricGuideIntro, '',
    '![' + workflow.alt + '](' + localImage(workflow.src) + ')', '',
    workflow.labels.join(' → '), '', fabricGuidePhotoNote, '',
  ]
  let group
  for (const chapter of fabricGuideChapters) {
    if (group !== chapter.group) {
      group = chapter.group
      output.push('## ' + group, '')
    }
    output.push('### ' + chapter.number + ' ' + chapter.title, '', chapter.summary, '',
      '**位置** ' + chapter.entry, '', '**操作步骤**', '')
    chapter.steps.forEach((step, index) => output.push((index + 1) + '. ' + step))
    output.push('')
    if (chapter.table) {
      output.push('**' + chapter.table.title + '**', '',
        '| ' + chapter.table.headings.join(' | ') + ' |',
        '| ' + chapter.table.headings.map(() => '---').join(' | ') + ' |')
      chapter.table.rows.forEach(row => output.push('| ' + row.join(' | ') + ' |'))
      output.push('')
    }
    output.push('**完成后检查** ' + chapter.result, '', '**操作时留意**', '')
    chapter.reminders.forEach(reminder => output.push('- ' + reminder))
    output.push('')
    for (const photo of chapter.photos) {
      output.push('![' + photo.caption + '](' + localImage(photo.src) + ')', '', photo.caption, '')
    }
    for (const target of chapter.destinations) {
      output.push('- [' + target.label + '](' + target.path + '?' + new URLSearchParams(target.query) + ')')
    }
    output.push('')
  }
  output.push('## ' + fabricGuideChecklistTitle, '', fabricGuideChecklistNote, '')
  for (const item of fabricGuideChecklist) output.push('- [ ] ' + item)
  return output.join('\n') + '\n'
}

function renderWorkflow() {
  const { width, height, labels, alt } = fabricGuideWorkflow
  const drawNodes = labels.map((label, index) => {
    const x = 26 + index * 214
    const center = x + 99
    const connector = index ? '<path d="M' + (x - 15) + ' 129h11m-5-5 5 5-5 5" stroke="#35958a" stroke-width="2.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>' : ''
    return [
      connector,
      '<rect x="' + x + '" y="52" width="198" height="143" rx="15" fill="#fff" stroke="#b8d8d4" stroke-width="2"/>',
      '<circle cx="' + center + '" cy="96" r="21" fill="#126c63"/>',
      '<text x="' + center + '" y="103" fill="white" font-size="19" font-weight="700">' + (index + 1) + '</text>',
      '<text x="' + center + '" y="153" fill="#164149" font-size="20" font-weight="700">' + escapeXml(label) + '</text>',
    ].filter(Boolean).join('\n    ')
  }).join('\n    ')
  return '<svg xmlns="http://www.w3.org/2000/svg" width="' + width + '" height="' + height + '" viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-labelledby="title description">\n'
    + '  <title id="title">' + escapeXml(alt) + '</title>\n'
    + '  <desc id="description">' + escapeXml(labels.join(' → ')) + '</desc>\n'
    + '  <rect x="1" y="1" width="1318" height="238" rx="18" fill="#eaf5f5" stroke="#bddee0" stroke-width="2"/>\n'
    + '  <g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif" text-anchor="middle">\n    '
    + drawNodes + '\n  </g>\n</svg>\n'
}

const check = process.argv.includes('--check')
const items = [
  ['../docs/business/布料仓使用教程.md', renderMarkdown()],
  ['../public' + fabricGuideWorkflow.src, renderWorkflow()],
]
for (const [file, content] of items) {
  const url = new URL(file, import.meta.url)
  if (check) {
    const actual = await readFile(url, 'utf8')
    if (actual.replaceAll('\r\n', '\n') !== content) throw new Error(file + ' 与教程数据不同步')
  } else {
    await mkdir(new URL('./', url), { recursive: true })
    await writeFile(url, content, 'utf8')
  }
  console.log(file + (check ? ' 已核对' : ' 已同步'))
}
