<script setup lang="ts">
import { computed, watch, nextTick, onBeforeUnmount, reactive, ref, shallowRef, useId } from 'vue'
import { suppliers, uniqueNames, useOptions, useRecipients } from './fabricCatalog'
import { isAxiosError } from 'axios'
import { ArrowDownLeft, ArrowUpRight, Download, RefreshCw } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { fabricSpoolApi as api, type SpoolDirection, type SpoolEntry, type SpoolEntryCreate, type SpoolLedger,
  type SpoolParty, type SpoolPartyType } from '@/api/fabricSpools'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { warehouseRequestId } from './requestIdentity'

const props = withDefaults(defineProps<{ factoryId: string; query?: string; canOperate?: boolean }>(), { canOperate: true })
const auth = useAuthStore()
const instance = useId()
const storageKey = auth.currentUser?.id ? `fabric-spool:${props.factoryId}:${auth.currentUser.id}` : ''
const labels = { SUPPLIER: '供应商', WORKSHOP: '车间' }
const count = new Intl.NumberFormat('zh-CN')
const ledger = shallowRef<SpoolLedger>()
const pending = shallowRef<SpoolEntryCreate | undefined>(restoreCommand())
const quantityInput = ref<HTMLInputElement>()
const loading = ref(false), saving = ref(false), exporting = ref(false)
const readError = ref(''), saveError = ref(''), exportError = ref(''), notice = ref('')
const selectedKey = ref(''), visibleCount = ref(24), recordedId = ref('')
let controller: AbortController | undefined
let active = true
const draft = reactive({
  businessDate: pending.value?.business_date ?? '', type: pending.value?.party_type ?? 'SUPPLIER' as SpoolPartyType,
  name: pending.value?.party_name ?? '', direction: pending.value?.direction ?? 'LEND' as SpoolDirection,
  quantity: pending.value ? String(pending.value.quantity) : '', note: pending.value?.note ?? '',
})
const canWrite = computed(() => Boolean(ledger.value?.can_operate && props.canOperate !== false))
const selectedParty = computed(() => ledger.value?.parties.find(party => party.party_key === selectedKey.value))
const { people } = useRecipients(() => props.factoryId === 'huakang-c' && draft.type === 'WORKSHOP')
const { items: supplierNames } = useOptions('suppliers', suppliers, () => props.factoryId === 'huakang-c' && draft.type === 'SUPPLIER')
const partyChoices = computed(() => uniqueNames([...names.value.map(p => p.party_name), ...(draft.type === 'SUPPLIER' ? supplierNames.value : people.value)]))
const names = computed(() => ledger.value?.parties.filter(party => party.party_type === draft.type) ?? [])
const searched = computed(() => ledger.value?.entries.filter(entry => !props.query ||
  [entry.party_name, entry.note, entry.actor_name, entry.request_id, entry.business_date].some(value => value?.toLocaleLowerCase().includes(props.query!))) ?? [])
const parties = computed(() => {
  const keys = new Set(searched.value.map(row => row.party_key))
  return ledger.value?.parties.filter(row => !props.query || keys.has(row.party_key)) ?? []
})
watch(() => props.query, () => selectParty(''))
const entries = computed(() => searched.value.filter(entry => !selectedKey.value || entry.party_key === selectedKey.value))
const displayed = computed(() => entries.value.slice(0, visibleCount.value))
const fixed = computed(() => Boolean(saving.value || pending.value))

function restoreCommand(): SpoolEntryCreate | undefined {
  if (!storageKey) return
  try {
    const command = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null') as SpoolEntryCreate | null
    if (command?.factory_id === props.factoryId && typeof command.request_id === 'string') return command
  } catch { /* The request stays local if the browser disables storage. */ }
}

function keepCommand(command?: SpoolEntryCreate) {
  pending.value = command
  if (!storageKey) return
  try {
    if (command) sessionStorage.setItem(storageKey, JSON.stringify(command))
    else sessionStorage.removeItem(storageKey)
  } catch { /* Keep the current request in memory. */ }
}

function recorded(entry: SpoolEntry) {
  keepCommand()
  recordedId.value = entry.request_id
  if (selectedKey.value && selectedKey.value !== entry.party_key) selectParty('')
  draft.quantity = ''
  draft.note = ''
  saveError.value = ''
  notice.value = `已登记${entry.direction === 'LEND' ? '发出' : '归还'} ${count.format(entry.quantity)} 筒 · ${entry.party_name}`
}

async function load() {
  controller?.abort()
  const request = new AbortController()
  controller = request
  loading.value = true
  readError.value = ''
  try {
    const result = await api.ledger(props.factoryId, request.signal)
    if (request.signal.aborted) return
    ledger.value = result
    if (!draft.businessDate) draft.businessDate = result.business_date
    const previous = result.entries.find(entry => entry.request_id === pending.value?.request_id)
    if (previous && !saving.value) recorded(previous)
  } catch (error) {
    if (!request.signal.aborted) {
      if (isAxiosError(error) && (error.response?.status === 401 || error.response?.status === 403)) ledger.value = undefined
      readError.value = getApiErrorMessage(error)
    }
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

function selectParty(key: string) {
  selectedKey.value = key
  visibleCount.value = 24
}

function useParty(party: SpoolParty) {
  draft.type = party.party_type
  draft.name = party.party_name
  void nextTick(() => quantityInput.value?.focus())
}

function formCommand(): SpoolEntryCreate | undefined {
  const quantity = Number(draft.quantity)
  if (!draft.businessDate || !draft.name.trim() || !/^[0-9]+$/.test(draft.quantity) || quantity < 1 || quantity > 1_000_000_000) {
    saveError.value = '请填写业务日期、往来对象和正整数筒数'
    return
  }
  return { factory_id: props.factoryId, business_date: draft.businessDate, party_type: draft.type,
    party_name: draft.name.trim(), direction: draft.direction, quantity, note: draft.note.trim(), request_id: warehouseRequestId() }
}

async function save() {
  if (!canWrite.value || saving.value || loading.value) return
  const retrying = Boolean(pending.value)
  const command = pending.value ?? formCommand()
  if (!command) return
  saving.value = true
  notice.value = ''
  saveError.value = ''
  keepCommand(command)
  try {
    recorded(await api.post(command))
    if (active) await load()
  } catch (error) {
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status && status < 500 && status !== 408 && (!retrying || ![401, 403].includes(status))) keepCommand()
    saveError.value = pending.value ? '暂时无法确认登记结果。请刷新余额核对，或按原记录重试。' : getApiErrorMessage(error)
    if (status === 409 && active) await load()
  } finally {
    saving.value = false
    if (active && !pending.value) void nextTick(() => quantityInput.value?.focus())
  }
}

async function download() {
  if (!ledger.value || loading.value || exporting.value) return
  exporting.value = true
  exportError.value = ''
  try {
    const file = await api.export(props.factoryId, ledger.value.revision)
    const url = URL.createObjectURL(file)
    const link = document.createElement('a')
    link.href = url
    link.download = '华康C布料仓-线筒借还台账.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (error) {
    exportError.value = await getApiErrorMessageAsync(error)
    if (isAxiosError(error) && error.response?.status === 409 && active) await load()
  } finally {
    exporting.value = false
  }
}

void load()
onBeforeUnmount(() => { active = false; controller?.abort() })
</script>

<template>
  <section class="spool-ledger" :class="{ 'spool-archive': !props.canOperate }" :aria-labelledby="`${instance}-title`">
    <header class="spool-heading">
      <div>
        <h2 :id="`${instance}-title`">{{ props.canOperate ? '线筒借还小本' : '旧账明细' }}</h2>
        <p v-if="props.canOperate">供应商与车间按实际筒数登记。</p>
        <p v-else>原手工记录仅供查询和导出，不计入上方余额。</p>
      </div>
      <div class="spool-actions">
        <Button type="button" variant="ghost" size="sm" :disabled="loading || saving" @click="load">
          <RefreshCw :size="15" aria-hidden="true" /> 刷新余额
        </Button>
        <Button type="button" variant="outline" size="sm" :disabled="!ledger?.entries.length || loading || saving || exporting || !!readError" @click="download">
          <Download :size="16" aria-hidden="true" /> {{ exporting ? '导出中…' : '导出台账' }}
        </Button>
      </div>
    </header>
    <p v-if="readError || exportError" class="spool-feedback error" role="alert">{{ readError || exportError }}</p>
    <p v-if="loading" class="spool-feedback" role="status">正在读取线筒借还…</p>
    <template v-if="ledger">
      <div class="spool-layout" :class="{ 'read-only': !canWrite }">
        <section class="spool-balance" :aria-labelledby="`${instance}-balance`">
          <div class="spool-balance-top">
            <div><h3 :id="`${instance}-balance`">往来余额</h3><span>{{ parties.length }} 个往来对象</span></div>
            <div class="spool-total" aria-label="欠筒合计"><small>{{ query ? '旧账全部欠筒' : '当前欠筒' }}</small><strong>{{ count.format(ledger.outstanding) }}</strong><span>筒</span></div>
          </div>
          <p v-if="!parties.length" class="spool-empty">{{ query ? '没有匹配的旧账记录。' : '还没有线筒借还记录。' }}</p>
          <ul v-else class="spool-parties" aria-label="按往来对象核对借还记录">
            <li v-for="party in parties" :key="party.party_key">
              <button type="button" class="spool-party" :aria-pressed="selectedKey === party.party_key"
                @click="selectParty(selectedKey === party.party_key ? '' : party.party_key)">
                <span class="spool-party-name"><strong>{{ party.party_name }}</strong><small>{{ labels[party.party_type] }}</small></span>
                <span class="spool-party-amount"><b v-if="party.outstanding">欠 {{ count.format(party.outstanding) }} 筒</b><small v-else>已还清</small>
                  <small>发 {{ count.format(party.lent) }} · 还 {{ count.format(party.returned) }}</small></span>
              </button>
            </li>
          </ul>
        </section>
        <section v-if="canWrite" class="spool-compose" :aria-labelledby="`${instance}-compose`">
          <h3 :id="`${instance}-compose`">记一笔</h3>
          <form aria-label="登记线筒借还" @submit.prevent="save">
            <fieldset class="spool-fields" :disabled="fixed">
              <label>业务日期<input v-model="draft.businessDate" name="business_date" type="date" :max="ledger.business_date" required /></label>
              <label>往来类别<select v-model="draft.type" name="party_type"><option value="SUPPLIER">供应商</option><option value="WORKSHOP">车间</option></select></label>
              <label class="spool-wide">往来对象<input v-model="draft.name" name="party_name" :list="`${instance}-names`" maxlength="128" required :placeholder="draft.type === 'SUPPLIER' ? '选择或填写供应商' : '选择或填写车间'" /></label>
              <datalist :id="`${instance}-names`"><option v-for="name in partyChoices" :key="name" :value="name" /></datalist>
              <fieldset class="spool-direction">
                <legend>借还方向</legend>
                <label><input v-model="draft.direction" :name="`${instance}-direction`" class="sr-only" type="radio" value="LEND" /><span><ArrowUpRight :size="15" aria-hidden="true" />发出</span></label>
                <label><input v-model="draft.direction" :name="`${instance}-direction`" class="sr-only" type="radio" value="RETURN" /><span><ArrowDownLeft :size="15" aria-hidden="true" />归还</span></label>
              </fieldset>
              <label>筒数<input ref="quantityInput" v-model="draft.quantity" name="quantity" inputmode="numeric" pattern="[0-9]+" maxlength="10" placeholder="正整数" required /></label>
              <label class="spool-wide">备注 <textarea v-model="draft.note" name="note" rows="2" maxlength="500" placeholder="选填" /></label>
            </fieldset>
            <p v-if="pending && !saving && !saveError" class="spool-feedback" role="status">有一笔登记待核对，可以按原记录重试。</p>
            <p v-if="saveError" class="spool-feedback error" role="alert">{{ saveError }}</p>
            <p v-if="notice" class="spool-feedback success" role="status">{{ notice }}</p>
            <Button type="submit" :disabled="saving || loading">
              {{ saving ? '正在登记…' : pending ? '按原记录重试' : draft.direction === 'LEND' ? '登记发出' : '登记归还' }}
            </Button>
          </form>
        </section>
      </div>
      <p v-if="props.canOperate && !canWrite" class="spool-feedback" role="status">当前账号可查看和导出台账。</p>
      <section class="spool-records" :aria-labelledby="`${instance}-records`">
        <header class="spool-records-head">
          <div><h3 :id="`${instance}-records`">逐笔记录</h3><p>{{ selectedParty ? `${selectedParty.party_name} · ${labels[selectedParty.party_type]}` : '全部往来' }} · {{ entries.length }} 笔</p></div>
          <div v-if="selectedParty" class="spool-actions">
            <Button v-if="canWrite" type="button" variant="outline" size="sm" :disabled="fixed" @click="useParty(selectedParty)">给该对象记一笔</Button>
            <Button type="button" variant="ghost" size="sm" @click="selectParty('')">全部往来</Button>
          </div>
        </header>
        <template v-if="displayed.length">
          <div class="spool-table-wrap" role="region" aria-label="线筒逐笔借还表" tabindex="0">
            <table class="spool-table">
              <thead><tr><th scope="col">日期</th><th scope="col">往来对象</th><th scope="col" class="spool-number">发出</th><th scope="col" class="spool-number">归还</th><th scope="col" class="spool-number">该笔后欠筒</th><th scope="col">经办人</th><th scope="col">备注</th></tr></thead>
              <tbody><tr v-for="entry in displayed" :key="entry.request_id" :data-recorded="entry.request_id === recordedId">
                <td><time :datetime="entry.business_date">{{ entry.business_date }}</time></td>
                <td><strong>{{ entry.party_name }}</strong><small>{{ labels[entry.party_type] }}</small></td>
                <td class="spool-number">{{ entry.lent ? count.format(entry.lent) : '—' }}</td><td class="spool-number">{{ entry.returned ? count.format(entry.returned) : '—' }}</td>
                <td class="spool-number"><b>{{ count.format(entry.outstanding) }}</b></td><td>{{ entry.actor_name }}</td><td class="spool-note">{{ entry.note || '—' }}</td>
              </tr></tbody>
            </table>
          </div>
          <ul class="spool-record-cards" aria-label="线筒逐笔借还记录">
            <li v-for="entry in displayed" :key="entry.request_id" :data-recorded="entry.request_id === recordedId">
              <div><strong>{{ entry.party_name }}</strong><small>{{ labels[entry.party_type] }} · <time :datetime="entry.business_date">{{ entry.business_date }}</time></small></div>
              <div class="spool-record-quantity"><b>{{ entry.lent ? `发出 ${count.format(entry.lent)}` : `归还 ${count.format(entry.returned)}` }} 筒</b><span>该笔后欠 {{ count.format(entry.outstanding) }} 筒</span></div>
              <p>{{ entry.actor_name }}<span v-if="entry.note"> · {{ entry.note }}</span></p>
            </li>
          </ul>
          <Button v-if="displayed.length < entries.length" type="button" variant="outline" size="sm" class="spool-more" @click="visibleCount += 24">查看更多记录</Button>
        </template>
        <p v-else class="spool-empty">暂无逐笔记录。</p>
      </section>
    </template>
  </section>
</template>

<style scoped>
.spool-ledger { display: grid; gap: 16px; min-width: 0; padding: clamp(12px, 2vw, 24px); color: var(--foreground); }
.spool-heading, .spool-records-head, .spool-balance-top { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px 16px; }
.spool-heading h2 { font-size: clamp(18px, 2.1vw, 24px); font-weight: 680; }
.spool-heading p, .spool-records-head p, .spool-balance-top span, .spool-party small, .spool-table small, .spool-record-cards small { color: var(--muted-foreground); font-size: 12px; }
.spool-actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.spool-layout { display: grid; grid-template-columns: minmax(0, 1.18fr) minmax(0, 1fr); align-items: start; gap: 14px; }
.spool-layout.read-only { grid-template-columns: minmax(0, 1fr); }
.spool-balance, .spool-compose, .spool-records { min-width: 0; border: 1px solid var(--border); border-radius: 12px; background: var(--card); }
.spool-balance h3, .spool-compose h3, .spool-records h3 { font-size: 15px; font-weight: 650; }
.spool-balance-top { padding: 14px 16px; background: color-mix(in srgb, var(--primary) 8%, var(--card)); border-radius: 11px 11px 0 0; }
.spool-total { display: flex; align-items: baseline; gap: 5px; font-variant-numeric: tabular-nums; }
.spool-total small { color: var(--muted-foreground); font-size: 12px; }
.spool-total strong { font-size: clamp(22px, 3vw, 32px); line-height: 1; font-weight: 680; }
.spool-parties { list-style: none; margin: 0; padding: 4px 10px; max-height: 16rem; overflow-y: auto; }
.spool-parties li + li { border-top: 1px solid var(--border); }
.spool-party { width: 100%; min-width: 0; min-height: 48px; display: flex; justify-content: space-between; gap: 8px; padding: 7px; text-align: left; border-radius: 6px; }
.spool-party:hover, .spool-party[aria-pressed="true"] { background: var(--accent); color: var(--accent-foreground); }
.spool-party-name, .spool-party-amount { display: grid; align-content: center; gap: 1px; overflow-wrap: anywhere; min-width: 0; }
.spool-party-amount { text-align: right; font-variant-numeric: tabular-nums; }
.spool-party-amount b, .spool-party-name strong { font-size: 13px; font-weight: 650; }
.spool-compose { padding: 14px 16px; }
.spool-compose form { display: grid; gap: 10px; margin-top: 10px; }
.spool-compose form > button { justify-self: end; }
.spool-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 10px; min-width: 0; }
.spool-fields label { display: grid; gap: 4px; min-width: 0; font-size: 12px; }
.spool-fields :is(input:not([type="radio"]), select, textarea) { width: 100%; min-width: 0; min-height: 36px; padding: 6px 8px; color: var(--foreground); border: 1px solid var(--input); border-radius: 7px; background: var(--background); font: inherit; font-size: 14px; }
.spool-fields textarea { min-height: 44px; resize: vertical; }
.spool-wide { grid-column: 1 / -1; }
.spool-direction { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px; min-width: 0; }
.spool-direction legend { margin-bottom: 4px; font-size: 12px; }
.spool-direction span { display: flex; justify-content: center; align-items: center; gap: 3px; min-height: 36px; padding: 5px 2px; border: 1px solid var(--input); border-radius: 7px; white-space: nowrap; cursor: pointer; }
.spool-direction input:checked + span { color: var(--foreground); border-color: var(--primary); background: color-mix(in srgb, var(--primary) 10%, var(--card)); font-weight: 650; }
.spool-direction input:disabled + span { cursor: default; }
.spool-party:focus-visible, .spool-table-wrap:focus-visible, .spool-fields :is(input, select, textarea):focus-visible, .spool-direction input:focus-visible + span { outline: 2px solid var(--ring); outline-offset: 2px; }
.spool-feedback { font-size: 13px; color: var(--muted-foreground); overflow-wrap: anywhere; }
.spool-feedback.error { color: var(--destructive); }
.spool-feedback.success { color: var(--primary); }
.spool-records-head { padding: 12px 16px; }
.spool-table-wrap { overflow-x: auto; }
.spool-table { width: 100%; min-width: 610px; border-collapse: collapse; }
.spool-table :is(td, th) { border-top: 1px solid var(--border); padding: 9px 12px; overflow-wrap: anywhere; text-align: left; vertical-align: top; }
.spool-table th { background: var(--muted); color: var(--muted-foreground); font-size: 12px; font-weight: 600; }
.spool-table small { display: block; }
.spool-table time, .spool-number { font-variant-numeric: tabular-nums; white-space: nowrap; }
.spool-table .spool-number { text-align: right; }
.spool-table .spool-note { width: 24%; white-space: pre-wrap; }
.spool-record-cards { display: none; }
.spool-more { margin: 8px 12px; }
.spool-empty { border-top: 1px solid var(--border); color: var(--muted-foreground); font-size: 13px; padding: 18px 16px; }
.spool-table tr[data-recorded="true"], .spool-record-cards li[data-recorded="true"] { background: color-mix(in srgb, var(--primary) 8%, var(--card)); }
@media (max-width: 760px) {
  .spool-ledger { padding: 10px; gap: 12px; }
  .spool-layout { grid-template-columns: minmax(0, 1fr); gap: 10px; }
  .spool-table-wrap { display: none; }
  .spool-record-cards { display: block; list-style: none; padding: 0; margin: 0; }
  .spool-record-cards li { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 0.9fr); gap: 6px; padding: 10px 13px; border-top: 1px solid var(--border); font-size: 13px; overflow-wrap: anywhere; }
  .spool-record-cards :is(strong, small) { display: block; }
  .spool-record-cards p { grid-column: 1 / -1; color: var(--muted-foreground); font-size: 12px; white-space: pre-wrap; }
  .spool-record-quantity { display: grid; gap: 2px; align-content: start; text-align: right; font-variant-numeric: tabular-nums; }
  .spool-record-quantity span { font-size: 12px; }
  .spool-ledger :is(button, input:not([type="radio"]), select, .spool-direction span) { min-height: 44px; }
}
.spool-ledger.spool-archive { padding: 0; gap: 12px; }
.spool-archive .spool-heading > div:first-child { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 12px; }
.spool-archive .spool-heading h2 { font-size: 14px; }
.spool-archive .spool-heading p { font-size: 13px; }
</style>
