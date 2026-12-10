import { expect, it, vi } from 'vitest'
import { shallowReactive } from 'vue'
import { numberDraft } from '../features/shipments/drafts'
function mount(value: number | undefined = 12) {
  const onCommit = vi.fn(() => true as boolean | Promise<boolean>),
    props = shallowReactive<{ value: number | undefined; onCommit: typeof onCommit }>({ value, onCommit })
  const d = numberDraft(props)
  return {
    onCommit,
    state: { props, flush: d.commit },
    render: () => ({
      value: d.draft.value,
      onChange: (v: number | null) => (d.draft.value = v),
      onBlur: d.commit,
    }),
  }
}
it('数字草稿等待数量校验，随后滚动/blur 与批量提交共用同一次请求', async () => {
  const cell = mount()
  cell.render().onChange(34)
  cell.render()
  let complete!: (accepted: boolean) => void
  cell.onCommit.mockReturnValue(
    new Promise<boolean>((resolve) => {
      complete = resolve
    }),
  )
  const flush = cell.state.flush(),
    blur = cell.render().onBlur()
  expect(cell.onCommit).toHaveBeenCalledExactlyOnceWith(34)
  cell.state.props.value = 34
  cell.render()
  complete(true)
  expect(await flush).toBe(true)
  expect(await blur).toBe(true)
  await cell.render().onBlur()
  expect(cell.onCommit).toHaveBeenCalledTimes(1)
})
it('数量校验拒绝时返回 false，保持原数字，不允许继续填充', async () => {
  const cell = mount()
  cell.render().onChange(99)
  cell.render()
  cell.onCommit.mockReturnValue(false)
  expect(await cell.state.flush()).toBe(false)
  expect(cell.render().value).toBe(12)
})

it('未提供显示值时选中输入框为空，输入 0 后离格恢复空白且不写入数据', async () => {
  const cell = mount()
  cell.state.props.value = undefined
  cell.render()
  expect(cell.render().value).toBeNull()
  cell.render().onChange(0)
  expect(cell.render().value).toBe(0)
  expect(await cell.render().onBlur()).toBe(true)
  expect(cell.render().value).toBeNull()
  expect(cell.onCommit).not.toHaveBeenCalled()
})

it('隐藏零值不截断 0 开头的小数输入，非零数量离格正常提交', async () => {
  const cell = mount()
  cell.state.props.value = undefined
  cell.render()
  cell.render().onChange(0)
  expect(cell.render().value).toBe(0)
  cell.render().onChange(0.0081)
  expect(cell.render().value).toBe(0.0081)
  expect(await cell.render().onBlur()).toBe(true)
  expect(cell.onCommit).toHaveBeenCalledExactlyOnceWith(0.0081)
})

it('从非零数量修改为 0 时仍提交真实的 0，仅把回显设为空白', async () => {
  const cell = mount(9)
  cell.render().onChange(0)
  cell.render()
  expect(await cell.render().onBlur()).toBe(true)
  expect(cell.onCommit).toHaveBeenCalledExactlyOnceWith(0)
  cell.state.props.value = undefined
  cell.render()
  expect(cell.render().value).toBeNull()
})
