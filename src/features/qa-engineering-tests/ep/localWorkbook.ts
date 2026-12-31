import { exportPaperReport, loadPaperTemplate } from '../paper/report'
import { exportSaltReport, loadSaltTemplate } from '../salt/report'
import { exportApplication, exportEpReport, loadEpAssets } from './report'
import { applicationName } from '../applications/application'
import { epReportName, reportDownloadSeries } from './reportName'
import { withApplicationCover } from '../applications/reportWorkbook'
import type { ApplicationForm } from '../applications/application'
import type { EpFormat, EpReportData, QaEngineeringTestStage, ReportExport, WorkbookFile } from '../types'

export interface StageWorkbook {
  kind?: EpReportData['kind']
  id: string
  documentName: string
  stage: QaEngineeringTestStage
  format: EpFormat
  name: string
  sku: string
  customer: string
  source: string
  quantity: string
}

async function requestStageFiles<T extends { action: string } | { id: string; reopen: true }>(request: T) {
  if (!import.meta.env.DEV || !['localhost', '127.0.0.1', '[::1]'].includes(location.hostname))
    throw new Error('请在本机 Windows 工作台打开 WPS 表格。')
  const response = await fetch('/__local/qa-ep-wps', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(request),
  })
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(result.message || '本机 WPS 文件服务暂时不可用，请重试。')
  return result
}

export interface ApplicationFile {
  path: string
  message: string
}

function applicationFile({ status, path }: { status?: string; path?: string }, saveOnly: boolean): ApplicationFile {
  if (status === 'desktop-unavailable') throw new Error('请在已登录的 Windows 桌面启动工作台后再打开申请表。')
  if (status === 'missing') throw new Error('原申请表已移动或删除，请在新位置打开，或下载页面副本。')
  if (typeof path === 'string' && /\.xlsx$/i.test(path)) {
    if (status === 'opened') return { path, message: `已用 WPS 打开，保存位置为 ${path}` }
    if (status === 'launched') return { path, message: `已请求 WPS 打开 ${path}` }
    if (status === 'saved') return { path, message: saveOnly ? `已保存到 ${path}` : `申请表已保存，请用 WPS 打开 ${path}` }
    if (status === 'readonly') return { path, message: `WPS 以只读方式打开了 ${path}，请关闭占用文件的窗口后重开。` }
  }
  throw new Error('未能确认申请表文件，请检查桌面「EP测试报告」中的部门申请表。')
}

export async function createEngineeringApplication(application: ApplicationForm, id: string, saveOnly: boolean) {
  return applicationFile(await requestStageFiles({ action: 'create-engineering-application', application, id, saveOnly }), saveOnly)
}

export async function openEngineeringApplication(id: string) {
  // Reopen the registered workbook, including any edits subsequently made in WPS.
  return applicationFile(await requestStageFiles({ id, reopen: true }), false)
}

export async function downloadApplicationCopy(form: ApplicationForm) {
  const bytes = exportApplication(form, await loadEpAssets('application'))
  downloadWorkbook(bytes, applicationName(form) + '.xlsx')
}

export async function stageWorkbook(request: { id: string; action: 'pick' | 'convert'; sourceStage?: QaEngineeringTestStage; targetStage?: QaEngineeringTestStage; sourceId?: string }): Promise<StageWorkbook | null> {
  const result = await requestStageFiles(request)
  if (!result?.id && result?.status !== 'cancelled') throw new Error('未收到本机 WPS 文件，请重试。')
  return result.status === 'cancelled' ? null : result
}

const pairKey = (sourceId: string) => 'rr.qa.pending-stage-pair:' + sourceId

export async function convertWorkbookPair(sourceId: string, sourceStage: QaEngineeringTestStage): Promise<StageWorkbook[]> {
  const key = pairKey(sourceId)
  function prepare(): { id: string; ppId: string } {
    const previous = localStorage.getItem(key)
    if (previous) {
      const { id, ppId } = JSON.parse(previous)
      return { id, ppId }
    }
    const pending = { id: newWorkbookId(), ppId: newWorkbookId() }
    localStorage.setItem(key, JSON.stringify(pending))
    return pending
  }
  const pending = navigator.locks ? await navigator.locks.request(key, prepare) : await prepare()
  const { files } = await requestStageFiles({ action: 'convert-pair', sourceStage, sourceId, ...pending })
  if (!Array.isArray(files) || files.length !== 2 || files[0]?.stage !== 'FEP' || files[0].id !== pending.id
      || files[1]?.stage !== 'PP' || files[1].id !== pending.ppId)
    throw new Error('还未收到完整的 FEP 和 PP 两份表格，请重试。')
  return files
}

export function completeWorkbookPair(sourceId: string, id: string) {
  const key = pairKey(sourceId)
  const pending = localStorage.getItem(key)
  if (pending && JSON.parse(pending).id === id) localStorage.removeItem(key)
}

export async function getWorkbookFiles(ids: string[]): Promise<Record<string, WorkbookFile>> {
  const response = await fetch('/__local/qa-ep-wps', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'workbook-files', ids }),
  })
  if (!response.ok) throw new Error('暂时无法连接本机工作表服务。')
  return response.json()
}

export function newWorkbookId() {
  const now = new Date()
  const two = (value: number) => String(value).padStart(2, '0')
  const date = [now.getFullYear(), two(now.getMonth() + 1), two(now.getDate())].join('')
  const time = [now.getHours(), now.getMinutes(), now.getSeconds()].map(two).join('')
  const random = crypto.getRandomValues(new Uint8Array(16))
  random[6] = (random[6]! & 15) | 64
  random[8] = (random[8]! & 63) | 128
  const hex = Array.from(random, byte => byte.toString(16).padStart(2, '0')).join('')
  return `${date}-${time}-${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

export async function openLocalWorkbook(id: string, report: ReportExport, reopen = false, preview = false, expectedDigest?: string): Promise<{ linked: boolean; readyToOpen?: boolean; documentName?: string; message: string }> {
  if (!reopen && !report.documentName) report = { ...report, documentName: epReportName(report) }
  const filename = (report.documentName || report.format || `EP全面测试报告-${id}`) + '.xlsx'
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)
  if (local) {
    const response = await fetch('/__local/qa-ep-wps', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(reopen ? { id, reopen, preview, expectedDigest } : { id, report, prepare: true }),
    })
    if (response.ok && response.headers.get('Content-Type')?.includes('application/json')) {
      const { status, path } = await response.json()
      const documentName = typeof path === 'string' ? path.split(/[\\/]/).pop()?.replace(/\.xlsx$/i, '') : undefined
      if (status === 'changed') throw new Error('工作表在送审后有修改，请核对原文件。')
      if (preview && ['opened', 'readonly', 'launched'].includes(status)) {
        const name = documentName?.replace(/^只读预览-[0-9a-f]{8}-/i, '')
        const label = name ? name + '.xlsx' : filename
        const action = status === 'launched' ? '已请求 WPS 打开' : '已用 WPS 打开'
        return { linked: true, message: `${action}「${label}」的只读预览。` }
      }
      if (status === 'prepared') return { linked: true, readyToOpen: true, documentName, message: '工作簿已保存在本机。' }
      if (status === 'opened') return { linked: true, documentName, message: `已用 WPS 打开。文件保存在 ${path}` }
      if (status === 'launched') return { linked: true, documentName, message: `已请求 WPS 打开 ${path}。` }
      if (status === 'saved') return { linked: true, documentName, message: `文件已保存，WPS 未能启动。请用 WPS 打开 ${path}` }
      if (status === 'readonly') return { linked: true, documentName, message: `WPS 以只读方式打开了 ${path}，编辑后请另存为。` }
      if (status === 'missing') throw new Error(`请从移动后的位置用 WPS 打开 ${path?.split(/[\\/]/).pop() || filename}。`)
      if (status === 'desktop-unavailable' || status === 'download')
        throw new Error('工作台未连接到 Windows 桌面。请在已登录的桌面启动本机工作台，再点「用 WPS 填写」。')
      throw new Error('无法确认 WPS 打开状态，请查看桌面「EP测试报告」文件夹。')
    }
    throw new Error('本机 WPS 服务暂时不可用，请在 Windows 桌面启动本机工作台后重试。')
  }
  if (reopen) return { linked: false, message: `请在本机用 WPS 继续打开之前保存的 ${filename}。` }
  const data = report.kind === 'salt-spray'
    ? exportSaltReport(report, await loadSaltTemplate())
    : report.kind === 'paper' ? exportPaperReport(report, await loadPaperTemplate())
      : exportEpReport(report, await loadEpAssets(report.format))
  await downloadReportWorkbook(withApplicationCover(report, data, await loadEpAssets('application')), filename, report.cover?.factoryId)
  return { linked: false, message: report.kind
    ? '已下载工作簿，请使用 WPS 打开。'
    : '已下载工作簿。可在本机工作台打开对应阶段的「转换 FEP/PP」，点击「选择文件」登记原表。' }
}

// Browser downloads have no access to the desktop WPS file index. Allocate
// the sequence at download time, after the workbook has been built successfully.
export async function downloadReportWorkbook(data: Uint8Array, filename: string, factory = '') {
  const series = reportDownloadSeries(filename, factory)
  if (!series) return downloadWorkbook(data, filename)
  const save = () => {
    const next = series.next()
    downloadWorkbook(data, next.filename)
    try { localStorage.setItem(series.key, String(next.sequence)) } catch { /* The browser handles conflicts. */ }
  }
  if (navigator.locks) await navigator.locks.request(series.key, save)
  else save()
}

export function downloadWorkbook(data: Uint8Array, filename: string) {
  const url = URL.createObjectURL(new Blob([new Uint8Array(data)], {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 30000)
}
