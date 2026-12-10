import dayjs from 'dayjs'
import {
  defineComponent,
  h,
  inject,
  onScopeDispose,
  provide,
  ref,
  useId,
  watchEffect,
  type InjectionKey,
} from 'vue'
import type { Path, RecordForm } from './form'
const formKey: InjectionKey<{ form: RecordForm; change: (values: any) => void }> = Symbol('form')
const listKey: InjectionKey<() => string> = Symbol('list')
const fieldKey: InjectionKey<{
  read: () => any
  write: (value: any) => void
  label: () => string
  name: () => string
}> = Symbol('field')
const attributes = (a: any) =>
  Object.fromEntries(
    Object.entries(a).filter(([k]) =>
      [
        'class',
        'style',
        'title',
        'placeholder',
        'disabled',
        'readonly',
        'maxLength',
        'rows',
        'min',
        'max',
        'id',
        'name',
        'aria-label',
        'onBlur',
        'onFocus',
        'onKeydown',
      ].includes(k),
    ),
  )
export const RecordFields = defineComponent({
  name: 'RecordFields',
  props: ['form', 'onValuesChange'],
  setup(p, { slots }) {
    provide(formKey, { form: p.form, change: (v) => p.onValuesChange?.(v) })
    return () => h('div', { class: 'order-record-form' }, slots.default?.())
  },
})
export const RecordField = defineComponent({
  name: 'RecordField',
  inheritAttrs: false,
  props: ['name', 'label', 'rules', 'hidden', 'initialValue', 'extra', 'normalize', 'getValueProps'],
  setup(p, { slots }) {
    const context = inject(formKey, null),
      list = inject(listKey, null),
      id = useId()
    const path = (): Path => (list ? [list(), ...(Array.isArray(p.name) ? p.name : [p.name])] : p.name)
    if (p.name !== undefined && context) {
      provide(fieldKey, {
        read: () => {
          const v = context.form.getFieldValue(path())
          return p.getValueProps ? p.getValueProps(v).value : v
        },
        write: (raw) => {
          const v = p.normalize ? p.normalize(raw) : raw
          context.form.setFieldValue(path(), v)
          context.change({ [String(p.name)]: v })
        },
        name: () => [path()].flat().join('.'),
        label: () => p.label || String(p.name),
      })
      watchEffect(() => {
        const key = path()
        if (p.initialValue !== undefined && context.form.getFieldValue(key) === undefined)
          context.form.setFieldValue(key, p.initialValue)
        context.form.rules.set(id, { path: key, rules: p.rules || [], message: p.label || String(p.name) })
      })
      onScopeDispose(() => context.form.rules.delete(id))
    }
    return () =>
      h('label', { class: 'order-field', hidden: p.hidden || undefined }, [
        p.label ? h('span', p.label) : null,
        ...(slots.default?.() || []),
        p.extra ? h('small', { class: 'field-extra' }, [p.extra]) : null,
      ])
  },
})
export const RecordList = defineComponent({
  name: 'RecordList',
  props: ['name', 'renderList'],
  setup(p) {
    const { form } = inject(formKey)!
    provide(listKey, () => p.name)
    return () => {
      const arr: Record<string, unknown>[] = form.getFieldValue(p.name) || []
      return h(
        'section',
        p.renderList(
          arr.map((_, name) => ({ name, key: name })),
          {
            add: (v: Record<string, unknown>) => form.setFieldValue(p.name, [...arr, v]),
            remove: (index: number) =>
              form.setFieldValue(
                p.name,
                arr.filter((_, i) => i !== index),
              ),
          },
        ),
      )
    }
  },
})
function control(name: string, kind: string) {
  return defineComponent({
    name,
    inheritAttrs: false,
    setup(_, { attrs, slots }) {
      const a: any = attrs,
        field = inject(fieldKey, null),
        id = useId(),
        search = ref(''),
        local = ref<any>(a.defaultValue ?? ''),
        value = () => (a.value !== undefined ? a.value : field ? field.read() : local.value)
      const write = (v: any, event?: any) => {
        local.value = v
        field?.write(v)
        if (kind === 'text' || kind === 'search' || kind === 'area' || kind === 'check') a.onChange?.(event)
        else a.onChange?.(v)
      }
      const options = (): { value: any; label?: string; disabled?: boolean }[] => a.options || []
      return () => {
        const v = value(),
          attrs: Record<string, any> = {
            ...attributes(a),
            id: a.id || 'order-' + kind + '-' + id,
            name: a.name || field?.name() || 'order-' + kind,
            'aria-label': a['aria-label'] || field?.label() || a.placeholder || undefined,
          },
          base = { ...attrs, class: ['order-input', attrs.class] }
        if (kind === 'choice') {
          const opts = options(),
            q = search.value.trim().toLowerCase(),
            displayed = opts.filter(
              (o) =>
                !q ||
                o.value === v ||
                String(o.label ?? o.value)
                  .toLowerCase()
                  .includes(q),
            )
          const select = h(
            'select',
            {
              ...base,
              value: String(v ?? ''),
              onChange: (e) => {
                const o = opts.find((o) => String(o.value) === (e.target as HTMLInputElement).value)
                write(o?.value)
                search.value = ''
              },
            },
            [
              !opts.some((o) => o.value === '') && (a.allowClear || v == null || a.placeholder)
                ? h('option', { value: '' }, a.placeholder || '请选择')
                : null,
              ...displayed.map((o) =>
                h('option', { value: String(o.value), disabled: o.disabled }, String(o.label ?? o.value)),
              ),
            ],
          )
          return a.showSearch && opts.length > 8
            ? h('span', { class: 'search-select' }, [
                h('input', {
                  type: 'search',
                  id: String(attrs.id) + '-filter',
                  name: String(attrs.name) + '-filter',
                  'aria-label': '搜索选项',
                  placeholder: '筛选选项',
                  value: search.value,
                  onInput: (e) => (search.value = (e.target as HTMLInputElement).value),
                  disabled: a.disabled,
                }),
                select,
              ])
            : select
        }
        if (kind === 'date')
          return h('input', {
            ...base,
            type: 'date',
            value: v && dayjs(v).isValid() ? dayjs(v).format('YYYY-MM-DD') : '',
            onChange: (e) =>
              write((e.target as HTMLInputElement).value ? dayjs((e.target as HTMLInputElement).value) : null),
          })
        if (kind === 'number')
          return h('span', { class: 'order-number' }, [
            h('input', {
              ...base,
              type: 'number',
              step: a.step || (a.precision === 0 ? '1' : 'any'),
              value: v ?? '',
              onInput: (e) => {
                const raw = (e.target as HTMLInputElement).value
                if (raw === '') {
                  write(null)
                  return
                }
                const num = Number(raw)
                if (Number.isFinite(num))
                  write(
                    Math.min(
                      a.max ?? Infinity,
                      Math.max(
                        a.min ?? -Infinity,
                        Number.isInteger(a.precision) ? Number(num.toFixed(a.precision)) : num,
                      ),
                    ),
                  )
              },
            }),
            a.addonAfter ? h('small', a.addonAfter) : null,
          ])
        if (kind === 'check' || kind === 'switch')
          return h('label', { class: 'order-check' }, [
            h('input', {
              ...attrs,
              type: 'checkbox',
              role: kind === 'switch' ? 'switch' : undefined,
              checked: a.checked ?? v ?? false,
              onChange: (e) => write((e.target as HTMLInputElement).checked, e),
            }),
            ...(slots.default?.() || []),
            kind === 'switch' ? (v ? a.checkedChildren : a.unCheckedChildren) : null,
          ])
        if (kind === 'suggest')
          return h('span', [
            h('input', {
              ...base,
              list: id,
              value: v ?? '',
              onInput: (e) => write((e.target as HTMLInputElement).value),
            }),
            h(
              'datalist',
              { id },
              options().map((o) => h('option', { value: o.value }, o.label)),
            ),
          ])
        return h(kind === 'area' ? 'textarea' : 'input', {
          ...base,
          type: kind === 'search' ? 'search' : undefined,
          value: v ?? '',
          onInput: (e) => {
            write((e.target as HTMLInputElement).value, e)
            if (kind === 'search') a.onSearch?.((e.target as HTMLInputElement).value)
          },
          onKeydown: (e) => {
            if (e.key === 'Enter') a.onPressEnter?.(e)
          },
        })
      }
    },
  })
}
export const TextField = control('TextField', 'text'),
  SearchField = control('SearchField', 'search'),
  LongText = control('LongText', 'area'),
  NumberField = control('NumberField', 'number'),
  DateField = control('DateField', 'date'),
  CheckField = control('CheckField', 'check'),
  ChoiceField = control('ChoiceField', 'choice'),
  SuggestField = control('SuggestField', 'suggest'),
  ToggleField = control('ToggleField', 'switch')
export const DateRange = defineComponent({
  name: 'DateRange',
  props: ['value', 'placeholder', 'onChange'],
  setup(p) {
    return () =>
      h(
        'span',
        { class: 'order-date-range' },
        [0, 1].map((i) =>
          h(DateField, {
            value: p.value?.[i],
            'aria-label': p.placeholder?.[i] || '日期',
            onChange: (v: dayjs.Dayjs | null) => {
              const next = [...(p.value || [null, null])]
              next[i] = v
              p.onChange(next)
            },
          }),
        ),
      )
  },
})
