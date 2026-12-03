<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { systemApi, type PasswordResetMatchedUser, type PasswordResetRequestDetail } from '@/api/system'
import { directoryDepartmentLabel, directoryFactoryLabel } from '@/lib/directoryLabels'
import { getApiErrorMessage } from '@/lib/http'
import { initialResetTarget, type ResetTargetChoice } from './resetTarget'

const props = defineProps<{ request: PasswordResetRequestDetail; disabled: boolean }>()
const choice = defineModel<ResetTargetChoice>({ required: true })
const query = ref('')
const results = ref<PasswordResetMatchedUser[]>([])
const loading = ref(false)
const searched = ref(false)
const error = ref('')
let searchVersion = 0
const selecting = computed(() => !props.request.matched_user || choice.value.manual)
const changing = computed(() => !!props.request.matched_user && !!choice.value.person && props.request.matched_user.id !== choice.value.person.id)
const shown = computed(() => selecting.value ? choice.value.person : props.request.matched_user)

function clearResults() {
  ++searchVersion
  results.value = []
  searched.value = false
  loading.value = false
  error.value = ''
}
function changeMode(manual: boolean) {
  query.value = ''
  clearResults()
  choice.value = { ...initialResetTarget(), manual }
}
watch(query, () => {
  clearResults()
  if (choice.value.person) choice.value = { ...initialResetTarget(), manual: true }
})
onBeforeUnmount(() => { ++searchVersion })
async function search() {
  const term = query.value.trim()
  if (!term || loading.value || props.disabled || !props.request.can_select_target) return
  const current = ++searchVersion
  choice.value = { ...initialResetTarget(), manual: true }
  results.value = []
  error.value = ''
  loading.value = true
  searched.value = false
  try {
    const found = await systemApi.searchPasswordResetCandidates(props.request.id, term)
    if (current === searchVersion) { results.value = found; searched.value = true }
  } catch (e) {
    if (current === searchVersion) error.value = getApiErrorMessage(e)
  } finally {
    if (current === searchVersion) loading.value = false
  }
}
function choose(person: PasswordResetMatchedUser) {
  choice.value = { manual: true, person, confirmed: false }
}
</script>

<template>
  <section class="reset-target" aria-label="核对找回账号">
    <div class="reset-target__heading">
      <strong>{{ request.matched_user ? '核对找回账号' : '待关联账号' }}</strong>
      <Button v-if="request.matched_user" type="button" variant="outline" size="sm" :disabled="disabled" @click="changeMode(!selecting)">
        {{ selecting ? '保留原匹配账号' : '更正匹配账号' }}
      </Button>
    </div>
    <template v-if="selecting">
      <div class="reset-target__search"><label :for="'recovery-search-' + request.id">按姓名或账号查找</label>
        <span class="reset-target__query">
          <input :id="'recovery-search-' + request.id" v-model="query" type="search" maxlength="128" :disabled="disabled" @keydown.enter.prevent="search">
          <Button type="button" variant="outline" :disabled="disabled || loading || !query.trim()" @click="search">查找人员</Button>
        </span>
      </div>
      <p v-if="loading" role="status">正在查找人员…</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="searched && !results.length" role="status">没有找到可关联的在用账号，请核对姓名或账号。</p>
      <fieldset v-if="results.length" class="reset-target__results" :disabled="disabled">
        <legend>选择实际申请人</legend>
        <label v-for="person in results" :key="person.id" class="reset-target__result">
          <input type="radio" :name="'recovery-target-' + request.id" :checked="choice.person?.id === person.id" @change="choose(person)">
          <span><strong>{{ person.display_name }} · {{ person.username }}</strong><small>{{ directoryFactoryLabel(person.factory_id) }} · {{ directoryDepartmentLabel(person.department) }}<template v-if="person.position"> · {{ person.position }}</template></small></span>
        </label>
      </fieldset>
    </template>
    <div class="reset-target__comparison">
      <div>
        <h4>申请人填写</h4>
        <p>{{ request.display_name }} · {{ request.username || '账号未填写' }}</p>
        <p>{{ request.contact || '未填写联系方式' }}</p>
        <p v-if="selecting && request.matched_user">原匹配账号：{{ request.matched_user.display_name }} · {{ request.matched_user.username }}</p>
      </div>
      <div>
        <h4>本次找回账号</h4>
        <template v-if="shown">
          <p><strong>{{ shown.display_name }} · {{ shown.username }}</strong></p>
          <p>{{ directoryFactoryLabel(shown.factory_id) }} · {{ directoryDepartmentLabel(shown.department) }}</p>
          <p>登记电话：{{ shown.phone || '未登记' }}</p>
          <p>登记邮箱：{{ shown.email || '未登记' }}</p>
        </template>
        <p v-else>请选择实际申请人。</p>
      </div>
    </div>
    <label v-if="changing" class="reset-target__confirm">
      <input type="checkbox" :checked="choice.confirmed" :disabled="disabled" @change="choice = { ...choice, confirmed: ($event.target as HTMLInputElement).checked }">
      确认将找回账号从 {{ request.matched_user?.username }} 更正为 {{ shown?.username }}
    </label>
  </section>
</template>

<style scoped>
.reset-target { display: grid; gap: .75rem; margin-block: .75rem; font-size: .8125rem; }
.reset-target__heading, .reset-target__query { display: flex; align-items: center; justify-content: space-between; gap: .6rem; }
.reset-target__search { display: grid; gap: .35rem; }
.reset-target__query input { min-width: 0; flex: 1; padding: .5rem .7rem; border: 1px solid var(--border); border-radius: .5rem; }
.reset-target__results { display: grid; gap: .25rem; max-height: 13rem; overflow: auto; }
.reset-target__result, .reset-target__confirm { display: flex; align-items: baseline; gap: .5rem; padding: .45rem .25rem; overflow-wrap: anywhere; }
.reset-target__result small { display: block; color: var(--muted-foreground); }
.reset-target__comparison { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); gap: .6rem; }
.reset-target__comparison > div { min-width: 0; padding: .65rem .75rem; border-radius: .6rem; border: 1px solid var(--border); overflow-wrap: anywhere; }
.reset-target__comparison h4 { font-weight: 600; margin: 0 0 .3rem; }
.reset-target__comparison p { margin: .15rem 0; }
.reset-target input:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
</style>
