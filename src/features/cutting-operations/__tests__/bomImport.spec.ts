import { beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import CuttingBomImport from '../CuttingBomImport.vue'
import type { BomPreview } from '../bomImportApi'

const api = vi.hoisted(() => ({ preview: vi.fn(), confirm: vi.fn(), recover: vi.fn(), template: vi.fn(),
  previewKingdee: vi.fn(), confirmKingdee: vi.fn(), recoverKingdee: vi.fn() }))
vi.mock('../bomImportApi', () => ({ bomImportApi: api }))

const source = { file_name: '工程.xlsx', file_sha256: 'a'.repeat(64) }
const material = { material_id: 'cloth', material_version: 3, part_codes: ['01'], quantity_per_set: '0.125001',
  unit: '米', stage: '裁剪', required_for_cutting: true, note: '' }
const data = { name: '蓝色套装', item_no: '00012', style: '测试款', color: '蓝', source_reference: 'ENG-V1',
  parts: [{ code: '01', name: '左片', pieces_per_set: 2 }], requirements: [material] }
const preview: BomPreview = { ...source, fingerprint: 'b'.repeat(64), issues: [],
  candidate: { code: 'B-001', existing_id: null, expected_version: 0, data,
    material_rows: [{ ...material, row: 2, material_code: 'M001', material_name: '蓝布' }] } }
const response = { ...source, record: { id: 'bom-1', code: 'B-001', kind: 'bom', status: 'draft', version: 1, data } }
beforeEach(() => {
  vi.resetAllMocks()
  api.preview.mockResolvedValue(preview)
  api.confirm.mockResolvedValue(response)
})
function button(wrapper: ReturnType<typeof mount>, label: string) {
  return wrapper.findAll('button').find(item => item.text() === label)!
}
async function readWorkbook(label = '导入工程 BOM') {
  const wrapper = mount(CuttingBomImport)
  await button(wrapper, label).trigger('click')
  const input = wrapper.get('input[type=file]')
  const file = new File(['test'], source.file_name)
  Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
  await input.trigger('change')
  await button(wrapper, '预览并校验').trigger('click')
  await flushPromises()
  return { wrapper, file }
}
async function confirm(wrapper: ReturnType<typeof mount>) {
  await wrapper.get('[name=cutting_bom_import_reason]').setValue('工程合成验收')
  await wrapper.get('input[type=checkbox]').setValue(true)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
}

it('shows row-specific validation failures and offers no draft confirmation', async () => {
  api.preview.mockResolvedValue({ ...preview, candidate: null, fingerprint: null,
    issues: [{ sheet: '物料用量', row: 2, message: '单位不一致' }] })
  const { wrapper } = await readWorkbook()
  expect(wrapper.text()).toContain('物料用量 · 第 2 行：单位不一致')
  expect(button(wrapper, '确认生成 BOM 草稿')).toBeUndefined()
  expect(api.confirm).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('previews the pinned material and confirms only a draft after acknowledgement', async () => {
  const { wrapper, file } = await readWorkbook()
  expect(wrapper.text()).toContain('M001 · 蓝布 · V3')
  expect(wrapper.text()).toContain('0.125001 米')
  expect(button(wrapper, '确认生成 BOM 草稿').attributes('disabled')).toBeDefined()
  await confirm(wrapper)
  expect(api.confirm).toHaveBeenCalledWith(file, expect.objectContaining({ expected_version: 0, fingerprint: preview.fingerprint }))
  expect(wrapper.emitted('imported')).toEqual([[response.record]])
  expect(wrapper.text()).toContain('已生成 BOM 草稿 B-001 V1')
  wrapper.unmount()
})

it('keeps the same operation and file for unknown outcomes until recovery', async () => {
  api.confirm.mockRejectedValueOnce(new Error('offline')).mockRejectedValueOnce({ response: { status: 409 } })
  api.recover.mockResolvedValue({ state: 'committed', result: response })
  const { wrapper, file } = await readWorkbook()
  await confirm(wrapper)
  const command = api.confirm.mock.calls[0][1]
  expect(wrapper.get('input[type=file]').attributes('disabled')).toBeDefined()
  await button(wrapper, '重试原导入').trigger('click')
  await flushPromises()
  expect(api.confirm).toHaveBeenLastCalledWith(file, command)
  await button(wrapper, '核对原导入结果').trigger('click')
  await flushPromises()
  expect(api.recover).toHaveBeenCalledWith(command)
  expect(wrapper.emitted('imported')).toEqual([[response.record]])
  wrapper.unmount()
})

const batch = { ...source, fingerprint: 'b'.repeat(64), errors: [], materials: { '01-001': { name: '白布', version: 0 } },
  missing: [{ code: '01-001', name: '白布' }],
  styles: [{ item_no: '001', code: 'KD-04-08-001', name: '款式一', row: 2, pieces: 2, yards: '0.0008',
    materials: [{ code: '01-001', attribute: '外购', total: '0.0008', rows: [5] }],
    parts: [{ code: '04-01-001', name: '耳裁片', pieces: 2, part_row: 4, row: 5, material: '01-001', quantity: '0.0008' }],
    lines: [
      { row: 5, name: '白布', code: '01-001', quantity: '0.0008', unit: '码', department: '裁床', part: '04-01-001', fabric: true },
      { row: 7, name: '刺绣布', code: '01-002', quantity: '0.01', unit: '码', department: '委外', part: null, fabric: true },
    ],
    excluded: [{ row: 7, name: '刺绣布', code: '01-002', fabric: true, quantity: '0.01', unit: '码' }] }] }

it('requires explicit material creation, preserves the batch command and recovers a committed upload', async () => {
  api.previewKingdee.mockResolvedValue(batch)
  api.confirmKingdee.mockRejectedValue(new Error('offline'))
  api.recoverKingdee.mockResolvedValue({ state: 'committed', result: { codes: ['KD-04-08-001'], created_materials: 1 } })
  const { wrapper, file } = await readWorkbook('批量导入金蝶 BOM')
  expect(wrapper.text()).toContain('0.0008 码／套')
  expect(wrapper.text()).toContain('刺绣布')
  expect(wrapper.text()).toContain('第 4 行')
  const checks = wrapper.findAll('form input[type=checkbox]')
  await wrapper.get('[name=cutting_bom_import_reason]').setValue('样本核对')
  await checks[1]!.setValue(true)
  await wrapper.get('form').trigger('submit')
  expect(api.confirmKingdee).not.toHaveBeenCalled()
  await checks[0]!.setValue(true)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  const cmd = api.confirmKingdee.mock.calls[0][1]
  expect(api.confirmKingdee).toHaveBeenCalledWith(file, expect.objectContaining({ create_materials: true, expected_version: 0 }))
  await button(wrapper, '核对原导入结果').trigger('click')
  await flushPromises()
  expect(api.recoverKingdee).toHaveBeenCalledWith(cmd)
  expect(wrapper.emitted('batchImported')).toEqual([[]])
  expect(wrapper.text()).toContain('已生成 1 款')
  expect(api.confirm).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('keeps the missing catalog visible but blocks confirmation on permission or duplicate failures', async () => {
  api.previewKingdee.mockResolvedValue({ ...batch, fingerprint: null, errors: ['无物料维护权限'] })
  const { wrapper } = await readWorkbook('批量导入金蝶 BOM')
  expect(wrapper.text()).toContain('无物料维护权限')
  expect(wrapper.text()).toContain('白布')
  expect(wrapper.find('form').exists()).toBe(false)
  wrapper.unmount()
})

it('can add from an original row even when the active catalog is empty, then undo deletion', async () => {
  api.previewKingdee.mockResolvedValue(batch)
  const { cuttingApi } = await import('../api')
  const catalog = vi.spyOn(cuttingApi, 'list').mockResolvedValue({ data: [], total: 0, page: 1, page_size: 50 })
  const { wrapper } = await readWorkbook('批量导入金蝶 BOM')
  await button(wrapper, '新增物料').trigger('click')
  await flushPromises()
  catalog.mockRestore()
  const form = wrapper.get('form')
  await form.get('select').setValue('5')
  await form.get('[inputmode=decimal]').setValue('0.0002')
  await form.findAll('select').at(-1)!.setValue('04-01-001')
  await form.trigger('submit')
  await flushPromises()
  expect(wrapper.text()).toContain('0.001 码／套')
  await wrapper.get('[aria-label="删除新增行"]').trigger('click')
  expect(wrapper.text()).toContain('0.0008 码／套')
  await button(wrapper, '撤销删除').trigger('click')
  await button(wrapper, '校验所选 1 款').trigger('click')
  expect(JSON.parse(api.previewKingdee.mock.calls[1][1])[0].edits).toEqual([
    { row: 0, source_row: 5, part: '04-01-001', unit: '码', department: '裁床', quantity: '0.0002' },
  ])
  wrapper.unmount()
})

it('isolates style selection, restores rows and preserves unsubmitted changes after partial confirmation', async () => {
  const second = { ...batch.styles[0], name: '款式二', code: 'KD-04-08-002' }
  api.previewKingdee.mockResolvedValueOnce({ ...batch, styles: [...batch.styles, second] })
    .mockResolvedValueOnce({ ...batch, missing: [], fingerprint: 'edited' })
  api.confirmKingdee.mockResolvedValue({ codes: ['KD-04-08-001'], created_materials: 0 })
  const { wrapper } = await readWorkbook('批量导入金蝶 BOM')
  await wrapper.get('[aria-label="删除5行"]').trigger('click')
  expect(wrapper.text()).toContain('裁片缺少裁床用料')
  expect(button(wrapper, '校验所选 2 款').attributes('disabled')).toBeDefined()
  await button(wrapper, '撤销删除').trigger('click')
  await wrapper.get('[aria-label="编辑5行"]').trigger('click')
  await wrapper.get('[inputmode=decimal]').setValue('0.123456')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(wrapper.text()).toContain('0.123456 码／套')
  await wrapper.get('[aria-label="导入 款式二"]').setValue(false)
  await wrapper.findAll('aside button')[1]!.trigger('click')
  await wrapper.get('[aria-label="选择7行 刺绣布"]').setValue(true)
  await wrapper.get('[aria-label="批量领料部门"]').setValue('手工')
  await button(wrapper, '批量改部门').trigger('click')
  await button(wrapper, '校验所选 1 款').trigger('click')
  await flushPromises()
  const selection = api.previewKingdee.mock.calls[1][1]
  expect(JSON.parse(selection)).toEqual([{ code: batch.styles[0]!.code, edits: [
    { row: 5, quantity: '0.123456', unit: '码', part: '04-01-001', department: '裁床' },
  ] }])
  await wrapper.get('[name=cutting_bom_import_reason]').setValue('核对')
  await wrapper.get('form input[type=checkbox]').setValue(true)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.confirmKingdee.mock.calls[0][1]).toMatchObject({ selection, fingerprint: 'edited' })
  expect(wrapper.emitted('batchImported')).toBeUndefined()
  expect(wrapper.get('tbody').text()).toContain('手工')
  expect(wrapper.find('[aria-label="导入 款式一"]').exists()).toBe(false)
  expect(wrapper.find('[name=cutting_bom_import_reason]').exists()).toBe(false)
  await button(wrapper, '恢复原值').trigger('click')
  expect(wrapper.get('tbody').text()).toContain('委外')
  await wrapper.get('[aria-label="全选筛选出的物料"]').setValue(true)
  await button(wrapper, '批量删除').trigger('click')
  expect(wrapper.findAll('button').filter(b => b.text() === '撤销删除')).toHaveLength(2)
  const discard = vi.spyOn(window, 'confirm').mockReturnValue(true)
  await button(wrapper, '收起导入').trigger('click')
  expect(wrapper.emitted('batchImported')).toEqual([[]])
  discard.mockRestore()
  wrapper.unmount()
})
