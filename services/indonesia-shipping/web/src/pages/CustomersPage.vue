<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Users, Plus, Search, RefreshCw } from '@lucide/vue'
import { api } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { useNavigationDraft } from '../auth/navigationState'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoButton from '../components/ui/IndoButton.vue'
import IndoBadge from '../components/ui/IndoBadge.vue'
import IndoDirectoryTable from '../components/ui/IndoDirectoryTable.vue'
import { askConfirm } from '../components/ui/confirm'
import { toast } from '../components/ui/toast'
import { useDirectoryLoad } from '../components/ui/useDirectoryLoad'
interface Customer {
  name: string
  active: boolean
}
const auth = useAuth(),
  editable = computed(() => auth.canEdit('customers'))
const name = ref(''),
  query = ref(''),
  includeInactive = ref(false),
  busy = ref(false)
useNavigationDraft(() => !!name.value.trim(), busy)
const {
  data: rows,
  loading,
  error,
  refresh,
} = useDirectoryLoad<Customer[]>([], async () => {
  const { data } = await api.get<Customer[]>('/customers', {
    params: { detailed: true, includeInactive: includeInactive.value },
  })
  return Array.isArray(data) ? data : []
})
watch(includeInactive, refresh, { immediate: true })
const filtered = computed(() =>
  rows.value.filter((r) => r.name.toLowerCase().includes(query.value.trim().toLowerCase())),
)
const active = computed(() => rows.value.filter((r) => r.active !== false).length)
async function add() {
  if (!editable.value || busy.value) return
  const n = name.value.trim()
  if (!n) {
    toast.warning('请输入客人名称')
    return
  }
  if (rows.value.some((r) => r.name === n)) {
    toast.warning('客人已存在')
    return
  }
  busy.value = true
  try {
    await api.post('/customers', { name: n })
    name.value = ''
    toast.success('已添加')
    await refresh()
  } catch {
  } finally {
    busy.value = false
  }
}
async function update(n: string, action: '停用' | '启用' | '彻底删除') {
  if (busy.value || !editable.value) return
  if (
    action !== '启用' &&
    !(await askConfirm({
      title: action + '客户',
      description: n + (action === '停用' ? ' 可随时重新启用。' : ' 将从客户目录中彻底删除。'),
      confirmLabel: action,
    }))
  )
    return
  if (busy.value || !editable.value) return
  busy.value = true
  try {
    if (action === '启用') await api.post('/customers/restore', null, { params: { name: n } })
    else await api.delete('/customers', { params: { name: n, ...(action === '彻底删除' ? { hard: true } : {}) } })
    toast.success('已' + action)
    await refresh()
  } catch {
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <section class="directory-page" aria-label="客户管理">
    <IndoPageHeader :icon="Users" title="客户管理" subtitle="维护走货客户名称及启停状态。">
      <template #summary>
        <IndoBadge tone="emerald">启用 {{ active }}</IndoBadge>
        <IndoBadge v-if="includeInactive" tone="slate">停用 {{ rows.length - active }}</IndoBadge>
      </template>
      <template #actions>
        <IndoButton variant="outline" :disabled="loading || busy" @click="refresh">
          <RefreshCw :size="14" />
          刷新
        </IndoButton>
      </template>
    </IndoPageHeader>
    <div class="filter-line">
      <label class="search-field">
        <Search :size="16" />
        <input
          id="customers-search"
          name="customers-search"
          v-model="query"
          type="search"
          placeholder="搜索客户"
          aria-label="搜索客户"
        />
      </label>
      <label class="switch-line">
        <input name="customers-include-inactive" v-model="includeInactive" type="checkbox" role="switch" />
        含停用
      </label>
      <form class="action-line" @submit.prevent="add">
        <input
          id="customer-new-name"
          name="customer-new-name"
          v-model="name"
          placeholder="新增客人名称"
          aria-label="新增客人名称"
          :disabled="!editable || busy"
        />
        <IndoButton type="submit" :disabled="!editable || busy">
          <Plus :size="15" />
          添加客户
        </IndoButton>
      </form>
    </div>
    <IndoDirectoryTable
      :rows="filtered"
      label="客户目录"
      :loading="loading"
      :error="error"
      :row-key="(r) => r.name"
      :empty="query ? '无匹配客户' : '暂无客人'"
      @retry="refresh"
    >
      <template #head>
        <tr>
          <th>客户名称</th>
          <th>状态</th>
          <th>操作</th>
        </tr>
      </template>
      <template #default="{ row }">
        <tr :class="{ 'muted-row': row.active === false }">
          <td>
            <b>{{ row.name }}</b>
          </td>
          <td>
            <IndoBadge :tone="row.active === false ? 'slate' : 'emerald'">
              {{ row.active === false ? '已停用' : '启用中' }}
            </IndoBadge>
          </td>
          <td>
            <div class="row-actions">
              <IndoButton
                size="xs"
                variant="ghost"
                :disabled="!editable || busy"
                @click="update(row.name, row.active === false ? '启用' : '停用')"
              >
                {{ row.active === false ? '启用' : '停用' }}
              </IndoButton>
              <IndoButton
                size="xs"
                variant="ghost"
                class="danger-text"
                :disabled="!editable || busy"
                @click="update(row.name, '彻底删除')"
              >
                彻底删除
              </IndoButton>
            </div>
          </td>
        </tr>
      </template>
    </IndoDirectoryTable>
  </section>
</template>
