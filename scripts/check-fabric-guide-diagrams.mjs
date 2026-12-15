import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile, readdir } from 'node:fs/promises'
import {
  fabricGuideChapters, fabricGuideChecklist, fabricGuideGroups, fabricGuideMarks, fabricGuideWorkflow,
} from '../src/features/warehouse-operations/fabricUsageGuide.ts'

function jpegSize(bytes, label) {
  assert(bytes.length > 3000 && bytes.readUInt16BE(0) === 0xffd8 && bytes.readUInt16BE(bytes.length - 2) === 0xffd9,
    label + ' 截图 JPEG 不完整')
  let cursor = 2
  while (cursor + 4 < bytes.length) {
    assert.equal(bytes[cursor++], 0xff, label + ' 的 JPEG 分段损坏')
    while (bytes[cursor] === 0xff) cursor++
    const marker = bytes[cursor++]
    if (marker === 0xda) break
    const length = bytes.readUInt16BE(cursor)
    assert(length >= 2 && cursor + length <= bytes.length, label + ' 的 JPEG 长度不完整')
    if ([0xc0, 0xc1, 0xc2].includes(marker)) {
      return [bytes.readUInt16BE(cursor + 5), bytes.readUInt16BE(cursor + 3)]
    }
    cursor += length
  }
  throw new Error(label + ' 找不到截图尺寸')
}

const imageDir = new URL('../public/fabric-guide/warehouse/', import.meta.url)
const used = new Set()
const requiredGroupSizes = [6, 3, 1, 2]
assert.deepEqual(fabricGuideGroups.map(group => fabricGuideChapters.filter(chapter => chapter.group === group).length), requiredGroupSizes)
assert.equal(new Set(fabricGuideChapters.map(chapter => chapter.id)).size, 12)
assert.equal(fabricGuideChecklist.length, 5)
assert.deepEqual(fabricGuideChapters.map(chapter => chapter.number), Array.from({ length: 12 }, (_, i) => String(i + 1).padStart(2, '0')))

for (const chapter of fabricGuideChapters) {
  const label = chapter.id
  assert(chapter.steps.length >= 3 && chapter.steps.length <= 4, label + ' 需要三至四步')
  assert(chapter.reminders.length <= 3, label + ' 提醒超过三条')
  assert(chapter.photos.length >= 1 && chapter.photos.length <= 4, label + ' 需要一至四张实景图')
  assert(chapter.destinations.length > 0 && chapter.destinations.every(target => target.query.factory === 'huakang-c'), label + ' 缺少华康 C 入口')
  const picturedSteps = []
  for (const photo of chapter.photos) {
    const name = photo.src.split('/').at(-1)
    assert.match(photo.src, /^\/fabric-guide\/warehouse\/guide\d{2}[a-z]?\.svg$/)
    assert(!used.has(name), name + ' 被重复引用')
    used.add(name)
    const svg = await readFile(new URL(name, imageDir), 'utf8')
    assert.match(svg, /<svg\b[^>]*width="1440"[^>]*height="900"[^>]*viewBox="0 0 1440 900"/, name)
    const escapedCaption = photo.caption.replace(/[&<>]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[char]))
    assert(svg.includes('<title id="title">' + escapedCaption + '</title>'), name + ' 图注与图片标题不符')
    assert.doesNotMatch(svg, /<script\b|<foreignObject\b|<use\b|on(?:click|load|error)=/i, name + ' 包含动态内容')
    const images = [...svg.matchAll(/<image\b[^>]*\bhref="data:image\/jpeg;base64,([A-Za-z0-9+/]+={0,2})"[^>]*\/>/g)]
    if (photo.kind === 'diagram') {
      assert(svg.includes('操作示意'), name + ' 须注明操作示意')
      assert.doesNotMatch(svg, /<image\b|\bhref=/i, name + ' 示意图仅使用原生矢量')
    } else {
    assert.equal(images.length, 1, name + ' 需要一张内嵌 JPEG')
    assert.match(images[0][0], /width="1440" height="900"/, name + ' 截图元素尺寸不符')
    assert.equal([...svg.matchAll(/\bhref=/g)].length, 1, name + ' 包含其他资源')
    const bytes = Buffer.from(images[0][1], 'base64')
    assert.equal(bytes.toString('base64'), images[0][1], name + ' 的截图内容不完整')
    assert.deepEqual(jpegSize(bytes, name), [1440, 900], name)
    assert(svg.includes('source-sha256:' + createHash('sha256').update(bytes).digest('hex')), name + ' 截图指纹不符')
    }

    const markers = [...svg.matchAll(/<g data-step="([1-4])">([\s\S]*?)<\/g>/g)]
    const declared = photo.marks.map(mark => mark.step)
    assert.deepEqual(markers.map(([, number]) => Number(number)), declared, name + ' 标号不符')
    assert.deepEqual([...photo.caption.matchAll(/[①②③④]/g)].map(([mark]) => fabricGuideMarks.indexOf(mark) + 1),
      declared, name + ' 图注标号不符')
    for (const [, number, marker] of markers) {
      assert.match(marker, /<rect\b[^>]*\bstroke="#c32232"/, name + ' 缺红框')
      assert.match(marker, /<circle\b[^>]*\bfill="#c32232"/, name + ' 缺红色圆标')
      assert(marker.includes('>' + number + '</text>'), name + ' 缺对应的可见编号')
    }
    picturedSteps.push(...declared)
  }
  assert.deepEqual(picturedSteps, chapter.steps.map((_, i) => i + 1), label + ' 步骤与配图不能一一对应')
}

const workflowName = fabricGuideWorkflow.src.split('/').at(-1)
const flow = await readFile(new URL(workflowName, imageDir), 'utf8')
assert(flow.includes('viewBox="0 0 ' + fabricGuideWorkflow.width + ' ' + fabricGuideWorkflow.height + '"'))
assert(fabricGuideWorkflow.labels.every(label => flow.includes(label)))
const found = (await readdir(imageDir)).filter(name => name.endsWith('.svg')).sort()
assert.deepEqual(found, [...used, workflowName].sort(), '配图目录存在遗留或缺失 SVG')
console.log('布料仓配图通过核对，12 章、' + used.size + ' 张 1440×900 实景或操作示意图及 1 张横向总览')
