<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter, RouterLink } from 'vue-router'
import { ArrowUpRight, ChevronDown, Search, X } from '@lucide/vue'
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from 'reka-ui'
import { warehousePath, WAREHOUSE_FACTORY, type WarehouseWorkspace } from './navigation'
import { guideEntries } from './semiUsageGuide'
import { semiIdentityKey } from './semiPresentation'

const props = defineProps<{ warehouse: WarehouseWorkspace; rememberedView?: string }>()
const emit = defineEmits<{ close: [] }>()
const route = useRoute()
const router = useRouter()
const entries = computed(() => guideEntries(props.warehouse))
const current = computed(() => {
  const section = props.warehouse.sections.find((s) => warehousePath(props.warehouse, s.path) === route.path)
  const selected = route.query.view ?? (section?.path === 'receipts' ? 'pending' : props.rememberedView)
  return section?.path + '/' + (selected || section?.views[0]?.id)
})
const search = ref('')
const group = ref('')
const selected = ref(current.value)
const reader = ref<HTMLElement>()
const searchBox = ref<HTMLInputElement>()
const heading = ref<HTMLElement>()
function startReading() {
  const target = window.innerWidth <= 720 ? heading.value : searchBox.value
  target?.focus({ preventScroll: true })
}
const terms = computed(() => search.value.trim().split(/\s+/).map(semiIdentityKey).filter(Boolean))
const matches = computed(() => {
  const rank = (item: (typeof entries.value)[number]) => {
    if (!terms.value.length) return item.key === current.value ? 1 : 0
    const label = semiIdentityKey(item.page + ' ' + item.title)
    return terms.value.reduce((score, term) => score + (label.includes(term) ? 1 : 0), 0)
  }
  return entries.value
    .filter((item) => terms.value.every((term) => item.searchable.includes(term)))
    .sort((left, right) => rank(right) - rank(left))
})
const nav = computed(() =>
  props.warehouse.sections
    .map((s) => ({
      path: s.path,
      title: s.title,
      count: matches.value.filter((item) => item.section === s.path).length,
    }))
    .filter((s) => s.count),
)
const shown = computed(() => matches.value.filter((item) => !group.value || item.section === group.value))
const position = (key: string) => entries.value.findIndex((row) => row.key === key)
const href = (item: (typeof entries.value)[number]) => ({
  path: warehousePath(props.warehouse, item.section),
  query: { factory: WAREHOUSE_FACTORY, view: item.view },
})
async function openPage(item: (typeof entries.value)[number]) {
  if (item.key === current.value) {
    emit('close')
    return
  }
  const target = href(item)
  const failure = await router.push(target)
  if (!failure || router.currentRoute.value.fullPath === router.resolve(target).fullPath) emit('close')
}
function align(key: string) {
  const row = reader.value?.querySelector<HTMLElement>('[data-guide-row="' + key + '"]')
  if (!reader.value || !row) return
  const offset = row.getBoundingClientRect().top - reader.value.getBoundingClientRect().top
  reader.value.scrollTop += offset
}
async function select(key: string) {
  selected.value = selected.value === key ? '' : key
  await nextTick()
  if (!selected.value) return
  const row = reader.value?.querySelector<HTMLElement>('[data-guide-row="' + key + '"]')
  if (
    row &&
    reader.value &&
    (row.getBoundingClientRect().bottom > reader.value.getBoundingClientRect().bottom ||
      row.getBoundingClientRect().top < reader.value.getBoundingClientRect().top)
  )
    align(key)
}
async function choose(section: string) {
  group.value = section
  selected.value = shown.value[0]?.key || ''
  await nextTick()
  if (reader.value) reader.value.scrollTop = 0
}
watch(search, () => {
  void choose('')
})
</script>
<template>
  <DialogRoot
    :open="true"
    @update:open="
      (v) => {
        if (!v) emit('close')
      }
    "
  >
    <DialogPortal>
      <DialogOverlay class="warehouse-guide-overlay" />
      <DialogContent class="warehouse-guide semi-guide" @open-auto-focus.prevent="startReading()">
        <header class="guide-top">
          <div ref="heading" tabindex="-1">
            <DialogTitle>{{ warehouse.title }}使用说明</DialogTitle
            ><DialogDescription>按手里的单据找做法，点右侧页名进入办理。</DialogDescription>
          </div>
          <label class="guide-search">
            <Search :size="17" aria-hidden="true" />
            <input
              v-model="search"
              ref="searchBox"
              type="search"
              placeholder="如退料、借料、月结锁账"
              aria-label="查找仓库使用说明"
            />
          </label>
          <DialogClose class="warehouse-guide-close" aria-label="关闭使用说明"><X :size="18" /></DialogClose>
        </header>
        <div class="guide-reader">
          <nav aria-label="按业务查找说明">
            <button type="button" :aria-pressed="!group" @click="choose('')">
              全部栏目 <span>{{ matches.length }}</span>
            </button>
            <button
              v-for="s in nav"
              :key="s.path"
              type="button"
              :aria-pressed="group === s.path"
              @click="choose(s.path)"
            >
              {{ s.title }} <span>{{ s.count }}</span>
            </button>
          </nav>
          <div ref="reader" class="guide-topics">
            <p v-if="!shown.length" role="status" class="empty-help">
              没有匹配的说明，试试「仓位」「借料」或「月结」。<button @click="search = ''">清空搜索</button>
            </p>
            <article v-for="item in shown" :key="item.key" :data-guide-row="item.key">
              <div class="topic-head">
                <button
                  type="button"
                  :aria-expanded="selected === item.key"
                  :aria-controls="'semi-help-' + position(item.key)"
                  @click="select(item.key)"
                >
                  <ChevronDown aria-hidden="true" :size="16" />
                  <span>{{ item.title }}</span>
                </button>
                <RouterLink custom :to="href(item)" v-slot="{ href: link }">
                  <a
                    :href="link"
                    :aria-current="item.key === current ? 'page' : undefined"
                    @click.exact.prevent="openPage(item)"
                    >{{ item.page }} <ArrowUpRight aria-hidden="true" :size="14"
                  /></a>
                </RouterLink>
              </div>
              <div :id="'semi-help-' + position(item.key)" v-show="selected === item.key" class="topic-steps">
                <ol>
                  <li v-for="step in item.steps" :key="step">{{ step }}</li>
                </ol>
                <p>{{ item.check }}</p>
              </div>
            </article>
          </div>
        </div>
        <footer class="warehouse-guide-footer">办理权限以当前岗位为准。查产品、单号或批次，请回业务页面搜索。</footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
<style scoped>
.semi-guide {
  height: min(745px, 92dvh);
  overflow: hidden;
}
.guide-top {
  display: flex;
  align-items: center;
  gap: 14px;
  border-bottom: 1px solid var(--border);
  padding: 18px 20px;
}
.guide-top h2 {
  font-size: 19px;
  font-weight: 650;
}
.guide-top p,
.empty-help {
  font-size: 13px;
  color: var(--muted-foreground);
  margin-top: 4px;
}
.guide-top .warehouse-guide-close {
  margin-left: 0;
}
.guide-search {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  height: 38px;
  width: clamp(240px, 33vw, 310px);
  border: 1px solid var(--border);
  padding: 0 10px;
  border-radius: 7px;
  color: var(--muted-foreground);
}
.guide-search:focus-within {
  border-color: var(--primary);
  box-shadow: 0 0 0 2px var(--accent);
}
.guide-search input {
  width: 100%;
  min-width: 0;
  outline: none !important;
  color: var(--foreground);
  font-size: 14px;
}
.guide-reader {
  display: grid;
  grid-template-columns: 164px 1fr;
  min-height: 0;
}
.guide-reader nav,
.guide-topics {
  overflow: auto;
  overscroll-behavior: contain;
  min-width: 0;
}
.guide-reader nav {
  background: var(--muted);
  padding: 14px 10px;
  border-right: 1px solid var(--border);
}
.guide-reader nav button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  min-height: 40px;
  gap: 12px;
  width: 100%;
  font-size: 14px;
  margin-bottom: 3px;
  border-radius: 6px;
}
.guide-reader nav span {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.guide-reader nav button:hover {
  background: var(--background);
}
.guide-reader nav [aria-pressed='true'] {
  background: var(--primary);
  color: var(--primary-foreground);
  font-weight: 600;
}
.guide-reader nav [aria-pressed='true']:hover {
  background: var(--primary);
}
.guide-topics {
  padding-inline: 20px;
}
.guide-topics article {
  border-bottom: 1px solid var(--border);
}
.topic-head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 14px;
  align-items: center;
}
.topic-head button,
.topic-head a {
  display: flex;
  align-items: center;
  text-align: left;
  gap: 6px;
  padding: 13px 2px;
  line-height: 1.6;
}
.topic-head button {
  font-size: 15px;
  font-weight: 550;
}
.topic-head svg {
  flex: none;
}
.topic-head button:hover,
.topic-head button[aria-expanded='true'],
.topic-head a,
.empty-help button {
  color: var(--primary);
}
.topic-head button[aria-expanded='false'] svg {
  transform: rotate(-90deg);
}
.topic-head a,
.empty-help button {
  font-size: 13px;
  gap: 2px;
  min-height: 38px;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.topic-steps {
  font-size: 14px;
  line-height: 1.75;
  margin: 0 14px 16px 24px;
}
.topic-steps ol {
  list-style: decimal;
  padding-left: 1.5em;
}
.topic-steps li::marker {
  color: var(--primary);
  font-variant-numeric: tabular-nums;
}
.topic-steps li + li {
  margin-top: 7px;
}
.topic-steps p {
  padding: 8px 12px;
  margin-top: 12px;
  border-left: 3px solid var(--primary);
  background: var(--accent);
  color: var(--foreground);
}
@media (max-width: 720px) {
  .guide-top {
    display: grid;
    grid-template-columns: 1fr auto;
    padding: 12px;
    gap: 7px;
  }
  .guide-search {
    width: 100%;
    grid-row: 2;
    grid-column: 1/-1;
  }
  .guide-reader {
    grid-template-columns: 1fr;
    grid-template-rows: auto minmax(0, 1fr);
  }
  .guide-reader nav {
    display: flex;
    gap: 4px;
    padding: 5px 8px;
    border: 0;
    border-bottom: 1px solid var(--border);
  }
  .guide-reader nav button {
    padding: 0 9px;
    min-height: 34px;
    gap: 5px;
    white-space: nowrap;
    margin: 0;
  }
  .guide-topics {
    padding: 0 12px;
  }
  .topic-head {
    gap: 8px;
  }
  .topic-head button {
    font-size: 14px;
  }
  .topic-head a {
    font-size: 13px;
    max-width: 7em;
  }
  .topic-steps {
    margin: 0 0 14px 5px;
  }
  .warehouse-guide-footer {
    padding: 9px 12px;
  }
}
</style>
