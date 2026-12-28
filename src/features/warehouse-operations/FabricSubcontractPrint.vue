<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogDescription, DialogTitle, DialogTrigger, DialogClose } from 'reka-ui'
import { Printer } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { SubOrder } from '@/api/fabricSubcontract'
import FabricSubcontractPaper from './FabricSubcontractPaper.vue'
import paperCss from './fabric-subcontract-paper.css?raw'

const props = defineProps<{ orders: SubOrder[]; locked: boolean; batch?: boolean }>()
const open = ref(false), merge = ref(false), prices = ref(false), amounts = ref(false), signatures = ref(true)
const paper = shallowRef<HTMLElement>()
const oneProcessor = computed(() => props.orders.length > 1 && !!props.orders[0]?.processor.id &&
  props.orders.every(o => o.processor.id === props.orders[0]!.processor.id))
const groups = computed(() => merge.value && oneProcessor.value ? [props.orders] : props.orders.map(o => [o]))
watch(open, active => {
  if (!active) {
    paper.value = undefined
    merge.value = prices.value = amounts.value = false
    signatures.value = true
  }
})
function prepare(event: Event) {
  const doc = (event.target as HTMLIFrameElement).contentDocument
  if (!doc || !open.value) return
  const style = doc.createElement('style')
  style.textContent = paperCss
  doc.head.append(style)
  paper.value = doc.body
}
function print() {
  if (props.orders.length && !props.locked) paper.value?.ownerDocument.defaultView?.print()
}
</script>

<template>
  <DialogRoot v-model:open="open">
    <DialogTrigger as-child>
      <Button type="button" variant="outline" :disabled="locked || !orders.length"
        :title="!orders.length ? '请先勾选要打印的委外单' : undefined">
        <Printer :size="16" aria-hidden="true" />{{ batch ? '批量打印' + (orders.length ? '（'+orders.length+'）' : '') : '打印订购单' }}
      </Button>
    </DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="warehouse-guide-overlay" />
      <DialogContent class="fabric-receipt-dialog fabric-touch-dialog sub-print-dialog">
        <header class="sub-print-bar">
          <div>
            <DialogTitle>委外订购单预览</DialogTitle>
            <DialogDescription>共 {{ orders.length }} 张原单 · {{ merge && oneProcessor ? '同厂合并' : '按原单分张' }}</DialogDescription>
          </div>
          <div class="sub-print-controls">
            <DialogClose as-child><Button variant="outline">关闭</Button></DialogClose>
            <Button :disabled="!paper || locked || !orders.length" @click="print">打印 / 保存 PDF</Button>
          </div>
        </header>
        <div class="sub-print-options">
          <label v-if="orders.length > 1"><input type="checkbox" v-model="merge" :disabled="!oneProcessor" />同厂合并</label>
          <span v-if="orders.length > 1 && !oneProcessor">不同加工厂只能分张打印</span>
          <label><input type="checkbox" v-model="prices" />含税单价及最低消费</label>
          <label><input type="checkbox" v-model="amounts" />预计金额</label>
          <label><input type="checkbox" v-model="signatures" />业务及经理签名栏</label>
        </div>
        <iframe title="委外订购单打印内容" srcdoc="<!doctype html><html lang='zh-CN'><head><meta charset='UTF-8'><title>委外订购单</title></head><body></body></html>" @load="prepare" />
        <Teleport v-if="paper" :to="paper">
          <FabricSubcontractPaper v-for="group in groups" :key="group[0]!.id" :orders="group"
            :prices="prices" :amounts="amounts" :signatures="signatures" />
        </Teleport>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.sub-print-dialog { height: 92dvh; grid-template-rows: auto auto minmax(0, 1fr); }
.sub-print-bar, .sub-print-options, .sub-print-controls { display: flex; align-items: center; gap: .6rem; flex-wrap: wrap; }
.sub-print-bar { padding: 1rem 1.25rem .5rem; justify-content: space-between; }
.sub-print-bar h2 { font-weight: 650; font-size: 1.125rem; }
.sub-print-bar p, .sub-print-options span { font-size: .83rem; color: var(--muted-foreground); }
.sub-print-options { padding: 0 1.25rem .65rem; gap: .25rem 1.25rem; font-size: .87rem; }
.sub-print-options label { display: flex; gap: .4rem; align-items: center; min-height: 2.25rem; cursor: pointer; }
.sub-print-options input { accent-color: var(--primary); width: 1rem; height: 1rem; }
.sub-print-dialog iframe { width: 100%; height: 100%; border: 0; border-top: 1px solid var(--border); }
@media (max-height: 520px) { .sub-print-dialog { overflow-y: auto; grid-template-rows: auto auto minmax(55dvh, 1fr); } }
</style>
