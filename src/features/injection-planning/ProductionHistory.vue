<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue'
import { Clock3, Search, Activity, ListOrdered, FileClock } from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import { failure, shown, stateName } from './dailyTypes'
const props = defineProps<{ api: PlanningApi; actions: string[] }>()
interface Item {
  id: string
  kind: string
  at: string
  reason: string
  demand: string | null
  amount: string | null
  event_revision?: number | null
}
type ShiftStat = {
  shift: string
  below_target: number
  pending: number
  reported_machines: number
  reasons: Record<string, number>
}
const shifts = ref<ShiftStat[]>([])
const q = ref(''),
  search = ref(''),
  offset = ref(0),
  day = ref(''),
  retry = ref(0),
  rows = ref<Item[]>([]),
  stats = ref<Record<string, number | null>>({}),
  error = ref(''),
  loading = ref(false)
let serial = 0
watch(
  [search, offset, day, retry],
  async () => {
    const n = ++serial
    loading.value = true
    error.value = ''
    try {
      const r = await props.api.get<{
        data: Item[]
        stats: Record<string, number | null>
        shifts: ShiftStat[]
        business_date: string
      }>('/history', {
        q: search.value,
        offset: offset.value,
        ...(day.value ? { business_date: day.value } : {}),
      })
      if (n !== serial) return
      rows.value = r.data
      stats.value = r.stats
      shifts.value = r.shifts
      if (!day.value) day.value = r.business_date
    } catch (e) {
      if (n === serial) {
        error.value = failure(e)
        rows.value = []
        stats.value = {}
        shifts.value = []
        batches.value = []
        sourceRows.value = []
      }
    } finally {
      if (n === serial) loading.value = false
    }
  },
  { immediate: true },
)
const old = ref(false),
  batches = ref<{ id: string; updated_at: string }[]>([]),
  batch = ref(''),
  sourceRows = ref<{ id: string; sheet: string; row_no: number; category: string }[]>([]),
  oldOffset = ref(0),
  originalSearch = ref('')
let originalGeneration = 0
function toggleOriginal() {
  old.value = !old.value
  if (old.value) void records(0)
}
function searchHistory() {
  search.value = q.value
  offset.value = 0
  retry.value++
}
async function records(start = 0) {
  const n = ++originalGeneration
  try {
    if (!batches.value.length) {
      const r = await props.api.get<{ data: typeof batches.value }>('/history/sources')
      if (n !== originalGeneration) return
      batches.value = r.data
      batch.value = r.data[0]?.id ?? ''
    }
    if (!batch.value) {
      sourceRows.value = []
      return
    }
    const r = await props.api.get<{ data: typeof sourceRows.value }>('/imports/' + batch.value + '/rows', {
      q: originalSearch.value,
      offset: start,
      limit: 40,
    })
    if (n === originalGeneration) {
      sourceRows.value = r.data
      oldOffset.value = start
      error.value = ''
    }
  } catch (e) {
    if (n === originalGeneration) {
      sourceRows.value = []
      error.value = failure(e)
    }
  }
}
onBeforeUnmount(() => {
  serial++
  originalGeneration++
})
</script>
<template>
  <section class="station-page role-desk history-desk">
    <header class="role-heading">
      <Clock3 />
      <h2>生产历史</h2>
      <button v-if="actions.includes('import_preview')" @click="toggleOriginal">
        {{ old ? '返回生产记录' : 'Excel 历史参考' }}
      </button>
    </header>
    <div v-if="old" class="desk-pane original-register">
      <h3 class="pane-title"><FileClock :size="17" />Excel 历史原件索引</h3>
      <label
        >历史参考批次<select v-model="batch" @change="records(0)">
          <option v-for="b in batches" :key="b.id" :value="b.id">
            {{ shown(b.updated_at, 'at') }} · {{ b.id.slice(0, 8) }}
          </option>
        </select></label
      >
      <form @submit.prevent="records(0)">
        <input v-model="originalSearch" placeholder="需求编号或原行号" aria-label="查历史原件" /><button>
          查询
        </button>
      </form>
      <p v-if="!sourceRows.length">尚无符合条件的历史来源记录。</p>
      <p v-for="r in sourceRows" :key="r.id">{{ r.sheet }} · 第 {{ r.row_no }} 行 · 原件参考</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <div>
        <button :disabled="!oldOffset" @click="records(Math.max(0, oldOffset - 40))">上一页</button
        ><button :disabled="sourceRows.length < 40" @click="records(oldOffset + 40)">下一页</button>
      </div>
    </div>
    <template v-else
      ><div class="work-tools">
        <form @submit.prevent="searchHistory">
          <Search /><input v-model.trim="q" aria-label="历史需求编号" placeholder="查找需求编号" /><button>
            查找
          </button>
        </form>
        <label>统计业务日 <input v-model="day" type="date" /></label>
      </div>
      <div class="history-layout">
        <aside class="desk-pane history-stats">
          <h3 class="pane-title"><Activity :size="17" />班次与设备</h3>
          <dl class="history-meters">
            <div
              v-for="(label, key) in {
                setup: '换模',
                color_change: '转色',
                changed_machines: '切换去重',
                downtime: '停机',
              }"
              :key="key"
            >
              <dt>{{ label }}</dt>
              <dd>{{ shown(stats[key]) }} <small>台</small></dd>
            </div>
          </dl>
          <div v-for="s in shifts" :key="s.shift" class="shift-summary">
            <h4>{{ s.shift }}</h4>
            <dl>
              <div>
                <dt>已报</dt>
                <dd>{{ s.reported_machines }} 台</dd>
              </div>
              <div>
                <dt>未达标</dt>
                <dd>{{ s.below_target }} 台</dd>
              </div>
              <div>
                <dt>待核</dt>
                <dd>{{ s.pending }} 台</dd>
              </div>
            </dl>
            <p v-for="(n, k) in s.reasons" :key="k">{{ k }} · {{ n }} 台</p>
          </div>
        </aside>
        <section class="desk-pane history-register">
          <h3 class="pane-title"><ListOrdered :size="17" />生产事件与修订</h3>
          <p v-if="loading" class="p2-notice" role="status">正在读取历史…</p>
          <p v-if="error" role="alert" class="p2-error">{{ error }} <button @click="retry++">重试</button></p>
          <p v-if="!loading && !error && !rows.length" class="p2-empty">当前查询没有历史记录。</p>
          <ol class="event-feed">
            <li v-for="r in rows" :key="r.kind + r.id">
              <time
                >{{ shown(r.at, 'at')
                }}<small v-if="r.event_revision != null" class="event-revision"
                  >修订 {{ r.event_revision }}</small
                ></time
              ><b>{{ stateName[r.kind] || { report: '班次报工', correction: '报工更正' }[r.kind] || r.kind }}</b
              ><span
                >{{ r.demand || '全厂计划' }} <strong v-if="r.amount !== null">{{ r.amount }} 啤</strong></span
              >
              <p>{{ r.reason }}</p>
            </li>
          </ol>
          <footer class="day-footer">
            <span>每页 50 项</span
            ><button :disabled="!offset" @click="offset = Math.max(0, offset - 50)">上一页</button
            ><button :disabled="rows.length < 50" @click="offset += 50">下一页</button>
          </footer>
        </section>
      </div></template
    >
  </section>
</template>
<style scoped>
.event-feed li {
  display: grid;
  grid-template-columns: 144px 95px minmax(100px, 1fr) minmax(120px, 2fr);
  align-items: start;
  gap: 10px;
  padding: 8px 15px;
  border-bottom: 1px solid var(--border);
  font-size: 13px;
}
.event-revision {
  display: block;
}
.event-feed time {
  color: var(--muted-foreground);
  font-variant-numeric: tabular-nums;
}
.event-feed p {
  overflow-wrap: anywhere;
}
@media (max-width: 640px) {
  .event-feed li {
    grid-template-columns: 1fr 1fr;
  }
}
</style>
