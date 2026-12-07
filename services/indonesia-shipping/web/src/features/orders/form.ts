import { reactive, shallowRef, type ShallowRef } from 'vue'
import { toast } from '../../components/ui/toast'
export type Update<T> = T | ((previous: T) => T)
export function editable<T>(initial?: T): [ShallowRef<T>, (next: Update<T>) => void] {
  const value = shallowRef(initial) as ShallowRef<T>
  return [
    value,
    (next) => {
      value.value = typeof next === 'function' ? (next as (previous: T) => T)(value.value) : next
    },
  ]
}
export type Path = string | (string | number)[]
export function recordForm<T extends object = Record<string, any>>() {
  const values: Record<string, any> = reactive({})
  const rules = new Map<
    string,
    {
      path: Path
      message: string
      rules: { required?: boolean; message?: string; validator?: (rule: unknown, value: any) => Promise<void> }[]
    }
  >()
  function getFieldValue(path: Path): any {
    return (Array.isArray(path) ? path : [path]).reduce((v, k) => v?.[k], values)
  }
  function setFieldValue(path: Path, value: unknown) {
    const keys = Array.isArray(path) ? path : [path]
    let target = values
    keys.slice(0, -1).forEach((k, i) => {
      target = target[k] ??= typeof keys[i + 1] === 'number' ? [] : {}
    })
    target[keys[keys.length - 1]] = value
  }
  function resetFields() {
    Object.keys(values).forEach((k) => delete values[k])
  }
  function getFieldsValue(): T {
    return { ...values } as T
  }
  async function validateFields() {
    for (const { path, message, rules: checks } of rules.values()) {
      const v = getFieldValue(path)
      for (const rule of checks) {
        try {
          if (rule.required && (v == null || String(v).trim() === '')) throw new Error(rule.message || message)
          await rule.validator?.(rule, v)
        } catch (e) {
          toast.warning(e instanceof Error ? e.message : message)
          throw e
        }
      }
    }
    return getFieldsValue()
  }
  return {
    values,
    rules,
    getFieldValue,
    setFieldValue,
    resetFields,
    getFieldsValue,
    validateFields,
    setFieldsValue: (fields: Partial<T>) => Object.assign(values, fields),
  }
}
export type RecordForm = ReturnType<typeof recordForm>
