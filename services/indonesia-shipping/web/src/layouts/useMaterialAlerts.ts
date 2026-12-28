import { ref, watch, type Ref } from 'vue'
import { api } from '../api/client'
import { isNexusSessionLocked } from '../auth/permissions'
import { publicAsset } from '../deployment'
import { watchMaterialAlerts } from '../utils/materialAlertRefresh'
interface AlertStats {
  pending_critical: number
  pending_warning: number
  pending_total: number
}

export function useMaterialAlerts(allowed: Ref<boolean>, open: () => void) {
  const count = ref<number | null>(null)
  watch(
    allowed,
    (enabled, _, cleanup) => {
      count.value = null
      if (!enabled) return
      let digest = ''
      let notification: Notification | undefined
      const timer = setTimeout(() => {
        if (!isNexusSessionLocked() && 'Notification' in window && Notification.permission === 'default')
          void Notification.requestPermission().catch(() => {})
      }, 3000)
      const stop = watchMaterialAlerts(
        async () => (await api.get<AlertStats>('/material-alerts/stats', { skipErrorToast: true } as any)).data,
        (stats) => {
          if (isNexusSessionLocked()) return
          count.value =
            Number.isSafeInteger(stats.pending_total) && stats.pending_total >= 0 ? stats.pending_total : null
          const critical = stats.pending_critical || 0,
            warning = stats.pending_warning || 0
          if (!critical && !warning) {
            digest = ''
            return
          }
          if (!('Notification' in window) || Notification.permission !== 'granted') return
          const key = [critical, warning, count.value].join('|')
          if (key === digest) return
          digest = key
          notification?.close()
          notification = new Notification(
            '物料追踪 · ' + (critical ? critical + ' 项超急提醒' : warning + ' 项紧急提醒'),
            {
              body: [
                critical && '超急 ' + critical + ' 项',
                warning && '紧急 ' + warning + ' 项',
                '点击查看详情并处理',
              ]
                .filter(Boolean)
                .join('，'),
              icon: publicAsset(import.meta.env.BASE_URL, 'favicon.svg'),
              tag: 'material-alerts',
              requireInteraction: critical > 0,
            },
          )
          notification.onclick = () => {
            if (!isNexusSessionLocked() && allowed.value) {
              window.focus()
              open()
            }
            notification?.close()
          }
        },
        (err) => console.warn('[MaterialAlerts] check failed', err),
      )
      cleanup(() => {
        clearTimeout(timer)
        stop()
        notification?.close()
      })
    },
    { immediate: true, flush: 'sync' },
  )
  return count
}
