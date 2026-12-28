import { describe, it, expect } from 'vitest'
import { semiVoucher } from '../semiPresentation'
describe('R3 真实编号格式与外部凭证身份', () => {
  it('保留完整外部号及前导零，仅隐藏实际内部ID格式', () => {
    expect(semiVoucher('SF-001')).toBe('SF-001')
    expect(semiVoucher('00017')).toBe('00017')
    expect(semiVoucher('SF-WORK-0007')).toBe('SF-WORK-0007')
    expect(semiVoucher('SF-abc12345')).toBe('SF-abc12345')
    expect(semiVoucher('SF-0123456789abcdef0123')).toBe('')
    expect(semiVoucher('FB-0123456789abcdef0123')).toBe('')
    expect(semiVoucher('SL-0123456789abcdef012345')).toBe('')
  })
})
