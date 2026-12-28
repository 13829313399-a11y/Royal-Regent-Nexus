<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import {
  BookOpen,
  Plus,
  ChartColumn,
  Layers,
  Folder,
  FolderOpen,
  ArrowUpRight,
  Check,
  ChevronLeft,
  ChevronRight,
  RotateCcw,
  FileText,
  X,
} from '@lucide/vue'
import {
  reasonApi,
  type Catalog,
  type Category,
  type Reason,
  type Use,
  type ReasonEdit,
  type SaveReason,
} from '@/api/fabricReasons'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { purchaseSearchKey } from './purchaseSearch'
import { warehouseRequestId } from './requestIdentity'

const auth = useAuthStore()
const q = inject(purchaseSearchKey, undefined)?.search ?? ref('')
const data = ref<Catalog>()
const month = ref(''),
  loading = ref(false),
  failure = ref(''),
  saving = ref(false)
const manage = computed(() => data.value?.can_manage)
const stats = computed(() => data.value?.can_track)
const cats = computed(() => data.value?.categories ?? [])
const cat = (id: number) => cats.value.find((c) => c.id === id)!
const pageMap = computed(() => data.value?.pages ?? {})
const use = computed(() => {
  const groups: Record<string, string[]> = {}
  for (const [group, label] of Object.values(pageMap.value)) (groups[group] ??= []).push(label)
  return groups
})
const pagesFor = (biz: string[]) => biz.flatMap((b) => use.value[b] ?? [])
function display(r: Reason) {
  const pairs = r.pages.map((k) => pageMap.value[k]!)
  return { ...r, c: r.category_id, biz: [...new Set(pairs.map((v) => v[0]))], pages: pairs.map((v) => v[1]) }
}
const records = computed(() => data.value?.reasons.map(display).sort((a, b) => a.sort - b.sort || b.id - a.id) ?? [])
const usageLines = computed(() => data.value?.usage ?? [])
const active = ref(-1),
  scene = ref(''),
  origin = ref(''),
  flag = ref(''),
  index = ref(0)
const panel = ref(''),
  error = ref(''),
  hint = ref(''),
  added = ref(''),
  catName = ref(''),
  catEdit = ref(-1)
const detail = ref<Use>(),
  showStats = ref(false)
const usage = ref<{ title: string; lines: Use[] }>({ title: '', lines: [] })
const blank = () => ({
  id: 0,
  name: '',
  c: '' as number | '',
  biz: [] as string[],
  pages: [] as string[],
  sort: 1,
  origin: '本厂自建',
  on: true,
})
const f = ref(blank())
const byReason = computed(() => {
  const rows = new Map<number, Use[]>()
  for (const line of usageLines.value) {
    if (!rows.has(line.id)) rows.set(line.id, [])
    rows.get(line.id)!.push(line)
  }
  return rows
})
const used = (id: number) => byReason.value.get(id) ?? []
const count = (id: number) => records.value.filter((r) => id === -1 || r.c === id).length
const cols = computed(() =>
  records.value.filter(
    (r) =>
      (active.value === -1 || active.value === r.c) &&
      (!scene.value || r.biz.includes(scene.value)) &&
      (!origin.value || r.origin === origin.value) &&
      (!flag.value || (r.on ? '启用' : '停用') === flag.value) &&
      [r.name, cat(r.c).name, ...r.biz, ...r.pages].join(' ').toLowerCase().includes(q.value.trim().toLowerCase()),
  ),
)
const n = 8,
  max = computed(() => Math.max(1, Math.ceil(cols.value.length / n)))
watch(
  [active, scene, flag, origin, q],
  () => {
    index.value = 0
  },
  { flush: 'sync' },
)
const sliced = computed(() => cols.value.slice(index.value * n, (index.value + 1) * n))
function reset() {
  active.value = -1
  scene.value = origin.value = flag.value = q.value = ''
  index.value = 0
}
let ticket = 0,
  timer: ReturnType<typeof setTimeout>,
  baseline = ''
const dialog = ref<HTMLDialogElement>()
const pending = ref<SaveReason>()
const conflict = ref(false)
const locked = computed(() => saving.value || !!pending.value || conflict.value)
function close() {
  dialog.value?.close()
  conflict.value = false
  panel.value = ''
  detail.value = undefined
  error.value = added.value = catName.value = ''
  catEdit.value = -1
  pending.value = undefined
}
watch(
  panel,
  (value) => {
    if (!value || !dialog.value) return
    if (!dialog.value.open) dialog.value.showModal()
    dialog.value.querySelector<HTMLElement>('input:enabled,select:enabled,button.link')?.focus()
  },
  { flush: 'post' },
)
function leave() {
  if (saving.value) return false
  if (pending.value) return window.confirm('保存结果尚未确认，离开后请先刷新核对。')
  if (catName.value || (panel.value.endsWith('原因') && baseline !== JSON.stringify(f.value)))
    return window.confirm('有未保存的修改，确定放弃？')
  return true
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
function dismiss() {
  if (leave()) close()
}
onBeforeUnmount(() => {
  ticket++
  clearTimeout(timer)
  close()
})
function toast(t: string) {
  hint.value = t
  clearTimeout(timer)
  timer = setTimeout(() => {
    hint.value = ''
  }, 2600)
}

async function load(period?: string) {
  const t = ++ticket
  loading.value = true
  failure.value = ''
  try {
    const result = await reasonApi.list(period)
    if (t !== ticket) return
    data.value = result
    month.value = result.month
    index.value = Math.min(index.value, max.value - 1)
  } catch (e) {
    if (t === ticket) {
      data.value = undefined
      failure.value = getApiErrorMessage(e)
    }
  } finally {
    if (t === ticket) loading.value = false
  }
}
watch(
  [() => auth.currentUser?.id, () => auth.authorizationVersion],
  () => {
    close()
    reset()
    data.value = undefined
    saving.value = false
    hint.value = ''
    void load()
  },
  { immediate: true, flush: 'sync' },
)

function edit(row?: ReturnType<typeof display>) {
  close()
  f.value = row
    ? { ...row, biz: [...row.biz], pages: [...row.pages] }
    : {
        ...blank(),
        c: active.value >= 0 && cat(active.value).on ? active.value : '',
        biz: scene.value ? [scene.value] : [],
        pages: scene.value ? pagesFor([scene.value]) : [],
      }
  panel.value = row ? '编辑原因' : '新增原因'
  baseline = JSON.stringify(f.value)
}
function selectScene(b: string) {
  const r = f.value
  if (r.biz.includes(b)) {
    r.biz = r.biz.filter((x) => x !== b)
    r.pages = r.pages.filter((x) => !pagesFor([b]).includes(x))
  } else {
    r.biz.push(b)
    r.pages.push(...pagesFor([b]))
  }
}
async function submit(change: ReasonEdit, inForm = false) {
  if (saving.value || conflict.value || !manage.value || !data.value) return
  const t = ++ticket
  const command: SaveReason = pending.value ?? {
    ...change,
    factory_id: 'huakang-c',
    revision: data.value.revision,
    request_id: warehouseRequestId(),
  }
  saving.value = true
  error.value = ''
  try {
    const result = await reasonApi.save(command)
    if (ticket !== t) return
    pending.value = undefined
    const current = await reasonApi.list(month.value)
    if (ticket !== t) return
    data.value = current
    if (!current.can_manage) {
      close()
      return
    }
    if (inForm && current.revision !== result.revision) {
      conflict.value = true
      error.value = '分类已添加，但其他人同时修改了资料。请关闭后核对最新原因，再重新编辑。'
      return
    }
    if (command.pages) {
      close()
      reset()
      active.value = records.value.find((r) => r.id === result.saved_id)?.c ?? -1
      index.value = Math.max(0, Math.floor(cols.value.findIndex((x) => x.id === result.saved_id) / n))
      toast('已保存「' + command.name + '」')
    } else {
      if (inForm) {
        f.value.c = result.saved_id
        added.value = ''
      }
      catName.value = ''
      catEdit.value = -1
    }
  } catch (e) {
    if (ticket !== t) return
    const status = (e as { response?: { status?: number } }).response?.status
    if (!status || status >= 500 || status === 408) pending.value = command
    else pending.value = undefined
    if (status === 409) conflict.value = true
    if (status === 401 || status === 403) {
      close()
      data.value = undefined
      failure.value = getApiErrorMessage(e)
    } else error.value = getApiErrorMessage(e)
  } finally {
    if (ticket === t) saving.value = false
  }
}
function save() {
  const r = f.value
  if (
    added.value ||
    !r.name.trim() ||
    r.c === '' ||
    !r.biz.length ||
    r.biz.some((b) => !pagesFor([b]).some((a) => r.pages.includes(a)))
  ) {
    error.value = '请填写名称、选择分类，并为每项适用业务至少选一个页面。'
    return
  }
  const pages = Object.keys(pageMap.value).filter((k) => r.pages.includes(pageMap.value[k]![1]))
  void submit({ id: r.id || undefined, name: r.name.trim(), category_id: r.c, pages, sort: r.sort, on: r.on })
}
function editCategory(category?: Category) {
  added.value = ''
  error.value = ''
  catEdit.value = category?.id ?? -1
  catName.value = category?.name ?? ''
}
function addCat(inForm = false) {
  const id = catEdit.value
  void submit({ id: id < 0 ? undefined : id, name: catName.value.trim(), on: id < 0 || cat(id).on }, inForm)
}
function toggle(c: Category) {
  void submit({ id: c.id, name: c.name, on: !c.on })
}
const totals = computed(() => {
  const buckets = new Map<string, Use[]>()
  for (const item of usageLines.value) {
    const key = JSON.stringify([item.category_id, item.category])
    if (!buckets.has(key)) buckets.set(key, [])
    buckets.get(key)!.push(item)
  }
  return [...buckets.values()]
    .map((lines) => ({ category: lines[0]!.category, lines }))
    .sort((a, b) => b.lines.length - a.lines.length)
})
function track(title: string, lines: Use[], via = false) {
  showStats.value = via
  usage.value = { title, lines }
  panel.value = '使用明细'
  detail.value = undefined
}
function back() {
  if (detail.value) {
    detail.value = undefined
    return
  }
  if (panel.value === '使用明细' && showStats.value) {
    panel.value = '使用统计'
    return
  }
  dismiss()
}
</script>
<template>
  <section class="fc-settings">
    <header class="top">
      <div class="row">
        <span class="emblem"><BookOpen /></span>
        <h2>常用业务原因</h2>
        <span v-if="data" class="meta">{{ cats.length }} 个分类 · {{ records.length }} 条原因</span>
      </div>
      <div v-if="data && !loading" class="row btnrow">
        <input v-if="stats" v-model="month" type="month" aria-label="统计月份" @change="load(month || undefined)" /><button
          v-if="stats"
          @click="panel = '使用统计'"
        >
          <ChartColumn />使用统计</button
        ><button v-if="manage" class="manage" @click="panel = '管理分类'"><Layers />管理分类</button
        ><button v-if="manage" class="accent" @click="edit()"><Plus />新增原因</button>
      </div>
    </header>
    <p v-if="loading" class="empty" role="status">正在读取原因资料…</p>
    <p v-else-if="failure" class="empty err" role="alert">{{ failure }} <button @click="load()">重新读取</button></p>
    <div v-else-if="data" class="catalog">
      <aside>
        <h3>原因分类</h3>
        <button
          v-for="c in [{ id: -1, name: '全部原因', on: true }, ...cats]"
          :key="c.id"
          :aria-pressed="active === c.id"
          @click="active = c.id"
        >
          <component :is="c.id === -1 ? Layers : active === c.id ? FolderOpen : Folder" /><span
            >{{ c.name }}{{ c.on ? '' : ' · 停用' }}</span
          ><small>{{ count(c.id) }}</small>
        </button>
        <button v-if="manage" class="manageSide" @click="panel = '管理分类'"><Layers />管理分类</button>
      </aside>
      <div class="book">
        <div class="bar">
          <div class="row">
            <select v-model="scene" aria-label="适用业务">
              <option value="">全部业务</option>
              <option v-for="(_, b) in use" :key="b">{{ b }}</option>
            </select>
            <select v-model="origin" aria-label="原因来源">
              <option value="">全部来源</option>
              <option>系统预设</option>
              <option>本厂自建</option>
            </select>
            <select v-model="flag" aria-label="启用状态">
              <option value="">全部状态</option>
              <option>启用</option>
              <option>停用</option>
            </select>
            <button v-if="scene || flag || origin || q || active !== -1" class="link" @click="reset">
              <RotateCcw />清空筛选
            </button>
          </div>
          <div class="row">
            <small>共 {{ cols.length }} 条</small><button class="link" @click="load(month || undefined)">刷新</button>
          </div>
        </div>
        <div class="scroll">
          <table>
            <thead>
              <tr>
                <th>常用原因</th>
                <th>原因分类</th>
                <th>适用业务</th>
                <th>可用界面</th>
                <th>来源</th>
                <th>状态</th>
                <th v-if="stats" class="num">当月使用</th>
                <th v-if="manage">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in sliced" :key="r.id">
                <th scope="row">{{ r.name }}</th>
                <td>
                  <span class="chip" :class="'c' + (r.c % 6)">{{ cat(r.c).name }}</span>
                </td>
                <td>{{ r.biz.join('、') }}</td>
                <td class="muted">{{ r.pages.join('、') }}</td>
                <td>{{ r.origin }}</td>
                <td>
                  <i class="status" :class="r.on ? '启用' : '停用'">{{ r.on ? '启用' : '停用' }}</i>
                </td>
                <td v-if="stats" class="num">
                  <button
                    v-if="used(r.id).length"
                    class="link"
                    :aria-label="r.name + '使用明细'"
                    @click="track(r.name, used(r.id))"
                  >
                    {{ used(r.id).length }} 次<ArrowUpRight /></button
                  ><small v-else>0 次</small>
                </td>
                <td v-if="manage" class="edit-cell">
                  <button class="link" @click="edit(r)" :aria-label="'编辑' + r.name">编辑</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="!cols.length" class="empty">暂无匹配原因。<button class="link" @click="reset">清空筛选</button></p>
        <div class="pager">
          <small>第 {{ index + 1 }} / {{ max }} 页</small
          ><button class="icon" aria-label="上一页" :disabled="!index" @click="index--"><ChevronLeft /></button
          ><button class="icon" aria-label="下一页" :disabled="index + 1 >= max" @click="index++"><ChevronRight /></button>
        </div>
      </div>
    </div>
    <dialog
      v-if="panel"
      ref="dialog"
      :class="{ wide: panel === '使用明细' || panel === '使用统计' }"
      aria-labelledby="reasonTitle"
      @cancel.prevent="dismiss"
    >
      <div class="paper">
        <header>
          <h2 id="reasonTitle">{{ detail ? '原单摘要' : panel }}</h2>
          <button class="icon" aria-label="关闭" :disabled="saving" @click="dismiss"><X /></button>
        </header>
        <div class="body">
          <fieldset class="reason-body" :disabled="locked">
            <form v-if="panel.endsWith('原因')" id="reasonForm" @submit.prevent="save">
              <div class="pair">
                <label>常用原因<input required maxlength="24" v-model="f.name" placeholder="例如 包装破损" /></label>
                <label
                  >原因分类<select required v-model="f.c">
                    <option value="" disabled>选择分类</option>
                    <option v-for="c in cats" :key="c.id" :value="c.id" :disabled="!c.on">{{ c.name }}</option>
                  </select></label
                >
              </div>
              <div v-if="added" class="inline">
                <input
                  v-model="catName"
                  placeholder="输入新分类名称"
                  aria-label="新分类名称"
                  maxlength="14"
                  @keydown.enter.prevent="addCat(true)"
                /><button type="button" @click="addCat(true)">添加并选用</button
                ><button
                  type="button"
                  class="link"
                  @click="editCategory()"
                >
                  取消
                </button>
              </div>
              <div v-else class="between">
                <small>来源 · {{ f.origin }}</small
                ><button class="link" type="button" @click="added = 'new'"><Plus />新增分类</button>
              </div>
              <fieldset>
                <legend>适用业务 <small>可多选</small></legend>
                <div class="biz">
                  <button v-for="(_, b) in use" type="button" :aria-pressed="f.biz.includes(b)" @click="selectScene(b)">
                    {{ b }}<Check v-if="f.biz.includes(b)" />
                  </button>
                </div>
              </fieldset>
              <fieldset>
                <legend>可用界面</legend>
                <div class="options" v-if="f.biz.length">
                  <label v-for="page in pagesFor(f.biz)" :key="page"
                    ><input type="checkbox" v-model="f.pages" :value="page" />{{ page }}</label
                  >
                </div>
                <p class="note" v-else>选择适用业务后，在这里勾选显示该原因的页面。</p>
              </fieldset>
              <div class="pair">
                <label>显示顺序<input v-model.number="f.sort" type="number" min="1" max="9999" required /></label>
                <label
                  >状态<select v-model="f.on">
                    <option :value="true">启用</option>
                    <option :value="false">停用</option>
                  </select></label
                >
              </div>
              <small>序号小的排在前面。修改或停用只影响后续选择，历史单据保留当时的原因和分类。</small>
            </form>
            <template v-else-if="panel === '管理分类'">
              <form class="inline" id="catForm" @submit.prevent="addCat()">
                <input aria-label="分类名称" maxlength="14" required v-model="catName" placeholder="输入分类名称" /><button
                  class="accent"
                >
                  {{ catEdit < 0 ? '添加分类' : '保存名称' }}</button
                ><button
                  type="button"
                  v-if="catEdit >= 0"
                  class="link"
                  @click="editCategory()"
                >
                  取消
                </button>
              </form>
              <div v-for="c in cats" :key="c.id" class="listline">
                <span class="chip" :class="'c' + (c.id % 6)">{{ c.name }}</span
                ><small>{{ count(c.id) }} 条原因</small>
                <div class="row">
                  <button
                    class="link"
                    @click="editCategory(c)"
                  >
                    改名</button
                  ><button class="link" @click="toggle(c)">{{ c.on ? '停用' : '启用' }}</button>
                </div>
              </div>
              <small>分类下有启用的原因时，须先调整这些原因的分类或将它们停用。</small></template
            >
            <template v-else-if="panel === '使用统计'">
              <div class="between">
                <h3>{{ month }}</h3>
                <small>按业务日期及登记时分类汇总</small>
              </div>
              <p v-if="!totals.length" class="empty">该月暂无常用原因使用记录</p>
              <div class="listline stat" v-for="t in totals" :key="t.lines[0]!.doc">
                <strong>{{ t.category }}</strong>
                <div class="meter">
                  <span :style="{ width: (t.lines.length / totals[0]!.lines.length) * 100 + '%' }"></span>
                </div>
                <button class="link" @click="track(t.category, t.lines, true)">
                  {{ t.lines.length }} 次<ChevronRight />
                </button>
              </div>
              <p class="note">
                每条明细只计一个主因。原因首段与当前界面的常用原因完全一致时计入，补充说明用逗号隔开。只统计接入后的记录，冲销保留原记录。
              </p>
            </template>
            <template v-else-if="detail"
              ><div class="row">
                <FileText />
                <h3 class="doc-id">{{ detail.doc }}</h3>
                <span class="chip">原单记录</span>
              </div>
              <dl>
                <template
                  v-for="(v, k) in {
                    业务日期: detail.date,
                    经办人: detail.person,
                    业务: detail.biz,
                    使用界面: detail.page,
                    关联凭证: detail.reference || '—',
                    物料: detail.material || '—',
                    涉及数量: detail.amount ? detail.amount + ' ' + detail.unit : '—',
                    原文: detail.reason,
                    登记时分类: detail.category,
                    登记时原因: detail.name,
                  }"
                  :key="k"
                  ><dt>{{ k }}</dt>
                  <dd>{{ v }}</dd></template
                >
              </dl></template
            >
            <template v-else
              ><div class="between">
                <h3>{{ usage.title }} · {{ usage.lines.length }} 次</h3>
                <small>{{ month }}</small>
              </div>
              <div class="scroll">
                <table class="history">
                  <thead>
                    <tr>
                      <th>业务日期</th>
                      <th>原单号</th>
                      <th>登记时原因</th>
                      <th>使用界面</th>
                      <th>经办人</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="s in usage.lines" :key="s.doc">
                      <td>{{ s.date }}</td>
                      <td>
                        <button class="link" @click="detail = s">{{ s.doc }}<ArrowUpRight /></button>
                      </td>
                      <td>{{ s.name }}</td>
                      <td>{{ s.page }}</td>
                      <td>{{ s.person }}</td>
                    </tr>
                  </tbody>
                </table>
              </div></template
            >
          </fieldset>
          <p v-if="error" role="alert" class="err">{{ error }}</p>
          <p v-if="pending" class="note">保存结果待核实，请重试同一请求。</p>
        </div>
        <footer>
          <button :disabled="saving" @click="back">
            {{ detail || (panel === '使用明细' && showStats) ? '返回' : panel.endsWith('原因') ? '取消' : '关闭' }}</button
          ><button v-if="pending" class="accent" :disabled="saving" @click="submit(pending, !!added)">重试原提交</button>
          <button
            type="submit"
            v-else-if="panel.endsWith('原因')"
            :disabled="locked || !!added"
            class="accent"
            form="reasonForm"
          >
            保存原因
          </button>
        </footer>
      </div>
    </dialog>
    <div v-if="hint" role="status" class="toast"><Check />{{ hint }}</div>
  </section>
</template>
<style scoped src="./fabric-settings.css"></style>
