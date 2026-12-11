<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { Preferences } from '@/api/collaboration'
import { useMessagingStore } from '@/stores/messaging'
import { getApiErrorMessage } from '@/lib/http'

const store = useMessagingStore(),
  busy = ref(false),
  status = ref(''),
  error = ref('')
type Editable = Omit<Preferences, 'version' | 'module_shortcuts'>
const edits = ref<Partial<Editable>>({})
const saveButton = ref<HTMLButtonElement | null>(null)
const base = ref<Preferences | null>(null)
const conflictMessage = '其他窗口已更新偏好。已载入最新值，请核对本次修改后再保存。'
const form = computed(() => store.preferences && { ...store.preferences, ...edits.value })
function edit<K extends keyof Editable>(key: K, value: Editable[K]) {
  base.value ??= store.preferences
  edits.value = { ...edits.value, [key]: value }
  status.value = ''
}
watch(
  () => store.identityKey,
  () => {
    edits.value = {}
    base.value = null
    busy.value = false
    status.value = ''
    error.value = ''
  },
)
async function useLatest() {
  edits.value = {}
  base.value = null
  error.value = ''
  await nextTick()
  saveButton.value?.focus({ preventScroll: true })
}
async function save() {
  if (!form.value || !store.preferences || busy.value) return
  const current = store.preferences,
    original = base.value
  if (
    original &&
    (Object.keys(edits.value) as (keyof Editable)[]).some(
      (field) => original[field] !== current[field] && edits.value[field] !== current[field],
    )
  ) {
    base.value = current
    error.value = conflictMessage
    return
  }
  const owner = store.identityKey,
    submitted = { ...edits.value }
  busy.value = true
  status.value = ''
  error.value = ''
  try {
    await store.savePreferences({ ...form.value })
    if (owner !== store.identityKey) return
    const remaining = { ...edits.value }
    for (const field of Object.keys(submitted) as (keyof Editable)[]) {
      if (remaining[field] === submitted[field]) delete remaining[field]
    }
    edits.value = remaining
    base.value = Object.keys(remaining).length ? store.preferences : null
    status.value = Object.keys(remaining).length ? '已保存提交的偏好，新修改尚未保存' : '偏好已保存'
  } catch (err) {
    if (owner !== store.identityKey) return
    if ((err as { response?: { status?: number } }).response?.status === 409) {
      try {
        await store.refreshPreferences()
        if (owner === store.identityKey) {
          base.value = store.preferences
          error.value = conflictMessage
        }
      } catch (refreshError) {
        if (owner === store.identityKey) error.value = getApiErrorMessage(refreshError)
      }
    } else error.value = getApiErrorMessage(err)
  } finally {
    if (owner === store.identityKey) busy.value = false
  }
}
</script>
<template>
  <form v-if="form" class="connect-preferences" @submit.prevent="save">
    <label>
      动效
      <select
        :value="form.motion"
        @change="edit('motion', ($event.target as HTMLSelectElement).value as Preferences['motion'])"
      >
        <option value="rich">标准动效</option>
        <option value="simple">简化动效</option>
        <option value="off">关闭动效</option>
      </select>
    </label>
    <label>
      显示密度
      <select
        :value="form.density"
        @change="edit('density', ($event.target as HTMLSelectElement).value as Preferences['density'])"
      >
        <option value="comfortable">舒适</option>
        <option value="compact">紧凑</option>
      </select>
    </label>
    <label>
      发送快捷键
      <select
        :value="form.send_key"
        @change="edit('send_key', ($event.target as HTMLSelectElement).value as Preferences['send_key'])"
      >
        <option value="enter">Enter</option>
        <option value="ctrl_enter">Ctrl / ⌘ + Enter</option>
      </select>
    </label>
    <label>
      私信提示音
      <input
        type="checkbox"
        :checked="form.sound_enabled"
        @change="edit('sound_enabled', ($event.target as HTMLInputElement).checked)"
      />
    </label>
    <label>
      向对方显示已读回执
      <input
        type="checkbox"
        :checked="form.read_receipts_enabled"
        @change="edit('read_receipts_enabled', ($event.target as HTMLInputElement).checked)"
      />
    </label>
    <label>
      免打扰 2 小时
      <input
        type="checkbox"
        :checked="Date.parse(form.dnd_until || '') > Date.now()"
        @change="
          edit(
            'dnd_until',
            ($event.target as HTMLInputElement).checked ? new Date(Date.now() + 7200000).toISOString() : null,
          )
        "
      />
    </label>
    <p v-if="error" class="connect-error" role="alert">
      {{ error }}
      <button
        v-if="error === conflictMessage"
        type="button"
        @click="useLatest"
      >
        采用最新设置
      </button>
    </p>
    <p v-if="status" class="connect-saved" role="status">{{ status }}</p>
    <button ref="saveButton" class="connect-primary" :disabled="busy">保存偏好</button>
  </form>
</template>
