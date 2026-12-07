import { validateExportSession } from '../auth/validateExportSession'
import { getSessionGeneration, isNexusSessionLocked } from '../auth/permissions'
import { toast } from '../components/ui/toast'

export function createActionGuard(state: () => { readOnly: boolean; nexus: boolean; path: string }) {
  let approved: HTMLElement | null = null
  let checking = false
  return function blockReadOnlyAction(event: MouseEvent) {
    const el =
      event.target instanceof Element ? event.target.closest<HTMLElement>('button,a,[role="button"]') : null
    if (!el) return
    const label = [el.innerText || el.textContent, el.getAttribute('aria-label')].filter(Boolean).join(' ')
    const { readOnly, nexus, path } = state()
    if (
      readOnly &&
      /新建|入库登记|登记入库|单项入库|整单入库|统一入库|确认入库|统一出库|调整追踪|恢复自动|批量下单|修正华胜益编号|加入当前采购单|新增|添加|编辑|删除|保存|上传|导入|生成|合并|清空|停用|启用|标记|取消|套用|回填|重编号/.test(
        label,
      )
    ) {
      event.preventDefault()
      event.stopPropagation()
      toast.warning('当前账户在此模块为只读权限')
      return
    }
    if (!nexus || !/导出|打印/.test(label)) return
    if (approved === el) {
      approved = null
      return
    }
    event.preventDefault()
    event.stopPropagation()
    if (checking) return
    checking = true
    const generation = getSessionGeneration()
    void validateExportSession(generation)
      .then((ok) => {
        if (
          ok &&
          !isNexusSessionLocked() &&
          generation === getSessionGeneration() &&
          state().path === path &&
          el.isConnected
        ) {
          approved = el
          try {
            el.click()
          } finally {
            approved = null
          }
        }
      })
      .finally(() => {
        checking = false
      })
  }
}
