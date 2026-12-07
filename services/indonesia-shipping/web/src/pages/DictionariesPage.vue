<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { BookOpen, Save, RefreshCw, Search, Plus } from '@lucide/vue'
import { api, type Dictionaries, type HsDict, type TranslationDict } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { useNavigationDraft } from '../auth/navigationState'
import { sortedTranslations } from '../utils/translationSort'
import { askConfirm } from '../components/ui/confirm'
import { toast } from '../components/ui/toast'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoButton from '../components/ui/IndoButton.vue'
import IndoBadge from '../components/ui/IndoBadge.vue'
import IndoDirectoryTable from '../components/ui/IndoDirectoryTable.vue'
import IndoTabs from '../components/ui/IndoTabs.vue'
const auth = useAuth(),
  editable = computed(() => auth.canEdit('products') && !busy.value && !error.value)
const hs = ref<HsDict[]>([]),
  translations = ref<TranslationDict[]>([]),
  dirty = ref(false),
  busy = ref(false),
  error = ref(''),
  loading = ref(false)
const tab = ref('hs'),
  hsSearch = ref(''),
  trSearch = ref(''),
  tabs = [
    { value: 'hs', label: 'HS 编码字典' },
    { value: 'translation', label: '中英翻译字典' },
  ]
const hsRows = computed(() =>
  hs.value
    .map((q, _i) => ({ q, _i }))
    .filter(({ q }) => [q.keyword, q.hsCN, q.hsID].join('').toLowerCase().includes(hsSearch.value.toLowerCase())),
)
const trRows = computed(() => sortedTranslations(translations.value, trSearch.value))
useNavigationDraft(dirty, busy)
async function load() {
  if (busy.value) return
  if (dirty.value && !(await askConfirm({ title: '重新加载字典', description: '放弃尚未保存的字典修改？' })))
    return
  busy.value = true
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get<Dictionaries>('/dictionaries')
    hs.value = data.hs || []
    translations.value = data.translations || []
    dirty.value = false
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
    loading.value = false
  }
}
onMounted(load)
async function save() {
  if (!dirty.value || !editable.value) return
  busy.value = true
  try {
    const { data } = await api.put('/dictionaries', { hs: hs.value, translations: translations.value })
    dirty.value = false
    toast.success('已保存字典，同步走货物料 ' + (data?.hs_synced ?? 0) + ' 条')
  } catch {
  } finally {
    busy.value = false
  }
}
async function sync() {
  if (dirty.value || !editable.value) return
  busy.value = true
  try {
    const { data } = await api.post('/dictionaries/hs/sync')
    toast.success('已同步 ' + (data?.updated ?? 0) + ' 条物料，重新打开走货资料可查看 HS CODE')
  } catch {
  } finally {
    busy.value = false
  }
}
function add() {
  if (!editable.value) return
  if (tab.value === 'hs') {
    hs.value.unshift({ keyword: '', hsCN: '', hsID: '' })
    hsSearch.value = ''
  } else {
    translations.value.unshift({ keyword: '', english: '', active: true, source: 'dictionary' })
    trSearch.value = ''
  }
  dirty.value = true
}
async function remove(i: number) {
  if (
    !editable.value ||
    !(await askConfirm({ title: '删除字典条目', description: '保存全部后生效。', confirmLabel: '删除' }))
  )
    return
  if (tab.value === 'hs') hs.value.splice(i, 1)
  else translations.value.splice(i, 1)
  dirty.value = true
}
const hsFields = [
  ['keyword', '关键字（包含匹配）'],
  ['hsCN', '中国 HS CODE'],
  ['hsID', '印尼 HS CODE'],
] as const
function toggleTranslation(row: TranslationDict, event: Event) {
  row.active = (event.target as HTMLInputElement).checked
  dirty.value = true
}
</script>
<template>
  <section class="directory-page" aria-label="HS/翻译字典">
    <IndoPageHeader :icon="BookOpen" title="HS/翻译字典" subtitle="维护物料归类编码与中英文名称。">
      <template #summary>
        <IndoBadge>HS {{ hs.length }}</IndoBadge>
        <IndoBadge tone="blue">翻译 {{ translations.length }}</IndoBadge>
      </template>
      <template #actions>
        <IndoButton variant="outline" :disabled="busy" @click="load">
          <RefreshCw :size="15" />
          重新加载
        </IndoButton>
        <IndoButton :disabled="!editable || !dirty" @click="save">
          <Save :size="15" />
          保存全部
        </IndoButton>
      </template>
    </IndoPageHeader>
    <div v-if="dirty" class="notice-amber" role="status">字典有未保存的修改</div>
    <IndoTabs v-model="tab" :tabs="tabs" label="字典类别">
      <template #hs>
        <div class="filter-line">
          <label class="search-field">
            <Search :size="16" />
            <input
              id="dictionary-hs-search"
              name="dictionary-hs-search"
              v-model="hsSearch"
              type="search"
              placeholder="搜索关键字 / HS 编码"
            />
          </label>
          <IndoButton variant="soft" :disabled="!editable" @click="add">
            <Plus :size="14" />
            新增 HS 编码
          </IndoButton>
          <IndoButton variant="outline" :disabled="!editable || dirty || !!error" @click="sync">
            同步到物料/走货
          </IndoButton>
        </div>
        <IndoDirectoryTable
          class="sheet-table"
          :rows="hsRows"
          :row-key="(r) => r._i"
          :loading="loading"
          :error="error"
          label="HS 编码字典"
          @retry="load"
        >
          <template #head>
            <tr>
              <th>#</th>
              <th v-for="[k, l] in hsFields" :key="k">{{ l }}</th>
              <th>操作</th>
            </tr>
          </template>
          <template #default="{ row, index }">
            <tr>
              <td>{{ index + 1 }}</td>
              <td v-for="[k, l] in hsFields" :key="k">
                <input
                  :name="'hs-' + k"
                  v-model="row.q[k]"
                  :aria-label="l"
                  :disabled="!editable"
                  @input="dirty = true"
                />
              </td>
              <td><button class="data-link danger" :disabled="!editable" @click="remove(row._i)">删除</button></td>
            </tr>
          </template>
        </IndoDirectoryTable>
      </template>
      <template #translation>
        <div class="filter-line">
          <label class="search-field">
            <Search :size="16" />
            <input
              id="dictionary-translation-search"
              name="dictionary-translation-search"
              v-model="trSearch"
              type="search"
              placeholder="搜索中文名 / 英文名"
            />
          </label>
          <IndoButton variant="soft" :disabled="!editable" @click="add">
            <Plus :size="14" />
            新增翻译
          </IndoButton>
          <span class="small-note">中文名按拼音排列，启用后精确匹配。</span>
        </div>
        <IndoDirectoryTable
          class="sheet-table"
          :rows="trRows"
          :row-key="(r) => r._i"
          :loading="loading"
          :error="error"
          label="中英翻译字典"
          @retry="load"
        >
          <template #head>
            <tr>
              <th>#</th>
              <th>物料中文名</th>
              <th>英文名</th>
              <th>来源</th>
              <th>启用</th>
              <th>操作</th>
            </tr>
          </template>
          <template #default="{ row, index }">
            <tr>
              <td>{{ index + 1 }}</td>
              <td>
                <input
                  name="translation-keyword"
                  v-model="row.q.keyword"
                  aria-label="物料中文名"
                  :disabled="!editable"
                  @input="dirty = true"
                />
              </td>
              <td>
                <input
                  name="translation-english"
                  v-model="row.q.english"
                  aria-label="英文名"
                  :disabled="!editable"
                  @input="dirty = true"
                />
              </td>
              <td>
                {{
                  row.q.source === 'material-save'
                    ? '物料保存学习'
                    : row.q.source === 'existing-material'
                      ? '已有物料'
                      : '字典维护'
                }}
              </td>
              <td>
                <input
                  name="translation-active"
                  type="checkbox"
                  aria-label="翻译启用"
                  :checked="row.q.active !== false"
                  :disabled="!editable"
                  @change="toggleTranslation(row.q, $event)"
                />
              </td>
              <td><button class="data-link danger" :disabled="!editable" @click="remove(row._i)">删除</button></td>
            </tr>
          </template>
        </IndoDirectoryTable>
      </template>
    </IndoTabs>
  </section>
</template>
