import { spawn } from 'node:child_process'
import { access, open, readFile } from 'node:fs/promises'
import type { IncomingMessage } from 'node:http'
import { createRequire } from 'node:module'
import { basename, join } from 'node:path'
import { unzipSync } from 'fflate'
import type { Plugin, ViteDevServer } from 'vite'
import { epWorkbookName, epWorkbookNameError } from '../src/features/qa-engineering-tests/ep/workbookName'
import { stageCopyName } from '../src/features/qa-engineering-tests/ep/reportName'
import { applicationName, blankApplication, isApplication, validTestPlan, type ApplicationForm } from '../src/features/qa-engineering-tests/applications/application'
import { isApplicationFactory } from '../src/features/qa-engineering-tests/applications/factory'
import type { EpReportData, QaEngineeringTestStage, ReportExport } from '../src/features/qa-engineering-tests/types'
import { readStageWorkbook } from './qa-stage-workbook'
import { installPhoneRelay } from './qa-phone/relay'
import { WorkbookFiles, workingPath, workbookIdPattern as idPattern } from './qa-workbook-files'
import { randomUUID } from 'node:crypto'
import { Worker } from 'node:worker_threads'

const endpoint = '/__local/qa-ep-wps'
const maxBytes = 16 * 1024 * 1024
const localPeers = new Set(['::1', '127.0.0.1', '::ffff:127.0.0.1'])

function localRequest(req: IncomingMessage) {
  const host = req.headers.host ?? ''
  return localPeers.has(req.socket.remoteAddress ?? '')
    && /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i.test(host)
    && [`http://${host}`, `https://${host}`].includes(req.headers.origin ?? '')
    && !req.headers.forwarded && !req.headers['x-forwarded-for']
}

function valuesMatch(obj: unknown, predicate: (value: unknown) => boolean) {
  return obj !== null && typeof obj === 'object' && !Array.isArray(obj)
    && Object.values(obj).every(predicate)
}
function isReport(obj: unknown): obj is ReportExport {
  if (!obj || typeof obj !== 'object') return false
  const { cover } = obj as ReportExport
  if (cover !== undefined && (!cover || !isApplicationFactory(cover.factoryId)
    || (cover.testPlan !== undefined && !validTestPlan(cover.testPlan)))) return false
  const { cells, checks, photos, documentName, format, kind } = obj as Record<string, unknown>
  return (documentName === undefined || (typeof documentName === 'string'
      && documentName === epWorkbookName(documentName) && !epWorkbookNameError(documentName)))
    && (kind === undefined || ((kind === 'salt-spray' || kind === 'paper') && format === '01'))
    && (format === undefined || format === '01' || format === '02')
    && valuesMatch(cells, v => typeof v === 'string' && v.length <= 32767)
    && valuesMatch(checks, v => typeof v === 'boolean')
    && valuesMatch(photos, v => typeof v === 'string' && /^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(v))
}

async function generateWorkbook(server: ViteDevServer, report: ReportExport) {
  const [body, assets, module] = await Promise.all([
    generateReportBody(server, report),
    readAssets(server, 'applications', 'silverlit-engineering.xlsx'),
    server.ssrLoadModule('/src/features/qa-engineering-tests/applications/reportWorkbook.ts'),
  ])
  const { JSDOM } = createRequire(import.meta.url)('jsdom')
  const dom = new JSDOM('')
  try { return Buffer.from(module.withApplicationCover(report, body, assets, dom.window)) }
  finally { dom.window.close() }
}

async function generateReportBody(server: ViteDevServer, report: EpReportData) {
  if (report.kind) {
    const paper = report.kind === 'paper'
    const directory = paper ? 'paper' : 'salt'
    const [template, module] = await Promise.all([
      readFile(join(server.config.root, `src/features/qa-engineering-tests/${directory}/silverlit-${directory}-01.xlsx`)),
      server.ssrLoadModule(`/src/features/qa-engineering-tests/${directory}/report.ts`),
    ])
    const { JSDOM } = createRequire(import.meta.url)('jsdom')
    const dom = new JSDOM('')
    try { return Buffer.from((paper ? module.exportPaperReport : module.exportSaltReport)(report, template, dom.window)) }
    finally { dom.window.close() }
  }
  return generateEpWorkbook(server, { report })
}

async function readAssets(server: ViteDevServer, directory: string, filename: string) {
  const dir = join(server.config.root, 'src/features/qa-engineering-tests', directory)
  const [source, variants] = await Promise.all([readFile(join(dir, filename)), readFile(join(dir, 'checkbox-variants.zip'))])
  return { template: unzipSync(source), variants: unzipSync(variants) }
}

async function generateEpWorkbook(server: ViteDevServer, input: { report: EpReportData } | { form: ApplicationForm }) {
  const directory = 'form' in input ? 'applications' : input.report.format === '02' ? 'ep/02' : 'ep'
  const filename = 'form' in input ? 'silverlit-engineering.xlsx' : input.report.format === '02' ? '02.xlsx' : 'silverlit-ep.xlsx'
  const [assets, module] = await Promise.all([
    readAssets(server, directory, filename),
    server.ssrLoadModule('/src/features/qa-engineering-tests/ep/report.ts'),
  ])
  const { JSDOM } = createRequire(import.meta.url)('jsdom')
  const dom = new JSDOM('')
  try {
    return Buffer.from('form' in input
      ? module.exportApplication(input.form, assets, dom.window)
      : module.exportEpReport(input.report, assets, dom.window))
  } finally {
    dom.window.close()
  }
}

function launch(root: string, id: string, data?: Buffer, documentName?: string, mode?: 'ResolveOnly' | 'PickSource' | 'SaveOnly' | 'ReadOnlyPreview' | 'ReportDirectory', options?: { expectedDigest?: string; stage?: QaEngineeringTestStage | '盐雾' | '水溶模胶纸老化跌落' | '部门申请表' }): Promise<string> {
  return new Promise((resolve, reject) => {
    const script = join(root, 'scripts/open-qa-ep-wps.ps1')
    const args = ['-NoProfile', '-STA', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', script, '-ReportId', id]
    if (mode) args.push('-' + mode)
    if (options?.expectedDigest) args.push('-ExpectedDigest', options.expectedDigest)
    if (options?.stage) args.push('-Stage', options.stage)
    if (!data) args.push('-Reopen')
    else if (documentName) args.push('-NameBase64', Buffer.from(documentName, 'utf8').toString('base64'))
    const child = spawn('powershell.exe', args, { windowsHide: true, timeout: mode === 'PickSource' ? 300000 : 60000 })
    let output = ''
    child.stdout.setEncoding('utf8').on('data', chunk => { output += chunk })
    child.stderr.resume()
    child.stdin.on('error', (error: NodeJS.ErrnoException) => {
      if (!['EPIPE', 'EOF'].includes(error.code ?? '')) reject(error)
    })
    child.on('error', reject)
    child.on('close', code => {
      if (code !== 0) { reject(new Error('无法启动 WPS')); return }
      try { JSON.parse(output); resolve(output.trim()) } catch (error) { reject(error) }
    })
    child.stdin.end(data?.toString('base64'))
  })
}

interface StageOperation {
  id: string
  sourceId?: string
  sourceStage?: QaEngineeringTestStage
  targetStage?: QaEngineeringTestStage
  ppId?: string
  action: 'pick' | 'convert' | 'convert-pair'
}

export async function stageOperation(root: string, input: StageOperation) {
  const picking = !input.sourceId
  const original = JSON.parse(await launch(root, input.sourceId || input.id, undefined, undefined, picking ? 'PickSource' : 'ResolveOnly'))
  if (original.status === 'cancelled') return original
  const pair = input.action === 'convert-pair'
  const outputs = new Map<QaEngineeringTestStage, string>()
  if (pair && original.directory) {
    for (const [stage, id] of [['FEP', input.id], ['PP', input.ppId!]] as const) {
      const target = await workingPath(original.directory, id)
      try { await access(target); outputs.set(stage, target) }
      catch (error) { if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error }
    }
  }
  // After an interrupted conversion, use the completed sibling to finish the same pair.
  const existing = outputs.entries().next().value
  if (!existing && !['selected', 'saved'].includes(original.status)) throw new Error('找不到原表，请选择本机已保存的 WPS 文件。')
  const readBytes = async (path: string) => {
    const file = await open(path, 'r')
    try {
      if ((await file.stat()).size > 64 * 1024 * 1024) throw new Error('目前支持 64 MB 以内的全面测试表格。')
      return await file.readFile()
    } finally { await file.close() }
  }
  const source = await readBytes(existing?.[1] ?? original.path)
  const { JSDOM } = createRequire(import.meta.url)('jsdom')
  const dom = new JSDOM('')
  try {
    const workbook = readStageWorkbook(source, dom.window, picking && !input.sourceStage)
    const { copy, ...summary } = workbook
    if (existing && summary.stage !== existing[0]) throw new Error('已生成的副本阶段已更改，请核对后重试。')
    if (!existing && input.sourceStage && summary.stage !== input.sourceStage) throw new Error(`原表首页勾选的是 ${summary.stage}，请切换到对应阶段后再转换。`)
    const name = basename(original.path, '.xlsx')
    if (picking) {
      if (typeof original.id === 'string' && idPattern.test(original.id)) return { ...summary, id: original.id, documentName: name }
      const safeName = epWorkbookNameError(name) ? summary.format : name
      const saved = JSON.parse(await launch(root, input.id, source, safeName, 'SaveOnly', { stage: summary.kind === 'paper' ? '水溶模胶纸老化跌落' : summary.kind === 'salt-spray' ? '盐雾' : summary.stage }))
      if (saved.status !== 'saved') throw new Error('未能保存选中的原表。')
      return { ...summary, id: input.id, documentName: basename(saved.path, '.xlsx') }
    }
    const dir = join(root, 'src/features/qa-engineering-tests/ep', summary.format === '02' ? '02' : '')
    const [template, variants] = await Promise.all([readFile(join(dir, summary.format === '02' ? '02.xlsx' : 'silverlit-ep.xlsx')), readFile(join(dir, 'checkbox-variants.zip'))])
    async function save(id: string, stage: QaEngineeringTestStage) {
      const existingPath = outputs.get(stage)
      if (existingPath) {
        const saved = existingPath === existing?.[1] ? workbook : readStageWorkbook(await readBytes(existingPath), dom.window)
        if (saved.stage !== stage) throw new Error('已生成的副本阶段已更改，请核对后重试。')
        const { copy: _copy, ...metadata } = saved
        return { ...metadata, id, documentName: basename(existingPath, '.xlsx') }
      }
      const bytes = stage === summary.stage ? source : copy(stage, unzipSync(template), unzipSync(variants))
      const saved = JSON.parse(await launch(root, id, bytes, stageCopyName(name, stage, summary), 'SaveOnly', { stage }))
      if (saved.status !== 'saved') throw new Error('未能保存 ' + stage + ' 工作簿，请重试。')
      return { ...summary, stage, id, documentName: basename(saved.path, '.xlsx') }
    }
    if (pair) {
      if (input.sourceStage === 'PP') {
        const pp = await save(input.ppId!, 'PP')
        return { files: [await save(input.id, 'FEP'), pp] }
      }
      return { files: [await save(input.id, 'FEP'), await save(input.ppId!, 'PP')] }
    }
    return save(input.id, input.targetStage!)
  } finally { dom.window.close() }
}

export function qaEpWpsPlugin(): Plugin {
  return {
    name: 'local-qa-ep-wps',
    configureServer(server) {
      installPhoneRelay(server, localRequest)
      const pendingPairs = new Map<string, ReturnType<typeof stageOperation>>()
      let store: Promise<WorkbookFiles> | undefined
      function files() {
        return store ??= (async () => {
          const probe = '20000101-000000-' + randomUUID()
          const directory = JSON.parse(await launch(server.config.root, probe, undefined, undefined, 'ReportDirectory'))
          if (directory.status !== 'directory') throw new Error('当前服务无法访问交互式 Windows 桌面。')
          return new WorkbookFiles(directory.path, path => new Promise((resolve, reject) => {
            const worker = new Worker(join(server.config.root, 'scripts/qa-workbook-cover.cjs'), { workerData: path })
            worker.once('message', resolve)
            worker.once('error', reject)
            worker.once('exit', () => reject(new Error('封面读取已结束。')))
          }))
        })().catch(error => { store = undefined; throw error })
      }
      server.middlewares.use(async (req, res, next) => {
        if (req.url !== endpoint) return next()
        res.setHeader('Content-Type', 'application/json; charset=utf-8')
        res.setHeader('Cache-Control', 'no-store')
        if (process.platform !== 'win32') { res.writeHead(404).end('{}'); return }
        if (!localRequest(req)) { res.writeHead(403).end('{}'); return }
        if (req.method !== 'POST') { res.writeHead(405).end('{}'); return }
        if (req.headers['content-type']?.split(';')[0] !== 'application/json') { res.writeHead(415).end('{}'); return }
        let input
        try {
          const chunks: Buffer[] = []
          let size = 0
          for await (const chunk of req) {
            size += chunk.length
            if (size > maxBytes) { res.writeHead(413).end('{}'); return }
            chunks.push(chunk)
          }
          input = JSON.parse(Buffer.concat(chunks).toString())
        } catch { res.writeHead(400).end('{}'); return }
        if (input?.action === 'workbook-files') {
          if (!Array.isArray(input.ids) || input.ids.length > 100 || !input.ids.every((id: unknown) => typeof id === 'string' && idPattern.test(id))) {
            res.writeHead(400).end('{}'); return
          }
          try {
            const current = await files()
            const entries = []
            for (const id of new Set<string>(input.ids)) {
              const status = await current.get(id).catch(() => ({ error: '暂时无法读取本机工作簿。' }))
              entries.push([id, status])
            }
            res.end(JSON.stringify(Object.fromEntries(entries)))
          } catch (e) {
            const message = e instanceof Error ? e.message : '无法访问 WPS 工作表目录。'
            server.config.logger.warn('WPS 工作表服务：' + message)
            res.writeHead(503).end(JSON.stringify({ message }))
          }
          return
        }
        if (input?.action === 'create-engineering-application') {
          // Older tabs request a fresh blank cover without a form or workbook ID.
          const blank = input.application === undefined
          const form = blank ? blankApplication('') : input.application
          const id = blank ? new Date().toISOString().slice(0, 19).replace(/[-:]/g, '').replace('T', '-') + '-' + randomUUID() : input.id
          if (!isApplication(form) || typeof id !== 'string' || !idPattern.test(id)
            || (!blank && typeof input.saveOnly !== 'boolean')) {
            res.writeHead(400).end(JSON.stringify({ message: '请检查申请部门、交办日期和文档名称。' }))
            return
          }
          try {
            const workbook = await generateEpWorkbook(server, { form })
            res.end(await launch(server.config.root, id, workbook, applicationName(form),
              input.saveOnly ? 'SaveOnly' : undefined, { stage: '部门申请表' }))
          } catch {
            res.writeHead(503).end(JSON.stringify({ message: '未能打开申请表，请检查桌面「EP测试报告」目录和 WPS。' }))
          }
          return
        }
        if (!input || typeof input.id !== 'string' || !idPattern.test(input.id)) {
          res.writeHead(400).end('{}'); return
        }
        if (['pick', 'convert', 'convert-pair'].includes(input.action)) {
          const stages = ['EP', 'FEP', 'PP']
          const hasSource = typeof input.sourceId === 'string' && idPattern.test(input.sourceId) && input.sourceId !== input.id
          const valid = input.action === 'convert-pair'
            ? hasSource && stages.includes(input.sourceStage)
              && typeof input.ppId === 'string' && idPattern.test(input.ppId) && input.ppId !== input.id && input.ppId !== input.sourceId
            : input.action === 'pick'
            ? input.sourceId === undefined && (input.sourceStage === undefined || stages.includes(input.sourceStage))
            : stages.includes(input.sourceStage) && stages.includes(input.targetStage) && input.sourceStage !== input.targetStage
              && [input.sourceStage, input.targetStage].includes('EP') && hasSource
          if (!valid) { res.writeHead(400).end('{}'); return }
          try {
            let operation
            if (input.action === 'convert-pair') {
              const key = [input.sourceId, input.sourceStage, input.id, input.ppId].join('/')
              operation = pendingPairs.get(key)
              if (!operation) {
                operation = stageOperation(server.config.root, input).finally(() => pendingPairs.delete(key))
                pendingPairs.set(key, operation)
              }
            } else operation = stageOperation(server.config.root, input)
            const result = await operation
            res.end(JSON.stringify(result))
          }
          catch (error) {
            const message = error instanceof Error && /[\u4e00-\u9fff]/.test(error.message) ? error.message : '无法读取这份全面测试表格，请先在 WPS 保存为 .xlsx 后重试。'
            res.writeHead(422).end(JSON.stringify({ message }))
          }
          return
        }
        if (input.action !== undefined) { res.writeHead(400).end('{}'); return }
        if (input.expectedDigest !== undefined && (input.preview !== true || input.reopen !== true || typeof input.expectedDigest !== 'string' || !/^[a-f0-9]{64}$/.test(input.expectedDigest))) {
          res.writeHead(400).end('{}'); return
        }
        if (input.reopen !== true && !isReport(input.report)) { res.writeHead(400).end('{}'); return }
        try {
          const data = input.reopen === true ? undefined : await generateWorkbook(server, input.report)
          if (data) {
            const stage = input.report.kind === 'paper' ? '水溶模胶纸老化跌落' : input.report.kind === 'salt-spray' ? '盐雾' : input.report.checks[2] ? 'FEP' : input.report.checks[3] ? 'PP' : 'EP'
            const saved = JSON.parse(await launch(server.config.root, input.id, data, input.report.documentName || input.report.format, 'SaveOnly', { stage }))
            if (saved.status !== 'saved') { res.end(JSON.stringify(saved)); return }
            if (input.prepare === true) { res.end(JSON.stringify({ ...saved, status: 'prepared' })); return }
          }
          res.end(await launch(server.config.root, input.id, undefined, undefined,
            input.preview === true && input.reopen === true ? 'ReadOnlyPreview' : undefined, { expectedDigest: input.expectedDigest }))
        } catch (error) {
          server.config.logger.warn(`EP WPS: ${error instanceof Error ? error.message : '操作失败'}`)
          res.writeHead(503).end('{}')
        }
      })
    },
  }
}
