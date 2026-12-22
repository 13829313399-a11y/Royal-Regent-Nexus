<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { Download, FileSpreadsheet, Upload } from '@lucide/vue'
import { getApiErrorMessage, http } from '@/lib/http'
import { api, plants, revision, type Board } from './model'
import { checkSheet, matchesBoard, type SheetBatch } from './shiftSheet'

const p = defineProps<{
  board: Board
  ids: string[]
  shift: string
  date: string
  pending: boolean
  stale: boolean
}>()
const emit = defineEmits<{
  review: [batch: SheetBatch]
  failed: [e: unknown]
  refresh: []
  cancel: []
}>()
const crew = ref(p.shift)
const day = ref(p.date)
const busy = ref('')
const error = ref('')
const file = ref<HTMLInputElement>()
const drag = ref(false)
const controller = new AbortController()
onBeforeUnmount(() => controller.abort())
const eligible = computed(() => !p.stale && !busy.value)
async function fail(e: unknown) {
  if (controller.signal.aborted) return
  emit('failed', e)
  const data = (e as { response?: { data: unknown } }).response?.data
  if (data instanceof Blob) {
    try {
      error.value = JSON.parse(await data.text()).detail
      return
    } catch {
      /* non-JSON download response */
    }
  }
  error.value = getApiErrorMessage(e)
}
async function download() {
  if (!eligible.value || !p.ids.length || !day.value) return
  busy.value = 'export'
  error.value = ''
  try {
    const b = p.board
    const res = await http.post<Blob>(
      api(b.factory) + '/export',
      {
        ...revision(b),
        template: 'shift',
        day: day.value,
        crew: crew.value,
        ids: p.ids,
      },
      { responseType: 'blob', signal: controller.signal, timeout: 30000 },
    )
    if (
      controller.signal.aborted ||
      b.factory !== p.board.factory ||
      b.actor !== p.board.actor ||
      p.stale
    )
      return
    const link = document.createElement('a')
    link.href = URL.createObjectURL(res.data)
    link.download = [plants[b.factory], day.value, crew.value, '班产登记.xlsx'].join('-')
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 5000)
  } catch (e) {
    await fail(e)
  } finally {
    busy.value = ''
  }
}
async function read(files?: FileList | null) {
  drag.value = false
  if (!files?.length || !eligible.value || p.pending) return
  const src = files[0]!
  if (files.length !== 1 || !/\.xlsx$/i.test(src.name) || src.size > 8_000_000) {
    error.value = '请选择一张系统导出的班产表（xlsx，8 MB 以内）'
    if (file.value) file.value.value = ''
    return
  }
  busy.value = 'import'
  error.value = ''
  try {
    const res = await checkSheet(src, p.board, controller.signal)
    if (controller.signal.aborted) return
    if (!matchesBoard(res, p.board) || p.stale || p.pending) {
      error.value = '登记状态已变化，请重新核对。'
      return
    }
    emit('review', res)
  } catch (e) {
    await fail(e)
  } finally {
    busy.value = ''
    if (file.value) file.value.value = ''
  }
}
</script>
<template>
  <div class="ic-body ic-sheets" @dragover.prevent @drop.prevent="read($event.dataTransfer?.files)">
    <div v-if="stale" class="ic-alert warn" role="alert">
      排期已有更新，请刷新后核对。<button class="ic-btn" @click="emit('refresh')">刷新</button>
    </div>
    <p v-if="error" class="risk" role="alert">{{ error }}</p>
    <section>
      <h3><FileSpreadsheet /> 导出班产表</h3>
      <p>{{ plants[board.factory] }} · 按当前列表顺序导出 {{ ids.length }} 条明细</p>
      <div class="ic-sheet-options">
        <input aria-label="登记表生产日" type="date" v-model="day" :disabled="!!busy" />
        <div class="ic-switch" aria-label="登记表班次" role="group">
          <button
            v-for="s of ['白班', '夜班', '白夜班']"
            :key="s"
            :class="{ on: crew === s }"
            :disabled="!!busy"
            :aria-pressed="crew === s"
            @click="crew = s"
          >
            {{ s }}
          </button>
        </div>
        <button class="ic-btn" :disabled="!eligible || !day || !ids.length" @click="download">
          <Download />{{ busy === 'export' ? '正在生成…' : '下载表格' }}
        </button>
      </div>
      <small v-if="!ids.length" class="warn"
        >当前没有可导出的明细，可返回列表调整筛选或直接回导已填表格。</small
      >
      <small v-else><i></i> 只填黄格，已录数会自动带出。填 0 表示未生产，留空保留原记录。</small>
    </section>
    <section>
      <h3><Upload /> 回导已填班产表</h3>
      <p v-if="pending" class="warn">当前有手填产量，先确认或撤销后再回导。</p>
      <template v-else>
        <p>按表内日期和班次自动对账。相同的数字跳过，确认前可查看后单影响。</p>
        <input
          ref="file"
          hidden
          type="file"
          accept=".xlsx"
          aria-label="已填班产表"
          @change="read(file?.files)"
        />
        <button
          class="ic-sheet-drop"
          :disabled="!eligible"
          :class="{ drag }"
          @click="file?.click()"
          @dragenter.prevent="drag = true"
          @dragleave="drag = false"
        >
          <Upload />{{ busy === 'import' ? '正在对账…' : '选择班产表'
          }}<small>或将 xlsx 文件拖到这里</small>
        </button>
      </template>
    </section>
  </div>
  <footer><button class="ic-btn" @click="emit('cancel')">关闭</button></footer>
</template>
<style scoped>
.ic-sheets {
  display: grid;
  gap: 22px;
  padding: 22px;
}
.ic-sheets section + section {
  border-top: 1px solid var(--line);
  padding-top: 18px;
}
.ic-sheets h3 {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 700;
  font-size: 15px;
  margin: 0;
}
.ic-sheets p {
  margin: 7px 0 15px;
}
.ic-sheets small {
  color: #4f657f;
  font-size: 12px;
  display: block;
}
.ic-sheets i {
  display: inline-block;
  background: #fff1b8;
  border: 1px solid #c8a13c;
  width: 12px;
  height: 12px;
  vertical-align: middle;
}
.ic-sheet-options {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.ic-sheet-options input {
  width: 148px;
}
.ic-sheet-options > .ic-btn {
  margin-left: auto;
}
.ic-sheet-drop {
  border: 1px dashed #93afd4;
  background: #f3f8ff;
  color: #174eaf;
  border-radius: 9px;
  min-height: 94px;
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  font-weight: 650;
}
.ic-sheet-drop svg,
.ic-sheet-drop small {
  pointer-events: none;
}
.ic-sheet-drop small {
  font-weight: 400;
}
.ic-sheet-drop:hover,
.ic-sheet-drop.drag {
  background: #e7f1ff;
  border-color: #2363ba;
}
@media (max-width: 580px) {
  .ic-sheets {
    padding: 15px;
  }
  .ic-sheet-options > .ic-btn {
    margin-left: 0;
  }
}
</style>
