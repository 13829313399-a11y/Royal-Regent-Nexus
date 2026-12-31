// @vitest-environment node
import { mkdtemp, mkdir, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { Worker } from 'node:worker_threads'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { strToU8, unzipSync, zipSync } from 'fflate'
import { it, expect } from 'vitest'
import { WorkbookFiles } from '../../../../scripts/qa-workbook-files'
import type { WorkbookFile } from '../types'

const id = '20261202-123000-11111111-aaaa-4000-8000-111111111111'
it.skipIf(process.platform !== 'win32')('reconnects a missing working copy to its original ID, month, and current file metadata', async () => {
  const root = await mkdtemp(join(tmpdir(), 'rr-month-restore-'))
  const service = new WorkbookFiles(root, readCover)
  try {
    const template = await readFile(resolve('src/features/qa-engineering-tests/ep/silverlit-ep.xlsx'))
    const index = join(root, '.ep-index')
    const filename = '原表.xlsx'
    await mkdir(index)
    await writeFile(join(index, id + '.txt'), filename)
    await writeFile(join(root, filename), template)
    const initial = await service.get(id)
    await writeFile(join(root, 'fixture.xlsx'), template)
    await rm(join(root, filename))
    await expect(service.get(id)).rejects.toThrow()
    const dest = join(root, '2026年', '01月', 'EP')
    await mkdir(dest, { recursive: true })
    await writeFile(join(dest, filename), 'other workbook')
    const script = `
      $ErrorActionPreference = 'Stop'
      [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
      . (Join-Path (Get-Location) 'scripts/qa-ep-file.ps1')
      $period = Get-EpWorkbookPeriod ([datetime]::new(2025,12,31,16,0,0,[DateTimeKind]::Utc))
      $argsForFile = @{ Directory=$env:RR_QA_TEST_ROOT; ReportId='${id}'; DefaultName='default.xlsx'; Stage='EP'; Period=$period }
      $bytes = [IO.File]::ReadAllBytes((Join-Path $env:RR_QA_TEST_ROOT 'fixture.xlsx'))
      $working = Resolve-EpWorkbookFile @argsForFile -RestoreMissing -Data $bytes
      $retry = Resolve-EpWorkbookFile @argsForFile -RestoreMissing -Data $bytes
      $reopen = Resolve-EpWorkbookFile @argsForFile -Reopen
      $picked = Find-EpWorkbookId $env:RR_QA_TEST_ROOT $working
      @{working=$working; retry=$retry; reopen=$reopen; picked=$picked} | ConvertTo-Json -Compress
    `
    const processResult = await promisify(execFile)('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand',
      Buffer.from(script, 'utf16le').toString('base64')], { env: { ...process.env, RR_QA_TEST_ROOT: root }, windowsHide: true })
    const working = join(dest, '原表 (2).xlsx')
    expect(JSON.parse(processResult.stdout)).toEqual({ working, retry: working, reopen: working, picked: id })
    expect(await readFile(join(dest, filename), 'utf8')).toBe('other workbook')
    expect((await readFile(working)).equals(template)).toBe(true)
    expect(await service.get(id)).toEqual(initial)
    const changed = zipSync({ ...unzipSync(template), 'customXml/change.xml': strToU8('<change/>') })
    await writeFile(working, changed)
    const updated = await service.get(id)
    expect(initial.digest).toMatch(/^[a-f0-9]{64}$/)
    expect(updated.digest).not.toBe(initial.digest)
    expect(await new WorkbookFiles(root, readCover).get(id)).toEqual(updated)
    const entries = await readdir(root, { recursive: true })
    expect(entries).not.toContain('归档')
    expect(entries.filter(name => name.endsWith('.xlsx'))).toHaveLength(3)
  } finally { await rm(root, { recursive: true, force: true }) }
}, 30000)

it.skipIf(process.platform !== 'win32')('reserves the path of a moved department application when generating a new one', async () => {
  const root = await mkdtemp(join(tmpdir(), 'rr-application-name-'))
  const newId = '20261202-123001-22222222-aaaa-4000-8000-222222222222'
  try {
    const index = join(root, '.ep-index')
    await mkdir(index)
    const previous = '2026年/12月/部门申请表/申请A.xlsx'
    await writeFile(join(index, id + '.txt'), previous)
    const script = `
      $ErrorActionPreference = 'Stop'
      [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
      . (Join-Path (Get-Location) 'scripts/qa-ep-file.ps1')
      $params = @{ Directory=$env:RR_QA_TEST_ROOT; DefaultName='default.xlsx'; Stage='部门申请表'; Period='2026-12' }
      $new = Resolve-EpWorkbookFile @params -ReportId '${newId}' -DocumentName '申请a' -Data ([byte[]](1,2))
      $original = Resolve-EpWorkbookFile @params -ReportId '${id}' -Reopen
      @{saved=$new; old=$original; exists=[IO.File]::Exists($original)} | ConvertTo-Json -Compress
    `
    const { stdout } = await promisify(execFile)('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand',
      Buffer.from(script, 'utf16le').toString('base64')], { env: { ...process.env, RR_QA_TEST_ROOT: root }, windowsHide: true })
    const saved = '2026年/12月/部门申请表/申请a (2).xlsx'
    expect(JSON.parse(stdout)).toEqual({ saved: join(root, saved), old: join(root, previous), exists: false })
    expect(await readFile(join(index, id + '.txt'), 'utf8')).toBe(previous)
    expect(await readFile(join(index, newId + '.txt'), 'utf8')).toBe(saved)
  } finally { await rm(root, { recursive: true, force: true }) }
}, 30000)

it.skipIf(process.platform !== 'win32').each([
  ['部门申请表', '银辉81282拍打器FEP全面测试报告X2026-11-24-'],
  ['FEP', '银辉#88638大象FEP全面测试报告X2026-5-25-'],
  ['盐雾', '银辉#81206大平板用两种材质（1、不锈铁 2、马口铁）做盐雾测试报告X2026-9-28-'],
  ['水溶模胶纸老化跌落', '银辉#89090跳舞水宠物针对水溶模胶纸做老化、跌落测试报告X2026-11-9-'],
] as const)('numbers %s workbooks without reusing moved files or replacing existing ones', async (stage, stem) => {
  const root = await mkdtemp(join(tmpdir(), 'rr-qa-application-series-'))
  const folder = join(root, '2026年', '11月', stage)
  try {
    await mkdir(folder, { recursive: true })
    await writeFile(join(folder, stem + '01.xlsx'), 'user workbook')
    await mkdir(join(root, '.ep-index'))
    await writeFile(join(root, '.ep-index', id + '.txt'), '2026年/11月/' + stage + '/' + stem + '02.xlsx')
    const script = `
      $ErrorActionPreference = 'Stop'
      [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
      . (Join-Path (Get-Location) 'scripts/qa-ep-file.ps1')
      $params = @{ Directory=$env:RR_QA_TEST_ROOT; DefaultName='default.xlsx'; Stage='${stage}'; Period='2026-11';
        DocumentName='${stem}01'; Data=([byte[]](1,2)) }
      $firstId = [guid]::NewGuid().ToString()
      $a = Resolve-EpWorkbookFile @params -ReportId $firstId
      $b = Resolve-EpWorkbookFile @params -ReportId ([guid]::NewGuid().ToString())
      $retry = Resolve-EpWorkbookFile @params -ReportId $firstId
      @($a,$b,$retry) | ConvertTo-Json -Compress
    `
    const { stdout } = await promisify(execFile)('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand',
      Buffer.from(script, 'utf16le').toString('base64')], { env: { ...process.env, RR_QA_TEST_ROOT: root }, windowsHide: true })
    expect(JSON.parse(stdout)).toEqual(['03', '04', '03'].map(n => join(folder, stem + n + '.xlsx')))
    expect(await readFile(join(folder, stem + '01.xlsx'), 'utf8')).toBe('user workbook')
    expect(await readdir(folder)).toHaveLength(3)
  } finally { await rm(root, { recursive: true, force: true }) }
}, 30000)

function readCover(path: string): Promise<WorkbookFile> {
  return new Promise((resolveCover, reject) => {
    const worker = new Worker(resolve('scripts/qa-workbook-cover.cjs'), { workerData: path })
    worker.once('message', resolveCover)
    worker.once('error', reject)
  })
}
