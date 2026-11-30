<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useId, watch } from 'vue'
import { cartonCustomerResponsibilitiesApi as api, emptyResponsibilities } from '@/api/cartonCustomerResponsibilities'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import CartonReasonQuickPicks from './CartonReasonQuickPicks.vue'
import { CARTON_REASON_PRESETS } from '@/features/carton-procurement/reasonPresets'

const props = defineProps<{ factoryId: string; search?: string }>()
const emit = defineEmits<{ changed: [] }>()
const auth = useAuthStore()
const data = ref(emptyResponsibilities()), error = ref(''), search = ref(''), saving = ref(false), loading = ref(false)
const editing = ref(''), selected = ref<string[]>([]), reason = ref(''), ownerId = ref<string | undefined>()
const confirmingRelease = ref('')
const expanded = ref(false)
const panelId = useId()
const claimedCount = computed(() => data.value.customers.filter(row => row.users.length > 0).length)
const rows = computed(() => data.value.customers.filter(row => [row.name, row.code, ...row.users.map(user => user.name)].some(value => value.toLowerCase().includes((props.search ?? search.value).trim().toLowerCase()))))
let epoch = 0, controller = new AbortController()
async function refresh(resetExpansion = false) {
  const current = ++epoch
  controller.abort(); controller = new AbortController()
  data.value = emptyResponsibilities(); editing.value = ''; confirmingRelease.value = ''; saving.value = false; loading.value = true; error.value = ''
  if (resetExpansion) expanded.value = false
  try {
    const result = await api.get(props.factoryId, controller.signal)
    if (current !== epoch) return
    data.value = result
    if (resetExpansion) expanded.value = claimedCount.value > 0
  } catch (cause) {
    if (current === epoch) {
      error.value = getApiErrorMessage(cause)
      expanded.value = true
    }
  }
  finally { if (current === epoch) loading.value = false }
}
async function save() {
  const row = data.value.customers.find(row => row.id === editing.value)
  if (!row || saving.value || !(row.can_manage ?? data.value.unrestricted)) return
  const current = epoch, factory = props.factoryId
  saving.value = true; error.value = ''
  try {
    const result = await api.save(factory, row.id, [...selected.value], row.revision, reason.value.trim(), controller.signal,
      data.value.unrestricted && ownerId.value !== undefined ? ownerId.value || null : undefined)
    if (current !== epoch) return
    data.value = result; editing.value = ''; reason.value = ''; emit('changed')
  } catch (cause) { if (current === epoch) error.value = `${getApiErrorMessage(cause)}；若请求中断，请刷新核实分配结果。` }
  finally { if (current === epoch) saving.value = false }
}
type CustomerRow = typeof data.value.customers[number]
function hasCollaborators(row: CustomerRow) {
  return row.users.some(person => person.id !== row.owner?.id)
}
async function changeClaim(row: CustomerRow, action: 'claim' | 'release') {
  if (saving.value) return
  if (action === 'claim' && !row.can_claim) return
  if (action === 'release' && (!row.can_release || hasCollaborators(row) || confirmingRelease.value !== row.id)) return
  const current = epoch, factory = props.factoryId
  saving.value = true; error.value = ''
  try {
    const result = await api[action](factory, row.id, row.revision, controller.signal)
    if (current !== epoch) return
    data.value = result; confirmingRelease.value = ''; editing.value = ''; emit('changed')
  } catch (cause) { if (current === epoch) error.value = `${getApiErrorMessage(cause)}；请刷新责任范围核实结果。` }
  finally { if (current === epoch) saving.value = false }
}
// Session heartbeats replace currentUser even when authorization is unchanged.
// Compare each stable boundary separately so they do not discard the list or a draft.
watch([
  () => props.factoryId,
  () => auth.currentUser?.id,
  () => auth.authorizationVersion,
  () => auth.authzMode,
  () => auth.currentUser?.identity?.effective_context_key,
  () => auth.currentUser?.identity?.employment_epoch,
], () => { void refresh(true) }, { immediate: true })
onBeforeUnmount(() => { epoch++; controller.abort() })
</script>

<template>
  <article class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm" aria-label="客户责任范围">
    <div class="flex items-center justify-between gap-3">
      <h3 class="font-bold">客户责任范围<span class="ml-2 text-xs font-normal text-slate-500">{{ loading ? '正在读取责任范围…' : error ? '需要核对' : claimedCount ? `已认领 ${claimedCount} 个客户` : '暂无已认领客户' }}</span></h3>
      <button type="button" class="rounded-lg border px-3 py-1.5 text-xs font-semibold" :aria-expanded="expanded" :aria-controls="panelId" :disabled="loading" @click="expanded = !expanded">{{ expanded ? '收起' : '展开' }}</button>
    </div>
    <div v-if="expanded" :id="panelId">
      <div class="mt-3 flex items-start justify-between gap-3"><p class="text-xs leading-5 text-slate-500">未认领客户对本厂有岗位权限的人员开放；认领后，负责人和获授权同事可操作订单；订单默认显示自己客户，需要时可切换查看其他客户。有本厂收料岗位权限的仓管可收全部客户来货，同一送货单可含多个客户，无须另行认领。负责人可授权订单协作；统筹、库存和 QC 仍按原岗位权限。</p><button type="button" :disabled="saving || loading" class="shrink-0 rounded-lg border px-3 py-2 text-xs" @click="refresh()">刷新责任范围</button></div>
      <p v-if="error" role="alert" class="mt-3 text-sm text-red-700">{{ error }}</p>
      <template v-if="!loading && !error">
        <input v-if="props.search === undefined" v-model="search" aria-label="搜索责任客户" placeholder="客户 / 责任人员" class="mt-3 h-9 w-full rounded-lg border px-3 text-sm">
        <div v-for="row in rows" :key="row.id" class="mt-3 rounded-lg border p-3 text-sm">
          <div class="flex flex-wrap items-center gap-3"><b>{{ row.name }}</b><span class="flex-1 text-xs text-slate-500">{{ row.users.length ? `负责人：${row.owner?.name || '待主管指定'}；协作人员：${row.users.filter(user => user.id !== row.owner?.id).map(user => user.name).join('、') || '无'}` : '未认领 · 本厂有岗位权限的人员均可操作' }}</span>
            <button v-if="row.can_claim" type="button" :disabled="saving" :aria-label="`认领客户 ${row.name}`" class="rounded border bg-teal-700 px-3 py-1.5 text-white" @click="changeClaim(row, 'claim')">我来负责</button>
            <button v-if="row.can_manage ?? data.unrestricted" type="button" :disabled="saving" :aria-label="`分配客户 ${row.name}`" class="rounded border px-3 py-1.5 text-teal-700" @click="confirmingRelease = ''; editing = row.id; selected = row.users.map(user => user.id); ownerId = row.owner?.id; reason = ''; error = ''">授权同事</button>
            <button v-if="row.can_release" type="button" :disabled="saving || hasCollaborators(row)" :aria-label="`退出负责 ${row.name}`" class="rounded border px-3 py-1.5 disabled:opacity-50" @click="editing = ''; confirmingRelease = row.id">退出负责</button>
          </div>
          <p v-if="row.can_release && hasCollaborators(row)" class="mt-2 text-xs text-slate-600">仍有协作人员，请先在「授权同事」中移除，或请主管转交负责人。</p>
          <div v-if="confirmingRelease === row.id" class="mt-3 space-y-2 rounded-lg bg-amber-50 p-3">
            <p>确定退出负责「{{ row.name }}」？退出后客户恢复未认领，本厂有岗位权限的人员均可操作。</p>
            <button type="button" :disabled="saving" class="rounded border bg-white px-3 py-1.5" @click="confirmingRelease = ''">取消</button>
            <button type="button" :disabled="saving" class="ml-2 rounded border bg-white px-3 py-1.5" @click="changeClaim(row, 'release')">确认退出</button>
          </div>
          <form v-if="editing === row.id" class="mt-3 space-y-3" @submit.prevent="save">
            <div class="grid max-h-64 gap-2 overflow-y-auto sm:grid-cols-3"><label v-for="user in [...data.users, ...row.users.filter(assigned => !data.users.some(user => user.id === assigned.id))]" :key="user.id" class="flex items-center gap-2 text-xs"><input v-model="selected" type="checkbox" :value="user.id" :disabled="saving || (!data.unrestricted && user.id === row.owner?.id)">{{ user.name }}<span v-if="!data.users.some(candidate => candidate.id === user.id)" class="text-amber-700">（已不具备操作资格，请移除）</span></label></div>
            <label v-if="data.unrestricted" class="block text-xs">客户负责人<select v-model="ownerId" aria-label="客户负责人" class="ml-2 rounded border p-2" :disabled="saving"><option :value="undefined">保持当前负责人</option><option value="">暂无负责人（保留所选人员）</option><option v-for="user in data.users.filter(user => selected.includes(user.id))" :key="user.id" :value="user.id">{{ user.name }}</option></select></label>
            <p v-if="data.unrestricted" class="text-xs text-slate-500">取消所有人员并保存，可解除认领，重新向本厂人员开放。已有多人分配且无负责人时，可在此指定。</p>
            <p v-if="!data.users.length" class="text-xs text-amber-700">没有具备本厂订单或入库权限的有效人员；请先维护岗位权限。</p>
            <div class="space-y-1">
              <label class="block text-xs">授权原因（选填）</label>
              <CartonReasonQuickPicks v-model="reason" :options="CARTON_REASON_PRESETS.customerResponsibility" :disabled="saving" />
              <textarea v-model="reason" maxlength="500" aria-label="客户责任分配原因" placeholder="可点选上方常见理由，或自行填写（选填）" class="mt-1 w-full rounded-lg border p-2 text-sm" :disabled="saving" />
            </div>
            <div class="flex gap-2"><button type="submit" :disabled="saving" class="rounded-lg bg-teal-700 px-4 py-2 text-white">保存分配</button><button type="button" :disabled="saving" class="rounded-lg border px-4 py-2" @click="editing = ''">取消</button></div>
          </form>
        </div><p v-if="!rows.length" class="mt-3 text-sm text-slate-500">暂无匹配客户；未设置责任范围的客户按岗位权限开放。</p>
      </template>
    </div>
  </article>
</template>
