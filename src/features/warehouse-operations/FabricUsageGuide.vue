<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ArrowDown, ArrowRight, BookOpen, Check, ExternalLink, List, Printer, Search, TriangleAlert, X } from '@lucide/vue'
import { DialogContent, DialogDescription, DialogOverlay, DialogPortal, DialogRoot, DialogTitle } from 'reka-ui'
import {
  fabricGuideChapters as chapters, fabricGuideChecklist as checklist, fabricGuideChecklistNote,
  fabricGuideChecklistTitle, fabricGuideGroups as groups, fabricGuideIntro, fabricGuideMarks as marks,
  fabricGuidePhotoNote, fabricGuideTitle, fabricGuideWorkflow as workflow, type FabricGuideDestination,
} from './fabricUsageGuide'
import './fabric-usage-guide.css'
import { initializationViews } from './navigation'

const props = defineProps<{ setupAccess?: string[] }>()
function visibleDestination(destination: FabricGuideDestination) {
  const id = destination.query.view
  return !id || !initializationViews.includes(id) || props.setupAccess?.includes(id)
}

const emit = defineEmits<{ close: []; navigate: [destination: FabricGuideDestination] }>()
const query = ref('')
const active = ref(chapters[0]!.id)
const checked = ref<number[]>([])
const reader = ref<HTMLElement>()
const search = ref<HTMLInputElement>()
const heading = ref<HTMLElement>()
const directory = ref(false)
const failed = ref(new Set<string>())
const printing = ref(false)
const printStatus = ref('')
const keyword = computed(() => query.value.trim().toLocaleLowerCase())
const visible = computed(() => chapters.filter(chapter => {
  const terms = keyword.value.split(/\s+/)
  const content = [
    chapter.number, chapter.group, chapter.title, chapter.summary, chapter.entry, chapter.result,
    ...chapter.steps, ...chapter.reminders, ...chapter.photos.map(photo => photo.caption),
    ...(chapter.table?.headings ?? []), ...(chapter.table?.rows.flat() ?? []),
  ].join(' ').toLocaleLowerCase()
  return terms.every(term => content.includes(term))
}))
const activeGroup = computed(() => chapters.find(chapter => chapter.id === active.value)?.group ?? groups[0])
const directoryChapters = computed(() => visible.value.filter(chapter => keyword.value || chapter.group === activeGroup.value))
watch(keyword, () => {
  if (!visible.value.some(chapter => chapter.id === active.value)) active.value = visible.value[0]?.id ?? ''
  if (reader.value) reader.value.scrollTop = 0
})

function focusGuide(event: Event) {
  event.preventDefault()
  const narrow = window.matchMedia?.('(max-width: 760px)').matches
  const target = narrow ? heading.value : search.value
  target?.focus({ preventScroll: true })
}

async function goTo(id: string) {
  active.value = id
  directory.value = false
  await nextTick()
  const pane = reader.value
  const target = pane?.querySelector<HTMLElement>('#fabric-guide-' + id)
  if (!pane || !target) return
  const top = target.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop - 16
  target.querySelector<HTMLElement>('h2')?.focus({ preventScroll: true })
  const motion = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  pane.scrollTo?.({ top, behavior: motion ? 'instant' : 'smooth' })
}

function selectGroup(group: typeof groups[number]) {
  const matched = visible.value.find(chapter => chapter.group === group)
  if (matched) return goTo(matched.id)
  query.value = ''
  return goTo(chapters.find(chapter => chapter.group === group)!.id)
}

function resetSearch() {
  query.value = ''
  active.value = chapters[0]!.id
  if (reader.value) reader.value.scrollTop = 0
  search.value?.focus({ preventScroll: true })
}

async function printGuide() {
  if (printing.value) return
  printing.value = true
  printStatus.value = ''
  query.value = ''
  await nextTick()
  try {
    const images = [...(reader.value?.querySelectorAll('img') ?? [])]
    const results = await Promise.allSettled(images.map(async image => {
      image.loading = 'eager'
      if (typeof image.decode === 'function') await image.decode()
      else if (!image.complete || !image.naturalWidth) throw new Error('Image unavailable')
    }))
    if (failed.value.size || results.some(result => result.status === 'rejected')) {
      printStatus.value = '有配图未能加载。请刷新后再打印，文字步骤仍可阅读。'
      return
    }
    window.print()
  } catch {
    printStatus.value = '浏览器未能打开打印窗口，请重试「打印 / 保存 PDF」。'
  } finally {
    printing.value = false
  }
}
</script>

<template>
  <DialogRoot :open="true" @update:open="!$event && emit('close')">
    <DialogPortal>
      <DialogOverlay class="fabric-guide-overlay" />
      <DialogContent class="fabric-guide-dialog" @open-auto-focus="focusGuide" @close-auto-focus.prevent>
        <header class="fabric-guide-heading">
          <div class="fabric-guide-heading-copy">
            <span class="fabric-guide-book"><BookOpen :size="20" aria-hidden="true" /></span>
            <div ref="heading" tabindex="-1">
              <DialogTitle>{{ fabricGuideTitle }}</DialogTitle>
              <DialogDescription>{{ fabricGuideIntro }}</DialogDescription>
            </div>
          </div>
          <div class="fabric-guide-tools fabric-guide-heading-actions">
            <button type="button" class="fabric-guide-print-top" :disabled="printing" @click="printGuide">
              <Printer :size="16" aria-hidden="true" /> 打印 / 保存 PDF
            </button>
            <button type="button" class="fabric-guide-close" aria-label="关闭使用教程" @click="emit('close')">
              <X :size="20" aria-hidden="true" />
            </button>
          </div>
        </header>
        <p v-if="printStatus" class="fabric-guide-feedback fabric-guide-tools" role="alert">{{ printStatus }}</p>
        <div class="fabric-guide-body">
          <aside class="fabric-guide-directory">
            <div class="fabric-guide-search">
              <Search :size="17" aria-hidden="true" />
              <input ref="search" v-model="query" type="search" aria-label="查找教程步骤" placeholder="搜索 · 扫码、退料、盘点…">
              <button v-if="keyword" type="button" aria-label="清空搜索" @click="resetSearch"><X :size="15" aria-hidden="true" /></button>
            </div>
            <button type="button" class="fabric-guide-directory-toggle" :aria-expanded="directory" @click="directory = !directory">
              <List :size="17" aria-hidden="true" /> 教程目录 <span>{{ directory ? '收起' : '展开' }}</span>
            </button>
            <nav class="fabric-guide-nav" :class="{ 'fabric-guide-nav-open': directory || keyword }" aria-label="使用教程目录">
              <div class="fabric-guide-groups" role="group" aria-label="教程分组">
                <button v-for="group in groups" :key="group" type="button" :aria-pressed="activeGroup === group" @click="selectGroup(group)">{{ group }}</button>
              </div>
              <p v-if="keyword" class="fabric-guide-search-count" role="status">找到 {{ visible.length }} 个相关主题</p>
              <button v-for="chapter in directoryChapters" :key="chapter.id" type="button" class="fabric-guide-chapter-link"
                :aria-current="active === chapter.id ? 'location' : undefined" @click="goTo(chapter.id)">
                <span>{{ chapter.number }}</span>{{ chapter.title }}
              </button>
              <button v-if="!keyword" type="button" class="fabric-guide-check-link" @click="goTo('checklist')">
                每天收尾自查 <ArrowDown :size="15" aria-hidden="true" />
              </button>
            </nav>
          </aside>
          <div ref="reader" class="fabric-guide-reader" role="region" aria-label="布料仓教程正文" tabindex="0">
            <section v-if="!keyword" class="fabric-guide-overview">
              <h2>每天的办理顺序</h2>
              <figure>
                <img :class="{ 'fabric-guide-image-missing': failed.has(workflow.src) }" :src="workflow.src"
                  :width="workflow.width" :height="workflow.height" :alt="workflow.alt" @error="failed.add(workflow.src)">
                <ol class="fabric-guide-mobile-flow" :class="{ 'fabric-guide-flow-fallback': failed.has(workflow.src) }" aria-label="办理顺序">
                  <li v-for="label in workflow.labels" :key="label">{{ label }}</li>
                </ol>
                <figcaption>
                  <span>{{ fabricGuidePhotoNote }}</span>
                  <a :href="workflow.src" class="fabric-guide-tools" target="_blank" rel="noopener" aria-label="查看大图：每天的办理顺序">
                    查看大图 <ExternalLink :size="14" aria-hidden="true" />
                  </a>
                </figcaption>
                <p v-if="failed.has(workflow.src)" class="fabric-guide-image-error" role="alert">总览图未能加载。办理顺序和正文仍可阅读。</p>
              </figure>
            </section>
            <p v-if="!visible.length" class="fabric-guide-empty">没有找到相关主题。试试「送货单」「期初」或「超时」。</p>
            <article v-for="chapter in visible" :id="'fabric-guide-' + chapter.id" :key="chapter.id" class="fabric-guide-chapter">
              <header class="fabric-guide-chapter-heading">
                <span class="fabric-guide-chapter-number">{{ chapter.number }}</span>
                <div>
                  <h2 tabindex="-1">{{ chapter.title }}</h2>
                  <p>{{ chapter.summary }}</p>
                </div>
              </header>
              <div class="fabric-guide-chapter-body">
                <p class="fabric-guide-entry"><strong>位置</strong> {{ chapter.entry }}</p>
                <ol class="fabric-guide-steps" aria-label="操作步骤">
                  <li v-for="(step, index) in chapter.steps" :key="step"><span aria-hidden="true">{{ marks[index] }}</span>{{ step }}</li>
                </ol>
                <div v-if="chapter.table" class="fabric-guide-role-table">
                  <table>
                    <caption>{{ chapter.table.title }}</caption>
                    <thead><tr><th v-for="heading in chapter.table.headings" :key="heading" scope="col">{{ heading }}</th></tr></thead>
                    <tbody>
                      <tr v-for="[role, ...cells] in chapter.table.rows" :key="role">
                        <th scope="row">{{ role }}</th><td v-for="cell in cells" :key="cell">{{ cell }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <p class="fabric-guide-result"><Check :size="17" aria-hidden="true" /><span><strong>完成后检查</strong> {{ chapter.result }}</span></p>
                <div class="fabric-guide-reminders">
                  <h3><TriangleAlert :size="16" aria-hidden="true" /> 操作时留意</h3>
                  <ul><li v-for="reminder in chapter.reminders" :key="reminder">{{ reminder }}</li></ul>
                </div>
                <figure v-for="(photo, index) in chapter.photos" :key="photo.src" class="fabric-guide-photo">
                  <img :class="{ 'fabric-guide-image-missing': failed.has(photo.src) }" :src="photo.src" :alt="photo.caption"
                    :width="photo.width" :height="photo.height" loading="lazy" decoding="async" @error="failed.add(photo.src)">
                  <figcaption>
                    <span>{{ photo.caption }}</span>
                    <a :href="photo.src" target="_blank" rel="noopener" class="fabric-guide-tools" :aria-label="chapter.title + ' 查看大图 ' + (index + 1)">
                      查看大图 <ExternalLink :size="14" aria-hidden="true" />
                    </a>
                  </figcaption>
                  <p v-if="failed.has(photo.src)" class="fabric-guide-image-error" role="alert">截图未能加载，可刷新页面重试。文字步骤仍可阅读。</p>
                </figure>
                <div class="fabric-guide-destinations fabric-guide-tools">
                  <button v-for="destination in chapter.destinations.filter(visibleDestination)" :key="destination.label" type="button" @click="emit('navigate', destination)">
                    {{ destination.label }} <ArrowRight :size="15" aria-hidden="true" />
                  </button>
                </div>
              </div>
            </article>
            <section v-if="!keyword" id="fabric-guide-checklist" class="fabric-guide-checklist">
              <h2 tabindex="-1">{{ fabricGuideChecklistTitle }}</h2>
              <p>{{ fabricGuideChecklistNote }}</p>
              <label v-for="(item, index) in checklist" :key="item"><input v-model="checked" :value="index" type="checkbox">{{ item }}</label>
            </section>
          </div>
        </div>
        <footer class="fabric-guide-footer fabric-guide-tools">
          <button type="button" class="fabric-guide-print-bottom" :disabled="printing" @click="printGuide"><Printer :size="16" aria-hidden="true" /> 打印 / 保存 PDF</button>
          <button type="button" class="fabric-guide-return" @click="emit('close')">返回当前工作</button>
        </footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
