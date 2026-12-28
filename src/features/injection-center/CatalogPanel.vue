<script setup lang="ts">
import { ref, computed, shallowRef, watch } from 'vue'
import { Plus, Search, ArrowLeft, ChevronLeft, ChevronRight, Check } from '@lucide/vue'
import { http, getApiErrorMessage } from '@/lib/http'
import { api, format, revision, type Action, type Board } from './model'
import DataWorkbook from './DataWorkbook.vue'
import { productionHistory, standardCheck } from './productionChecks'
type Values = Record<string, string | number | null>
type Item = {
  values: Values
  errors?: Record<string, string>
  affected?: number
  hints?: Record<string, string>
}
type Result = {
  items: Item[]
  total: number
  version: number
  catalogVersion: number
  pending: number
  fields: Record<string, string>
  required: string[]
}
const p = defineProps<{
  board: Board
  action: Action
  busy: boolean
  pending?: boolean
  bill?: string
  query?: string
}>()
const emit = defineEmits<{ refresh: [message: string] }>()
const mode = ref(p.pending ? 'pending' : 'library'),
  q = ref(p.query || ''),
  offset = ref(0)
const localOnly = ref(!!p.bill)
const result = shallowRef<Result>()
const waiting = ref(false),
  preview = ref(false),
  error = ref(''),
  notice = ref('')
const editing = ref(false),
  initial = ref<Item>(),
  draft = ref<Values>({}),
  lockedVersion = ref(revision(p.board))
const fields = computed(() => result.value?.fields || {})
const required = computed(() => result.value?.required || [])
const extras = computed(() => Object.keys(fields.value).filter((k) => !required.value.includes(k)))
const missing = computed(() =>
  required.value.filter(
    (k) =>
      !String(draft.value[k] ?? '').trim() ||
      (initial.value?.errors?.[k] && initial.value?.values[k] === draft.value[k]),
  ),
)
const ids = computed(() =>
  localOnly.value && p.bill
    ? p.board.rows.filter((r) => r.bill === p.bill).map((r) => r.id)
    : undefined,
)
const stale = computed(
  () =>
    editing.value &&
    (lockedVersion.value.version !== p.board.version ||
      lockedVersion.value.catalogVersion !== (p.board.catalogVersion ?? 0)),
)
const current = computed(
  () =>
    !!result.value &&
    result.value.version === p.board.version &&
    result.value.catalogVersion === (p.board.catalogVersion ?? 0),
)
const pending = computed(() => mode.value === 'pending')
const localHistory = computed(() => productionHistory(p.board))
const standardNote = computed(() =>
  standardCheck(
    String(draft.value.mold || '').trim(),
    pending.value ? undefined : initial.value?.values.target,
    draft.value.target,
    localHistory.value,
  ),
)
const columns = ['rating', 'coreRequirement', 'arm', 'target', 'weight']
const placeholders: Record<string, string> = {
  mold: '如 MX-001',
  rating: '如 14A',
  target: '白夜两班合计',
  weight: '克',
  water: '如 10%',
  limits: '设备、工艺及生产说明',
}
function describe(key: string) {
  if (initial.value?.errors?.[key] && draft.value[key] === initial.value.values[key])
    return initial.value.errors[key]
  return missing.value.includes(key) ? '待填写' : ''
}
function edit(item?: Item) {
  if (!current.value || waiting.value || p.busy) return
  initial.value = item
  draft.value = { ...item?.values }
  if (typeof draft.value.water === 'number')
    draft.value.water = Number((draft.value.water * 100).toFixed(6)) + '%'
  lockedVersion.value = revision(p.board)
  editing.value = true
  error.value = ''
  notice.value = ''
}
function exit() {
  editing.value = false
  error.value = ''
}
function saved(message: string) {
  result.value = undefined
  waiting.value = true
  notice.value = message
  emit('refresh', message)
}
function select(value: string) {
  mode.value = value
  q.value = ''
  offset.value = 0
}
async function save() {
  if (!current.value || p.busy || stale.value || missing.value.length) return
  const { mold, ...values } = draft.value
  const payload = { mold, values, create: !initial.value || pending.value }
  if (await p.action('master', payload)) {
    notice.value = String(mold) + ' 已保存，关联任务已更新'
    exit()
  }
}
watch([q, mode, localOnly], () => (offset.value = 0))
watch(
  [q, mode, offset, localOnly, () => p.board.version, () => p.board.catalogVersion],
  (_, __, cleanup) => {
    const abort = new AbortController()
    waiting.value = true
    error.value = ''
    const timer = window.setTimeout(
      async () => {
        try {
          const { data } = await http.get<Result>(api(p.board.factory) + '/catalog', {
            params: {
              mode: mode.value,
              q: q.value.trim(),
              offset: offset.value,
              bill: localOnly.value ? p.bill : undefined,
            },
            signal: abort.signal,
          })
          if (abort.signal.aborted) return
          result.value = data
          if (offset.value >= data.total && offset.value)
            offset.value = Math.max(0, offset.value - 100)
        } catch (e) {
          if (!abort.signal.aborted) error.value = getApiErrorMessage(e)
        } finally {
          if (!abort.signal.aborted) waiting.value = false
        }
      },
      q.value ? 150 : 0,
    )
    cleanup(() => {
      clearTimeout(timer)
      abort.abort()
    })
  },
  { immediate: true },
)
</script>
<template>
  <div class="ic-catalog">
    <div v-if="error" class="ic-alert danger" role="alert">{{ error }}</div>
    <div v-else-if="result && !current && !waiting && !editing" class="ic-alert">
      工模库或排期已更新。<button @click="emit('refresh', '已刷新资料')">刷新核对</button>
    </div>
    <template v-if="!editing">
      <div class="ic-cat-head">
        <div v-if="!preview" class="ic-inline">
          <div class="ic-switch">
            <button :class="{ on: !pending }" @click="select('library')">四厂工模库</button>
            <button :class="{ on: pending }" @click="select('pending')">
              待补工模 {{ result?.pending || 0 }}
            </button>
          </div>
          <button v-if="pending && bill" class="ic-btn plain" @click="localOnly = !localOnly">
            {{ localOnly ? '仅 ' + bill + ' ×' : '只看 ' + bill }}
          </button>
        </div>
        <div class="ic-spacer" v-if="!preview" />
        <DataWorkbook
          :class="{ expanded: preview }"
          type="catalog"
          :board="board"
          :pending="result?.pending"
          :ids="ids"
          @preview="preview = $event"
          @saved="saved"
        />
        <button v-if="!preview" class="ic-btn primary" :disabled="!current || busy" @click="edit()">
          <Plus />新增工模
        </button>
      </div>
      <template v-if="!preview">
        <div class="ic-cat-search">
          <label class="ic-search"
            ><Search /><input v-model="q" placeholder="搜索工模编号、名称" aria-label="搜索工模库"
          /></label>
          <small v-if="pending">相同模号只补一次，黄色处需核对。可直接补齐或用表格批量填写。</small>
          <small v-else>华兴、华登、华康 A、华康 B 共用。用料跟随订单。</small>
          <div class="ic-spacer" />
          <span v-if="waiting">读取中…</span>
          <small v-else>共 {{ format(result?.total || 0) }} 个</small>
          <button class="ic-icon" aria-label="上一页" :disabled="!offset" @click="offset -= 100">
            <ChevronLeft />
          </button>
          <button
            class="ic-icon"
            aria-label="下一页"
            :disabled="offset + 100 >= (result?.total || 0)"
            @click="offset += 100"
          >
            <ChevronRight />
          </button>
        </div>
        <p v-if="notice" class="ic-good" role="status">{{ notice }}</p>
        <div v-if="current && !waiting && result?.items.length" class="ic-table-scroll">
          <table class="ic-list ic-cat-table">
            <thead>
              <tr>
                <th>工模编号 / 名称</th>
                <th v-if="pending">关联任务</th>
                <th v-for="k in columns" :key="k">{{ fields[k] }}</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in result.items"
                :key="String(item.values.mold)"
                @dblclick="edit(item)"
              >
                <td>
                  <b>{{ item.values.mold }}</b
                  ><small :class="{ 'ic-fill': item.errors?.name }">{{
                    item.values.name || '名称待填'
                  }}</small>
                </td>
                <td v-if="pending">{{ item.affected }} 条</td>
                <td
                  v-for="k in columns"
                  :key="k"
                  :class="{ 'ic-fill': item.errors?.[k] }"
                  :title="item.hints?.[k] || item.errors?.[k]"
                >
                  {{
                    item.errors?.[k]
                      ? item.values[k]
                        ? '请核对'
                        : '待填写'
                      : format(item.values[k])
                  }}
                </td>
                <td>
                  <button
                    class="ic-btn"
                    :disabled="!current || busy || waiting"
                    @click="edit(item)"
                  >
                    {{ pending ? '补齐资料' : '编辑' }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else-if="!waiting" class="ic-empty">
          {{
            q
              ? '没有匹配的工模'
              : pending
                ? '当前范围的工模资料已齐备'
                : '还没有建档的工模，可手动新增或下载模板批量填写。'
          }}
        </div>
      </template>
    </template>
    <form v-else class="ic-cat-edit" @submit.prevent="save">
      <div class="ic-inline">
        <button type="button" class="ic-btn plain" @click="exit"><ArrowLeft />返回</button>
        <h3>{{ initial ? (pending ? '补齐工模资料' : '编辑工模') : '新增工模' }}</h3>
        <small v-if="initial?.affected">关联 {{ initial.affected }} 条任务，保存后自动匹配</small>
      </div>
      <div v-if="stale" class="ic-alert">
        排期或工模资料已更新。输入已保留，请核对最新资料后再保存。
      </div>
      <div class="ic-cat-fields">
        <div v-for="k in required" :key="k" class="ic-cat-field" :class="{ missing: describe(k) }">
          <label :for="'standard-' + k"
            >{{ fields[k] }}<span v-if="describe(k)">{{ describe(k) }}</span></label
          >
          <div
            v-if="k === 'coreRequirement' || k === 'arm'"
            class="ic-switch"
            role="group"
            :aria-label="fields[k]"
          >
            <button
              type="button"
              v-for="v in k === 'arm' ? ['无需', '单臂', '双臂'] : ['需要抽芯', '无需抽芯']"
              :key="v"
              :aria-pressed="draft[k] === v"
              :class="{ on: draft[k] === v }"
              @click="draft[k] = v"
            >
              {{ v }}
            </button>
          </div>
          <input
            v-else
            :id="'standard-' + k"
            v-model="draft[k]"
            :disabled="k === 'mold' && !!initial"
            :placeholder="placeholders[k]"
            :inputmode="['target', 'weight'].includes(k) ? 'decimal' : 'text'"
            required
          />
          <small v-if="k === 'target' && standardNote" class="ic-check-note" role="status">{{
            standardNote.reason
          }}</small>
          <small v-if="initial?.hints?.[k]" class="warn">{{ initial.hints[k] }}</small>
        </div>
      </div>
      <details :open="extras.some((k) => !!initial?.errors?.[k] || !!initial?.hints?.[k])">
        <summary>
          毛重、单件重量、水口比例、夹具和工艺要求
          <small v-if="draft.water">　水口 {{ draft.water }}</small>
        </summary>
        <div class="ic-cat-fields">
          <div v-for="k in extras" :key="k" class="ic-cat-field" :class="{ missing: describe(k) }">
            <label :for="'standard-' + k"
              >{{ fields[k] }}<span v-if="describe(k)">{{ describe(k) }}</span></label
            >
            <input :id="'standard-' + k" v-model="draft[k]" :placeholder="placeholders[k]" />
            <small v-if="initial?.hints?.[k]" class="warn">{{ initial.hints[k] }}</small>
          </div>
        </div>
      </details>
      <div class="ic-inline ic-cat-save">
        <small>保存后四厂共用，已发布任务重新检查机台适配。</small>
        <div class="ic-spacer" />
        <button type="button" class="ic-btn" @click="exit">取消</button>
        <button
          class="ic-btn primary"
          type="submit"
          :disabled="busy || stale || !current || !!missing.length"
        >
          <Check />{{ missing.length ? '还需填写 ' + missing.length + ' 项' : '保存工模' }}
        </button>
      </div>
    </form>
  </div>
</template>
