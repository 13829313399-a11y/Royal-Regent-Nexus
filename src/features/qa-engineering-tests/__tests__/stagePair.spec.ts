// @vitest-environment node
import { copyFile, mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { strToU8, unzipSync, zipSync } from 'fflate'
import { createRequire } from 'node:module'
import { expect, it } from 'vitest'
import { readStageWorkbook } from '../../../../scripts/qa-stage-workbook'
import { stageOperation } from '../../../../scripts/vite-qa-ep-wps'

// Exercise the actual Windows file index, collision naming, and WPS conversion without opening a user document.
it.skipIf(process.platform !== 'win32').each([
  ['01', 'EP'], ['02', 'EP'], ['01', 'FEP'], ['02', 'PP'],
] as const)('saves independent %s copies from one saved %s workbook and reuses both on retry', async (format, sourceStage) => {
  const root = await mkdtemp(join(tmpdir(), 'rr-stage-pair-'))
  const scripts = join(root, 'scripts')
  const directory = join(scripts, 'reports')
  const index = join(directory, '.ep-index')
  const ids = [1, 2, 3].map(i => '20261202-120000-aaaaaaaa-aaaa-4aaa-8aaa-' + String(i).padStart(12, '0'))
  const [sourceId, id, ppId] = ids as [string, string, string]
  const folder = join('src/features/qa-engineering-tests/ep', format === '02' ? '02' : '')
  const template = format === '02' ? '02.xlsx' : 'silverlit-ep.xlsx'
  const { JSDOM } = createRequire(import.meta.url)('jsdom')
  const dom = new JSDOM('')
  try {
    await Promise.all([mkdir(index, { recursive: true }), mkdir(join(root, folder), { recursive: true })])
    await Promise.all([template, 'checkbox-variants.zip'].map(name => copyFile(join(folder, name), join(root, folder, name))))
    await copyFile(resolve('scripts/qa-ep-file.ps1'), join(scripts, 'qa-ep-file.ps1'))
    const launcher = await readFile(resolve('scripts/open-qa-ep-wps.ps1'), 'utf8')
    const fixtureLauncher = launcher.replace(/^\$directory = .*$/m, "$directory = Join-Path $PSScriptRoot 'reports'")
    expect(fixtureLauncher).not.toContain("GetFolderPath('DesktopDirectory')")
    await writeFile(join(scripts, 'open-qa-ep-wps.ps1'), fixtureLauncher
      .replace('[Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0', '$false'))
    const parts = unzipSync(await readFile(join(folder, template)))
    const variants = unzipSync(await readFile(join(folder, 'checkbox-variants.zip')))
    if (format === '02') {
      const sheet = new dom.window.DOMParser().parseFromString(new TextDecoder().decode(parts['xl/worksheets/sheet1.xml']), 'application/xml')
      for (const [ref, text] of Object.entries({ B6: '大象', E6: '#88638', H6: '银辉' })) {
        const cell = sheet.querySelector('c[r="' + ref + '"]')!
        cell.setAttribute('t', 'inlineStr')
        const inline = sheet.createElementNS(cell.namespaceURI, 'is')
        const value = sheet.createElementNS(cell.namespaceURI, 't')
        value.textContent = text
        inline.append(value)
        cell.replaceChildren(inline)
      }
      parts['xl/worksheets/sheet1.xml'] = strToU8(new dom.window.XMLSerializer().serializeToString(sheet))
    }
    parts['customXml/item1.xml'] = strToU8('<note>WPS 已填写</note>')
    const original = readStageWorkbook(zipSync(parts), dom.window).copy(sourceStage, parts, variants)
    const leaf = format === '02' ? '银辉#88638大象' + sourceStage + '全面测试报告X2026-5-25-01.xlsx' : '样品-' + sourceStage + '.xlsx'
    const date = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit' }).format(new Date())
    const [year, month] = date.split('-')
    const period = year + '年/' + month + '月'
    const relative = format === '01' ? leaf : period + '/' + sourceStage + '/' + leaf
    if (format === '02') await mkdir(join(directory, period, sourceStage), { recursive: true })
    await writeFile(join(index, sourceId + '.txt'), relative)
    const newer = zipSync({ ...unzipSync(original), 'customXml/item1.xml': strToU8('<note>后续编辑</note>') })
    await writeFile(join(directory, relative), original)
    const request = { action: 'convert-pair', sourceStage, sourceId, id, ppId } satisfies Parameters<typeof stageOperation>[1]
    // A file at the second stage's folder interrupts only the second publication.
    const blocked = join(directory, period, sourceStage === 'PP' ? 'FEP' : 'PP')
    await mkdir(join(directory, period), { recursive: true })
    await writeFile(blocked, 'blocked')
    await expect(stageOperation(root, request)).rejects.toThrow()
    const workbookCount = async () => (await readdir(directory, { recursive: true })).filter(name => name.endsWith('.xlsx')).length
    expect(await workbookCount()).toBe(2)
    await rm(blocked)
    const firstId = sourceStage === 'PP' ? ppId : id
    const firstPath = join(directory, await readFile(join(index, firstId + '.txt'), 'utf8'))
    const firstBytes = await readFile(firstPath)
    await writeFile(firstPath, 'incomplete workbook during save')
    await expect(stageOperation(root, request)).rejects.toThrow()
    expect(await workbookCount()).toBe(2)
    await writeFile(firstPath, firstBytes)
    await writeFile(join(directory, relative), newer)
    const result = await stageOperation(root, request)
    expect(result.files.map((file: { stage: string }) => file.stage)).toEqual(['FEP', 'PP'])
    for (const file of result.files) {
      const location = await readFile(join(index, file.id + '.txt'), 'utf8')
      expect(location).toBe(period + '/' + file.stage + '/' + file.documentName + '.xlsx')
      const copy = await readFile(join(directory, location))
      expect(readStageWorkbook(copy, dom.window).stage).toBe(file.stage)
      expect(unzipSync(copy)['customXml/item1.xml']).toEqual(parts['customXml/item1.xml'])
      if (sourceStage === 'EP' && file.stage === 'FEP') {
        // The other stage's unchecked control, including its saved picture, must retain the source bytes.
        const other = 3
        for (const path of [`xl/jdecontrols/jdecontrol${other}.xml`, `xl/media/image${other}.png`]) {
          expect(unzipSync(copy)[path]).toEqual(parts[path])
        }
      }
      if (file.stage === sourceStage) expect(copy.equals(original)).toBe(true)
      if (format === '02') {
        const sequence = file.stage === sourceStage ? '02' : '01'
        expect(file.documentName).toBe('银辉#88638大象' + file.stage + '全面测试报告X2026-5-25-' + sequence)
      } else expect(file.documentName).toBe('样品-' + file.stage)
    }
    expect(await stageOperation(root, request)).toEqual(result)
    expect(await workbookCount()).toBe(3)
    expect((await readFile(join(directory, relative))).equals(newer)).toBe(true)
  } finally {
    dom.window.close()
    await rm(root, { recursive: true, force: true })
  }
}, 30000)
