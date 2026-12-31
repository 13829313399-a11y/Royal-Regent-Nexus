import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import { isApplicationFactory } from './factory'
import { epWorkbookName, epWorkbookNameError } from '../ep/workbookName'
import { reportName } from '../ep/reportName'
import { shanghaiToday } from '../catalog'
import { validPhotoNotes, validTransportPhotos, type PhotoNotes, type TransportPhoto } from './transportPhotos'
import {
  transportChecks, transportStructure, validTransportMerges, validTransportOmissions, validTransportRows,
  type TransportInsert, type TransportMerge,
} from './transportStructure'

export { transportChecks }

export const departments = ['工程部', '运输部', '业务部'] as const
export const toyTypes = ['功能玩具', '无功能玩具', '塑胶功能玩具', '塑胶无功能玩具'] as const
// Store the display name with the sheet so removing a preset never breaks its history.
export interface CustomToyType { id: string; name: string }
export type BuiltInToyType = typeof toyTypes[number]
export type ToyType = BuiltInToyType | CustomToyType
// Keep the original keys for saved applications and per-type test settings.
export const builtInToyName = (type: BuiltInToyType) =>
  type === '功能玩具' || type === '无功能玩具' ? type + '（毛绒）' : type
export const toyName = (type?: ToyType) => typeof type === 'string' ? builtInToyName(type) : type?.name
export const toyKey = (type?: ToyType) => typeof type === 'string' ? type : type?.id
export const stages = ['EP', 'FEP', 'PP', 'PS', '其它'] as const
export const standards = ['ASTM', 'EN71', '客户标准', '本厂标准', '其它'] as const
export const verdictOptions = [
  { id: 13, value: 'ACC', label: 'Accept=Acc(合格)' },
  { id: 14, value: 'Rej', label: 'Reject=Rej(不合格)' },
  { id: 15, value: '参考', label: 'For.REF Only=Ref(参考)' },
] as const
export type Verdict = typeof verdictOptions[number]['value']
export type VerdictFills = Partial<Record<Verdict, string>>

export function verdictInk(fill: string) {
  const linear = (offset: number) => {
    const channel = parseInt(fill.slice(offset, offset + 2), 16) / 255
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * linear(1) + 0.7152 * linear(3) + 0.0722 * linear(5) > 0.179 ? '#000000' : '#ffffff'
}

// A local report conclusion is independent of test order review and approval.
export const blankSignOff = { verdict: '', tester: '', reviewer: '', reportDate: '' } as const

// Control IDs are stable across saved applications. The order here is the
// printed order starting at A19 and G19, independent of the order added in WPS.
export const saltFogId = 42
export const saltWaterId = 53
export const otherReliabilityId = 45
export const otherSafetyId = 38
export const safetyTests = [
  [57, '外观', 'AESTHETICS'], [47, '拉力', 'TENSION'], [16, '压力', 'COMPRESSION'],
  [17, '屈曲', 'FLEXURE'], [18, '扭力', 'TORQUE'], [19, '咬力', 'BITE'],
  [20, '冲击', 'IMPACT'], [46, '投掷', 'TOY DROP'], [21, '利角', 'SHARP POINT'],
  [22, '利边', 'SHARP EDGE'], [23, '细小物体', 'SMALL PARTS'], [58, '摇铃', 'RATTLE GAUGES'],
  [59, '燃烧', 'FLAMMABILITY'], [25, '噪音', 'NOISE'], [26, '电池箱', 'BATTERY BOX'],
  [27, '反向极性', 'REVERSE POLARITY'], [60, '耐压', 'HIPOT'], [61, '假手指', 'FINGER PROBE'],
  [12, '高/低电压', 'HIGH/LOW VOLTAGE'], [62, '抛射物', 'PROJECTILE'],
  [63, '纸箱爆破', 'CARTON BLASTING RESISTANCE'], [64, '升温', 'TEMPERATURE RISE TEST'],
  [28, '电流测试', 'CURRENT TEST'], [11, '寿命', 'LIFE'], [otherSafetyId, '其它', 'OTHERS'],
] as const
export const reliabilityTests = [
  [29, '外观', 'AESTHETICS'], [30, '功能', 'FUNCTION'], [31, '运输', 'TRANSIT'],
  [32, '掷箱', 'CARTON DROP'], [33, '扭力', 'TORQUE'], [36, '投掷', 'TOY DROP'],
  [49, '压箱', 'CARTON COMPRESSION'], [34, '拉力', 'TENSION'], [37, '压力', 'COMPRESSION'],
  [50, '屈曲', 'FLEXURE'], [35, '界油', 'ADHESION'], [51, '擦油', 'ABRASION'],
  [39, '老化', 'AGING'], [40, '冷冻', 'FREEZING'], [41, '冷热', 'PRE-CONDITIONING'],
  [52, '湿度', 'HUMIDITY'], [saltWaterId, '盐水', 'SALT WATER'], [saltFogId, '盐雾', 'SALT FOG'],
  [43, '硬度', 'HARDNESS'], [54, '电流', 'ELECTRICAL CHARACTERISTICS'], [24, '寿命', 'LIFE'],
  [55, '内阻', 'INNER RESISTANCE'], [56, '操作力度', 'OPERATION FORCE'],
  [44, '生熟度', 'The domestic rubber'], [48, '温升', ''], [otherReliabilityId, '其它', 'OTHERS'],
] as const

export const testGroups = [
  {
    title: '安全性',
    items: safetyTests.map(([id, label], index) => [id, label, 'E' + (19 + index)] as const),
  },
  {
    title: '可靠性',
    items: reliabilityTests.map(([id, label], index) => [id, label, 'K' + (19 + index)] as const),
  },
] as const

// Match both columns by exact name. Each row keeps its own ID and measurement cells.
// Safety 电流测试 is preset, while reliability 电流 remains a manual choice.
const allToyItems = [...testGroups[0].items, ...testGroups[1].items]
const commonNames = ['外观', '功能', '扭力', '投掷', '拉力', '老化']
const functionalNames = [...commonNames, '寿命', '界油', '电流测试']
const commonToyItems = allToyItems.filter(([, label]) => commonNames.includes(label))
const functionalToyItems = allToyItems.filter(([, label]) => functionalNames.includes(label))
export const toyTestItems = {
  功能玩具: functionalToyItems,
  无功能玩具: commonToyItems,
  塑胶功能玩具: functionalToyItems,
  塑胶无功能玩具: commonToyItems,
}

export const resultCell = (sample: string) => (sample.startsWith('E') ? 'F' : 'L') + sample.slice(1)

export function sampleQuantity(value: string) {
  const number = value.trim()
  return /^\d+$/.test(number) ? number + 'pcs' : value
}

export const fields = {
  reportNumber: 'K4', product: 'B6', sku: 'E6', customer: 'H6', applicant: 'K6',
  date: 'B8', quantity: 'E8', age: 'H8', department: 'K8', description: 'B10', remarks: 'A46',
  tester: 'B50', reviewer: 'F50', reportDate: 'J50',
} as const

export type TestEntry = number | { id: number; name: string }
export type TestPlan = [TestEntry[], TestEntry[]]
export type TransportColumn = 'M' | 'N' | 'O' | 'P' | 'Q' | 'R' | 'S'
// The first part keeps its original field (and any link to the cover).
// Additional parts are independent, ordered values to its right.
export type TransportRow = Partial<Record<TransportColumn, string>> & {
  splits?: Partial<Record<TransportColumn, string[]>>
  // Index zero is the main cell, then one entry per split. Null uses the default font.
  colors?: Partial<Record<TransportColumn, (string | null)[]>>
}

export interface ApplicationForm {
  factoryId?: ProductionFactoryContextId
  // Missing on legacy records and when the factory template is used.
  companyHeading?: string
  testPlan?: TestPlan
  layoutVersion?: 2 | 3
  toyType?: ToyType
  reportNumber: string
  verdict: '' | Verdict
  verdictFills?: VerdictFills
  tester: string
  reviewer: string
  reportDate: string
  department: string
  product: string
  sku: string
  customer: string
  applicant: string
  date: string
  quantity: string
  age: string
  description: string
  remarks: string
  documentName: string
  stage: string
  standards: string[]
  items: number[]
  samples: Record<string, string>
  results: Record<string, string>
  // Base checks and test:<control ID> stay independent of the displayed row number.
  transport?: Record<string, TransportRow>
  transportPhotos?: TransportPhoto[]
  transportPhotoNotes?: PhotoNotes
  transportPickMode?: true
  transportOmitted?: string[]
  transportRows?: TransportInsert[]
  transportMerges?: TransportMerge[]
  safetyOtherText: string
  otherText: string
}

export function blankApplication(date: string, factoryId: ProductionFactoryContextId = 'huaxing'): ApplicationForm {
  return {
    factoryId,
    layoutVersion: 3, reportNumber: '', ...blankSignOff,
    department: '工程部', product: '', sku: '', customer: '', applicant: '',
    date, quantity: '', age: '', description: '', remarks: '', documentName: '',
    stage: '', standards: [], items: [], samples: {}, results: {}, safetyOtherText: '', otherText: '',
  }
}

const templates = [safetyTests, reliabilityTests] as const
const catalog = templates.map(group => new Map<number, readonly [number, string, string]>(
  group.map(entry => [entry[0], entry] as const),
))
export const basePlan: TestPlan = [safetyTests.map(([id]) => id), reliabilityTests.map(([id]) => id)]
export const maxTestRows = 128
export const testId = (entry: TestEntry) => typeof entry === 'number' ? entry : entry.id
export const extraRows = (plan?: TestPlan) => plan ? Math.max(26, plan[0].length, plan[1].length) - 26 : 0
export const shiftedRef = (ref: string, extra: number) =>
  Number(ref.slice(1)) >= 45 ? ref[0]! + (Number(ref.slice(1)) + extra) : ref

// Saved quantities keep stable keys even if a preceding test is removed.
// Only the view and spreadsheet use the actual row number.
export function testRows(plan: TestPlan = basePlan) {
  return plan.map((entries, side) => entries.map((entry, index) => {
    const id = testId(entry)
    const original = typeof entry === 'number' ? catalog[side]!.get(entry) : undefined
    const label = typeof entry === 'number' ? original![1] : entry.name
    const caption = original?.[2] ? label + ' ' + original[2] : label
    const sample = testGroups[side]!.items.find(item => item[0] === id)?.[2] ?? (side ? 'K' : 'E') + id
    const row = 19 + index
    return {
      id, label, caption, side, row, sample, result: resultCell(sample),
      sampleRef: (side ? 'K' : 'E') + row, resultRef: (side ? 'L' : 'F') + row,
      titleRef: (side ? 'G' : 'A') + row,
      custom: typeof entry !== 'number',
      other: id === otherSafetyId ? 'safetyOtherText' as const : id === otherReliabilityId ? 'otherText' as const : undefined,
    }
  }))
}
export const testNameKey = (name: string) => name.normalize('NFKC').replace(/\s+/g, '').toLowerCase()

export function isCustomToyType(value: unknown): value is CustomToyType {
  if (!value || typeof value !== 'object' || !('id' in value) || !('name' in value)) return false
  const { id, name } = value
  return typeof id === 'string' && /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/.test(id)
    && validText(name) && name.length <= 40 && name === name.trim() && !!testNameKey(name) && !/[\r\n\t]/.test(name)
    && !toyTypes.some(type => testNameKey(type) === testNameKey(name))
}

export function validTestPlan(plan: unknown): plan is TestPlan {
  if (!Array.isArray(plan) || plan.length !== 2) return false
  const ids = new Set<number>()
  for (const [side, entries] of plan.entries()) {
    if (!Array.isArray(entries) || entries.length > maxTestRows) return false
    for (const entry of entries) {
      if (typeof entry === 'number') {
        if (!catalog[side]!.has(entry)) return false
      } else if (!entry || !Number.isInteger(entry.id) || entry.id <= 64 || entry.id > 64 + 2 * maxTestRows
        || !validText(entry.name) || !entry.name.trim() || entry.name !== entry.name.trim()
        || entry.name.length > 60 || /[\r\n\t]/.test(entry.name)) return false
      const id = testId(entry)
      if (ids.has(id)) return false
      ids.add(id)
    }
  }
  for (const rows of testRows(plan as TestPlan)) {
    const names = new Set<string>()
    for (const row of rows) {
      const keys = [row.label, row.caption].map(testNameKey)
      if (keys.some(key => names.has(key))) return false
      keys.forEach(key => names.add(key))
    }
  }
  return true
}

export function validText(value: unknown): value is string {
  return typeof value === 'string' && value.length <= 32767 && !/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(value)
}

export function validSingleLineText(value: unknown): value is string {
  return validText(value) && /[^\s\p{Default_Ignorable_Code_Point}]/u.test(value)
    && !/[\r\n\t\u0085\u2028\u2029]/.test(value)
}

export function validCompanyHeading(value: unknown): value is string {
  if (!validText(value) || value.length >= 32767) return false
  const lines = value.split('\n')
  return lines.length <= 2 && lines.every(validSingleLineText)
}

// K8 is a label on the application, independent of the current user's saved choices.
export const validDepartment = validSingleLineText

function validEntries(entries: unknown, allowed: Set<string>) {
  return !!entries && typeof entries === 'object' && !Array.isArray(entries)
    && Object.entries(entries).every(([cell, text]) => allowed.has(cell) && validText(text))
}

export function validTransportCount(value: string) {
  return value === '' || (/^\d+$/.test(value) && Number.isSafeInteger(Number(value)))
}

export function hasTransportDetails(form: ApplicationForm, id: number) {
  return Object.entries(form.transport?.['test:' + id] ?? {}).some(([col, value]) => col !== 'colors' && !!value)
}

export function validTransportColor(value: unknown): value is string {
  return typeof value === 'string' && /^#[0-9a-f]{6}$/i.test(value)
}

function validRowColors(value: unknown, row: TransportRow) {
  return !!value && typeof value === 'object' && !Array.isArray(value)
    && Object.entries(value).every(([col, colors]) =>
      /^[M-S]$/.test(col) && Array.isArray(colors)
      && colors.length <= 1 + (row.splits?.[col as TransportColumn]?.length ?? 0)
      && colors.some(validTransportColor) && colors.every(c => c === null || validTransportColor(c)))
}

function validTransport(entries: unknown, itemIds: Set<number>, rows?: TransportInsert[]) {
  if (!entries || typeof entries !== 'object' || Array.isArray(entries)) return false
  const validPart = (col: string, text: unknown) => validText(text) && (!/^[O-Q]$/.test(col) || validTransportCount(text))
  const standalone = new Set([...Object.keys(transportChecks), ...(rows ?? []).map(row => row.key)])
  return Object.entries(entries).every(([key, row]) => {
    const base = standalone.has(key)
    if (!base && (!/^test:[1-9]\d*$/.test(key) || !itemIds.has(Number(key.slice(5))))) return false
    // Linked N/S are owned by the request, so never store a second value.
    return !!row && typeof row === 'object' && !Array.isArray(row)
      && Object.entries(row).every(([col, text]) => {
        if (col === 'colors') return validRowColors(text, row)
        if (col !== 'splits') return (base ? /^[M-S]$/ : /^[MO-R]$/).test(col) && validPart(col, text)
        return !!text && typeof text === 'object' && !Array.isArray(text)
          && Object.entries(text).every(([column, parts]) => /^[M-S]$/.test(column)
            && Array.isArray(parts) && parts.length > 0 && parts.every(value => validPart(column, value)))
      })
  })
}

export function isApplication(value: unknown): value is ApplicationForm {
  if (!value || typeof value !== 'object') return false
  const data = value as ApplicationForm
  if (data.factoryId !== undefined && !isApplicationFactory(data.factoryId)) return false
  if (data.companyHeading !== undefined && !validCompanyHeading(data.companyHeading)) return false
  if (!Object.keys(fields).every(key => validText(data[key as keyof typeof fields]))) return false
  for (const value of [data.date, data.reportDate]) {
    if (!value) continue
    const date = new Date(value + 'T00:00:00Z')
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== value) return false
  }
  const version = data.layoutVersion ?? 1
  if (data.testPlan !== undefined && (version !== 3 || !validTestPlan(data.testPlan))) return false
  const rows = testRows(data.testPlan).flat()
  const itemIds = new Set(rows.map(row => row.id))
  const sampleCells = new Set(rows.map(row => row.sample))
  const resultCells = new Set(rows.map(row => row.result))
  const maxId = version === 1 ? 48 : version === 2 ? 56 : Infinity
  return (data.layoutVersion === undefined || data.layoutVersion === 2 || data.layoutVersion === 3)
    && validDepartment(data.department)
    && (data.toyType === undefined || toyTypes.some(type => type === data.toyType) || isCustomToyType(data.toyType))
    && (data.verdict === '' || verdictOptions.some(option => option.value === data.verdict))
    && (data.verdictFills === undefined || (data.verdictFills !== null && typeof data.verdictFills === 'object'
      && !Array.isArray(data.verdictFills) && Object.entries(data.verdictFills).every(([key, fill]) =>
        verdictOptions.some(option => option.value === key) && typeof fill === 'string' && /^#[0-9a-f]{6}$/i.test(fill))))
    && validText(data.documentName) && !epWorkbookNameError(data.documentName)
    && (data.stage === '' || stages.some(stage => stage === data.stage))
    && Array.isArray(data.standards) && data.standards.every(name => standards.some(s => s === name))
    && Array.isArray(data.items) && data.items.every(id => itemIds.has(id) && id <= maxId)
    && validEntries(data.samples, sampleCells) && validEntries(data.results, resultCells)
    && (data.transportPhotos === undefined || validTransportPhotos(data.transportPhotos))
    && (data.transportPhotoNotes === undefined || validPhotoNotes(data.transportPhotoNotes))
    && (data.transportPickMode === undefined || data.transportPickMode === true)
    && validTransportOmissions(data.transportOmitted, itemIds)
    && validTransportRows(data.transportRows, itemIds)
    && (data.transportRows ?? []).every(row => (row.item === undefined || (row.after === 'check' && validSingleLineText(row.item)))
      && (!data.transportPickMode || (row.after !== 'size' && row.after !== 'weight')))
    && (data.transport === undefined || validTransport(data.transport, itemIds, data.transportRows))
    && validTransportMerges(data, rows)
    && (version === 3 || [...Object.keys(data.samples), ...Object.keys(data.results)]
      .every(ref => Number(ref.slice(1)) <= (/^[EF]/.test(ref) ? 34 : version === 1 ? 35 : 44)))
    && validText(data.safetyOtherText) && validText(data.otherText)
}

// B10 is the request. A checked TRANSIT box, department or filename alone is not.
export function requestsTransportReport(description: string) {
  const text = description.normalize('NFKC').replace(/\s+/g, '').replaceAll('運輸', '运输')
    .replaceAll('測試', '测试').replaceAll('報告', '报告').replaceAll('試驗', '试验')
  const request = /运输(?:[、和及与+\/](?:老化|跌落|掷箱|振动|震箱))*(?:(?:测试|试验)(?:报告)?|报告)/g
  const declined = /(?:不|无需|无须|免|取消|未要求|排除|参考)(?:是|需要?|用|必|含|要求|再|要|做|出具?|生成|安排|进行|提供|附上?|包含|加做|旧|原|本次|该|老化[、和及与+\/]){0,4}$/
  const cancelled = /^(?:已|本次|暂)?(?:取消|不做|无需|不用|免做|不需要|不要求|不出|不生成)/
  let testing = false
  let report: boolean | undefined
  for (const match of text.matchAll(request)) {
    const before = text.slice(Math.max(0, match.index - 32), match.index)
    const end = match.index + match[0].length
    const after = text.slice(end, end + 16)
    const wanted = !declined.test(before) && !cancelled.test(after)
    // An explicit decision about the report takes precedence over a test request.
    if (match[0].endsWith('报告')) report = wanted
    else if (/^[,、;]?(?:无需|不用|不需要|不)(?:出具?|提供|生成)?报告/.test(after)) report = false
    else if (wanted) testing = true
  }
  return report ?? testing
}

export function applicationName(form: ApplicationForm, filledAt = Date.now(), sequence = 1) {
  const manual = epWorkbookName(form.documentName)
  if (manual) return manual
  const day = shanghaiToday(new Date(filledAt))
  if (requestsTransportReport(form.description)) {
    return reportName('transport', { name: form.product, sku: form.sku, customer: form.customer }, day, sequence)
  }
  // Leave room for the stage, date and sequence within the desktop filename limit.
  const part = (text: string, length: number) => text.trim().replace(/[\\/:*?"<>|\r\n\t]/g, '-')
    .slice(0, length).replace(/[\uD800-\uDBFF]$/, '')
  const customer = part(form.customer, 36)
  const sku = part(form.sku.trim().replace(/^[#＃]\s*/, ''), 40)
  const product = part(form.product, 118 - customer.length - sku.length)
  const name = `${customer}${sku}${product}${form.stage}全面测试报告X${day}-${String(sequence).padStart(2, '0')}`
  return epWorkbookNameError(name) ? '_' + name : name
}

// Some empty cells in the original have a fixed red font from an earlier test.
export function applicationCellColor(ref: string, value: string | undefined, medium: 'screen' | 'workbook' = 'screen', extra = 0) {
  if (!value || Number(ref.slice(1)) === 50 + extra) return
  if (/^[EK]\d+$/.test(ref) && Number(ref.slice(1)) >= 19) return '#0136E3'
  if (!/^[FL]\d+$/.test(ref) || Number(ref.slice(1)) < 19) return
  if (!/^(rej(ect)?|fail|不合格)$/i.test(value.trim())) return '#0136E3'
  return medium === 'workbook' ? '#FF0000' : '#D10000'
}

// Old records store samples by physical cell. Follow the original control IDs
// so reordering rows cannot attach an old measurement to a different test.
const oldSafety: number[] = [18, 47, 46, 16, 20, 19, 17, 21, 22, 23, 25, 26, 27, 28, 12, 11]
const oldReliability: number[] = [29, 30, 31, 32, 33, 34, 36, 37, 39, 40, 41, 42, 44, 43, 24, 35, 45]
export function sourceSample(id: number, cell: string, version: ApplicationForm['layoutVersion']) {
  if (version === 3) return cell
  if (cell.startsWith('E')) {
    // 寿命 and 其它 previously shared E34.
    return 'E' + (19 + oldSafety.indexOf(id === otherSafetyId ? 11 : id))
  }
  if (version === 2) return cell
  // 温升 and 其它 (including the salt-water shortcut) previously shared K35.
  return 'K' + (19 + oldReliability.indexOf(id === 48 || id === saltWaterId ? otherReliabilityId : id))
}

export function currentApplication(form: ApplicationForm): ApplicationForm {
  if (form.layoutVersion === 3) return form
  const water = !form.layoutVersion && form.items.includes(otherReliabilityId) && form.otherText.trim() === '盐水'
  const items = form.items.map(id => water && id === otherReliabilityId ? saltWaterId : id)
  const samples: Record<string, string> = {}
  const results: Record<string, string> = {}
  for (const group of testGroups) {
    for (const [id, , cell] of group.items) {
      if (!items.includes(id)) continue
      const old = sourceSample(id, cell, form.layoutVersion)
      if (form.samples[old]) samples[cell] = form.samples[old]
      if (form.results[resultCell(old)]) results[resultCell(cell)] = form.results[resultCell(old)]
    }
  }
  return { ...form, layoutVersion: 3, items, samples, results, otherText: water ? '' : form.otherText }
}

function copyTransportRow(row: TransportRow): TransportRow {
  const copy = { ...row }
  if (row.splits) copy.splits = Object.fromEntries(Object.entries(row.splits).map(([col, parts]) => [col, [...parts]]))
  if (row.colors) copy.colors = Object.fromEntries(Object.entries(row.colors).map(([col, colors]) => [col, [...colors]]))
  return copy
}

// A temporary untick can be undone while editing. Saved copies only keep selected rows.
export function applicationSnapshot(input: ApplicationForm): ApplicationForm {
  const current = currentApplication(input)
  const { transport, transportRows, transportMerges, transportOmitted, transportPhotos, transportPhotoNotes, ...form } = current
  const checked = new Set(form.items)
  const samples: Record<string, string> = {}
  const results: Record<string, string> = {}
  const saved: Record<string, TransportRow> = {}
  const plan = testRows(form.testPlan).flat()
  const include = requestsTransportReport(form.description)
  const details = include ? transport : undefined
  const layout = include && (transportRows?.length || transportMerges?.length) ? transportStructure(current, plan) : undefined
  if (details) {
    for (const key of [...Object.keys(transportChecks), ...(layout?.rows ?? []).map(row => row.key)]) {
      if (details[key]) saved[key] = copyTransportRow(details[key])
    }
  }
  for (const { id, sample, result } of plan) {
    if (!checked.has(id)) continue
    if (form.samples[sample]) samples[sample] = form.samples[sample]
    if (form.results[result]) results[result] = form.results[result]
    const key = 'test:' + id
    if (details?.[key]) {
      const row = copyTransportRow(details[key])
      delete row.N
      delete row.S
      saved[key] = row
    }
  }
  return {
    ...form, items: [...form.items], standards: [...form.standards], samples, results,
    ...(Object.keys(saved).length > 0 && { transport: saved }),
    ...(include && transportPhotoNotes && { transportPhotoNotes: { ...transportPhotoNotes } }),
    ...(include && transportPhotos?.length && {
      transportPhotos: transportPhotos.map(({ src, width, height, group, caption, fitVersion, placement }) => ({
        src, width, height, ...(group !== undefined && { group }), ...(caption?.trim() && { caption: caption.trim() }),
        ...(fitVersion !== undefined && { fitVersion }),
        ...(placement && { placement: {
          x: placement.x, y: placement.y, scale: placement.scale,
          ...(placement.scaleY !== undefined && { scaleY: placement.scaleY }),
          ...(placement.rotation !== undefined && { rotation: placement.rotation }),
        } }),
      })),
    }),
    ...(include && transportOmitted?.length && { transportOmitted: [...transportOmitted] }),
    ...(layout?.rows.length && { transportRows: layout.rows }),
    ...(layout?.merges.length && { transportMerges: layout.merges }),
    ...(form.verdictFills && { verdictFills: { ...form.verdictFills } }),
    safetyOtherText: checked.has(otherSafetyId) ? form.safetyOtherText : '',
    otherText: checked.has(otherReliabilityId) ? form.otherText : '',
  }
}

export function applicationValues(form: ApplicationForm) {
  const snapshot = applicationSnapshot(form)
  const cells: Record<string, string> = {}
  for (const test of testRows(snapshot.testPlan).flat()) {
    const { sample, result, sampleRef, resultRef, titleRef, other } = test
    if (snapshot.samples[sample]) cells[sampleRef] = snapshot.samples[sample]
    if (snapshot.results[result]) cells[resultRef] = snapshot.results[result]
    if (other) cells[titleRef] = snapshot[other]
    if (test.custom) cells[titleRef] = test.caption
  }
  const extra = extraRows(snapshot.testPlan)
  for (const [key, ref] of Object.entries(fields)) cells[shiftedRef(ref, extra)] = form[key as keyof typeof fields]
  const checked = new Set(snapshot.items)
  const fills: Record<number, string> = {}
  for (const option of verdictOptions) {
    const fill = snapshot.verdictFills?.[option.value]
    if (fill) fills[option.id] = fill
  }
  const verdict = verdictOptions.find(option => option.value === form.verdict)
  if (verdict) checked.add(verdict.id)
  stages.forEach((stage, index) => { if (form.stage === stage) checked.add(index + 1) })
  standards.forEach((name, index) => { if (form.standards.includes(name)) checked.add(index + 6) })
  return { cells, checked, fills }
}
