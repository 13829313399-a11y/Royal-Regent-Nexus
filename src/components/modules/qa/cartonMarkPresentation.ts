import type { CartonMarkComparisonItem, CartonMarkDocumentContentComparison } from '@/api/cartonMark'
import type { LeftLabelFeedback } from './cartonMarkRecords'

export function getPhotoStatusClass(status: string) {
  if (status === '核对通过') {
    return 'bg-green-50 text-green-700'
  }

  if (status === '发现异常') {
    return 'bg-red-50 text-red-700'
  }

  return 'bg-amber-50 text-amber-700'
}

export function getAutoCheckStatusClass(status: string) {
  if (status === '核对通过') {
    return 'border-green-200 bg-green-50 text-green-700'
  }

  if (status === '发现异常') {
    return 'border-red-200 bg-red-50 text-red-700'
  }

  if (status === '未识别') {
    return 'border-slate-200 bg-slate-50 text-slate-600'
  }

  return 'border-amber-200 bg-amber-50 text-amber-700'
}

export function getDocumentCheckStatusClass(status: string) {
  if (status === '核对通过') return 'border-green-200 bg-green-50 text-green-700'
  if (status === '发现差异') return 'border-red-200 bg-red-50 text-red-700'
  return 'border-amber-200 bg-amber-50 text-amber-700'
}

export function getDocumentComparisonStatusLabel(status: CartonMarkDocumentContentComparison['status']) {
  if (status === 'pass') return '一致'
  if (status === 'changed') return '文字改变'
  if (status === 'missing') return 'PDF 缺失'
  if (status === 'unexpected') return 'PDF 多出'
  if (status === 'review') return '需复核'
  return '待判断'
}

export function getDocumentComparisonStatusClass(status: CartonMarkDocumentContentComparison['status']) {
  if (status === 'pass') return 'bg-green-50 text-green-700'
  if (status === 'changed') return 'bg-red-50 text-red-700'
  if (status === 'missing' || status === 'unexpected') return 'bg-orange-50 text-orange-700'
  return 'bg-amber-50 text-amber-700'
}

export function getComparisonStatusLabel(status: CartonMarkComparisonItem['status']) {
  if (status === 'pass') return '通过'
  if (status === 'mismatch') return '不一致'
  if (status === 'missing_expected') return 'PDF 未识别'
  if (status === 'missing_actual') return '照片未识别'
  if (status === 'review') return '需复核'
  return '待判断'
}

export function getComparisonStatusClass(status: CartonMarkComparisonItem['status']) {
  if (status === 'pass') return 'bg-green-50 text-green-700'
  if (status === 'mismatch') return 'bg-red-50 text-red-700'
  if (status === 'missing_expected' || status === 'missing_actual') return 'bg-orange-50 text-orange-700'
  return 'bg-amber-50 text-amber-700'
}

export function getComparisonScopeLabel(scope: CartonMarkComparisonItem['comparison_scope'] | undefined) {
  return scope === 'left_label' ? '左侧字段名' : '右侧数值'
}

function isLeftLabelComparison(item: CartonMarkComparisonItem) {
  return item.comparison_scope === 'left_label' || item.field_key.startsWith('left_label:')
}

export function buildLeftLabelFeedback(comparisons: CartonMarkComparisonItem[]): LeftLabelFeedback {
  const leftLabelComparisons = comparisons.filter(isLeftLabelComparison)
  return {
    total: leftLabelComparisons.length,
    passed: leftLabelComparisons.filter((item) => item.status === 'pass').length,
    issues: leftLabelComparisons.filter((item) => item.status !== 'pass'),
  }
}

export function getLeftLabelFeedbackText(feedback: LeftLabelFeedback) {
  if (feedback.total === 0) {
    return '本次结果尚未返回左侧字段名核验记录；请重新自动核对以生成反馈。'
  }

  if (feedback.issues.length === 0) {
    return `已核对 ${feedback.total} 个左侧字段名，均与 PDF 模板一致。`
  }

  return `已核对 ${feedback.total} 个左侧字段名，其中 ${feedback.passed} 个一致，${feedback.issues.length} 个需要处理。`
}

export function getLeftLabelFeedbackBadge(feedback: LeftLabelFeedback) {
  if (feedback.total === 0) return '待生成反馈'
  if (feedback.issues.length === 0) return '左侧字段名一致'
  return `需处理 ${feedback.issues.length} 项`
}

export function getLeftLabelFeedbackClass(feedback: LeftLabelFeedback) {
  if (feedback.total === 0) return 'border-amber-200 bg-amber-50 text-amber-800'
  if (feedback.issues.length > 0) return 'border-red-200 bg-red-50 text-red-800'
  return 'border-green-200 bg-green-50 text-green-800'
}

export function getLeftLabelFeedbackBadgeClass(feedback: LeftLabelFeedback) {
  if (feedback.total === 0) return 'bg-amber-100 text-amber-800'
  if (feedback.issues.length > 0) return 'bg-red-100 text-red-800'
  return 'bg-green-100 text-green-800'
}

export function formatConfidence(confidence: number) {
  return `${Math.round(confidence * 100)}%`
}

export function formatDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(value))
}
