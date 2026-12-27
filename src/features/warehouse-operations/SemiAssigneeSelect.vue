<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getApiErrorMessage } from '@/lib/http'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { useAuthStore } from '@/stores/auth'

type Person = { id: string; name: string; username?: string }
const props = defineProps<{
  label: string
  lookup: (query: string) => Promise<Person[]>
  exclude?: string
  disabled?: boolean
  retry?: boolean
}>()
const value = defineModel<string>({ required: true })
const auth = useAuthStore()
const emit = defineEmits<{ selected: [name: string] }>()
const searchable = ref(false)
const people = ref<Person[]>([])
const search = ref('')
const error = ref('')
const loading = ref(false)
const options = computed(() => people.value.filter((p) => p.id !== props.exclude))
let epoch = 0
let timer: ReturnType<typeof setTimeout> | undefined
function display(person: Person) {
  const others = people.value.filter((p) => p.id !== person.id && p.name === person.name)
  if (!others.length) return person.name
  // Only disambiguate duplicate names. Use the shortest distinguishing suffix.
  const login = person.username || ''
  for (let n = 2; n < login.length; n++) {
    if (others.every((p) => p.username?.slice(-n) !== login.slice(-n)))
      return person.name + ' · 账号末尾 ' + login.slice(-n)
  }
  return person.name + ' · ' + login
}
function update() {
  clearTimeout(timer)
  const seq = ++epoch,
    generation = getAuthenticationGeneration()
  if (props.retry) return
  loading.value = true
  error.value = ''
  people.value = []
  const run = async () => {
    try {
      const result = await props.lookup(search.value.trim())
      if (epoch !== seq || generation !== getAuthenticationGeneration() || props.retry) return
      people.value = result
      if (result.length >= 12) searchable.value = true
      if (value.value && !options.value.some((p) => p.id === value.value)) value.value = ''
    } catch (e) {
      if (epoch === seq && generation === getAuthenticationGeneration()) {
        value.value = ''
        error.value = getApiErrorMessage(e)
      }
    } finally {
      if (epoch === seq) loading.value = false
    }
  }
  if (search.value) timer = setTimeout(run, 220)
  else void run()
}
watch(value, (id) => {
  const p = people.value.find((x) => x.id === id)
  emit('selected', p ? display(p) : '')
})
watch(search, () => {
  value.value = ''
  update()
})
watch([() => auth.currentUser?.id, () => auth.authorizationVersion, () => props.exclude, () => props.retry], update, {
  immediate: true,
})
onBeforeUnmount(() => {
  epoch++
  clearTimeout(timer)
})
</script>

<template>
  <div class="assignee-choices">
    <label v-if="!retry && searchable"
      >按姓名查找
      <input v-model="search" type="search" maxlength="128" :disabled="disabled" placeholder="输入部分姓名" />
    </label>
    <label
      >{{ label }}
      <select v-model="value" :aria-label="label" :disabled="disabled || retry || loading || !options.length">
        <option v-if="retry" :value="value">上次指定的接收人</option>
        <template v-else>
          <option value="">
            {{ loading ? '正在读取可选人员…' : options.length ? '请选择' + label : '暂无其他有权经办人' }}
          </option>
          <option v-for="p in options" :key="p.id" :value="p.id">
            {{ display(p) }}{{ p.id === auth.currentUser?.id ? '（本人）' : '' }}
          </option>
        </template>
      </select>
    </label>
    <small v-if="people.length >= 50">仅列前 50 人，可按姓名缩小范围。</small>
    <span v-if="error" role="alert" class="fabric-row-error"
      >{{ error }} <button type="button" @click="update">重试</button></span
    >
  </div>
</template>

<style scoped>
.assignee-choices {
  display: flex;
  gap: 10px;
  align-items: end;
  min-width: 0;
  flex-wrap: wrap;
}
.assignee-choices label {
  display: grid;
  gap: 5px;
  min-width: 0;
  max-width: 100%;
  font-size: 14px;
}
.assignee-choices input,
.assignee-choices select {
  max-width: 100%;
  min-width: min(180px, 100%);
  height: 36px;
  border: 1px solid var(--input);
  background: var(--card);
  border-radius: 6px;
  padding: 6px 9px;
}
.assignee-choices small {
  color: var(--muted-foreground);
}
.assignee-choices button {
  color: var(--primary);
  text-decoration: underline;
}
</style>
