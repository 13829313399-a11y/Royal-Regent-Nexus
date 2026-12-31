<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { ArrowDown, ArrowUp, PenLine, X } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogTitle, DialogDescription } from '@/components/ui/dialog'
import type { ApplicationForm } from './application'
import type { transportLayout } from './transportLayout'
import TransportPhotoFrame from './TransportPhotoFrame.vue'
import { photoBaseHeight } from './photoPlacement'
import { photoCaptionLimit, photoGroups, photoStripRows, samePhotoPlacement, validPhotoCaption, type PhotoGroup, type PhotoPlacement, type TransportPhoto } from './transportPhotos'

const props = defineProps<{ layout?: ReturnType<typeof transportLayout>; draft?: ApplicationForm; heights?: number[] }>()
const strips = computed(() => {
  if (props.layout) return props.layout.strips
  const photos = props.draft?.transportPhotos ?? []
  return photoGroups.map(group => {
    const indices = photos.flatMap((p, i) => (p.group ?? 1) === group ? [i] : [])
    return { group, row: group, rows: photoStripRows, baseRows: photoStripRows, indices, photos: indices.map(i => photos[i]!) }
  }).filter(strip => strip.photos.length)
})

function place(index: number, placement?: PhotoPlacement) {
  const photos = props.draft?.transportPhotos
  const photo = photos?.[index]
  if (!photo || !photos) return
  if (samePhotoPlacement(photo.placement, placement)) return
  const next = { ...photo }
  if (placement) next.placement = placement
  else delete next.placement
  photos[index] = next
}
const groupName = (group: PhotoGroup) => group === 1 ? '第一组' : '第二组'
const editing = shallowRef<{ index: number; photo: TransportPhoto; trigger: HTMLElement }>()
const caption = ref('')
function editCaption(index: number, event: Event) {
  const photo = props.draft?.transportPhotos?.[index]
  if (!photo || !(event.currentTarget instanceof HTMLElement)) return
  editing.value = { index, photo, trigger: event.currentTarget }
  caption.value = photo.caption ?? ''
}
watch(() => props.draft, () => { editing.value = undefined })
function closeCaption() {
  const trigger = editing.value?.trigger
  editing.value = undefined
  void nextTick(() => trigger?.focus({ preventScroll: true }))
}
function applyCaption() {
  const edit = editing.value
  const photos = props.draft?.transportPhotos
  if (!edit || !photos || photos[edit.index] !== edit.photo || !validPhotoCaption(caption.value)) return
  const updated = { ...edit.photo }
  if (caption.value.trim()) updated.caption = caption.value.trim()
  else delete updated.caption
  photos[edit.index] = updated
  closeCaption()
}

const confirmation = shallowRef<{ message: string; note: string; confirm: () => void }>()
function updatePhoto(index: number, move: boolean) {
  const draft = props.draft
  const photos = draft?.transportPhotos
  const photo = photos?.[index]
  if (!draft || !photos || !photo) return
  const from = photo.group ?? 1
  const to = from === 1 ? 2 : 1
  const note = draft.transportPhotoNotes?.[from]
  const last = !photos.some((other, i) => i !== index && (other.group ?? 1) === from)
  const moveNote = move && photos.length === 1 && !draft.transportPhotoNotes?.[to]
  function apply() {
    confirmation.value = undefined
    if (!draft || !photos || !photo || props.draft !== draft || photos[index] !== photo) return
    if (last && note && draft.transportPhotoNotes) {
      if (moveNote) draft.transportPhotoNotes[to] = note
      delete draft.transportPhotoNotes[from]
      if (!Object.keys(draft.transportPhotoNotes).length) delete draft.transportPhotoNotes
    }
    if (move) photos[index] = { ...photo, group: to }
    else photos.splice(index, 1)
    if (!photos.length) delete draft.transportPhotos
  }
  if (!last || !note) return apply()
  const action = move ? '移到' + groupName(to) : '移除'
  confirmation.value = {
    message: '这是' + groupName(from) + '最后一张照片。' + action + '后，'
      + (moveNote ? '备注将随照片一起移动。' : '将同时清除下面的本组备注，另一组的备注保持不变。'),
    note, confirm: apply,
  }
}
</script>

<template>
  <section v-for="strip in strips" :key="strip.row" :class="layout ? 'photo-strip' : 'draft-photos'"
    :style="layout ? { gridRow: strip.row + ' / span ' + strip.rows } : undefined">
    <strong v-if="!layout" class="self-center text-xs">{{ groupName(strip.group) }}</strong>
    <figure v-for="(photo, i) in strip.photos" :key="strip.indices[i]" :data-photo-group="photo.group ?? 1">
      <TransportPhotoFrame :photo="photo" :count="strip.photos.length" :number="strip.indices[i]! + 1" :thumbnail="!layout"
        :editable="!!draft" :base-height="photoBaseHeight(heights, strip.row - 1, photo.fitVersion === 2 ? strip.baseRows : undefined)"
        @change="place(strip.indices[i]!, $event)">
        <div v-if="draft" class="photo-actions">
          <button v-if="layout" type="button" class="move-photo"
            :title="strip.group === 2 ? '移到上方第一组' : '移到测试项目下方的第二组'"
            :aria-label="'将包装产品图 ' + (strip.indices[i]! + 1) + (strip.group === 2 ? ' 移到第一组' : ' 移到第二组')"
            @click="updatePhoto(strip.indices[i]!, true)">
            <component :is="strip.group === 2 ? ArrowUp : ArrowDown" :size="16" aria-hidden="true" />
          </button>
          <button type="button" class="remove-photo" title="移除图片"
            :aria-label="'移除包装产品图 ' + (strip.indices[i]! + 1)" @click="updatePhoto(strip.indices[i]!, false)">
            <X :size="16" aria-hidden="true" />
          </button>
          <button type="button" class="edit-caption" aria-haspopup="dialog" :title="photo.caption ? '修改这张照片的备注' : '为这张照片添加备注'"
            :aria-label="'编辑包装产品图 ' + (strip.indices[i]! + 1) + ' 备注'" @click="editCaption(strip.indices[i]!, $event)">
            <PenLine :size="14" class="shrink-0" aria-hidden="true" />
            <span>{{ layout ? '备注' : photo.caption || '添加备注' }}</span>
          </button>
        </div>
      </TransportPhotoFrame>
    </figure>
    <p v-if="!layout && draft?.transportPhotoNotes?.[strip.group]" class="w-full whitespace-pre-wrap wrap-anywhere text-xs">
      {{ groupName(strip.group) }}备注：{{ draft.transportPhotoNotes[strip.group] }}
    </p>
  </section>
  <Dialog v-if="draft && editing" open @update:open="closeCaption">
    <DialogContent class="max-w-md gap-3 overflow-y-auto bg-white p-5" @close-auto-focus.prevent>
      <DialogTitle class="pr-8">包装产品图 {{ editing.index + 1 }} 备注</DialogTitle>
      <DialogDescription>仅用于这张照片，留空可清除。整组备注保持不变。</DialogDescription>
      <img :src="editing.photo.src" :alt="'包装产品图 ' + (editing.index + 1)" class="max-h-[32dvh] w-full rounded-lg bg-slate-50 object-contain">
      <textarea v-model="caption" :maxlength="photoCaptionLimit" rows="3" placeholder="填写这张照片的备注"
        :aria-label="'包装产品图 ' + (editing.index + 1) + ' 备注'" :aria-invalid="!validPhotoCaption(caption)"
        class="min-h-20 w-full resize-y rounded-lg border border-slate-300 p-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
      <p v-if="!validPhotoCaption(caption)" role="alert" class="text-sm text-red-700">请检查备注长度，并去除特殊控制字符。</p>
      <div class="flex items-center justify-end gap-2">
        <span class="mr-auto text-xs text-slate-600 tabular-nums">{{ caption.length }}/{{ photoCaptionLimit }}</span>
        <Button type="button" variant="outline" @click="closeCaption">取消</Button>
        <Button type="button" :disabled="!validPhotoCaption(caption)" @click="applyCaption">应用备注</Button>
      </div>
    </DialogContent>
  </Dialog>
  <Dialog v-if="confirmation" open @update:open="confirmation = undefined">
    <DialogContent class="max-w-sm">
      <DialogTitle>确认照片和备注的变更</DialogTitle>
      <DialogDescription>{{ confirmation.message }}</DialogDescription>
      <p class="max-h-36 overflow-auto rounded-md bg-slate-50 p-3 text-sm whitespace-pre-wrap wrap-anywhere">{{ confirmation.note }}</p>
      <div class="flex justify-end gap-2">
        <Button type="button" variant="outline" @click="confirmation = undefined">取消</Button>
        <Button type="button" @click="confirmation.confirm">确认变更</Button>
      </div>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
.draft-photos { display: flex; flex-wrap: wrap; align-items: start; gap: 6px; }
.draft-photos figure { position: relative; flex: 0 0 132px; min-width: 0; padding: 6px; background: white; border: 1px solid #d7e3e4; border-radius: 6px; }
.edit-caption {
  display: flex; align-items: center; justify-content: center; gap: 4px; pointer-events: auto; cursor: pointer;
  color: #00685d; background: white; border-radius: 6px; padding: 4px; font: 500 13px/1.35 Arial, "Microsoft YaHei", sans-serif;
}
.draft-photos .edit-caption { margin-top: 4px; width: 100%; text-align: left; overflow-wrap: anywhere; white-space: pre-wrap; }
.photo-strip .edit-caption { height: 26px; white-space: nowrap; }
.edit-caption:hover { background: #e4faf5; }
.edit-caption:focus-visible { outline: 2px solid #007568; outline-offset: 1px; }
.photo-strip {
  grid-column: 1 / -1; position: absolute; inset: 0; display: flex;
  align-items: center; justify-content: center; pointer-events: none;
}
.photo-strip figure { position: relative; flex: 1; min-width: 0; height: 100%; margin: 0; }
.photo-strip .photo-actions { display: flex; gap: 2px; align-items: center; }
.photo-strip figure:focus-within { z-index: 4; }
.remove-photo, .move-photo {
  position: absolute; right: -4px; top: -4px; width: 25px; height: 25px;
  pointer-events: auto; display: inline-flex; align-items: center; justify-content: center;
  cursor: pointer; border-radius: 6px; border: 1px solid #f4bdc6; background: white; color: #ab213d;
}
.photo-strip :is(.remove-photo, .move-photo) { position: static; border: none; }
.move-photo { color: #00685d; }
.photo-strip .remove-photo { order: 1; }
.move-photo:hover { background: #e4faf5; }
.remove-photo:hover { background: #ffe7eb; }
.remove-photo:focus-visible, .move-photo:focus-visible { outline: 2px solid #007568; outline-offset: 1px; }
</style>
