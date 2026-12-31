// @vitest-environment jsdom
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { h, ref } from 'vue'
import { beforeEach, expect, it, onTestFinished, vi } from 'vitest'
import ApplicationOptionField from '../applications/ApplicationOptionField.vue'
import { applicationOptions, type OptionField } from '../applications/applicationOptions'

const scope = { userId: 'qa', factoryId: 'huaxing' } as const

beforeEach(() => {
  const entries = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => entries.set(key, value),
    removeItem: (key: string) => entries.delete(key),
  })
  onTestFinished(() => { vi.unstubAllGlobals() })
  if (!HTMLElement.prototype.scrollIntoView) {
    HTMLElement.prototype.scrollIntoView = vi.fn()
    onTestFinished(() => { Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView') })
  }
})

function render(field: OptionField, label: string, initial = '') {
  const value = ref(initial)
  const picked: string[] = []
  const wrapper = mount({
    setup: () => () => h(ApplicationOptionField, {
      scope, field, label, inputLabel: label, placeholder: label, modelValue: value.value,
      requireInput: field !== 'transportItem',
      'onUpdate:modelValue': (text: string) => { value.value = text },
      onPickItem: (item: string) => { picked.push(item) },
    }),
  }, { attachTo: document.body })
  onTestFinished(() => wrapper.unmount())
  const page = new DOMWrapper(document.body)
  const input = wrapper.get<HTMLInputElement>('input[role="combobox"]')
  async function choose(text: string) {
    await input.trigger('click')
    await flushPromises()
    const items = page.get('[role="listbox"]').findAll('[role="option"]')
    const labels = items.map(item => item.text())
    await items.find(item => item.text() === text)!.trigger('click')
    await flushPromises()
    return labels
  }
  const dialog = () => page.get('[role="dialog"]')
  async function submit() {
    await dialog().get('form').trigger('submit')
    await flushPromises()
  }
  return { input, choose, dialog, submit, value, picked }
}

it('offers the displayed sample codes but keeps the saved choices separate from results, factories and accounts', async () => {
  const { choose, value, dialog, submit } = render('transportSample', '样板数', '1')
  expect(await choose('1CTN 一箱')).toEqual(['添加并收录', '选择删除', 'ACC 合格', 'Rej 不合格', '1CTN 一箱', '参考', '待结果'])
  expect(value.value).toBe('1CTN')
  await choose('选择删除')
  await dialog().get('input[value="1ctn"]').setValue(true)
  await submit()
  expect(value.value).toBe('1CTN')
  const choices = applicationOptions(scope, 'transportSample')
  expect(choices.read().has('1ctn')).toBe(false)
  expect(applicationOptions(scope, 'result').read().has('1ctn')).toBe(true)
  expect(applicationOptions({ ...scope, userId: 'other' }, 'transportSample').read().has('1ctn')).toBe(true)
  expect(applicationOptions({ ...scope, factoryId: 'huadeng' }, 'transportSample').read().has('1ctn')).toBe(true)
  expect(choices.add('1CTN 一箱')).toBe('1CTN')
})

it('keeps the sample quantity in the sheet without offering to collect it with an existing code', async () => {
  const { input, choose, value, dialog, submit } = render('transportSample', '样板数')
  const page = new DOMWrapper(document.body)
  const choices = applicationOptions(scope, 'transportSample')
  await input.setValue('556')
  await input.trigger('keydown', { key: 'Enter' })
  await flushPromises()
  expect(page.get('[role="listbox"]').text()).toContain('添加并收录')
  expect(page.get('[role="listbox"]').text()).not.toContain('556')
  await choose('ACC 合格')
  expect(value.value).toBe('556ACC')
  expect(page.find('[role="listbox"]').exists()).toBe(false)
  await choose('添加并收录')
  expect(dialog().get<HTMLInputElement>('input').element.value).toBe('ACC')
  expect(dialog().text()).not.toContain('556')
  await submit()
  expect(choices.read()).toEqual(choices.initial)
  expect(value.value).toBe('556ACC')
  await choose('ACC 合格')
  expect(value.value).toBe('556ACC')
  expect(page.find('[role="listbox"]').exists()).toBe(false)
  await choose('Rej 不合格')
  expect(value.value).toBe('556Rej')
  await input.setValue('22')
  await choose('ACC 合格')
  expect(value.value).toBe('22ACC')
  await input.setValue('A')
  await choose('ACC 合格')
  expect(value.value).toBe('ACC')
})

it('offers only a new code on blur, keeps the typed sample and reuses the code with a different quantity', async () => {
  const { input, value, dialog, submit, choose } = render('transportSample', '样板数')
  const page = new DOMWrapper(document.body)
  input.element.focus()
  await input.setValue('556BOX')
  await input.trigger('keydown', { key: 'Enter', isComposing: true })
  await flushPromises()
  expect(page.find('[role="listbox"]').exists()).toBe(false)
  input.element.blur()
  await vi.waitFor(() => expect(page.get('[role="option"]').text()).toBe('添加并收录'))
  expect(page.get('[role="listbox"]').text()).toContain('BOX')
  expect(page.get('[role="listbox"]').text()).not.toContain('556')
  const choices = applicationOptions(scope, 'transportSample')
  expect(choices.read().has('box')).toBe(false)
  await page.get('[role="option"]').trigger('click')
  await flushPromises()
  expect(dialog().get<HTMLInputElement>('input').element.value).toBe('BOX')
  await submit()
  expect(value.value).toBe('556BOX')
  expect(choices.read().get('box')).toBe('BOX')
  expect(choices.read().has('556box')).toBe(false)
  await input.setValue('3')
  await choose('BOX')
  expect(value.value).toBe('3BOX')
  expect(applicationOptions({ ...scope, userId: 'other' }, 'transportSample').read().has('box')).toBe(false)
  expect(applicationOptions({ ...scope, factoryId: 'huadeng' }, 'transportSample').read().has('box')).toBe(false)
  await choose('选择删除')
  for (const id of ['box', 'acc']) await dialog().get(`input[value="${id}"]`).setValue(true)
  await submit()
  expect(choices.read().has('box')).toBe(false)
  expect(choices.read().has('acc')).toBe(false)
  expect(value.value).toBe('3BOX')
})

it('collects only the code even if a quantity is pasted into the dialog or sent to the store', async () => {
  const { input, choose, value, dialog, submit } = render('transportSample', '样板数')
  const choices = applicationOptions(scope, 'transportSample')
  await input.setValue('556')
  await choose('添加并收录')
  expect(dialog().get<HTMLInputElement>('input').element.value).toBe('')
  await dialog().get('input').setValue('556')
  expect(dialog().get('button[type="submit"]').attributes('disabled')).toBeDefined()
  await dialog().get('input').setValue('556SET')
  expect(dialog().get('[role="status"]').text()).toContain('仅收录代码「SET」')
  await submit()
  expect(value.value).toBe('556SET')
  expect(choices.read().get('set')).toBe('SET')
  expect(() => choices.add('556')).toThrow()
  expect(choices.add('556ACC')).toBe('ACC')
  expect(choices.add('５５６ Rej')).toBe('Rej')
  expect(choices.read().size).toBe(choices.initial.size + 1)
  expect([...choices.read().values()].join()).not.toContain('556')
})

it('restores a removed sample code without collecting the quantity or modifying the result list', async () => {
  const { input, choose, value, dialog, submit } = render('transportSample', '样板数')
  const choices = applicationOptions(scope, 'transportSample')
  choices.remove(['acc'])
  await input.setValue('556ACC')
  await choose('添加并收录')
  expect(dialog().get<HTMLInputElement>('input').element.value).toBe('ACC')
  await submit()
  expect(choices.read()).toEqual(choices.initial)
  expect(applicationOptions(scope, 'result').read()).toEqual(choices.initial)
  expect(value.value).toBe('556ACC')
})

it('picks test names in order without overwriting the inspection heading or collecting it', async () => {
  const { input, choose, dialog, submit, value, picked } = render('transportItem', '测试项目', '测试前检查')
  const choices = applicationOptions(scope, 'transportItem')
  const defaults = [
    '包装尺寸 Master Carton Size', '包装重量 Master Carton Weight', '投掷 TOY DROP',
    '运输（震箱）Vibration Test', '掷箱（投箱）Carton Drop',
  ]
  expect(input.element.readOnly).toBe(true)
  expect(await choose(defaults[2]!)).toEqual(['添加并收录', '选择删除', ...defaults])
  await choose(defaults[0]!)
  expect(picked).toEqual([defaults[2], defaults[0]])
  expect(input.element.value).toBe('测试前检查')
  await choose('添加并收录')
  expect(dialog().get<HTMLInputElement>('input').element.value).toBe('')
  await dialog().get('input').setValue('外箱检查')
  await submit()
  expect(picked).toEqual([defaults[2], defaults[0], '外箱检查'])
  expect(value.value).toBe('测试前检查')
  expect([...choices.read().values()]).toEqual(['外箱检查', ...defaults])
  expect(applicationOptions(scope, 'transportSample').read().has('外箱检查')).toBe(false)
  expect(applicationOptions({ ...scope, userId: 'other' }, 'transportItem').read().has('外箱检查')).toBe(false)
})

it('preserves existing custom choices and supports removing and restoring a preset independently of the sheet', async () => {
  const choices = applicationOptions(scope, 'transportItem')
  choices.add('旧选项')
  const { input, choose, dialog, submit, picked } = render('transportItem', '测试项目', '原检查标题')
  const preset = '投掷 TOY DROP'
  await choose('旧选项')
  await choose('选择删除')
  await dialog().get(`input[value="${choices.idFor(preset)}"]`).setValue(true)
  await submit()
  expect(choices.read().has(choices.idFor(preset))).toBe(false)
  expect(choices.read().has('旧选项')).toBe(true)
  expect(picked).toEqual(['旧选项'])
  expect(input.element.value).toBe('原检查标题')
  expect(choices.add(preset)).toBe(preset)
  expect(choices.read().size).toBe(6)
})

const defectFields = [
  ['transportCritical', 'Cri极严重'],
  ['transportMajor', 'Maj严重'],
  ['transportMinor', 'Min轻微'],
] as const

it.each([['transportSample', '样板数'], ...defectFields, ['result', '测试结果']] as const)(
  'waits for nonblank input and a second action before opening the %s menu',
  async (field, label) => {
    const { input } = render(field, label)
    const page = new DOMWrapper(document.body)
    const isOpen = () => page.find('[role="listbox"]').exists()
    await input.trigger('click')
    await input.trigger('click')
    await input.trigger('keydown', { key: 'Enter' })
    await input.trigger('keydown', { key: 'ArrowDown' })
    await flushPromises()
    expect(isOpen()).toBe(false)
    await input.setValue('   ')
    await input.trigger('click')
    expect(input.attributes('aria-expanded')).toBe('false')
    await input.setValue('0')
    await input.trigger('keydown', { key: 'Enter', isComposing: true })
    await flushPromises()
    expect(isOpen()).toBe(false)
    for (const action of ['click', 'Enter', 'NumpadEnter', 'Accept']) {
      if (action === 'click') await input.trigger('click')
      else await input.trigger('keydown', { key: action, code: action })
      await flushPromises()
      expect(isOpen(), action).toBe(true)
      expect(input.element.value).toBe('0')
      await input.setValue('')
      await input.trigger('click')
      await flushPromises()
      expect(isOpen()).toBe(false)
      await input.setValue('0')
    }
  },
)

it.each(defectFields)('rejects invalid %s counts before collecting them and accepts zero on retry', async (field, label) => {
  const { input, choose, dialog, submit, value } = render(field, label)
  const choices = applicationOptions(scope, field)
  expect(input.attributes('inputmode')).toBe('numeric')
  await input.setValue('1.5')
  expect(input.attributes('aria-invalid')).toBe('true')
  await choose('添加并收录')
  await submit()
  expect(dialog().get('[role="alert"]').text()).toContain('0 或正整数')
  expect(value.value).toBe('1.5')
  expect(choices.read().size).toBe(0)
  await dialog().get('input').setValue('0')
  await submit()
  expect(value.value).toBe('0')
  expect(input.attributes('aria-invalid')).toBe('false')
  expect([...choices.read().values()]).toEqual(['0'])
  for (const invalid of ['-1', '0.5', '9007199254740992', '']) expect(() => choices.add(invalid)).toThrow()
})

it.each(defectFields)(
  'saves and reuses %s choices, then removes multiple options without clearing the cell or other lists',
  async (field, label) => {
    const { input, choose, dialog, submit, value } = render(field, label)
    const choices = applicationOptions(scope, field)
    const other = applicationOptions(scope, field === 'transportCritical' ? 'transportMajor' : 'transportCritical')
    other.add('3')
    choices.add('2')
    await input.setValue('3')
    await choose('添加并收录')
    await dialog().get('input').setValue('3')
    await submit()
    expect(value.value).toBe('3')
    expect(applicationOptions(scope, field).read().get('3')).toBe('3')
    expect(applicationOptions({ ...scope, userId: 'other' }, field).read().has('3')).toBe(false)
    expect(applicationOptions({ ...scope, factoryId: 'huadeng' }, field).read().has('3')).toBe(false)
    await input.setValue('2')
    await choose('3')
    expect(value.value).toBe('3')
    await choose('选择删除')
    for (const id of ['2', '3']) await dialog().get(`input[value="${id}"]`).setValue(true)
    await submit()
    expect(choices.read()).toEqual(choices.initial)
    expect(other.read().get('3')).toBe('3')
    expect(value.value).toBe('3')
  },
)
