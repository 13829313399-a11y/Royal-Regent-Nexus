<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Building2,
  ChevronDown,
  ChevronRight,
  ChevronLeft,
  MessagesSquare,
  Search,
  Users,
  MapPin,
  SlidersHorizontal,
  X,
} from '@lucide/vue'
import {
  directoryApi,
  type DirectoryMember,
  type DirectoryOrganization,
  type PresenceFilter,
} from '@/api/directory'
import { useDirectoryQuery } from '@/composables/useDirectoryQuery'
import { useAuthStore } from '@/stores/auth'
import { useMessagingStore } from '@/stores/messaging'
import { directoryDepartmentLabel, directoryFactoryLabel } from '@/lib/directoryLabels'
import { getApiErrorMessage } from '@/lib/http'
import MemberDetailPanel from './MemberDetailPanel.vue'
import MemberIdentity from './MemberIdentity.vue'
import { useDirectorySummary } from './directorySummary'

const props = defineProps<{ compact?: boolean }>()
const emit = defineEmits<{ chat: [DirectoryMember] }>()
const route = useRoute(),
  router = useRouter(),
  auth = useAuthStore(),
  messaging = useMessagingStore()
const directory = useDirectorySummary()
const local = ref<Record<string, string | undefined>>({})
const query = (key: string): string => String((props.compact ? local.value[key] : route.query[key]) || '')
const presenceOptions = { all: '全部状态', online: '在线', away: '最近在线', offline: '离线' } as const
const orgId = computed(() => query('org_unit_id') || query('factory_id'))
const department = computed(() => query('department'))
const presence = computed<PresenceFilter>(() =>
  Object.hasOwn(presenceOptions, query('presence')) ? (query('presence') as PresenceFilter) : 'all',
)
const params = computed(() => ({
  page: Math.max(1, Number(query('page')) || 1),
  page_size: props.compact ? 20 : 36,
  q: query('q'),
  presence: presence.value,
  org_unit_id: orgId.value,
  department: department.value,
}))
const { items, total, totalPages, loading, error, stale, load } = useDirectoryQuery(
  params,
  () => messaging.canViewDirectory,
)
const searchText = ref(query('q')),
  composing = ref(false),
  showFilters = ref(false),
  expandedOrg = ref(orgId.value)
const orgs = ref<DirectoryOrganization[]>([]),
  catalogError = ref(''),
  selected = ref<DirectoryMember | null>(null),
  detailError = ref('')
const selectedId = computed(() => query('member'))
const selectedOrg = computed(() => orgs.value.find((o) => o.id === orgId.value))
const myOrg = computed(
  () =>
    auth.currentUser?.identity?.primary_assignment?.org_unit_id || auth.currentUser?.profile?.primary_factory_id,
)
const scopeName = computed(
  () =>
    selectedOrg.value?.departments.find((d) => d.id === department.value)?.name ||
    selectedOrg.value?.name ||
    '全部成员',
)
const owner = computed(() =>
  [
    auth.currentUser?.id,
    auth.currentUser?.identity?.employment_epoch,
    auth.currentUser?.identity?.effective_context_key,
    auth.authorizationVersion,
  ].join(':'),
)
let debounce: ReturnType<typeof setTimeout> | undefined,
  detailRequest: AbortController | undefined,
  catalogRequest: AbortController | undefined,
  refreshTimer: ReturnType<typeof setInterval> | undefined
function filter(patch: Record<string, string | undefined>, replace = false) {
  const next = {
    ...(props.compact ? local.value : route.query),
    page: undefined,
    member: undefined,
    contacts: undefined,
    ...patch,
  }
  if (props.compact) local.value = next as Record<string, string | undefined>
  else void router[replace ? 'replace' : 'push']({ query: next })
}
function startComposition() {
  composing.value = true
  clearTimeout(debounce)
}
function endComposition() {
  composing.value = false
  search()
}
function search() {
  clearTimeout(debounce)
  if (!composing.value) debounce = setTimeout(() => filter({ q: searchText.value.trim() || undefined }, true), 250)
}
function scope(org = '', dept = '') {
  expandedOrg.value = org
  showFilters.value = false
  filter({ org_unit_id: org || undefined, factory_id: undefined, department: dept || undefined })
}
async function catalog() {
  catalogRequest?.abort()
  const req = (catalogRequest = new AbortController())
  try {
    const value = await directoryApi.getCatalog(req.signal)
    if (!req.signal.aborted) {
      orgs.value = value.organizations
      catalogError.value = ''
    }
  } catch (err) {
    if (!req.signal.aborted) catalogError.value = getApiErrorMessage(err)
  }
}
async function detail() {
  detailRequest?.abort()
  selected.value = null
  detailError.value = ''
  if (!selectedId.value || !messaging.canViewDirectory) return
  const req = (detailRequest = new AbortController())
  try {
    const value = await directoryApi.getMember(selectedId.value, req.signal)
    if (!req.signal.aborted) selected.value = value
  } catch (err) {
    if (!req.signal.aborted) detailError.value = getApiErrorMessage(err)
  }
}
function selectMember(id?: string) {
  filter({ member: id, page: query('page') || undefined })
}
function clearFilters() {
  searchText.value = ''
  clearTimeout(debounce)
  filter({
    q: undefined,
    presence: undefined,
    org_unit_id: undefined,
    factory_id: undefined,
    department: undefined,
  })
  expandedOrg.value = ''
}
watch(
  () => query('q'),
  (value) => {
    searchText.value = value
    clearTimeout(debounce)
  },
)
watch(orgId, (value) => {
  expandedOrg.value = value
})
watch([selectedId, owner], detail, { immediate: true })
watch(owner, () => {
  orgs.value = []
  local.value = {}
  if (messaging.canViewDirectory) void catalog()
})
onMounted(() => {
  void catalog()
  refreshTimer = setInterval(() => {
    if (!document.hidden && navigator.onLine) void catalog()
  }, 60_000)
})
onBeforeUnmount(() => {
  clearTimeout(debounce)
  clearInterval(refreshTimer)
  catalogRequest?.abort()
  detailRequest?.abort()
})
</script>
<template>
  <div
    class="connect-directory"
    :class="{ 'is-compact': compact, 'has-profile': selectedId, 'show-filters': showFilters }"
  >
    <nav v-if="!compact" class="connect-tree" aria-label="组织架构">
      <h3>
        <Building2 :size="16" />
        组织架构
      </h3>
      <button :aria-pressed="!orgId" @click="scope()">
        <Users :size="16" />
        全部成员
        <small v-if="directory.summary" class="connect-tree-count">
          {{ directory.summary.state_counts.online }} / {{ directory.summary.total_members }}
        </small>
      </button>
      <button v-if="myOrg" @click="scope(myOrg)">
        <MapPin :size="16" />
        我的组织
      </button>
      <hr />
      <div v-for="org in orgs" :key="org.id" class="connect-tree-branch">
        <div>
          <button
            class="connect-tree-toggle"
            :aria-label="(expandedOrg === org.id ? '折叠' : '展开') + org.name"
            :aria-expanded="expandedOrg === org.id"
            @click="expandedOrg = expandedOrg === org.id ? '' : org.id"
          >
            <component :is="expandedOrg === org.id ? ChevronDown : ChevronRight" :size="14" />
          </button>
          <button :aria-pressed="orgId === org.id && !department" @click="scope(org.id)">
            {{ org.name }}
            <small :title="org.online + ' 人在线 / ' + org.total + ' 人'">
              {{ org.online }} / {{ org.total }}
            </small>
          </button>
        </div>
        <ul v-if="expandedOrg === org.id">
          <li v-for="dept in org.departments" :key="dept.id">
            <button :aria-pressed="orgId === org.id && department === dept.id" @click="scope(org.id, dept.id)">
              {{ dept.name }}
              <small :title="dept.online + ' 人在线 / ' + dept.total + ' 人'">
                {{ dept.online }} / {{ dept.total }}
              </small>
            </button>
          </li>
        </ul>
      </div>
      <p class="connect-tree-legend">在线 / 总人数</p>
      <button v-if="catalogError" @click="catalog">重新加载组织</button>
    </nav>
    <section class="connect-results">
      <header>
        <h2>
          {{ scopeName }}
          <small>{{ loading && !items.length ? '…' : total }}</small>
        </h2>
        <button
          v-if="!compact"
          class="connect-icon-button connect-filter-toggle"
          aria-label="组织筛选"
          @click="showFilters = !showFilters"
        >
          <SlidersHorizontal :size="17" />
        </button>
      </header>
      <div class="connect-search-controls">
        <label class="connect-field">
          <Search :size="16" />
          <input
            v-model="searchText"
            type="search"
            aria-label="搜索成员"
            placeholder="搜索姓名、部门或职位"
            maxlength="64"
            @input="search"
            @compositionstart="startComposition"
            @compositionend="endComposition"
          />
        </label>
        <select
          :value="presence"
          aria-label="在线状态"
          @change="filter({ presence: ($event.target as HTMLSelectElement).value })"
        >
          <option v-for="(label, value) in presenceOptions" :key="value" :value="value">{{ label }}</option>
        </select>
        <select
          v-if="compact"
          :value="orgId"
          aria-label="组织筛选"
          @change="scope(($event.target as HTMLSelectElement).value)"
        >
          <option value="">全部组织</option>
          <option v-for="org in orgs" :key="org.id" :value="org.id">{{ org.name }}</option>
        </select>
        <select
          v-if="compact && selectedOrg?.departments.length"
          :value="department"
          aria-label="部门筛选"
          @change="scope(orgId, ($event.target as HTMLSelectElement).value)"
        >
          <option value="">全部部门</option>
          <option v-for="dept in selectedOrg.departments" :key="dept.id" :value="dept.id">{{ dept.name }}</option>
        </select>
        <button
          v-if="orgId || query('q') || presence !== 'all'"
          class="connect-icon-button"
          aria-label="清除筛选"
          @click="clearFilters"
        >
          <X :size="15" />
        </button>
      </div>
      <p v-if="error" class="connect-error" role="alert">
        {{ stale ? '显示上次结果' : error }}
        <button @click="load()">重试</button>
      </p>
      <p v-if="loading && !items.length" class="connect-empty" role="status">正在查找成员…</p>
      <div v-else class="connect-roster">
        <div
          v-for="member in items"
          :key="member.id"
          class="connect-roster-row"
          :class="{ selected: selectedId === member.id }"
        >
          <button
            class="connect-roster-person"
            :aria-label="'查看' + member.display_name + '的档案'"
            @click="selectMember(member.id)"
          >
            <MemberIdentity
              :name="member.display_name"
              :avatar="member.avatar_url"
              :presence="member.presence_state"
            />
            <span>
              <strong>{{ member.display_name }}</strong>
              <small>
                {{ member.org_name || directoryFactoryLabel(member.primary_factory_id) }} ·
                {{ directoryDepartmentLabel(member.primary_department) }}
              </small>
            </span>
            <span class="connect-position">
              {{ member.position }}
              <em v-if="member.additional_assignment_count">兼 {{ member.additional_assignment_count }} 职</em>
            </span>
          </button>
          <button
            v-if="messaging.ready && member.actions?.can_message"
            class="connect-contact-action"
            :aria-label="'给' + member.display_name + '发私信'"
            @click="emit('chat', member)"
          >
            <MessagesSquare :size="15" />
            <span>发私信</span>
          </button>
        </div>
        <p v-if="!items.length && !error" class="connect-empty">没有匹配的成员</p>
      </div>
      <footer v-if="totalPages > 1" class="connect-pagination">
        <button
          aria-label="上一页"
          :disabled="params.page <= 1"
          @click="filter({ page: String(params.page - 1) })"
        >
          <ChevronLeft :size="15" />
        </button>
        <span>{{ params.page }} / {{ totalPages }}</span>
        <button
          aria-label="下一页"
          :disabled="params.page >= totalPages"
          @click="filter({ page: String(params.page + 1) })"
        >
          <ChevronRight :size="15" />
        </button>
      </footer>
    </section>
    <aside v-if="selectedId" class="connect-detail-slot">
      <MemberDetailPanel
        v-if="selected"
        :member="selected"
        closable
        :can-chat="messaging.ready && !!selected.actions?.can_message"
        @chat="emit('chat', $event)"
        @close="selectMember()"
      />
      <div v-else class="connect-empty" role="status">
        {{ detailError || '正在读取档案…' }}
        <button @click="selectMember()">返回成员列表</button>
      </div>
    </aside>
  </div>
</template>
