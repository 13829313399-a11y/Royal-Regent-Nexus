<script setup lang="ts">
import {
  Activity,
  ArrowRight,
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsUpDown,
  Clock3,
  Cpu,
  Factory,
  GitCompareArrows,
  History,
  Layers3,
  ListFilter,
  LockKeyhole,
  Play,
  RotateCcw,
  Search,
  ShieldCheck,
  Square,
  Workflow,
  Zap,
  Wrench,
  Plus,
  X,
  PanelLeftClose,
  PanelLeftOpen,
} from "@lucide/vue";
import type { PlanningApi } from "@/api/injectionPlanning";
import { factoryNames, isPlanningFactory } from "./navigation";
import OptimizationChart from "./OptimizationChart.vue";
import { modeNames, runState, strategyNames } from "./optimizerTypes";
import { hourMinute } from "./assistTypes";
import {
  useOptimizerWorkspace,
  type OptimizerEvents,
} from "./useOptimizerWorkspace";
import "./optimizer.css";
const props = defineProps<{ api: PlanningApi; actions: string[] }>();
const emit = defineEmits<OptimizerEvents>();
const icons = {
  incremental: Plus,
  urgent: Zap,
  breakdown: Wrench,
  global: Workflow,
};
const {
  scope,
  run,
  data,
  compare,
  strategy,
  writer,
  mode,
  descriptions,
  search,
  pool,
  page,
  picked,
  machines,
  urgent,
  whole,
  start,
  end,
  failed,
  faultStart,
  faultEnd,
  plan,
  reference,
  budget,
  seed,
  shadow,
  advanced,
  sourceBusy,
  sourceError,
  opError,
  notice,
  busy,
  collapsed,
  selectedRow,
  group,
  partial,
  subset,
  reason,
  priorityException,
  consent,
  detailPage,
  comparePage,
  history,
  historyOpen,
  draft,
  draftFocus,
  runId,
  receiptButton,scopeToggle,
  historyTrigger,
  option,
  displayedMetrics,
  epoch,
  lane,
  detail,
  active,
  issues,
  displayedCount,
  lockedInputs,
  basisText,
  selectedCount,
  bounds,
  rangePage,
  inspectBounds,
  changed,
  toggleOrder,
  pickMode,
  searchNow,
  openRun,
  launch,
  stop,
  showHistory,
  choose,
  changeSubset,
  flipPartial,
  turnPage,
  checkSelection,
  accept,
  leaveResult,
  repeat,
  replaySnapshot,
  toggleScope,
  closeHistory,
  retryReads,
  pointTime,
} = useOptimizerWorkspace(props, emit);
</script>

<template>
  <section class="opt-center" aria-label="智能排产中心">
    <header class="opt-command">
      <div class="opt-title">
        <span class="opt-symbol"><Workflow :size="24" /></span>
        <div>
          <h2>智能排产中心</h2>
          <span>{{ basisText }} <i /> 厂区修订 {{ epoch ?? "—" }}</span>
        </div>
      </div>
      <div class="opt-command-right">
        <span class="opt-author"
          ><ShieldCheck :size="15" />{{
            writer ? "排期员工作区" : "只读工作区"
          }}</span
        ><button
          ref="historyTrigger"
          v-if="writer"
          :disabled="busy === 'accept'"
          type="button"
          @keydown.esc.prevent="closeHistory"
          :aria-expanded="historyOpen"
          @click="showHistory"
        >
          <History :size="15" />试算记录
        </button>
      </div>
    </header>
    <div
      v-if="historyOpen"
      class="opt-history"
      @keydown.esc.stop.prevent="closeHistory"
    >
      <header>
        <strong>我的试算记录</strong
        ><button aria-label="关闭试算记录" @click="closeHistory">
          <X :size="15" />
        </button>
      </header>
      <p v-if="!history.length">暂无已保存的试算。</p>
      <button v-for="h in history" :key="h.id" @click="openRun(h.id)">
        <span>{{ hourMinute(h.created_at) }}</span
        ><b>{{ modeNames[h.mode] }} · {{ runState[h.state] }}</b
        ><small
          >{{ h.machines }} 台 / {{ h.orders ?? "全范围" }} 单 · 修订
          {{ h.revision }}</small
        ><ChevronRight :size="14" />
      </button>
    </div>
    <div v-if="opError || sourceError" class="opt-alert" role="alert">
      {{ opError || sourceError }} <button @click="retryReads">重新读取</button>
    </div>
    <div v-if="notice" class="opt-notice" role="status">
      <Check :size="15" />{{ notice
      }}<button v-if="draft" ref="receiptButton" @click="emit('draft', draft, draftFocus)">
        打开 P2 草稿 <ArrowRight :size="14" />
      </button>
    </div>
    <div class="opt-work" :class="{ collapsed }">
      <aside
        v-if="!collapsed"
        class="opt-scope"
        :class="{ 'is-readback': !!runId || !writer }"
        aria-label="求解输入"
      >
        <header>
          <h3>
            <ListFilter :size="16" /> {{ runId ? "本次试算范围" : "排产范围" }}
          </h3>
          <button ref="scopeToggle" aria-label="收起范围" @click="toggleScope">
            <PanelLeftClose :size="16" />
          </button>
        </header>
        <fieldset :disabled="lockedInputs || !writer || !!runId">
          <legend>运行模式</legend>
          <div class="opt-modes">
            <button
              v-for="(name, k) in modeNames"
              :key="k"
              :aria-pressed="mode === k"
              @click="pickMode(k)"
            >
              <component :is="icons[k]" :size="15" />{{ name }}
            </button>
          </div>
          <p class="opt-helper">{{ descriptions[mode] }}</p>
          <label
            >计算基线<select v-model="plan">
              <option value="">当前正式计划</option>
              <option
                v-for="p in scope?.plans.filter((p) => p.status === 'draft')"
                :key="p.id"
                :value="p.id"
              >
                草稿 v{{ p.version }} · {{ p.reason }}
              </option>
            </select></label
          >
          <div class="opt-section">
            <strong>机台</strong
            ><span
              >{{ machines.length }} / {{ scope?.machines.length ?? "—" }}</span
            ><button
              class="opt-link"
              @click="
                machines =
                  machines.length === scope?.machines.length
                    ? []
                    : (scope?.machines.map((m) => m.id) ?? [])
              "
            >
              {{
                machines.length && machines.length === scope?.machines.length
                  ? "清空"
                  : "全选机台"
              }}
            </button>
          </div>
          <div class="opt-machines">
            <button
              v-for="m in scope?.machines"
              :key="m.id"
              :aria-pressed="machines.includes(m.id)"
              :title="m.name || m.code"
              @click="machines = changed(machines, m.id)"
            >
              {{ m.code }}
            </button>
          </div>
          <div class="opt-section">
            <strong>上海时窗</strong><Clock3 :size="14" />
          </div>
          <label class="opt-date"
            >从<input type="datetime-local" v-model="start" /></label
          ><label class="opt-date"
            >至<input type="datetime-local" v-model="end"
          /></label>
          <div v-if="mode === 'breakdown'" class="opt-fault">
            <label
              >故障机台<select v-model="failed">
                <option value="">选择机台</option>
                <option
                  v-for="m in scope?.machines.filter((x) =>
                    machines.includes(x.id),
                  )"
                  :key="m.id"
                  :value="m.id"
                >
                  {{ m.code }}
                </option>
              </select></label
            >
            <label
              >停机开始<input
                type="datetime-local"
                v-model="faultStart" /></label
            ><label
              >预计恢复<input type="datetime-local" v-model="faultEnd"
            /></label>
          </div>
          <button
            class="opt-details-button"
            :aria-expanded="advanced"
            @click="advanced = !advanced"
          >
            <ChevronsUpDown :size="14" />对照版本与求解预算
          </button>
          <div v-if="advanced" class="opt-advanced">
            <label
              >P3 人工对照<select v-model="reference">
                <option value="">未选择</option>
                <option
                  v-for="p in scope?.plans.filter((p) => p.status === 'draft')"
                  :key="p.id"
                  :value="p.id"
                >
                  v{{ p.version }} · {{ p.reason }}
                </option>
              </select></label
            >
            <label
              >求解秒数<input
                type="number"
                min="1"
                max="180"
                v-model.number="budget" /></label
            ><label
              >复演种子<input
                type="number"
                min="0"
                v-model.number="seed" /></label
            ><label
              >历史观察时刻（影子对照）<input
                type="datetime-local"
                v-model="shadow"
            /></label>
          </div>
        </fieldset>
        <div v-if="run && !whole" class="opt-scope-orders">
          <strong>本次选单</strong
          ><span v-for="id in picked.slice(0, 12)" :key="id">{{
            scope?.orders.find((o) => o.id === id)?.code ??
            run.order_labels?.[id] ??
            id
          }}</span
          ><small v-if="picked.length > 12">共 {{ picked.length }} 单</small>
        </div>
        <div class="opt-runbar">
          <div>
            <strong>{{ selectedCount }} 单</strong
            ><span>{{ machines.length }} 台 · {{ budget }} 秒预算</span>
          </div>
          <button
            class="opt-primary"
            :disabled="
              !writer ||
              lockedInputs ||
              !!runId ||
              sourceBusy ||
              !scope ||
              !machines.length ||
              (!whole && !picked.length)
            "
            @click="launch"
          >
            <Play :size="15" />{{ busy === "solve" ? "正在提交" : "开始求解" }}
          </button>
        </div>
      </aside>
      <main class="opt-canvas">
        <button
          ref="scopeToggle"
          v-if="collapsed"
          class="opt-expand"
          @click="toggleScope"
        >
          <PanelLeftOpen :size="15" />展开范围
        </button>
        <div v-if="!run && !runId" class="opt-initial">
          <div class="opt-stage-head">
            <div>
              <span class="opt-kicker"
                ><Factory :size="13" />
                {{ isPlanningFactory(scope?.factory_id) ? factoryNames[scope.factory_id] + "厂区" : "厂区" }} ·
                计算输入</span
              >
              <h3>选择本次可调整的订单</h3>
            </div>
            <span class="opt-fixed"
              ><LockKeyhole :size="14" /> 全厂保护
              {{ scope?.fixed_count ?? "—" }} 单</span
            >
          </div>
          <div class="opt-order-tools">
            <form @submit.prevent="searchNow">
              <Search :size="15" /><input
                v-model="search"
                aria-label="查询工单、单号或品名"
                placeholder="工单、单号或品名"
              /><button type="submit">查询</button>
            </form>
            <select aria-label="订单类型" v-model="pool">
              <option value="all">全部订单</option>
              <option value="new">未排订单</option>
              <option value="fixed">受保护订单</option>
            </select>
            <label v-if="writer"
              ><input type="checkbox" v-model="whole" @change="picked = []" />
              纳入所选机台与时窗内全部订单</label
            >
          </div>
          <div class="opt-order-window" :aria-busy="sourceBusy">
            <div class="opt-order-row opt-order-head">
              <span>选择</span><span>工单 / 品名</span><span>机位</span
              ><span>注塑交期</span><span>现场状态</span
              ><span v-if="mode === 'urgent'">急单</span>
            </div>
            <div
              v-for="o in scope?.orders"
              :key="o.id"
              class="opt-order-row"
              :class="{ picked: picked.includes(o.id) }"
            >
              <input
                type="checkbox"
                :aria-label="'选择 ' + o.code"
                :disabled="!writer || !!o.fixed || whole"
                :checked="picked.includes(o.id)"
                @change="toggleOrder(o.id)"
              />
              <span
                ><strong>{{ o.code }}</strong
                ><small>{{ o.name || o.order_no || "品名待核" }}</small></span
              ><span
                >{{ o.machine || "待定" }}
                <small>{{
                  o.sequence ? "#" + o.sequence : "待排"
                }}</small></span
              ><span class="opt-number">{{ o.due || "待核" }}</span>
              <span
                :class="
                  o.fixed ? 'opt-locked' : o.ready ? 'opt-ready' : 'opt-pending'
                "
                >{{ o.fixed || (o.ready ? "已齐料" : "未齐料") }}</span
              >
              <input
                v-if="mode === 'urgent'"
                type="checkbox"
                :aria-label="'标记急单 ' + o.code"
                :disabled="
                  !writer || !!o.fixed || (!whole && !picked.includes(o.id))
                "
                :checked="urgent.includes(o.id)"
                @change="urgent = changed(urgent, o.id)"
              />
            </div>
            <p v-if="sourceBusy && !scope" role="status">正在读取本厂订单…</p>
            <p v-else-if="scope && !scope.orders.length" class="opt-empty">
              当前条件下没有订单。
            </p>
          </div>
          <div class="opt-pager">
            <span
              >已选 {{ selectedCount }} · 共 {{ scope?.total ?? "—" }} 单</span
            ><button
              :disabled="page === 0 || sourceBusy"
              @click="page--"
              aria-label="上一页订单"
            >
              <ChevronLeft :size="15" /></button
            ><b>{{ page + 1 }}</b
            ><button
              :disabled="!scope || (page + 1) * 30 >= scope.total || sourceBusy"
              @click="page++"
              aria-label="下一页订单"
            >
              <ChevronRight :size="15" />
            </button>
          </div>
          <div v-if="writer" class="opt-bounds">
            <button
              :disabled="
                !!busy || !machines.length || (!picked.length && !whole)
              "
              @click="inspectBounds()"
            >
              <ShieldCheck :size="14" />{{
                busy === "scope" ? "正在核对…" : "核对本次可动与保留范围"
              }}
            </button>
            <div v-if="bounds">
              <b
                >{{ bounds.total }} 单纳入 ·
                {{ bounds.eligible }} 单进入适配检查 ·
                {{ bounds.fixed }} 单受保护或保留</b
              >
              <ul>
                <li v-for="r in bounds.orders" :key="r.id">
                  <strong>{{ r.code }}</strong
                  ><span
                    >{{ r.machine || "待排" }}
                    {{ r.sequence ? "#" + r.sequence : "" }}</span
                  ><span>{{ r.reason || "进入机模及时间复验" }}</span>
                </li>
              </ul>
              <div v-if="bounds.total > 20" class="opt-pager">
                <button
                  :disabled="!rangePage || !!busy"
                  @click="inspectBounds(rangePage - 1)"
                >
                  前页范围</button
                ><button
                  :disabled="(rangePage + 1) * 20 >= bounds.total || !!busy"
                  @click="inspectBounds(rangePage + 1)"
                >
                  后页范围
                </button>
              </div>
            </div>
          </div>
          <div class="opt-chart-caption">
            <h3>正式计划时段</h3>
            <span><i class="before" /> 已发布 · 上海时间</span>
          </div>
          <OptimizationChart
            :rows="scope?.overview ?? []"
            :active="selectedRow"
            baseline
            compact
            @select="selectedRow = $event"
          />
        </div>
        <template v-else-if="run">
          <div class="opt-stage-head">
            <div>
              <span class="opt-kicker"
                ><Activity :size="14" /> {{ modeNames[run.input.mode] }} ·
                求解记录</span
              >
              <h3>{{ run.stage }}</h3>
            </div>
            <button
              v-if="active && writer"
              @click="stop()"
              :disabled="!!busy || run.state === 'cancelling'"
            >
              <Square :size="13" />取消求解</button
            ><button v-else @click="repeat" :disabled="!!busy">
              <RotateCcw :size="14" />重新计算
            </button>
          </div>
          <div class="opt-run-status">
            <span :class="{ 'opt-pending': run.stale }">{{
              run.stale ? "基线已过期" : runState[run.state]
            }}</span
            ><span
              >{{ run.input.machine_ids.length }} 台 ·
              {{
                run.input.all_in_range
                  ? "全范围"
                  : run.input.demand_ids.length + " 单"
              }}</span
            ><span
              >{{ hourMinute(run.input.start) }} —
              {{ hourMinute(run.input.end) }}</span
            ><span v-if="run.input.as_of || run.replay">只读影子对照</span
            ><span v-if="run.input.fault"
              >故障假设 {{ hourMinute(run.input.fault.start) }} —
              {{ hourMinute(run.input.fault.end) }}</span
            >
          </div>
          <div v-if="active" class="opt-running" role="status">
            <div>
              <Cpu :size="22" /><strong>{{ run.stage }}</strong
              ><b>{{ run.progress }}%</b>
            </div>
            <progress :value="run.progress" max="100"></progress
            ><span>可离开此页，稍后从试算记录继续查看。</span>
          </div>
          <template v-if="run.variants.length">
            <div class="opt-chart-caption">
              <h3>方案对照</h3>
              <span>同一快照 · 全厂复验</span>
            </div>
            <div class="opt-variants">
              <div v-if="run.baseline" class="opt-reference">
                <span>原计划 v{{ run.basis?.plan_version }}</span
                ><strong
                  >{{ run.baseline.late }} <small>单预计延期</small></strong
                ><small
                  >已知切换 {{ run.baseline.setup_minutes.toLocaleString() }} 分
                  · 待核 {{ run.baseline.setup_unknown }}</small
                >
              </div>
              <div v-if="run.reference" class="opt-reference">
                <span>P3 人工对照 v{{ run.reference.version }}</span
                ><strong
                  >{{ run.reference.metrics.late }}
                  <small>单预计延期</small></strong
                ><small>{{ run.reference.blockers }} 项阻断</small>
              </div>
              <button
                v-for="v in run.variants"
                :key="v.id"
                class="opt-variant"
                :disabled="!!busy"
                :aria-pressed="strategy === v.id"
                @click="choose(v.id)"
              >
                <span
                  ><GitCompareArrows :size="15" />{{ strategyNames[v.id] }}
                  <Check v-if="strategy === v.id" :size="14"
                /></span>
                <strong>{{ v.metrics.late }} <small>单预计延期</small></strong
                ><small
                  >{{ v.moves_count }} 项调整 ·
                  {{ v.blockers_count }} 项阻断</small
                >
              </button>
            </div>
            <div v-if="displayedMetrics" class="opt-readouts">
              <strong>{{ compare ? "重算选中组合" : "当前全方案" }}</strong
              ><span
                >全体延期
                <b
                  >{{ displayedMetrics.late }} 单 /
                  {{ displayedMetrics.late_days }} 天</b
                ></span
              ><span
                >急单延期
                <b
                  >{{ displayedMetrics.urgent_late }} 单 /
                  {{ displayedMetrics.urgent_late_days }} 天</b
                ></span
              ><span
                >已知切换
                <b
                  >{{ displayedMetrics.setup_minutes.toLocaleString() }} 分</b
                ></span
              ><span
                >时长待核 <b>{{ displayedMetrics.setup_unknown }} 单</b></span
              ><span
                >已知换模 / 转色
                <b
                  >{{ displayedMetrics.mold_changes }} /
                  {{ displayedMetrics.color_changes }}</b
                >
                · 待核 {{ displayedMetrics.mold_unknown ?? "—" }} /
                {{ displayedMetrics.color_unknown ?? "—" }}</span
              ><span
                >同机同款喷油顺序冲突
                <b>{{ displayedMetrics.spray_conflicts ?? "待核" }}</b></span
              >
            </div>
            <div class="opt-chart-caption">
              <div class="opt-result-tabs">
                <button
                  :aria-pressed="group === 'differences'"
                  @click="group = 'differences'"
                >
                  时段差异
                  {{
                    compare?.differences_count ?? option?.differences_count
                  }}</button
                ><button
                  :aria-pressed="group === 'unplaced'"
                  @click="group = 'unplaced'"
                >
                  保留 / 未排 {{ option?.unplaced_count }}</button
                ><button
                  :aria-pressed="group === 'blockers'"
                  @click="group = 'blockers'"
                >
                  阻断 {{ compare?.blockers_count ?? option?.blockers_count }}
                </button>
              </div>
              <span v-if="group === 'differences'"
                ><i class="before" />{{
                  run.input.fault ? "故障下保留原队列" : "原计划"
                }}
                <i class="after" />{{
                  run.input.fault ? "故障下重排建议" : "建议"
                }}</span
              >
            </div>
            <OptimizationChart
              v-if="group === 'differences'"
              :rows="lane"
              :fault="!!run.input.fault"
              :active="selectedRow"
              @select="selectedRow = $event"
            />
            <div v-else class="opt-reasons">
              <p v-if="!issues.length">本页没有相关记录。</p>
              <article v-for="(i, index) in issues" :key="i.demand_id + index">
                <b>{{ i.code || "全厂" }}</b
                ><small v-if="i.rule">{{ i.scenario }} {{ i.rule }}</small
                ><span>{{ i.reason }}</span>
              </article>
            </div>
            <div class="opt-pager">
              <span
                >{{ compare ? "已重算选中组合" : "全方案" }} ·
                {{ displayedCount }} 项</span
              ><button
                :disabled="
                  (compare && group !== 'unplaced'
                    ? comparePage
                    : detailPage) === 0 || !!busy
                "
                @click="turnPage(-1)"
                aria-label="上一页差异"
              >
                <ChevronLeft :size="15" /></button
              ><b>{{
                (compare && group !== "unplaced" ? comparePage : detailPage) + 1
              }}</b
              ><button
                :disabled="
                  ((compare && group !== 'unplaced'
                    ? comparePage
                    : detailPage) +
                    1) *
                    32 >=
                    displayedCount || !!busy
                "
                @click="turnPage(1)"
                aria-label="下一页差异"
              >
                <ChevronRight :size="15" />
              </button>
            </div>
            <div
              v-if="option?.applicable && writer && !run.stale && !draft"
              class="opt-accept"
            >
              <header>
                <h3>
                  <Layers3 :size="16" />
                  {{ compare ? "复验与草稿" : "接受范围" }}
                </h3>
                <button
                  :aria-pressed="partial"
                  @click="flipPartial"
                  :disabled="!!busy"
                >
                  {{ partial ? "改为完整接受" : "选择部分变更" }}
                </button>
              </header>
              <div v-if="partial" class="opt-subset">
                <label v-for="m in data?.moves" :key="m.demand_id"
                  ><input
                    type="checkbox"
                    :checked="subset.includes(m.demand_id)"
                    :disabled="!!busy"
                    @change="changeSubset(m.demand_id, $event)"
                  />{{
                    m.code ??
                    data?.differences.find((d) => d.demand_id === m.demand_id)
                      ?.code ??
                    m.demand_id
                  }}</label
                ><span v-if="!data?.moves.length"
                  >本页没有直接调整。可翻页查看其他变更。</span
                >
              </div>
              <button
                v-if="!compare"
                class="opt-primary"
                :disabled="!!busy || (partial && !subset.length)"
                @click="checkSelection()"
              >
                <ShieldCheck :size="14" />{{
                  busy === "compare"
                    ? "正在复验…"
                    : "重算并核对" +
                      (partial ? "所选 " + subset.length + " 单" : "完整方案")
                }}
              </button>
              <div
                v-else-if="
                  compare.applicable && !run.input.as_of && !run.replay
                "
                class="opt-confirm"
              >
                <div v-if="compare.priority_conflicts_count" role="group" aria-label="交期与喷油优先冲突">
                  <strong>急单与同款齐料喷油件冲突 · {{ compare.priority_conflicts_count }} 项</strong>
                  <p v-for="pair in compare.priority_conflicts" :key="pair.machine_id+pair.spray_code">{{ pair.family }} · {{ pair.urgent_code }} 在喷油件 {{ pair.spray_code }} 之前</p>
                  <label><input type="checkbox" v-model="priorityException" :disabled="!!busy" />采用急单交期优先并记录例外</label>
                  <p>保留喷油优先时，请调整选单或重新求解。</p>
                </div>
                <label
                  >调整依据<input
                    v-model="reason"
                    :disabled="!!busy"
                    maxlength="600"
                    placeholder="填写供手工排程核对的业务依据" /></label
                ><label class="opt-check"
                  ><input
                    type="checkbox"
                    v-model="consent"
                    :disabled="!!busy"
                  />
                  已核对 {{ compare.differences_count }} 项直接与连带影响</label
                ><button
                  class="opt-primary"
                  :disabled="!reason.trim() || !consent || (!!compare.priority_conflicts_count && !priorityException) || !!busy"
                  @click="accept"
                >
                  生成 P2 草稿 <ArrowRight :size="14" />
                </button>
              </div>
              <p v-else>
                {{
                  run.input.as_of || run.replay
                    ? "历史时点仅供影子对照。按当前现场重算后可生成草稿。"
                    : "当前选中组合仍有阻断，请调整选单后重算。"
                }}
              </p>
            </div>
          </template>
          <p v-else-if="!active" class="opt-empty">
            {{
              run.incumbent_feasible
                ? "已核实原计划可行，此次没有可接受的已验证变更。"
                : "本次没有可用的已验证方案。"
            }}
          </p>
          <p v-if="run.search_positions_scope" class="opt-helper">
            {{ run.search_positions_scope }}
          </p>
          <div class="opt-bottom">
            <button :disabled="active || !!busy" @click="leaveResult">
              <ArrowLeft :size="14" />返回选单</button
            ><button
              v-if="
                writer &&
                !active &&
                run.can_replay &&
                run.state !== 'discarded'
              "
              :disabled="!!busy"
              @click="replaySnapshot"
            >
              复演此快照</button
            ><button
              v-if="writer && !active && run.state !== 'discarded'"
              :disabled="!!busy"
              @click="stop(true)"
            >
              放弃试算</button
            ><span v-if="run.timings"
              >准备 {{ run.timings.prepare_seconds.toFixed(2) }}s · 求解
              {{ run.timings.solve_seconds.toFixed(2) }}s · 复验
              {{ run.timings.verify_seconds.toFixed(2) }}s</span
            >
          </div>
        </template>
        <p v-else role="status" class="opt-empty">正在读取试算记录…</p>
        <div v-if="detail" class="opt-detail">
          <div>
            <strong>{{ detail.code }}</strong
            ><span>{{
              detail.reason ||
              (detail.outside ? "选外连带影响" : "选内工单变化")
            }}</span>
          </div>
          <dl>
            <div v-if="run?.input.fault">
              <dt>正常班历预计完工</dt>
              <dd>{{ hourMinute(detail.before?.end) }}</dd>
            </div>
            <div>
              <dt>原机位</dt>
              <dd>
                {{ detail.before?.machine ?? "待排" }}
                {{
                  detail.before?.sequence ? "#" + detail.before.sequence : ""
                }}
              </dd>
            </div>
            <div v-if="detail.after">
              <dt>建议机位</dt>
              <dd>{{ detail.after.machine }} #{{ detail.after.sequence }}</dd>
            </div>
            <div>
              <dt>
                {{ run?.input.fault ? "故障下保留原序完工" : "原预计完工" }}
              </dt>
              <dd>{{ hourMinute(pointTime(detail.before, "end")) }}</dd>
            </div>
            <div v-if="detail.after">
              <dt>
                {{
                  run?.input.fault ? "故障下建议完工 / 入库" : "建议完工 / 入库"
                }}
              </dt>
              <dd>
                {{ hourMinute(pointTime(detail.after, "end")) }} /
                {{ hourMinute(pointTime(detail.after, "stock_in")) }}
              </dd>
            </div>
            <div>
              <dt>交期差（天）</dt>
              <dd>
                {{ pointTime(detail.before, "slack") ?? "待核"
                }}<template v-if="detail.after">
                  → {{ pointTime(detail.after, "slack") ?? "待核" }}</template
                >
              </dd>
            </div>
          </dl>
        </div>
        <details v-if="scope" class="opt-objectives">
          <summary>
            <ShieldCheck :size="14" />约束与目标 <ChevronDown :size="14" />
          </summary>
          <ol>
            <li v-for="objective in scope.objectives" :key="objective">
              {{ objective }}
            </li>
          </ol>
          <span>{{ scope.algorithm }} · {{ scope.rules }}</span>
        </details>
      </main>
    </div>
  </section>
</template>
