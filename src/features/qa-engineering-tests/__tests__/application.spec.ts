// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { crc32, inflateSync } from 'node:zlib'
import { strFromU8, strToU8, unzipSync, zipSync } from 'fflate'
import { expect, it } from 'vitest'
import { applicationName, blankApplication, currentApplication, departments, isApplication, testGroups, toyTestItems } from '../applications/application'
import { epWorkbookNameError } from '../ep/workbookName'
import { applicationSheet, exportApplication } from '../ep/report'
import { changeTest, changeTests } from '../applications/testPlan'
import { extraToyRows, syncCustomExtras, type CustomExtra } from '../applications/functionalToyExtras'
import { otherSafetyId, testRows, validTestPlan } from '../applications/application'
import { parseApplication } from '../applications/importApplication'

const folder = resolve('src/features/qa-engineering-tests')
const cover = readFileSync(resolve(folder, 'applications/silverlit-engineering.xlsx'))
const assets = {
  template: unzipSync(cover),
  variants: unzipSync(readFileSync(resolve(folder, 'applications/checkbox-variants.zip'))),
}

function workbookHeading(buffer: Uint8Array) {
  const parts = unzipSync(buffer)
  const parse = (name: string) => new DOMParser().parseFromString(strFromU8(parts['xl/' + name + '.xml']!), 'application/xml')
  const index = parse('worksheets/sheet1').querySelector('c[r="A1"][t="s"] v')!.textContent
  const strings = parse('sharedStrings')
  return { title: strings.querySelectorAll('si')[Number(index)]!.textContent?.trim(), strings }
}

it.each(['huaxing', 'huakang-a'] as const)('writes the saved %s company heading to A1 without affecting earlier forms', factoryId => {
  const original = strFromU8(assets.template['xl/sharedStrings.xml']!)
  const earlier = blankApplication('2026-12-17', factoryId)
  const companyHeading = '河源玩具 & 制品有限公司\nA & B <TOYS>'
  const form = { ...earlier, companyHeading }
  expect(isApplication(form)).toBe(true)
  expect(workbookHeading(exportApplication(form, assets)).title).toBe(companyHeading)
  expect(strFromU8(assets.template['xl/sharedStrings.xml']!)).toBe(original)
  expect(workbookHeading(exportApplication(earlier, assets)).title).toContain(factoryId === 'huaxing' ? '华兴玩具制品' : '华康A玩具制品')
})

it('accepts legacy forms and a single company name but rejects invalid company headings', () => {
  const form = blankApplication('2026-12-17')
  expect(isApplication(form)).toBe(true)
  expect(isApplication({ ...form, companyHeading: '河源玩具厂' })).toBe(true)
  for (const companyHeading of [null, 123, '', ' \n ', '甲\n乙\n丙', '甲\u0001乙']) {
    expect(isApplication({ ...form, companyHeading })).toBe(false)
  }
})

it.each([
  ['huakang-a', '华康A', 'HUAKANG A TOYS'],
  ['huakang-b', '华康B', 'HUAKANG B TOYS'],
  ['huakang-c', '华康C', 'HUAKANG C TOYS'],
  ['huakang-d', '华康D', 'HUAKANG D TOYS'],
  ['huadeng', '华登', 'HUADENG TOYS'],
  ['huaxing', '华兴', 'WUA HAN TOYS PRODUCTS(HEYUAN)LTD;'],
] as const)('writes %s to the actual WPS heading and preserves the source template', (factoryId, cn, en) => {
  const form = { ...blankApplication('2026-12-17', factoryId), product: '申请样品', tester: '不导入', items: [57] }
  const buffer = exportApplication(form, assets)
  const { title, strings } = workbookHeading(buffer)
  expect(title).toBe(cn + '玩具制品（河源）有限公司\n' + en)
  if (factoryId !== 'huaxing') expect(strings.documentElement.textContent).not.toContain('华兴')
  expect(strFromU8(assets.template['xl/sharedStrings.xml']!)).toContain('华兴玩具制品')
  expect(parseApplication(buffer, '申请单.xlsx', factoryId)).toMatchObject({ factoryId, product: '申请样品', customer: '', tester: '', items: [57] })
  expect(isApplication({ ...form, factoryId: 'group' })).toBe(false)
})

it('swaps names in place and round-trips both columns after batch changes without carrying old answers', () => {
  const form = blankApplication('2026-12-17')
  form.items = [57, 47, 29, 38, 45]
  form.samples = { E19: '1pcs', E20: '2pcs', K19: '3pcs' }
  form.results = { F19: 'ACC', F20: 'Rej', L19: '参考' }
  form.safetyOtherText = '备注一'
  form.otherText = '备注二'
  expect(changeTests(form, '替换', [
    { side: 0, target: 47, text: '外观' }, { side: 0, target: 57, text: '拉力' },
    { side: 1, target: 45, text: '自定义' },
  ])).toBeUndefined()
  expect(form.testPlan?.[0].slice(0, 2)).toEqual([47, 57])
  expect(form.samples).toEqual({ K19: '3pcs' })
  expect(form.results).toEqual({ L19: '参考' })
  expect(form.otherText).toBe('')
  expect(changeTests(form, '删除', [{ side: 0, target: 38 }, { side: 1, target: 30 }])).toBeUndefined()
  expect(form.safetyOtherText).toBe('')
  expect(changeTests(form, '添加', [{ side: 1, text: '项目一' }, { side: 1, text: '项目二' }])).toBeUndefined()
  const parsed = parseApplication(exportApplication(form, assets), '批量申请.xlsx')
  expect(parsed.testPlan).toEqual(form.testPlan)
  expect(parsed.samples).toEqual(form.samples)
  expect(parsed.items.sort()).toEqual([...form.items].sort())
})

it('customizes only this application, retaining unrelated measurements and exporting working rows', () => {
  const form = blankApplication('2026-12-01')
  form.items = [57, 47, 29, 45, 38]
  form.samples = { E19: '1pcs', E20: '2pcs', K19: '3pcs' }
  form.results = { F19: 'Rej', F20: 'ACC', L19: 'ACC' }
  form.otherText = '自由项目'
  form.safetyOtherText = '探针'
  form.remarks = '备注'
  form.reviewer = '例'
  form.verdict = 'ACC'
  form.stage = 'PP'
  form.standards = ['客户标准']
  expect(changeTest(form, 0, '删除', 57, '')).toBe('')
  expect(changeTest(form, 1, '替换', 29, '开关耐久')).toBe('')
  expect(changeTest(form, 1, '添加', 0, '附着力 & 脱色')).toBe('')
  expect(changeTest(form, 1, '添加', 0, '附着力 & 脱色')).toContain('同名')
  expect(changeTest(form, 1, '添加', 0, '  ')).toContain('名称')
  expect(changeTest(form, 0, '删除', 30, '')).toContain('选择')
  expect(form.items).toEqual([47, 45, 38, 65, 66])
  expect(form.samples).toEqual({ E20: '2pcs' })
  expect(form.results).toEqual({ F20: 'ACC' })
  form.samples.K66 = '7pcs'
  form.results.L66 = 'Rej'
  expect(isApplication(form)).toBe(true)
  expect(isApplication({ ...form, items: [57] })).toBe(false)
  expect(isApplication({ ...form, samples: { E19: '1pcs' } })).toBe(false)
  expect(validTestPlan([[57], [57]])).toBe(false)
  expect(validTestPlan([[], [null]])).toBe(false)
  expect(validTestPlan([[{ id: 1, name: 'test' }], []])).toBe(false)
  expect(validTestPlan([[{ id: 100, name: '外观' }, 57], []])).toBe(false)
  expect(testRows().map(group => group.length)).toEqual([25, 26])

  const file = exportApplication(form, assets)
  const parts = unzipSync(file)
  const sheet = new DOMParser().parseFromString(strFromU8(parts['xl/worksheets/sheet1.xml']!), 'application/xml')
  const cell = (ref: string) => sheet.querySelector('c[r="' + ref + '"]')?.textContent
  expect(['E19', 'F19', 'G19', 'K19', 'L19', 'A42', 'G44', 'G45', 'K45', 'L45', 'A47', 'F51'].map(cell))
    .toEqual(['2pcs', 'ACC', '开关耐久', '', '', '探针', '自由项目', '附着力 & 脱色', '7pcs', 'Rej', '备注', '例'])
  expect(parts['xl/jdecontrols/jdecontrol57.xml']).toBeUndefined()
  expect(parts['xl/jdecontrols/jdecontrol29.xml']).toBeUndefined()
  expect(strFromU8(parts['xl/jdecontrols/jdecontrol66.xml']!)).toContain('<value>true</value>')
  expect(strFromU8(parts['xl/workbook.xml']!)).toContain('首页!$A$1:$L$52')
  const roundtrip = parseApplication(file, '自定义.xlsx')
  expect(roundtrip.testPlan).toEqual(form.testPlan)
  expect(roundtrip.samples).toEqual(form.samples)
  expect(roundtrip.items.sort()).toEqual([...form.items].sort())
  expect(roundtrip).toMatchObject({ remarks: '备注', safetyOtherText: '探针', otherText: '自由项目',
    stage: 'PP', standards: ['客户标准'], results: {}, reviewer: '', verdict: '' })
  delete parts['xl/jdecontrols/jdecontrol66.xml']
  expect(() => parseApplication(zipSync(parts), '错位.xlsx')).toThrow()
})

it.each(['append', 'reorder'])('rejects a customized sheet missing its layout names (%s)', kind => {
  const form = blankApplication('')
  if (kind === 'reorder') changeTest(form, 0, '删除', 57, '')
  changeTest(form, 0, '添加', 0, kind === 'reorder' ? '外观' : '包装')
  const parts = unzipSync(exportApplication(form, assets))
  const path = 'xl/workbook.xml'
  parts[path] = strToU8(strFromU8(parts[path]!).replace(/<definedName name="_QA_[^<]+<\/definedName>/g, ''))
  expect(() => parseApplication(zipSync(parts), '缺少项目位置.xlsx')).toThrow()
})

it('names the report by customer, item, product, stage and the Beijing filing day', () => {
  const form = { ...blankApplication('2026-10-01'), sku: '#81282', product: '拍打器', stage: 'FEP', reportDate: '2026-11-25' }
  const filled = Date.parse('2026-11-23T16:00:00Z')
  expect(form.customer).toBe('')
  expect(applicationName(form, filled)).toBe('81282拍打器FEP全面测试报告X2026-11-24-01')
  form.customer = '银辉'
  expect(applicationName(form, filled)).toBe('银辉81282拍打器FEP全面测试报告X2026-11-24-01')
  expect(applicationName(form, filled - 1, 2)).toBe('银辉81282拍打器FEP全面测试报告X2026-11-23-02')
  expect(applicationName({ ...form, documentName: '指定的名称.xlsx' }, filled)).toBe('指定的名称')
  const long = applicationName({ ...form, customer: 'CON.', sku: '001/2', product: '测试:*?'.repeat(100) }, filled, 100)
  expect(epWorkbookNameError(long)).toBe('')
  expect(long).toContain('001-2')
  expect(long.endsWith('FEP全面测试报告X2026-11-24-100')).toBe(true)
})

it('exports custom toy selections without replacing the product or inferring a preset on import', () => {
  const toyType = { id: '00000000-0000-4000-8000-000000000001', name: '毛绒玩具' }
  const form = {
    ...blankApplication('2026-12-17'), product: '小熊', toyType, items: [57, 30],
    stage: 'FEP', standards: ['ASTM', '客户标准'],
  }
  expect(isApplication(form)).toBe(true)
  expect(isApplication({ ...form, toyType: { ...toyType, name: '功能玩具' } })).toBe(false)
  expect(isApplication({ ...form, toyType: { ...toyType, id: '' } })).toBe(false)
  const imported = parseApplication(exportApplication(form, assets), '小熊.xlsx')
  expect(imported).toMatchObject({ product: '小熊', stage: 'FEP', standards: ['ASTM', '客户标准'] })
  expect(imported.items.sort((a, b) => a - b)).toEqual([30, 57])
  expect(imported).not.toHaveProperty('toyType')
})

it.each([
  ['功能玩具', [11, 18, 24, 28, 29, 30, 33, 34, 35, 36, 39, 46, 47, 57]],
  ['塑胶功能玩具', [11, 18, 24, 28, 29, 30, 33, 34, 35, 36, 39, 46, 47, 57]],
  ['无功能玩具', [18, 29, 30, 33, 34, 36, 39, 46, 47, 57]],
  ['塑胶无功能玩具', [18, 29, 30, 33, 34, 36, 39, 46, 47, 57]],
] as const)('exports %s checks in the original WPS columns without choosing standards or results', (toyType, expected) => {
  const form = { ...blankApplication('2026-12-17'), toyType, items: toyTestItems[toyType].map(([id]) => id) }
  expect(isApplication(form)).toBe(true)
  expect(isApplication({ ...form, toyType: '未知' })).toBe(false)
  const bytes = exportApplication(form, assets)
  const parts = unzipSync(bytes)
  const checked = Array.from({ length: 64 }, (_, i) => i + 1).filter(id =>
    strFromU8(parts[`xl/jdecontrols/jdecontrol${id}.xml`]!).includes('<value>true</value>'))
  expect(checked).toEqual(expected)
  const imported = parseApplication(bytes, toyType + '.xlsx')
  expect([...imported.items].sort((a, b) => a - b)).toEqual(expected)
  expect(imported).toMatchObject({ standards: [], samples: {}, results: {}, verdict: '' })
  expect(imported).not.toHaveProperty('toyType')
})

it('round-trips functional toy custom names, matching manual rows and protecting entered data', () => {
  const form = blankApplication('2026-12-17')
  changeTest(form, 0, '添加', 0, '振动')
  const marked = new Set<number>()
  const tests: CustomExtra[] = [
    { side: 0, name: '振 动', checked: true }, { side: 1, name: '耐磨', checked: true },
    { side: 0, name: '推力', checked: true }, { side: 1, name: '弯折', checked: false },
  ]
  expect(syncCustomExtras(form, tests, marked).skipped).toEqual([])
  expect([...marked]).toEqual([66, 67])
  expect(form.items).toEqual([65, 66, 67])
  form.samples.K66 = '4pcs'
  const bytes = exportApplication(form, assets)
  const imported = parseApplication(bytes, '功能玩具加测.xlsx')
  expect(imported.testPlan).toEqual(form.testPlan)
  expect(imported.samples).toEqual({ K66: '4pcs' })
  expect(imported.items.sort()).toEqual([65, 66, 67])
  syncCustomExtras(form, [], marked)
  expect(form.items).toEqual([65, 66])
  expect(form.samples.K66).toBe('4pcs')
  expect(imported.testPlan?.[0].at(-1)).toEqual({ id: 67, name: '推力' })
})

it('writes functional toy additions to both applicable WPS columns without changing standards or results', () => {
  const form = blankApplication('2026-12-17')
  form.items = [...toyTestItems.功能玩具, ...extraToyRows([37, 17, 53, 42, 54, 61, 64, 38])].map(([id]) => id)
  expect(form.items).not.toContain(otherSafetyId)
  form.items.push(otherSafetyId)
  form.safetyOtherText = '耐磨'
  expect(form.items).toHaveLength(24)
  const bytes = exportApplication(form, assets)
  const imported = parseApplication(bytes, '功能玩具.xlsx')
  expect(imported).toMatchObject({
    items: expect.arrayContaining([16, 17, 28, 37, 50, 53, 42, 54, 61, 64, 38]), standards: [], results: {}, verdict: '',
    safetyOtherText: '耐磨', otherText: '',
  })
  expect(imported.items).not.toContain(45)
  expect(imported.items).not.toContain(48)
})

it('keeps the 25 safety rows in order with separate controls and data for both temperature tests', () => {
  const names = [
    '外观', '拉力', '压力', '屈曲', '扭力', '咬力', '冲击', '投掷', '利角', '利边', '细小物体', '摇铃', '燃烧',
    '噪音', '电池箱', '反向极性', '耐压', '假手指', '高/低电压', '抛射物', '纸箱爆破', '升温', '电流测试', '寿命', '其它',
  ]
  const rows = testGroups[0].items
  expect(rows.map(([, name]) => name)).toEqual(names)
  const form = {
    ...blankApplication(''), items: [...rows.map(([id]) => id), 48], safetyOtherText: '推力',
    samples: { ...Object.fromEntries(names.map((_, i) => ['E' + (19 + i), (i + 1) + 'pcs'])), K43: '50pcs' },
    results: { ...Object.fromEntries(names.map((_, i) => ['F' + (19 + i), '结果' + i])), L43: '参考' },
  }
  const bytes = exportApplication(form, assets)
  const parts = unzipSync(bytes)
  const part = (path: string) => strFromU8(parts[path]!)
  const sheet = new DOMParser().parseFromString(part('xl/worksheets/sheet1.xml'), 'application/xml')
  const cell = (ref: string) => sheet.querySelector('c[r="' + ref + '"]')?.textContent
  expect([cell('A43'), cell('K43'), cell('L43')]).toEqual(['推力', '50pcs', '参考'])
  const anchors = part('xl/drawings/drawing1.xml').match(/<xdr:twoCellAnchor[^]*?<\/xdr:twoCellAnchor>/g)!
  for (const [i, [id, , ref]] of rows.entries()) {
    expect(ref).toBe('E' + (19 + i))
    expect(cell(ref)).toBe((i + 1) + 'pcs')
    expect(cell('F' + (19 + i))).toBe('结果' + i)
    const control = applicationSheet.controls.find(c => c.id === id)!
    expect(part(control.part)).toContain('<caption>' + control.label + '</caption>')
    expect(part(control.part)).toContain('<value>true</value>')
    expect(parts[control.media]).toEqual(assets.variants[control.media])
    expect(parts[control.media]).not.toEqual(assets.template[control.media])
    const anchor = anchors.find(a => a.includes('r:id="rId' + 2 * id + '"'))!
    expect(anchor).toContain('<xdr:row>' + (18 + i) + '</xdr:row>')
    expect(anchor).toContain('r:embed="rId' + (2 * id - 1) + '"')
  }
  expect(parseApplication(bytes, '安全性.xlsx')).toMatchObject({
    items: form.items, samples: form.samples, results: {}, safetyOtherText: '推力',
  })
  delete parts['xl/jdecontrols/jdecontrol57.xml']
  expect(() => parseApplication(zipSync(parts), '缺外观.xlsx')).toThrow()
})

it.each([undefined, 2] as const)('remaps legacy safety rows including shared E34, version %s', layoutVersion => {
  const old = {
    ...blankApplication(''), layoutVersion, items: [18, 46, 16, 28, 11, 38, 29], safetyOtherText: '振动',
    samples: { E19: '3pcs', E21: '4pcs', E22: '6pcs', E32: '2pcs', E34: '7pcs', K19: '8pcs' },
    results: { F19: 'ACC', F21: 'Rej', F32: '参考', F34: '待结果' },
  }
  const form = currentApplication(old)
  expect(form.samples).toEqual({ E23: '3pcs', E26: '4pcs', E21: '6pcs', E41: '2pcs', E42: '7pcs', E43: '7pcs', K19: '8pcs' })
  expect(form.results).toEqual({ F23: 'ACC', F26: 'Rej', F41: '参考', F42: '待结果', F43: '待结果' })
  expect(currentApplication(form)).toBe(form)
  expect(parseApplication(exportApplication(old, assets), '兼容.xlsx')).toMatchObject({
    samples: form.samples, results: {}, safetyOtherText: '振动', layoutVersion: 3,
  })
})

it('places all 26 reliability tests and their distinct samples and results in the requested order', () => {
  const names = [
    '外观', '功能', '运输', '掷箱', '扭力', '投掷', '压箱', '拉力', '压力', '屈曲', '界油', '擦油', '老化',
    '冷冻', '冷热', '湿度', '盐水', '盐雾', '硬度', '电流', '寿命', '内阻', '操作力度', '生熟度', '温升', '其它',
  ]
  const rows = testGroups[1].items
  expect(rows.map(([, name]) => name)).toEqual(names)
  const form = {
    ...blankApplication(''), items: rows.map(([id]) => id), otherText: '振动',
    samples: Object.fromEntries(names.map((_, i) => ['K' + (19 + i), (i + 1) + 'pcs'])),
    results: Object.fromEntries(names.map((_, i) => ['L' + (19 + i), '结果' + i])),
  }
  const bytes = exportApplication(form, assets)
  const parts = unzipSync(bytes)
  const part = (path: string) => strFromU8(parts[path]!)
  const sheet = new DOMParser().parseFromString(part('xl/worksheets/sheet1.xml'), 'application/xml')
  const cell = (ref: string) => sheet.querySelector('c[r="' + ref + '"]')?.textContent
  expect(part('xl/workbook.xml')).toContain('$A$1:$L$51')
  expect(cell('G44')).toBe('振动')
  expect(cell('A45')).not.toBe('')
  const anchors = part('xl/drawings/drawing1.xml').match(/<xdr:twoCellAnchor[^]*?<\/xdr:twoCellAnchor>/g)!
  const rels = part('xl/drawings/_rels/drawing1.xml.rels')
  for (const [i, [id, , key]] of rows.entries()) {
    const row = 19 + i
    expect(key).toBe('K' + row)
    expect(cell(key)).toBe((i + 1) + 'pcs')
    expect(cell('L' + row)).toBe('结果' + i)
    const control = applicationSheet.controls.find(c => c.id === id)!
    expect(part(control.part)).toContain('<caption>' + control.label + '</caption>')
    expect(part(control.part)).toContain('<value>true</value>')
    expect(parts[control.media]).toEqual(assets.variants[control.media])
    expect(parts[control.media]).not.toEqual(assets.template[control.media])
    const anchor = anchors.find(a => a.includes('r:id="rId' + 2 * id + '"'))!
    expect(anchor).toContain('<xdr:row>' + (row - 1) + '</xdr:row>')
    expect(anchor).toContain('r:embed="rId' + (2 * id - 1) + '"')
    expect(rels).toContain('Target="../jdecontrols/jdecontrol' + id + '.xml"')
  }
  expect(parseApplication(bytes, '完整.xlsx')).toMatchObject({
    items: form.items, otherText: '振动', samples: form.samples, results: {}, verdict: '',
  })
  const missing = 'xl/jdecontrols/jdecontrol54.xml'
  delete parts[missing]
  expect(() => parseApplication(zipSync(parts), '缺项.xlsx')).toThrow()
  parts[missing] = assets.template['xl/jdecontrols/jdecontrol28.xml']!
  expect(() => parseApplication(zipSync(parts), '电流错位.xlsx')).toThrow()
})

it('reads both old covers by ID without importing the appendix verdict or the wrong sample', () => {
  const parts = unzipSync(readFileSync(resolve(folder, 'ep/02/02.xlsx')))
  const sheet = 'xl/worksheets/sheet1.xml'
  const update = (path: string, change: (s: string) => string) => { parts[path] = strToU8(change(strFromU8(parts[path]!))) }
  update(sheet, xml => xml.replace('<c r="K8" s="105"/>', '<c r="K8" t="str"><v>工程部</v></c>')
    .replace('<c r="K24" s="121"/>', '<c r="K24" t="str"><v>6pcs</v></c>')
    .replace('<c r="K35" s="121"/>', '<c r="K35" t="str"><v>2pcs</v></c>'))
  const path = 'xl/jdecontrols/jdecontrol48.xml'
  const tick = (s: string) => s.replace('<value>false</value>', '<value>true</value>')
  update('xl/jdecontrols/jdecontrol34.xml', tick)
  update(path, tick)
  const load = () => parseApplication(zipSync(parts), '原版.xlsx')
  expect(load()).toMatchObject({ items: [34], samples: { K26: '6pcs' } })
  delete parts[path]
  expect(load().items).toEqual([34])
  update(sheet, xml => xml.replace('G35:J35', 'G35:I35'))
  expect(load).toThrow()
  parts[path] = strToU8(tick(strFromU8(assets.template[path]!)))
  expect(load()).toMatchObject({ items: [34, 48], samples: { K26: '6pcs', K43: '2pcs' }, results: {} })
})

it('moves old shared row data by the checked IDs and leaves current records alone', () => {
  const old = {
    ...blankApplication(''), layoutVersion: undefined, items: [35, 42, 45, 48], otherText: '盐水',
    samples: { K30: '3pcs', K34: '4pcs', K35: '2pcs' }, results: { L30: 'ACC', L34: '参考', L35: '待结果' },
  }
  const converted = currentApplication(old)
  expect(converted).toMatchObject({
    items: [35, 42, 53, 48], otherText: '', samples: { K36: '3pcs', K29: '4pcs', K35: '2pcs', K43: '2pcs' },
    results: { L36: 'ACC', L29: '参考', L35: '待结果', L43: '待结果' },
  })
  expect(currentApplication(converted)).toBe(converted)
  const legacyExport = exportApplication(old, assets)
  const imported = parseApplication(legacyExport, '旧版盐水.xlsx')
  expect(imported.items).toEqual([35, 53, 42, 48])
  expect(imported.samples).toEqual(converted.samples)
  expect(imported.otherText).toBe('')
  expect(currentApplication({ ...old, otherText: '振动' })).toMatchObject({ otherText: '振动', samples: { K44: '2pcs', K43: '2pcs' } })
  expect(old.samples.K30).toBe('3pcs')
})

it.each([...departments, '品管 & 研发部'])('exports an editable %s application using only the original cover', department => {
  const form = {
    ...blankApplication('2026-12-15'), department, product: '=样品 & 甲', sku: '0030', customer: '客户 A & B',
    applicant: '测试人', quantity: '6 PCS', age: '3+', description: '第一行\n第二行', remarks: '按客户要求\n复测后保留样品',
    stage: 'EP', standards: ['EN71', '客户标准'], items: [47, 34, 31],
    samples: { E20: '2 PCS', K26: '3 PCS', K19: '旧数量' },
  }
  expect(isApplication(form)).toBe(true)
  expect(applicationName(form, Date.parse('2026-12-15T01:00:00Z'))).toBe('客户 A & B0030=样品 & 甲EP全面测试报告X2026-12-15-01')
  const parts = unzipSync(exportApplication(form, assets))
  expect(Object.keys(parts).filter(key => /^xl\/worksheets\/sheet\d+\.xml$/.test(key))).toEqual(['xl/worksheets/sheet1.xml'])
  const sheet = new DOMParser().parseFromString(strFromU8(parts['xl/worksheets/sheet1.xml']!), 'application/xml')
  const value = (cell: string) => sheet.querySelector(`c[r="${cell}"]`)?.textContent
  expect(sheet.querySelector('parsererror, f')).toBeNull()
  expect([value('B6'), value('E6'), value('H6'), value('K6')]).toEqual(['=样品 & 甲', '0030', '客户 A & B', '测试人'])
  expect([value('B8'), value('E8'), value('H8'), value('K8')]).toEqual(['46371', '6 PCS', '3+', department])
  expect([value('B10'), value('A46')]).toEqual([form.description, form.remarks])
  expect([value('E20'), value('K26'), value('K19')]).toEqual(['2 PCS', '3 PCS', ''])
  expect([value('F20'), value('L26'), value('B50'), value('F50')]).toEqual(['', '', '', ''])
  const checked = []
  for (let id = 1; id <= 64; id++) {
    const xml = strFromU8(parts[`xl/jdecontrols/jdecontrol${id}.xml`]!)
    if (xml.includes('<value>true</value>')) checked.push(id)
  }
  expect(checked).toEqual([1, 7, 8, 31, 34, 47])
  expect(parts['xl/media/image1.png']).toEqual(assets.variants['xl/media/image1.png'])
  expect(parts['xl/media/image31.png']).toEqual(assets.variants['xl/media/image31.png'])
  const imported = parseApplication(zipSync(parts), '再导入.xlsx')
  expect(imported).toEqual({ ...form, documentName: '再导入', items: [47, 31, 34], samples: { E20: '2 PCS', K26: '3 PCS' } })
})

it.each(['QAT20261102001', 'E20261102002', 'QEW20261102003'])('keeps %s in K4 when exporting and importing the workbook', reportNumber => {
  const form = { ...blankApplication('2026-11-02'), reportNumber }
  const bytes = exportApplication(form, assets)
  const xml = strFromU8(unzipSync(bytes)['xl/worksheets/sheet1.xml']!)
  const sheet = new DOMParser().parseFromString(xml, 'application/xml')
  expect(sheet.querySelector('c[r="K4"]')?.textContent).toBe(reportNumber)
  expect(parseApplication(bytes, '申请单.xlsx').reportNumber).toBe(reportNumber)
})

function verdictPixels(png: Uint8Array) {
  const image = Buffer.from(png)
  const stride = image.readUInt32BE(16) * 4 + 1
  const top = Math.floor((image.readUInt32BE(20) - 20) / 2)
  const end = image.readUInt32BE(33) + 41
  expect(crc32(image.subarray(37, end))).toBe(image.readUInt32BE(end))
  const rows = inflateSync(image.subarray(41, end))
  return (x: number, y: number) => {
    const start = (top + y) * stride + 1 + 4 * x
    return rows.subarray(start, start + 4).toString('hex')
  }
}

it('colors only the requested workbook verdict squares, preserving the check mark and template', () => {
  const form = blankApplication('2026-12-28')
  form.verdict = 'ACC'
  form.verdictFills = { ACC: '#123456', Rej: '#fecaca' }
  const original = assets.variants['xl/media/image13.png']!.slice()
  const files = unzipSync(exportApplication(form, assets))
  for (const id of [13, 14]) {
    const color = verdictPixels(files[`xl/media/image${id}.png`]!)
    expect(color(4, 2)).toBe(id === 13 ? '123456ff' : 'fecacaff')
    expect(color(14, 7)).toBe(id === 13 ? 'ffffffff' : 'fecacaff')
    expect(strFromU8(files[`xl/jdecontrols/jdecontrol${id}.xml`]!)).toContain(`<value>${id === 13}</value>`)
  }
  expect(files['xl/media/image15.png']).toEqual(assets.template['xl/media/image15.png'])
  expect(strFromU8(files['xl/jdecontrols/jdecontrol13.xml']!)).toContain(`<back_color>${0xff123456}</back_color>`)
  expect(assets.variants['xl/media/image13.png']).toEqual(original)
  expect(isApplication({ ...form, verdictFills: { ACC: 'red' } })).toBe(false)
  expect(isApplication({ ...form, verdictFills: { unknown: '#010203' } })).toBe(false)
  expect(isApplication({ ...form, verdictFills: null })).toBe(false)
  expect(isApplication(form)).toBe(true)
  expect(parseApplication(zipSync(files), '申请表.xlsx').verdict).toBe('')
})

it('exports a red background with a bold white tick when red was explicitly chosen', () => {
  const form = blankApplication('2026-12-28')
  form.verdict = 'Rej'
  form.verdictFills = { Rej: '#dc2626' }
  const parts = unzipSync(exportApplication(form, assets))
  const check = strFromU8(parts['xl/jdecontrols/jdecontrol14.xml']!)
  expect(check).toContain(`<back_color>${0xffdc2626}</back_color>`)
  expect(check).toContain(`<fore_color>${0xffffffff}</fore_color>`)
  const color = verdictPixels(parts['xl/media/image14.png']!)
  expect([color(1, 1), color(18, 18)]).toEqual(['dc2626ff', 'dc2626ff'])
  expect([color(4, 10), color(7, 14), color(14, 7)]).toEqual(['ffffffff', 'ffffffff', 'ffffffff'])
})

it.each([[13, 'ACC'], [14, 'Rej'], [15, '参考']] as const)('writes only the selected conclusion %i and drops sign-off when importing', (id, verdict) => {
  const form = {
    ...blankApplication('2026-11-24'), reportNumber: '00081282', verdict,
    tester: '测试人员', reviewer: '审核人员', reportDate: '2026-11-25',
  }
  expect(isApplication(form)).toBe(true)
  const bytes = exportApplication(form, assets)
  const parts = unzipSync(bytes)
  const sheet = new DOMParser().parseFromString(strFromU8(parts['xl/worksheets/sheet1.xml']!), 'application/xml')
  const value = (ref: string) => sheet.querySelector(`c[r="${ref}"]`)?.textContent
  expect(['K4', 'B50', 'F50'].map(value)).toEqual(['00081282', '测试人员', '审核人员'])
  expect(Number(value('J50'))).toBe(Number(value('B8')) + 1)
  for (const n of [13, 14, 15]) {
    const check = strFromU8(parts[`xl/jdecontrols/jdecontrol${n}.xml`]!)
    expect(check).toContain(`<value>${n === id}</value>`)
    const media = `xl/media/image${n}.png`
    if (n !== id) {
      expect(parts[media]).toEqual(assets.template[media])
      expect(check).not.toContain(`<back_color>${0xffdc2626}</back_color>`)
      continue
    }
    expect(check).not.toContain(`<back_color>${0xffdc2626}</back_color>`)
    expect(check).toContain(`<fore_color>${0xff000000}</fore_color>`)
    const color = verdictPixels(parts[media]!)
    expect([color(1, 1), color(18, 18)]).toEqual(['ffffffff', 'ffffffff'])
    expect([color(4, 10), color(7, 14), color(14, 7)]).toEqual(['000000ff', '000000ff', '000000ff'])
  }
  expect(parseApplication(bytes, '原表.xlsx')).toEqual({
    ...blankApplication('2026-11-24'), documentName: '原表', reportNumber: '00081282',
  })
})

it.each([11, 38])('keeps safety checkbox %i and its quantity independent', id => {
  const ref = id === 11 ? 'E42' : 'E43'
  const result = id === 11 ? 'F42' : 'F43'
  const form = { ...blankApplication(''), items: [id], safetyOtherText: '挤压', samples: { [ref]: '2pcs' }, results: { [result]: '参考' } }
  const bytes = exportApplication(form, assets)
  const parts = unzipSync(bytes)
  expect(parseApplication(bytes, '独立行.xlsx')).toMatchObject({
    items: [id], samples: form.samples, results: {}, safetyOtherText: id === 38 ? '挤压' : '',
  })
  expect(strFromU8(parts['xl/worksheets/sheet1.xml']!).includes('挤压')).toBe(id === 38)
  expect(strFromU8(parts['xl/worksheets/sheet1.xml']!)).toContain('参考')
})

it('writes checked sample and result pairs, but only reimports the request and custom item', () => {
  const form = {
    ...blankApplication('2026-12-17'), items: [18, 28, 11, 38, 31, 45], safetyOtherText: '=推力', otherText: '温升 & 温差',
    samples: { E23: '4pcs', E43: '1pcs', K21: '1CTN', K44: '3pcs', K26: '隐藏' },
    results: { F23: 'Rej', F41: 'ACC', F43: '参考', L21: '待结果', L44: '=自填', L26: '已取消' },
  }
  expect(isApplication(form)).toBe(true)
  const bytes = exportApplication(form, assets)
  const parts = unzipSync(bytes)
  const sheet = new DOMParser().parseFromString(strFromU8(parts['xl/worksheets/sheet1.xml']!), 'application/xml')
  const cell = (ref: string) => sheet.querySelector(`c[r="${ref}"]`)!
  expect(sheet.querySelector('parsererror, f')).toBeNull()
  expect(['E23', 'F23', 'F41', 'E43', 'F43', 'K21', 'L21', 'G44', 'K44', 'L44'].map(ref => cell(ref).textContent))
    .toEqual(['4pcs', 'Rej', 'ACC', '1pcs', '参考', '1CTN', '待结果', '温升 & 温差', '3pcs', '=自填'])
  expect(cell('F23').querySelector('color')?.getAttribute('rgb')).toBe('FFFF0000')
  expect(cell('A43').textContent).toBe('=推力')
  expect(cell('F41').querySelector('color')?.getAttribute('rgb')).toBe('FF0136E3')
  expect(['K26', 'L26', 'B50', 'F50', 'J50'].map(ref => cell(ref).textContent)).toEqual(['', '', '', '', ''])
  expect(parseApplication(bytes, '测试.xlsx')).toEqual({
    ...form, documentName: '测试', results: {}, samples: { E23: '4pcs', E43: '1pcs', K21: '1CTN', K44: '3pcs' },
  })
})

it('rejects a displaced report number heading before interpreting K4 as the number', () => {
  const parts = unzipSync(cover)
  const path = 'xl/worksheets/sheet1.xml'
  const doc = new DOMParser().parseFromString(strFromU8(parts[path]!), 'application/xml')
  doc.querySelector('c[r="L4"]')!.remove()
  doc.querySelector('c[r="K4"]')!.setAttribute('r', 'L4')
  doc.querySelector('c[r="J4"]')!.setAttribute('r', 'K4')
  parts[path] = strToU8(new XMLSerializer().serializeToString(doc))
  expect(() => parseApplication(zipSync(parts), '编号错位.xlsx')).toThrow('J4')
})

it('imports application details and never reuses QA results, approval or signatures', () => {
  const parts = unzipSync(cover)
  const path = 'xl/worksheets/sheet1.xml'
  const doc = new DOMParser().parseFromString(strFromU8(parts[path]!), 'application/xml')
  for (const [ref, value] of Object.entries({ F19: 'ACC', L21: '待结果', B50: '测试员', F50: '审核人', J50: '46351' })) {
    const cell = doc.querySelector(`c[r="${ref}"]`)!
    cell.setAttribute('t', 'str')
    const v = doc.createElementNS(doc.documentElement.namespaceURI, 'v')
    v.textContent = value
    cell.replaceChildren(v)
  }
  parts[path] = strToU8(new XMLSerializer().serializeToString(doc))
  const result = 'xl/jdecontrols/jdecontrol14.xml'
  parts[result] = strToU8(strFromU8(parts[result]!).replace('<value>false</value>', '<value>true</value>'))
  // The original workbook still has 银辉 in H6. Imported sheets keep their own client.
  expect(parseApplication(zipSync(parts), '已签名.xlsx')).toEqual({ ...blankApplication(''), customer: '银辉', documentName: '已签名' })
  const heading = doc.querySelector('c[r="E18"]')!
  heading.setAttribute('t', 'str')
  const headerText = doc.createElementNS(doc.documentElement.namespaceURI, 'v')
  headerText.textContent = 'Result结果'
  heading.replaceChildren(headerText)
  parts[path] = strToU8(new XMLSerializer().serializeToString(doc))
  expect(() => parseApplication(zipSync(parts), '结果列错位.xlsx')).toThrow('E18')
  parts[path] = unzipSync(cover)[path]!
  delete parts['xl/jdecontrols/jdecontrol6.xml']
  expect(() => parseApplication(zipSync(parts), '缺少勾选框.xlsx')).toThrow()
  expect(() => parseApplication(new Uint8Array([0, 1]), '损坏.xlsx')).toThrow()
})

it('validates department names, item controls and sample cells', () => {
  const form = blankApplication('2026-12-15')
  expect(isApplication({ ...form, department: '其它' })).toBe(true)
  for (const department of ['', '   ', ' \u200b\u200d ', '测试\n部门', 'a\u0000b', '甲\u2028乙', '甲\u2029乙', 123, undefined]) {
    expect(isApplication({ ...form, department })).toBe(false)
  }
  expect(isApplication({ ...form, items: [13] })).toBe(false)
  expect(isApplication({ ...form, verdict: '自动合格' })).toBe(false)
  expect(isApplication({ ...form, reportDate: '2026-02-30' })).toBe(false)
  expect(isApplication({ ...form, reviewer: 123 })).toBe(false)
  expect(isApplication({ ...form, samples: { F50: '签名' } })).toBe(false)
  expect(isApplication({ ...form, results: { F50: '签名' } })).toBe(false)
  expect(isApplication({ ...form, results: { E19: '覆盖数量' } })).toBe(false)
  expect(isApplication({ ...form, results: { L35: 123 } })).toBe(false)
  expect(isApplication({ ...form, otherText: 'A'.repeat(32768) })).toBe(false)
  expect(isApplication({ ...form, safetyOtherText: 123 })).toBe(false)
  expect(isApplication({ ...form, date: '2026-02-30' })).toBe(false)
  expect(isApplication({ ...form, documentName: '../目录' })).toBe(false)
  const parts = unzipSync(cover)
  for (const group of testGroups) {
    for (const [id, label] of group.items) {
      expect(strFromU8(parts[`xl/jdecontrols/jdecontrol${id}.xml`]!)).toContain(`<caption>${label}`)
    }
  }
})
