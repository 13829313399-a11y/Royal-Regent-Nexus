<script setup lang="ts">
import { CheckCircle2, Layers3, PackageOpen, Plus } from '@lucide/vue'
import { computed, nextTick, ref } from 'vue'
import type { SalesPricingComponent } from '@/lib/internalQuoteSectionPayload'

const props = defineProps<{
  productName: string
  components: SalesPricingComponent[]
  addComponent?: (name: string) => Promise<void>
  busy?: boolean
}>()
const model = defineModel<string>({ required: true })
const adding = ref(false)
const saving = ref(false)
const name = ref('')
const error = ref('')
const nameInput = ref<HTMLInputElement>()
const addButton = ref<HTMLButtonElement>()
const limitReached = computed(() => props.components.length >= 50)
const exists = (value: string) => props.components.some(row => row.name.trim().toLowerCase() === value.toLowerCase())

async function openAdd() {
  let suffix = props.components.length
  while (exists('配件' + suffix)) suffix++
  name.value = '配件' + suffix
  error.value = ''
  adding.value = true
  await nextTick()
  nameInput.value?.select()
}

async function closeAdd() {
  adding.value = false
  await nextTick()
  addButton.value?.focus()
}

async function submitAdd() {
  if (saving.value || props.busy || !props.addComponent) return
  const value = name.value.trim()
  error.value = limitReached.value ? '每款最多添加 49 个配件。'
    : !value || value.length > 64 ? '请输入 1 至 64 个字符的配件名称。'
    : exists(value) ? '该名称已使用，请换一个配件名称。' : ''
  if (error.value) { nameInput.value?.focus(); return }
  saving.value = true
  try {
    await props.addComponent(value)
    await closeAdd()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '添加失败，请重试。'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="quote-component-scope" aria-label="JustPlay 当前配件">
    <div class="quote-component-scope-copy">
      <span class="quote-component-scope-icon"><Layers3 /></span>
      <span>
        <strong>JustPlay 当前配件</strong>
        <small>当前款：{{ productName }} · 切换后，各部门只显示该配件明细；新增明细自动归入该配件。</small>
      </span>
    </div>
    <div class="quote-component-options" role="radiogroup" aria-label="选择当前报价配件">
      <button
        v-for="(component,index) in components"
        :key="component.id"
        type="button"
        :class="{ active: model === component.id }"
        role="radio"
        :aria-checked="model === component.id"
        :aria-label="`选择配件 ${component.name}`"
        @click="model = component.id"
      >
        <span><PackageOpen /></span>
        <span><small>{{ index === 0 ? '主体' : '配件 ' + index }}</small><strong>{{ component.name }}</strong></span>
        <CheckCircle2 />
      </button>
    </div>
    <div v-if="addComponent" class="component-add">
      <button v-if="!adding" ref="addButton" type="button" :disabled="busy || limitReached" @click="openAdd">
        <Plus aria-hidden="true" />{{ limitReached ? '已达 49 个配件上限' : '添加配件' }}
      </button>
      <form v-else @submit.prevent="submitAdd" @keydown.esc.prevent.stop="!saving && closeAdd()">
        <label>配件名称<input ref="nameInput" v-model="name" maxlength="64" :disabled="saving" @input="error = ''"></label>
        <button type="submit" :disabled="busy || saving">{{ saving ? '添加中…' : '确认添加' }}</button>
        <button type="button" class="cancel" :disabled="saving" @click="closeAdd">取消</button>
        <small v-if="error" role="alert">{{ error }}</small>
      </form>
    </div>
    <p>包装材料、纸箱及包装/混装工序属于当前单款共用项，不随配件切换隐藏。</p>
  </section>
</template>

<style scoped>
.component-add form,.component-add label,.component-add button{display:flex;align-items:center;gap:8px}
.component-add form{flex-wrap:wrap}
.component-add label{flex-wrap:wrap;color:#134e4a;font-size:12px;font-weight:600}
.component-add input,.component-add button{min-height:34px;border:1px solid #99d5cb;border-radius:8px;padding:6px 10px;background:white}
.component-add input{min-width:0;width:min(210px,100%);font-size:14px}
.component-add button{color:#0f766e;font-size:12px;font-weight:700;cursor:pointer}
.component-add button[type=submit]{color:white;background:#0f766e;border-color:#0f766e}
.component-add button.cancel{border-color:#cbd5e1;color:#475569}
.component-add button:disabled{opacity:.65;cursor:default}
.component-add svg{width:16px;height:16px}
.component-add small{flex-basis:100%;color:#b91c1c;font-size:12px}
.quote-component-scope{display:grid;gap:12px;border:1px solid #5eead4;border-radius:13px;background:linear-gradient(110deg,#f0fdfa,#fff);padding:14px 15px;box-shadow:0 10px 24px rgb(15 118 110/.08)}.quote-component-scope-copy{display:flex;align-items:center;gap:11px}.quote-component-scope-icon{display:grid;width:38px;height:38px;flex:0 0 38px;place-items:center;border-radius:10px;background:#0f766e;color:#fff}.quote-component-scope-icon svg{width:19px}.quote-component-scope-copy>span:last-child{display:grid;gap:3px}.quote-component-scope-copy strong{color:#134e4a;font-size:14px}.quote-component-scope-copy small{color:#47716d;font-size:11px;line-height:1.5}.quote-component-options{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}.quote-component-options button{display:grid;min-width:0;grid-template-columns:32px minmax(0,1fr) 18px;align-items:center;gap:8px;border:1px solid #cbd5e1;border-radius:10px;background:#fff;padding:9px 10px;color:#475569;text-align:left;cursor:pointer;transition:border-color .16s ease,background .16s ease,box-shadow .16s ease}.quote-component-options button:hover{border-color:#5eead4;background:#f0fdfa}.quote-component-options button.active{border-color:#0d9488;background:#ecfdf5;box-shadow:0 0 0 2px rgb(13 148 136/.1);color:#0f766e}.quote-component-options button>span:first-child{display:grid;width:32px;height:32px;place-items:center;border-radius:8px;background:#f1f5f9}.quote-component-options button.active>span:first-child{background:#ccfbf1}.quote-component-options svg{width:16px}.quote-component-options button>span:nth-child(2){display:grid;min-width:0;gap:2px}.quote-component-options small{color:#94a3b8;font-size:9px;font-weight:800}.quote-component-options strong{overflow:hidden;color:inherit;font-size:12px;text-overflow:ellipsis;white-space:nowrap}.quote-component-options button>svg{color:#cbd5e1}.quote-component-options button.active>svg{color:#0d9488}.quote-component-scope>p{margin:0;border-top:1px dashed #99f6e4;padding-top:9px;color:#64748b;font-size:10px;line-height:1.5}
@media(max-width:600px){
.component-add label,.component-add input{width:100%}
.component-add label{display:grid;gap:4px}
.component-add input{font-size:16px}
.quote-component-options{grid-template-columns:1fr}.quote-component-scope-copy{align-items:flex-start}}
</style>
