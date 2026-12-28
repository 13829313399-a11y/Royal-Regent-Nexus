import { computed, shallowRef, watch as watchState } from 'vue'
import TrackingHeaderFilter from '../../components/TrackingHeaderFilter.vue'
import {
  filterTrackingMaterials,
  materialTrackingCompletion,
  type MaterialTrackingFilters,
} from '../../utils/materialTrackingFilters'
import { trackingColumns, trackingOptions } from './TrackingColumns'
import { api } from '../../api/client'
import { useNavigationDraft } from '../../auth/navigationState'
import { getStoredSession, hasBits } from '../../auth/permissions'
import { toast } from '../../components/ui/toast'
import { refreshMaterialAlerts } from '../../utils/materialAlertRefresh'
import { Action, DotBadge, Hint, node, QuantityProgress, Stack, StatusTag, Text } from '../orders/controls'
import { useLoadState } from '../orders/loadState'
import {
  numberFmt,
  PROFILE_CATEGORIES,
  statusMeta,
  type AlertItem,
  type AlertResponse,
  type LeadProfile,
  type ProfileMatrixRow,
  type TrackingOrder,
  type TrackingRevision,
} from './MaterialAlertsDomain'
import { MaterialAlertsState } from './MaterialAlertsState'
export function useMaterialAlertsWorkspace() {
  const state = MaterialAlertsState()
  const fetchState = useLoadState()
  const statsCache = computed(() => {
    const { data } = state
    return (() => {
      const items = data.items || []
      return {
        pending: items.filter((x) => x.status === 'normal' || x.status === 'unconfigured').length,
        critical: items.filter((x) => x.status === 'critical').length,
        warning: items.filter((x) => x.status === 'warning').length,
        shortage: items.reduce((sum, x) => sum + Number(x.shortage_qty || 0), 0),
        orders: data.order_count ?? new Set(items.flatMap((x) => x.order_nos || [])).size,
        covered: items.filter((x) => x.status === 'covered').length,
        unconfigured: items.filter((x) => x.status === 'unconfigured').length,
        purchase: items.filter((x) => x.tracking_type === 'purchase').length,
        plastic: items.filter((x) => x.tracking_type === 'plastic').length,
        vinyl: items.filter((x) => x.tracking_type === 'vinyl').length,
      }
    })()
  })
  const filters = shallowRef<MaterialTrackingFilters>({})
  const filterOptions = computed(() => trackingOptions(state.data.items))
  const filteredCache = computed(() =>
    filterTrackingMaterials(state.data.items, {
      ...filters.value,
      keyword: state.q,
      scope: state.scope,
      typeScope: state.typeScope,
    }),
  )
  function clearTrackingFilters() {
    state.setQ('')
    state.setScope('全部')
    state.setTypeScope('全部类型')
    filters.value = {}
  }
  function updateFilters(next: MaterialTrackingFilters) {
    if (next.risks?.length && next.risks !== filters.value.risks) state.setScope('全部')
    filters.value = next
  }
  function trackingTitle(key: keyof typeof trackingColumns) {
    return node(TrackingHeaderFilter, {
      key,
      column: trackingColumns[key],
      filters: filters.value,
      options: filterOptions.value,
      onChange: updateFilters,
    })
  }
  const profileRowsCache = computed(() => {
    const { profiles, profileSearch } = state
    return (() => {
      const grouped = new Map<string, LeadProfile[]>()
      profiles.forEach((profile) => {
        const key = profile.product_code.trim()
        grouped.set(key, [...(grouped.get(key) || []), profile])
      })
      const keyword = profileSearch.trim().toLowerCase()
      return [...grouped.entries()]
        .map(([productCode, rows]) => {
          const newest = [...rows].sort((a, b) =>
            String(b.updated_at || '').localeCompare(String(a.updated_at || '')),
          )[0]
          return {
            product_code: productCode,
            product_name: rows.find((x) => x.product_name)?.product_name || '',
            active: rows.some((x) => x.active !== false),
            source_name: newest?.source_name,
            updated_at: newest?.updated_at,
            categories: Object.fromEntries(
              PROFILE_CATEGORIES.map((category) => [category, rows.filter((x) => x.category === category)]),
            ),
          }
        })
        .filter((row) => !keyword || `${row.product_code} ${row.product_name}`.toLowerCase().includes(keyword))
        .sort((a, b) => a.product_code.localeCompare(b.product_code, 'zh-CN', { numeric: true }))
    })()
  })
  const view = computed(() => {
    const {
      data,
      profiles,
      loading,
      revisionId,
      revisions,
      q,
      scope,
      typeScope,
      preview,
      previewOpen,
      saving,
      profileSearch,
      profileEditorOpen,
      editingCode,
      profileSaving,
      orderDetailItem,
      adjustingOrder,
      adjustmentSaving,
      historyOrder,
      adjustmentHistory,
      historyPage,
      historyLoading,
      setData,
      setProfiles,
      setLoading,
      setRevisionId,
      setRevisions,
      setQ,
      setScope,
      setTypeScope,
      setPreview,
      setPreviewOpen,
      setSaving,
      setProfileSearch,
      setProfileEditorOpen,
      setEditingCode,
      setProfileSaving,
      setOrderDetailItem,
      setAdjustingOrder,
      setAdjustmentSaving,
      setHistoryOrder,
      setAdjustmentHistory,
      setHistoryPage,
      setHistoryLoading,
      fileRef,
      loadSequence,
      profileForm,
      adjustmentForm,
      historySequence,
    } = state
    const message = toast
    const canAdjust = !revisionId && hasBits(getStoredSession()?.usereditpower, [4])
    async function loadAdjustmentHistory(order: TrackingOrder, page = 1) {
      const sequence = ++historySequence.value
      setHistoryOrder(order)
      setHistoryPage(page)
      setHistoryLoading(true)
      setAdjustmentHistory({ items: [], total: 0 })
      try {
        const response = await api.get('/material-alerts/adjustment-history', {
          params: { order_key: order.key, page },
        })
        if (sequence === historySequence.value) setAdjustmentHistory(response.data)
      } finally {
        if (sequence === historySequence.value) setHistoryLoading(false)
      }
    }
    function openAdjustment(order: TrackingOrder) {
      setAdjustingOrder(order)
      const adjustment = order.adjustment
      adjustmentForm.resetFields()
      adjustmentForm.setFieldsValue({
        required_qty:
          adjustment?.required_delta == null
            ? null
            : Math.max(0, order.source_required_qty + adjustment.required_delta),
        ordered_qty:
          adjustment?.ordered_qty == null
            ? null
            : Math.max(
                0,
                order.source_ordered_qty +
                  adjustment.ordered_qty -
                  (adjustment.ordered_base ?? order.source_ordered_qty),
              ),
        received_qty:
          adjustment?.received_qty == null
            ? null
            : Math.max(
                0,
                order.source_received_qty +
                  adjustment.received_qty -
                  (adjustment.received_base ?? order.source_received_qty),
              ),
        outbound_qty:
          adjustment?.outbound_qty == null
            ? null
            : Math.max(
                0,
                order.source_outbound_qty +
                  adjustment.outbound_qty -
                  (adjustment.outbound_base ?? order.source_outbound_qty),
              ),
        manual_qty:
          adjustment?.manual_qty == null
            ? null
            : Math.max(
                0,
                order.source_manual_qty +
                  adjustment.manual_qty -
                  (adjustment.manual_base ?? order.source_manual_qty),
              ),
        status: adjustment?.status,
        note: adjustment?.note || '',
      })
    }
    async function saveAdjustment(reset = false) {
      if (!adjustingOrder || !canAdjust) return
      const values = reset ? {} : await adjustmentForm.validateFields()
      setAdjustmentSaving(true)
      try {
        await api.put('/material-alerts/adjustment', {
          ...values,
          reset,
          order_key: adjustingOrder.key,
          expected_version: adjustingOrder.adjustment_version || 0,
          expected_revision_id: data.latest_revision_id,
          expected_source_required: adjustingOrder.source_required_qty,
          expected_source_ordered: adjustingOrder.source_ordered_qty,
          expected_source_received: adjustingOrder.source_received_qty,
          expected_source_outbound: adjustingOrder.source_outbound_qty,
          expected_source_manual: adjustingOrder.source_manual_qty,
          ...(reset ? { note: '用户确认恢复自动计算' } : {}),
        })
        setAdjustingOrder(null)
        message.success(reset ? '已恢复自动追踪，实际业务记录未改动' : '已保存手动追踪调整，实际业务记录未改动')
        await load()
      } finally {
        setAdjustmentSaving(false)
      }
    }
    const load = fetchState.wrap(readList)
    async function readList() {
      const sequence = ++loadSequence.value
      setLoading(true)
      try {
        const [alertsResp, profilesResp, historyResp] = await Promise.all([
          api.get<AlertResponse>('/material-alerts', { params: { revisionId } }),
          api.get<LeadProfile[]>('/material-alerts/profiles'),
          api.get<TrackingRevision[]>('/material-alerts/history'),
        ])
        if (sequence !== loadSequence.value) return
        setData(alertsResp.data?.items ? alertsResp.data : { items: [] })
        setOrderDetailItem((current) =>
          current ? alertsResp.data.items.find((item) => item.key === current.key) || null : null,
        )
        setProfiles(Array.isArray(profilesResp.data) ? profilesResp.data : [])
        setRevisions(Array.isArray(historyResp.data) ? historyResp.data : [])
        refreshMaterialAlerts()
      } finally {
        if (sequence === loadSequence.value) setLoading(false)
      }
    }
    const stats = statsCache.value
    const filtered = filteredCache.value
    const profileRows = profileRowsCache.value
    function openNewProfile() {
      setEditingCode(null)
      profileForm.resetFields()
      profileForm.setFieldsValue({ active: true })
      setProfileEditorOpen(true)
    }
    function openEditProfile(row: ProfileMatrixRow) {
      setEditingCode(row.product_code)
      const values: Record<string, any> = {
        product_code: row.product_code,
        product_name: row.product_name,
        active: row.active,
      }
      PROFILE_CATEGORIES.forEach((category) => {
        const categoryProfiles = row.categories[category] || []
        if (category === '搪胶' || category === '喷油') {
          values[`components_${category}`] = categoryProfiles.map((profile) => ({
            component_name: profile.component_name,
            lead_days: profile.lead_days || 15,
            capacity_per_day: profile.capacity_per_day || undefined,
          }))
        } else {
          const profile = categoryProfiles[0]
          values[`days_${category}`] = profile?.lead_days || undefined
          values[`capacity_${category}`] = profile?.capacity_per_day || undefined
        }
      })
      profileForm.setFieldsValue(values)
      setProfileEditorOpen(true)
    }
    async function saveProductProfile() {
      const values = await profileForm.validateFields()
      const productCode = String(values.product_code || '').trim()
      if (!editingCode && profiles.some((x) => x.product_code.toLowerCase() === productCode.toLowerCase())) {
        message.error('这个货号已存在，请在表格中点击“编辑”')
        return
      }
      const rows: Array<{
        category: string
        component_name?: string
        lead_days: number
        capacity_per_day: number
      }> = []
      PROFILE_CATEGORIES.forEach((category) => {
        if (category === '搪胶' || category === '喷油') {
          ;(values[`components_${category}`] || []).forEach((component: any) => {
            const capacity = Number(component?.capacity_per_day || 0)
            const name = String(component?.component_name || '').trim()
            if (name && capacity > 0)
              rows.push({
                category,
                component_name: name,
                lead_days: Number(component?.lead_days || 15),
                capacity_per_day: capacity,
              })
          })
        } else {
          const leadDays = Number(values[`days_${category}`] || 0)
          const capacity = Number(values[`capacity_${category}`] || 0)
          if (leadDays > 0 || capacity > 0)
            rows.push({ category, lead_days: leadDays, capacity_per_day: capacity })
        }
      })
      if (!rows.length) {
        message.error('至少填写一个物料类别的交货周期或日产能')
        return
      }
      setProfileSaving(true)
      try {
        await api.put('/material-alerts/profiles/product', {
          product_code: productCode,
          product_name: String(values.product_name || '').trim(),
          active: values.active !== false,
          profiles: rows,
        })
        message.success(editingCode ? `已更新货号 ${productCode}` : `已新增货号 ${productCode}`)
        setProfileEditorOpen(false)
        await load()
      } finally {
        setProfileSaving(false)
      }
    }
    async function enableDesktopNotifications() {
      if (!('Notification' in window)) {
        message.warning('当前浏览器不支持桌面通知')
        return
      }
      const permission = await Notification.requestPermission()
      if (permission === 'granted') {
        new Notification('物料追踪提醒已开启', { body: '系统将在物料临期、逾期或仍有欠数时提醒你。' })
        message.success('桌面提醒已开启')
      } else message.warning('浏览器未允许通知，请在地址栏的网站设置中开启')
    }
    async function parseLeadTimeFile(file: File) {
      try {
        const XLSX = await import('xlsx')
        const workbook = XLSX.read(await file.arrayBuffer(), { type: 'array', cellDates: true })
        const sheetName = workbook.SheetNames.find((x) => x.trim() === '印尼') || workbook.SheetNames[0]
        const grid = XLSX.utils.sheet_to_json<any[]>(workbook.Sheets[sheetName], { header: 1, defval: null })
        const headers = (grid[0] || []).map((x) => String(x || '').replace(/\s+/g, ''))
        const codeCol = headers.findIndex((x) => x === 'item' || x === '货号')
        const nameCol = headers.findIndex((x) => x === '品名' || x.includes('名称'))
        if (codeCol < 0) throw new Error('没有找到 item/货号列')

        const categories = [
          '五金',
          '吸塑',
          '彩盒',
          '电子',
          '电池',
          '搪胶',
          '喷油',
          '塑胶',
          '电镀',
          '平卡',
          '其他外购',
        ]
        const parsed: LeadProfile[] = []
        for (let rowIndex = 1; rowIndex < grid.length; rowIndex++) {
          const row = grid[rowIndex] || []
          const rawCodes = String(row[codeCol] || '').trim()
          if (!rawCodes) continue
          const productName = String(row[nameCol] || '').trim()
          const codes = rawCodes
            .split(/[\/\n]+/)
            .map((x) => x.replace(/^（旧）|^\(旧\)/, '').trim())
            .filter(Boolean)
          for (const category of categories) {
            const markerCol = headers.findIndex((x) => x === category)
            const cycleCol = headers.findIndex((x) => x === `${category}周期`)
            if (cycleCol < 0) continue
            const marker = markerCol >= 0 ? String(row[markerCol] || '').trim() : ''
            const rawCycle = row[cycleCol]
            const cycleText = String(rawCycle ?? '')
            const componentCapacities = cycleText
              .split(/\r?\n+/)
              .map((line) => {
                const componentMatch = line.trim().match(/^(.+?)\s*日产能\s*[:：]?\s*(\d+(?:\.\d+)?)/)
                return componentMatch
                  ? { component_name: componentMatch[1].trim(), capacity: Number(componentMatch[2]) }
                  : null
              })
              .filter((x): x is { component_name: string; capacity: number } =>
                Boolean(x?.component_name && x.capacity > 0),
              )
            const capacityMatches = [...cycleText.matchAll(/日产能\s*[:：]?\s*(\d+(?:\.\d+)?)/g)]
            const capacityPerDay = capacityMatches.length
              ? Math.min(...capacityMatches.map((x) => Number(x[1])))
              : 0
            const match = cycleText.match(/^\s*(\d+(?:\.\d+)?)\s*天?\s*$/)
            const leadDays = match
              ? Math.round(Number(match[1]))
              : capacityPerDay > 0 && (category === '搪胶' || category === '喷油')
                ? 15
                : 0
            if (!marker && !leadDays && !capacityPerDay) continue
            if (!leadDays && !capacityPerDay) continue
            for (const code of codes) {
              const base = {
                product_code: code,
                product_name: productName,
                category,
                lead_days: leadDays,
                source_name: `${file.name}-${sheetName}`,
                active: !/^（旧）|^\(旧\)/.test(rawCodes),
              }
              if (componentCapacities.length && (category === '搪胶' || category === '喷油')) {
                componentCapacities.forEach((component) =>
                  parsed.push({
                    ...base,
                    component_name: component.component_name,
                    capacity_per_day: component.capacity,
                  }),
                )
              } else parsed.push({ ...base, capacity_per_day: capacityPerDay })
            }
          }
        }
        const unique = new Map(parsed.map((x) => [`${x.product_code}|${x.category}|${x.component_name || ''}`, x]))
        setPreview([...unique.values()])
        setPreviewOpen(true)
        message.success(`识别 ${unique.size} 条货号物料交货周期`)
      } catch (e: any) {
        message.error('读取产品总表失败：' + (e?.message || e))
      }
    }
    async function saveImport() {
      setSaving(true)
      try {
        await api.put('/material-alerts/profiles?replace=true', preview)
        message.success(`已按新版总表更新 ${preview.length} 条周期/产能资料`)
        setPreviewOpen(false)
        await load()
      } finally {
        setSaving(false)
      }
    }
    const columns: any[] = [
      {
        title: trackingTitle('risk'),
        dataIndex: 'status',
        width: 112,
        fixed: 'left',
        render: (v: AlertItem['status'], row: AlertItem) =>
          node(StatusTag, { color: statusMeta[v].color }, row.risk_label || statusMeta[v].text),
      },
      {
        title: trackingTitle('product'),
        width: 260,
        fixed: 'left',
        render: (_: any, r: AlertItem) =>
          node(
            'div',
            null,
            node(
              Stack,
              { size: 6 },
              node(Text, { strong: true }, r.product_code),
              node(
                StatusTag,
                {
                  color:
                    r.tracking_type === 'plastic' ? 'purple' : r.tracking_type === 'vinyl' ? 'magenta' : 'blue',
                },
                r.tracking_type === 'plastic' ? '塑胶生产' : r.tracking_type === 'vinyl' ? '搪胶生产' : '外购',
              ),
              node(StatusTag, null, r.lead_category || r.category),
            ),
            node(
              'div',
              { style: { marginTop: 4 } },
              r.item_no ? `${r.item_no} · ` : '',
              r.material_name || '未命名物料',
            ),
            node(
              Text,
              { type: 'secondary', style: { fontSize: 12 } },
              r.supplier || (r.tracking_type === 'purchase' ? '供应商未填写' : '车间未填写'),
              r.detail ? ` · ${r.detail}` : '',
            ),
          ),
      },
      {
        title: trackingTitle('progress'),
        dataIndex: 'workflow_status',
        width: 225,
        render: (v: string, r: AlertItem) => {
          const pct = materialTrackingCompletion(r) ?? 0
          return node(
            Stack,
            { direction: 'vertical', size: 6, style: { width: '100%' } },
            node(
              Stack,
              { size: [4, 4], wrap: true },
              r.has_adjustments &&
                node(
                  Hint,
                  {
                    title: `含订单级手动调整。原始统计：需求 ${r.source_required_qty}，采购/排产 ${r.source_ordered_qty}，入库 ${r.source_received_qty}，出库 ${r.source_outbound_qty}`,
                  },
                  node(StatusTag, { color: 'purple' }, '手动追踪'),
                ),
              (v || '待处理').split('·').map((step) =>
                node(
                  StatusTag,
                  {
                    key: step,
                    bordered: false,
                    color:
                      step.startsWith('已完成') || step === '已送完(手动)'
                        ? 'success'
                        : step.includes('欠')
                          ? 'error'
                          : step.includes('部分')
                            ? 'warning'
                            : step.includes('待')
                              ? 'default'
                              : 'processing',
                    style: { marginInlineEnd: 0 },
                  },
                  step,
                ),
              ),
            ),
            node(
              Hint,
              {
                title: r.manual_completed
                  ? '相关订单已手动确认送完；账面入库、出库数量保持实际记录'
                  : `追踪入库 ${numberFmt.format(r.received_qty)} / 出库 ${numberFmt.format(r.outbound_qty)}；出库达到需求后才算完成`,
              },
              node(QuantityProgress, {
                percent: pct,
                size: 'small',
                status: r.status === 'covered' ? 'success' : r.status === 'critical' ? 'exception' : 'active',
              }),
            ),
          )
        },
      },
      {
        title: trackingTitle('order'),
        dataIndex: 'order_count',
        width: 110,
        align: 'center',
        render: (v: number, r: AlertItem) =>
          node(
            Hint,
            { title: (r.order_nos || []).join('、') || '排期未填写订单号' },
            node(
              Action,
              {
                type: 'link',
                size: 'small',
                onClick: () => setOrderDetailItem(r),
                'aria-label': `查看 ${r.product_code} ${r.material_name} 对应订单`,
              },
              node(DotBadge, { count: v, showZero: true, color: '#1677ff', overflowCount: 999 }),
            ),
          ),
      },
      {
        title: trackingTitle('accepted'),
        dataIndex: 'accepted_date',
        width: 110,
        render: (v: string) => v || '-',
      },
      {
        title: trackingTitle('lead'),
        dataIndex: 'lead_days',
        width: 110,
        align: 'right',
        render: (v: number | undefined, r: AlertItem) =>
          r.capacity_per_day
            ? node('b', null, v ? `${v} 天 + ` : '', numberFmt.format(r.capacity_per_day), ' / 天')
            : v
              ? node('b', null, v, ' 天')
              : node(StatusTag, null, '待设置'),
      },
      {
        title: trackingTitle('due'),
        dataIndex: 'due_date',
        width: 120,
        render: (v: string | undefined, r: AlertItem) =>
          v
            ? node(
                Stack,
                { direction: 'vertical', size: 0 },
                node(
                  Text,
                  { strong: r.status === 'critical', type: r.status === 'critical' ? 'danger' : undefined },
                  v,
                ),
                node(
                  Text,
                  {
                    type: r.days_remaining != null && r.days_remaining < 0 ? 'danger' : 'secondary',
                    style: { fontSize: 12 },
                  },
                  r.days_remaining == null
                    ? ''
                    : r.days_remaining < 0
                      ? `超出预计 ${Math.abs(r.days_remaining)} 天`
                      : `剩余 ${r.days_remaining} 天`,
                ),
              )
            : '-',
      },
      {
        title: trackingTitle('required'),
        dataIndex: 'required_qty',
        width: 120,
        align: 'right',
        render: (v: number) => numberFmt.format(v),
      },
      {
        title: trackingTitle('ordered'),
        dataIndex: 'ordered_qty',
        width: 125,
        align: 'right',
        render: (v: number) => node('span', { style: { color: '#1e668b' } }, numberFmt.format(v)),
      },
      {
        title: trackingTitle('stock'),
        width: 170,
        render: (_: any, r: AlertItem) =>
          node(
            Stack,
            { direction: 'vertical', size: 1, style: { width: '100%' } },
            node(
              'div',
              { style: { display: 'flex', justifyContent: 'space-between', gap: 8 } },
              node(Text, { type: 'secondary', style: { fontSize: 12 } }, r.has_adjustments ? '追踪入库' : '入库'),
              node(Text, { style: { color: '#157250' } }, numberFmt.format(r.received_qty)),
            ),
            node(
              'div',
              { style: { display: 'flex', justifyContent: 'space-between', gap: 8 } },
              node(Text, { type: 'secondary', style: { fontSize: 12 } }, r.has_adjustments ? '追踪出库' : '出库'),
              node(Text, { strong: true, style: { color: '#116440' } }, numberFmt.format(r.outbound_qty)),
            ),
            node(
              'div',
              { style: { display: 'flex', justifyContent: 'space-between', gap: 8 } },
              node(Text, { type: 'secondary', style: { fontSize: 12 } }, '实际库存'),
              node(Text, null, numberFmt.format(r.available_qty)),
            ),
          ),
      },
      {
        title: trackingTitle('shortage'),
        width: 175,
        render: (_: any, r: AlertItem) =>
          node(
            Stack,
            { direction: 'vertical', size: 1, style: { width: '100%' } },
            [
              ['采购/排产', r.purchase_shortage_qty],
              ['入库', r.receipt_shortage_qty],
              ['出库', r.outbound_shortage_qty],
            ].map(([label, value]) => {
              const qty = Number(value ?? 0)
              return node(
                'div',
                { key: String(label), style: { display: 'flex', justifyContent: 'space-between', gap: 8 } },
                node(Text, { type: 'secondary', style: { fontSize: 12 } }, label),
                node(
                  Text,
                  { strong: label === '出库', type: qty > 0 ? 'danger' : 'success' },
                  numberFmt.format(qty),
                ),
              )
            }),
          ),
      },
    ]

    return {
      readError: fetchState.error.value,
      retry: () => load().catch(() => undefined),
      stats,
      data,
      enableDesktopNotifications,
      fileRef,
      parseLeadTimeFile,
      loading,
      load,
      revisionId,
      setRevisionId,
      revisions,
      typeScope,
      setTypeScope,
      scope,
      setScope,
      q,
      setQ,
      filtered,
      clearTrackingFilters,
      columns,
      setOrderDetailItem,
      orderDetailItem,
      canAdjust,
      openAdjustment,
      loadAdjustmentHistory,
      adjustingOrder,
      adjustmentSaving,
      setAdjustingOrder,
      saveAdjustment,
      adjustmentForm,
      historyOrder,
      setHistoryOrder,
      historySequence,
      historyLoading,
      adjustmentHistory,
      historyPage,
      profileRows,
      profileSearch,
      setProfileSearch,
      openNewProfile,
      openEditProfile,
      profileEditorOpen,
      editingCode,
      profileSaving,
      saveProductProfile,
      setProfileEditorOpen,
      profileForm,
      previewOpen,
      saving,
      saveImport,
      setPreviewOpen,
      preview,
      setData,
      loadSequence,
    }
  })
  watchState(
    () => state.revisionId,
    (_revision, _old, cleanup) => {
      state.setData({ items: [] })
      state.setOrderDetailItem(null)
      state.setAdjustingOrder(null)
      state.setHistoryOrder(null)
      state.historySequence.value++
      void view.value.retry()
      cleanup(() => {
        state.loadSequence.value++
      })
    },
    { immediate: true },
  )
  useNavigationDraft(
    () => {
      const { previewOpen, profileEditorOpen, adjustingOrder } = view.value
      return Boolean(adjustingOrder || profileEditorOpen || previewOpen)
    },
    () => {
      const { saving, profileSaving, adjustmentSaving } = view.value
      return adjustmentSaving || profileSaving || saving
    },
  )
  return view
}
export type MaterialAlertsWorkspace = ReturnType<typeof useMaterialAlertsWorkspace>['value']
