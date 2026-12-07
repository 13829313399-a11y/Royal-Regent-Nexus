<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ChevronDown } from '@lucide/vue'
import { DropdownMenuRoot, DropdownMenuTrigger, DropdownMenuPortal, DropdownMenuContent, DropdownMenuItem } from 'reka-ui'
import CartonOrderMenuItem from './CartonOrderMenuItem.vue'
import type { QuickAsset } from '@/api/cartonQuickAssets'

const props = defineProps<{
  asset: QuickAsset
  associationLabel: string
  associate: boolean
  details: boolean
  share: boolean
  previewUrl: string
  sourcePicker?: boolean
  canPick: boolean
  supplier: boolean
  pairedExcel?: string
  busy: boolean
  downloading: string
}>()
const emit = defineEmits<{
  associate: [opener: HTMLElement]
  details: [opener: HTMLElement]
  share: [opener: HTMLElement]
  download: []
  pick: [action: 'use' | 'pair' | 'generate' | 'review']
}>()
type Action = { label: string; hint?: string; aria?: string; dialog?: boolean; disabled?: boolean; href?: string; run?: (opener: HTMLElement) => void }
const trigger = ref<HTMLButtonElement>()
let dialogAction: Action | undefined
const actions = computed(() => {
  const { asset } = props
  const download: Action = { label: props.downloading === asset.id ? '下载中…' : '下载', aria: `下载 ${asset.file_name}`,
    hint: '下载此版本原件', disabled: !!props.downloading, run: () => emit('download') }
  const preview: Action | undefined = asset.kind === 'excel' ? undefined : {
    label: '预览', aria: `预览 ${asset.file_name}`, hint: '在新窗口查看原件', href: props.previewUrl,
  }
  const picks: Action[] = []
  const picker = (label: string, action: 'use' | 'pair' | 'generate' | 'review', hint: string): Action =>
    ({ label, hint, run: () => emit('pick', action) })
  if (props.sourcePicker && props.canPick) {
    if (asset.kind === 'excel') {
      picks.push(picker('选择 Excel 核对', 'use', '将本版 Excel 带入核对页'))
      if (props.supplier) picks.push(picker('生成 PDF', 'generate', '使用本版 Excel 生成 PDF'))
      picks.push(picker('搭配资料库 PDF', 'pair', '再选择同厂同单的 PDF'))
    } else if (asset.kind === 'pdf' || asset.kind === 'image') {
      if (props.pairedExcel && asset.kind === 'pdf') picks.push(picker('一起核对', 'pair', props.pairedExcel))
      if (asset.kind === 'pdf' && !props.supplier) picks.push(picker('选择 PDF 核对', 'use', '将此 PDF 带入核对页'))
      picks.push(picker(asset.photo_group_id ? '整组人工审核' : '提交人工审核', 'review', asset.photo_group_id ? '将整组图片提交人工审核' : '将此原件提交人工审核'))
    }
  }
  const primary = picks.shift() ?? preview ?? download
  const more = picks
  if (props.associate) more.push({ label: props.associationLabel, hint: props.supplier ? '维护本资料的订单关联' : '选择或调整关联单据',
    dialog: true, disabled: props.busy, run: el => emit('associate', el) })
  if (preview && primary !== preview) more.push(preview)
  if (primary !== download) more.push(download)
  if (props.details) more.push({ label: '资料详情', dialog: true, hint: '查看版本、修改稿和共享范围', disabled: props.busy, run: el => emit('details', el) })
  if (props.share) more.push({ label: '共享厂区', dialog: true, hint: '设置可查看的厂区', disabled: props.busy, run: el => emit('share', el) })
  return { primary, more }
})
function select(item: Action) {
  if (!trigger.value || item.disabled) return
  if (item.dialog) dialogAction = item
  else item.run?.(trigger.value)
}
function closeFocus(event: Event) {
  const action = dialogAction
  if (!action || !trigger.value) return
  event.preventDefault()
  dialogAction = undefined
  const opener = trigger.value
  // Mount the dialog after the menu's focus scope has been removed.
  void nextTick(() => action.run?.(opener))
}
</script>

<template>
  <div data-asset-actions class="asset-actions">
    <a v-if="actions.primary.href" :href="actions.primary.href" :aria-label="actions.primary.aria" target="_blank" rel="noopener" class="asset-action asset-accent">{{ actions.primary.label }}</a>
    <button v-else type="button" :disabled="actions.primary.disabled" :aria-label="actions.primary.aria" :title="actions.primary.hint"
      class="asset-action asset-accent" @click="actions.primary.run?.($event.currentTarget as HTMLElement)">{{ actions.primary.label }}</button>
    <DropdownMenuRoot v-if="actions.more.length" :modal="false">
      <DropdownMenuTrigger as-child><button ref="trigger" type="button" class="asset-action" :aria-label="`更多 ${asset.file_name} 操作`">更多<ChevronDown aria-hidden="true" class="size-3" /></button></DropdownMenuTrigger>
      <DropdownMenuPortal>
        <DropdownMenuContent align="end" :side-offset="4" :collision-padding="8" :aria-label="`${asset.file_name} 操作`"
          class="z-[75] max-h-[var(--reka-dropdown-menu-content-available-height)] w-60 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-lg border border-slate-200 bg-white py-1 shadow-xl" @close-auto-focus="closeFocus">
          <template v-for="item in actions.more" :key="item.label">
            <DropdownMenuItem v-if="item.href" as-child><a :href="item.href" target="_blank" rel="noopener" :aria-label="item.aria" class="block px-3 py-2 text-[13px] font-semibold text-slate-700 outline-none data-[highlighted]:bg-slate-50">{{ item.label }}<small class="mt-0.5 block text-xs font-normal text-slate-500">{{ item.hint }}</small></a></DropdownMenuItem>
            <CartonOrderMenuItem v-else :disabled="item.disabled" @select="select(item)">
              <span>{{ item.label }}<small v-if="item.hint" class="mt-0.5 block text-xs font-normal text-slate-500">{{ item.hint }}</small></span>
            </CartonOrderMenuItem>
          </template>
        </DropdownMenuContent>
      </DropdownMenuPortal>
    </DropdownMenuRoot>
  </div>
</template>

<style scoped>
.asset-actions { grid-area: actions; display: grid; grid-template-columns: var(--primary-width) var(--more-width); gap: var(--action-gap); align-items: start; }
.asset-action { display: inline-flex; height: var(--control-height, 2rem); align-items: center; justify-content: center; gap: .25rem; white-space: nowrap; border: 1px solid var(--color-slate-200); border-radius: var(--control-radius, .375rem); background: white; padding-inline: .25rem; font-size: .8125rem; font-weight: 600; color: var(--color-slate-700); }
.asset-action:hover, .asset-action[data-state=open] { background: var(--color-slate-50); border-color: var(--color-slate-300); }
.asset-action.asset-accent { background: var(--color-teal-50); color: var(--color-teal-800); border-color: var(--color-teal-200); }
.asset-action.asset-accent:hover { background: var(--color-teal-100); }
.asset-action:disabled { opacity: .45; }
</style>
