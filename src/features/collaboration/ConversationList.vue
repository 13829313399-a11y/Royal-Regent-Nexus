<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { BellOff, Pin, Search } from '@lucide/vue'
import { collaborationApi, type Conversation, type Page } from '@/api/collaboration'
import { useDirectoryQuery } from '@/composables/useDirectoryQuery'
import { useMessagingStore } from '@/stores/messaging'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { directoryDepartmentLabel } from '@/lib/directoryLabels'
import MemberIdentity from './MemberIdentity.vue'
import { messagePreview } from './messagePreview'

const emit = defineEmits<{ select: [string]; peer: [string] }>()
const auth = useAuthStore()
const store = useMessagingStore(),
  input = ref(''),
  query = ref(''),
  view = ref<'all' | 'unread' | 'archived'>('all')
const views = { all: '全部', unread: '未读', archived: '已归档' } as const
const filtered = computed(() => !!query.value || view.value !== 'all')
const cursor = ref<string | null>(null),
  loading = ref(false),
  error = ref('')
const rows = computed(() => {
  const needle = query.value.toLocaleLowerCase()
  return store.conversations
    .filter((c) => !needle || c.peer.display_name.toLocaleLowerCase().includes(needle))
    .filter((c) =>
      view.value === 'archived' ? !!c.archived_at : !c.archived_at && (view.value !== 'unread' || c.unread > 0),
    )
    .sort((a, b) => b.pin_order - a.pin_order || b.updated_at.localeCompare(a.updated_at))
})
const offerPeople = computed(
  () => store.canViewDirectory && store.ready && (Boolean(query.value) || (!filtered.value && !rows.value.length)),
)
const { items: members } = useDirectoryQuery(
  () => ({ q: query.value, presence: query.value ? 'all' : 'online', page_size: 8 }),
  offerPeople,
)
const people = computed(() =>
  members.value.filter((p) => p.actions?.can_message && p.id !== store.capabilities?.owner.user_id),
)
const date = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric' })
const clock = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit' })
function stamp(value: string) {
  const at = new Date(value)
  if (!Number.isFinite(at.getTime())) return ''
  return date.format(at) === date.format(Date.now()) ? clock.format(at) : date.format(at)
}
let timer: ReturnType<typeof setTimeout> | undefined, request: AbortController | undefined
watch(input, (value) => {
  clearTimeout(timer)
  timer = setTimeout(() => {
    query.value = value.trim()
  }, 200)
})
async function search(more = false) {
  request?.abort()
  const req = (request = new AbortController())
  if (!more) cursor.value = null
  error.value = ''
  loading.value = false
  if (!filtered.value || !store.ready) return
  loading.value = true
  const previous = new Map(store.conversations.map((c) => [c.id, c]))
  try {
    const page = await collaborationApi.get<Page<Conversation>>('/conversations', req.signal, {
      q: query.value,
      view: view.value,
      cursor: more ? cursor.value : undefined,
    })
    if (!req.signal.aborted) {
      for (const item of page.items) {
        const index = store.conversations.findIndex((c) => c.id === item.id)
        if (index < 0) store.conversations.push(item)
        else if (store.conversations[index] === previous.get(item.id)) store.conversations[index] = item
      }
      cursor.value = page.next_cursor
    }
  } catch (caught) {
    if (!req.signal.aborted) error.value = getApiErrorMessage(caught)
  } finally {
    if (!req.signal.aborted) loading.value = false
  }
}
async function more() {
  if (filtered.value) return search(true)
  try {
    await store.moreConversations()
  } catch (caught) {
    error.value = getApiErrorMessage(caught)
  }
}
watch(
  [
    query,
    view,
    () => store.identityKey,
    () => auth.authorizationVersion,
    () => auth.currentUser?.identity?.effective_context_key,
  ],
  () => {
    void search()
  },
)
onBeforeUnmount(() => {
  clearTimeout(timer)
  request?.abort()
})
</script>
<template>
  <aside class="connect-conversation-list" aria-label="会话列表">
    <header>
      <h2>会话</h2>
      <span v-if="store.unread" class="connect-list-count">{{ store.unread }} 条未读</span>
    </header>
    <div class="connect-list-controls">
      <label class="connect-field">
        <Search :size="16" />
        <input
          v-model="input"
          type="search"
          placeholder="搜会话或找同事开聊"
          aria-label="搜会话或找同事开聊"
          maxlength="64"
        />
      </label>
      <nav class="connect-list-filters" aria-label="会话筛选">
        <button v-for="(label, value) in views" :key="value" :aria-pressed="view === value" @click="view = value">
          {{ label }}
        </button>
      </nav>
    </div>
    <p
      v-if="store.status && !['已连接', '正在连接'].includes(store.status)"
      class="connect-connection"
      role="status"
    >
      {{ store.status }}
    </p>
    <div class="connect-conversations">
      <button
        v-for="conv in rows"
        :key="conv.id"
        class="connect-conversation"
        :aria-pressed="conv.id === store.selectedId"
        @click="emit('select', conv.id)"
      >
        <MemberIdentity
          :name="conv.peer.display_name"
          :avatar="conv.peer.avatar_url"
          :presence="conv.peer.presence_state"
        />
        <span class="connect-row-info">
          <strong>
            {{ conv.peer.display_name }}
            <Pin v-if="conv.pin_order" :size="12" aria-label="已置顶" />
            <BellOff v-if="Date.parse(conv.mute_until || '') > Date.now()" :size="12" aria-label="已静音" />
          </strong>
          <small v-if="conv.peer.available">
            {{ conv.peer.org_name }} · {{ directoryDepartmentLabel(conv.peer.primary_department) }}
          </small>
          <span>{{ messagePreview(conv.last_message) }}</span>
        </span>
        <span class="connect-row-meta">
          <time>{{ stamp(conv.updated_at) }}</time>
          <b v-if="conv.unread" class="connect-count">{{ conv.unread }}</b>
        </span>
      </button>
      <p v-if="error" class="connect-error" role="alert">
        {{ error }}
        <button @click="search()">重试</button>
      </p>
      <p v-if="!rows.length && !error" class="connect-empty">
        {{
          loading
            ? '正在查找会话…'
            : view === 'unread'
              ? '没有未读会话'
              : view === 'archived'
                ? '没有已归档会话'
                : query
                  ? '没有匹配的会话'
                  : '还没有会话'
        }}
      </p>
      <button
        v-if="filtered ? cursor : store.nextConversationCursor"
        class="connect-button connect-more"
        :disabled="loading"
        @click="more"
      >
        更多会话
      </button>
      <template v-if="offerPeople">
        <h3>{{ query ? '匹配的同事' : '在线同事' }}</h3>
        <button
          v-for="person in people"
          :key="person.id"
          class="connect-contact-link"
          @click="emit('peer', person.id)"
        >
          <MemberIdentity
            :name="person.display_name"
            :avatar="person.avatar_url"
            :presence="person.presence_state"
          />
          <span>
            <strong>{{ person.display_name }}</strong>
            <small>{{ person.org_name }} · {{ person.position }}</small>
          </span>
        </button>
        <p v-if="!people.length" class="connect-empty">
          {{ query ? '没有找到同事' : '暂无在线同事，可按姓名查找' }}
        </p>
      </template>
    </div>
  </aside>
</template>
