import type { ApplicationScope } from './factory'
import { createRandomUuid } from '@/lib/randomUuid'
import { builtInToyName, isCustomToyType, testNameKey, toyTypes, type CustomToyType } from './application'
import { customCatalog, preferences, type FunctionalExtras } from './functionalToyExtras'

interface ToyPreset {
  type: CustomToyType
  tests: FunctionalExtras
}

export class ToyTypeError extends Error {}

function normalizeTests(value: FunctionalExtras) {
  return preferences(value, customCatalog)
}

// Names and their checklists change in one write. Keep this separate from the
// original functional-toy preferences and from individual application records.
export function customToyTypes(scope: ApplicationScope) {
  const key = 'rr.qa.custom-toy-types.v1:' + scope.factoryId + ':' + encodeURIComponent(scope.userId)

  function read(): ToyPreset[] {
    const raw = window.localStorage.getItem(key)
    if (raw === null) return []
    const entries = JSON.parse(raw)
    if (!Array.isArray(entries)) throw new ToyTypeError('玩具类型清单格式异常。')
    const names = new Set<string>()
    const ids = new Set<string>()
    return entries.map(entry => {
      const type = entry?.type
      if (!isCustomToyType(type) || ids.has(type.id) || names.has(testNameKey(type.name))) {
        throw new ToyTypeError('玩具类型清单格式异常。')
      }
      ids.add(type.id)
      names.add(testNameKey(type.name))
      return { type, tests: normalizeTests(entry.tests) }
    })
  }

  function write(entries: ToyPreset[]) {
    if (entries.length) window.localStorage.setItem(key, JSON.stringify(entries))
    else window.localStorage.removeItem(key)
  }

  function find(entries: ToyPreset[], type: CustomToyType) {
    const entry = entries.find(item => item.type.id === type.id)
    if (!entry) throw new ToyTypeError('此玩具类型已删除，请重新选择。')
    return entry
  }

  function add(text: string, tests: FunctionalExtras) {
    const entries = read()
    const name = text.trim()
    if (!name) throw new ToyTypeError('请填写玩具类型名称。')
    const names = [...toyTypes, ...toyTypes.map(builtInToyName), ...entries.map(item => item.type.name)]
    if (names.some(label => testNameKey(label) === testNameKey(name))) {
      throw new ToyTypeError('已有同名玩具类型，请换一个名称。')
    }
    const type = { id: createRandomUuid(), name }
    if (!isCustomToyType(type)) throw new ToyTypeError('请输入不超过 40 个字符的玩具类型名称。')
    const entry = { type, tests: normalizeTests(tests) }
    write([...entries, entry])
    return entry
  }

  function save(type: CustomToyType, tests: FunctionalExtras) {
    const entries = read()
    const entry = find(entries, type)
    entry.tests = normalizeTests(tests)
    write(entries)
    return entry
  }

  return {
    list: () => read().map(item => item.type),
    tests: (type: CustomToyType) => find(read(), type).tests,
    add, save,
    remove: (ids: string[]) => write(read().filter(item => !ids.includes(item.type.id))),
  }
}
