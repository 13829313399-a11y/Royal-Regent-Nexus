import type { SemiBatchBucket } from '@/api/warehouseOperations'

import { semiVoucher } from './semiPresentation'

export const shanghaiToday = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
export const safeInventoryText = (value?: string) => semiVoucher(value, '原记录')
  .replace(/\b(?:DRAFT|POSTED|CANCELLED|NORMAL|DEFECT_PENDING|NEW|SKIP|ERROR)\b/g, '') || '—'
export const bucketName = (bucket?: SemiBatchBucket | '') => bucket === 'DEFECT_PENDING' ? '待处理不良' : '正常库存'
