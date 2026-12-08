<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue'
import { Download, FileSpreadsheet, Upload } from '@lucide/vue'
import { customerOrderPrices, type POPriceReference } from '@/api/customerOrderPrices'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; customerCode: string; customerName: string }>()
const emit = defineEmits<{ changed: [] }>()
const state = ref<POPriceReference | null>(null)
const file = ref<File | null>(null)
const input = ref<HTMLInputElement | null>(null)
const busy = ref(false)
const message = ref('')
const error = ref('')
let epoch = 0
watch(() => [props.factoryId, props.customerCode], async () => {
  const request = ++epoch
  state.value = null; file.value = null; error.value = ''; message.value = ''; busy.value = true
  if (input.value) input.value.value = ''
  try {
    const result = await customerOrderPrices.status(props.factoryId, props.customerCode)
    if (request === epoch) state.value = result
  } catch (e) { if (request === epoch) error.value = getApiErrorMessage(e) || '单价参照暂时无法读取' }
  finally { if (request === epoch) busy.value = false }
}, { immediate: true })
onBeforeUnmount(() => { epoch++ })

async function download(kind: 'template' | 'current') {
  const request = epoch
  const name = kind === 'template' ? '客户PO单价填写模板.xlsx' : state.value?.file_name || '客户PO单价.xlsx'
  busy.value = true; error.value = ''
  try {
    const blob = await customerOrderPrices.download(props.factoryId, props.customerCode, kind)
    if (request !== epoch) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a'); link.href = url; link.download = name
    document.body.appendChild(link); link.click(); link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) { if (request === epoch) error.value = getApiErrorMessage(e) || '下载失败，请重试' }
  finally { if (request === epoch) busy.value = false }
}
function choose(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0] || null
  message.value = ''; error.value = ''
}
async function save() {
  if (!file.value || !state.value?.can_write || busy.value) return
  const request = epoch
  busy.value = true; error.value = ''; message.value = ''
  try {
    const result = await customerOrderPrices.upload(props.factoryId, props.customerCode, state.value.revision, file.value)
    if (request !== epoch) return
    state.value = { ...result, can_write: true }
    file.value = null
    if (input.value) input.value.value = ''
    message.value = `已导入 ${result.count} 条 PO 单价，版本 ${result.revision}。请重新解析订单以使用新价格。`
    emit('changed')
  } catch (e) { if (request === epoch) error.value = getApiErrorMessage(e) || '导入失败，现有价格未更改' }
  finally { if (request === epoch) busy.value = false }
}
</script>

<template>
  <details class="po-prices">
    <summary>
      <FileSpreadsheet aria-hidden="true" />
      <span><strong>客户 PO 单价</strong><small>订单有价优先 · 缺价时使用导入的参照</small></span>
      <span class="po-prices__count">{{ state?.count ? `${state.count} 条 · v${state.revision}` : '尚未导入' }}</span>
    </summary>
    <div class="po-prices__body">
      <p>当前客户 <b>{{ customerName }}</b>。参照表按完整货号匹配，可用客名、PO 号、正式合同号和来单日期限定范围。</p>
      <p v-if="factoryId === 'huakang-a' && customerCode === '360'">用本单完整 OH/RL 编号填写正式合同号。客户美元单价另列，原排期出厂价保留。</p>
      <p v-else-if="customerCode === 'disney'">同货号可能按 PO 变价，补价时请填客户 PO 号。</p>
      <p v-if="state?.file_name" class="po-prices__source">当前表：{{ state.file_name }} · {{ state.updated_at }}</p>
      <div class="po-prices__actions">
        <button type="button" :disabled="busy" @click="download('template')"><Download aria-hidden="true" />下载填写模板</button>
        <button v-if="state?.count" type="button" :disabled="busy" @click="download('current')">下载当前价格表</button>
      </div>
      <div v-if="state?.can_write" class="po-prices__import">
        <label>导入 {{ customerName }} 的 PO 单价表<input ref="input" type="file" accept=".xlsx" :disabled="busy" @change="choose"></label>
        <button type="button" class="po-prices__save" :disabled="busy || !file" @click="save"><Upload aria-hidden="true" />{{ busy ? '处理中…' : '导入单价表' }}</button>
        <p>每次导入替换本客户的整份参照；先下载当前表再修改，保留仍需使用的行。历史版本保留，已有订单不会自动改价。</p>
      </div>
      <p v-else-if="state">当前账号可查看和下载；导入需要订单写入权限。</p>
      <p v-if="message" role="status" class="po-prices__success">{{ message }}</p>
      <p v-if="error" role="alert" class="po-prices__error">{{ error }}</p>
    </div>
  </details>
</template>

<style scoped>
.po-prices { min-width: 0; border: 1px solid var(--border); border-radius: 8px; background: var(--card); font-size: 13px; }
summary { display: flex; align-items: center; gap: 12px; padding: 15px 18px; cursor: pointer; flex-wrap: wrap; }
summary::after { content: '+'; margin-left: auto; font-size: 20px; color: var(--primary); }
details[open] summary::after { content: '−'; }
summary > svg { width: 22px; color: var(--primary); }
summary strong, summary small { display: block; }
summary small { color: var(--muted-foreground); margin-top: 3px; font-weight: 400; }
.po-prices__count { color: var(--primary); margin-left: auto; font-variant-numeric: tabular-nums; }
.po-prices__body { padding: 0 18px 16px; line-height: 1.7; overflow-wrap: anywhere; }
.po-prices__body p { margin: 8px 0; }
.po-prices__source { color: var(--muted-foreground); }
.po-prices__actions, .po-prices__import { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 12px; }
button { display: inline-flex; gap: 6px; align-items: center; border: 1px solid var(--border); background: var(--card); border-radius: 6px; padding: 8px 12px; min-height: 38px; color: var(--primary); cursor: pointer; }
button svg { width: 16px; height: 16px; }
button:disabled { opacity: .55; cursor: not-allowed; }
button:focus-visible, summary:focus-visible, input:focus-visible { outline: 2px solid var(--ring); outline-offset: 3px; }
.po-prices__import { padding-top: 12px; border-top: 1px solid var(--border); }
.po-prices__import label { flex: 1 1 280px; min-width: 0; }
input { display: block; width: 100%; margin-top: 6px; }
.po-prices__import p { flex-basis: 100%; color: var(--muted-foreground); font-size: 12px; }
.po-prices__save { color: var(--primary-foreground); background: var(--primary); }
.po-prices__success { color: var(--primary); }
.po-prices__error { color: var(--destructive); }
</style>
