<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { ArrowRight } from '@lucide/vue'
import { format, time, type Board } from './model'
import { deliveryDays, priorSlot, type Estimate, type productionImpact } from './workflow'
import { shiftDelta, shiftScale, type LastOutput } from './desk'
import ShiftRail from './ShiftRail.vue'

const props = defineProps<{
  cell: LastOutput
  shift: Board['shift']
  changed: boolean
  invalidated: boolean
  busy: boolean
  stale: boolean
  ready: boolean
  loading: boolean
  result?: Estimate
  message: string
  checks: string[]
  impact: ReturnType<typeof productionImpact>
}>()
const emit = defineEmits<{ confirm: []; cancel: []; retry: []; refresh: [] }>()
const text = defineModel<string>({ required: true })
const field = ref<HTMLInputElement>()
const row = computed(() => props.cell.row)
const invalid = computed(
  () =>
    !!text.value.trim() && (!/^\d+$/.test(text.value.trim()) || Number(text.value) > 1_000_000_000),
)
const same = computed(() => !!text.value.trim() && Number(text.value) === props.cell.actual)
const enabled = computed(
  () =>
    !invalid.value &&
    !same.value &&
    !props.stale &&
    !props.invalidated &&
    !props.busy &&
    props.ready,
)
const previous = computed(() => priorSlot(row.value, props.result))
const delivery = computed(() => props.result && deliveryDays({ ...row.value, ...props.result }))
const impacts = computed(() =>
  props.impact.following.map((d) => {
    const from = d.row.slot?.prepare,
      to = d.slot?.prepare
    return {
      ...d,
      start: from,
      next: to,
      delta: shiftDelta(from, to),
      scale: shiftScale([from, to]),
    }
  }),
)
const lead = computed(
  () =>
    impacts.value.find((d) => d.lost || d.uncertain) ??
    impacts.value.find((d) => d.delta?.changed) ??
    impacts.value[0],
)
const others = computed(() => impacts.value.filter((d) => d !== lead.value))
function submitOnEnter(e: KeyboardEvent) {
  if (e.isComposing || !enabled.value) return
  // The submit button remains the explicit confirmation after reviewing the effects.
  submit.value?.focus()
}
const submit = ref<HTMLButtonElement>()
onMounted(async () => {
  await nextTick()
  field.value?.focus()
  field.value?.select()
})
</script>

<template>
  <div class="ic-body ic-quick-shift">
    <div class="ic-q-name">
      <b>{{ row.machine }} · {{ row.name || row.mold }}</b
      ><span>{{ shift.day }} {{ shift.shift }}</span>
    </div>
    <div class="ic-q-source">
      {{ row.mold }} · {{ row.bill }}
      {{ [row.sku, row.color, row.material].filter(Boolean).join(' · ') }}
    </div>
    <div class="ic-q-entry">
      <label for="ic-quick-total"
        >本班有效啤数<small>{{
          cell.actual == null ? '尚未登记' : '已报 ' + format(cell.actual) + ' 啤'
        }}</small></label
      >
      <input
        ref="field"
        id="ic-quick-total"
        v-model="text"
        :disabled="busy || invalidated"
        aria-describedby="ic-q-help"
        :aria-invalid="invalid"
        inputmode="numeric"
        autocomplete="off"
        @keydown.enter.prevent="submitOnEnter"
      />
    </div>
    <div id="ic-q-help" class="ic-q-help" :class="{ risk: invalid }">
      <template v-if="invalidated">已保留原先填写的数量。</template>
      <template v-else-if="invalid">请填 0 到 1,000,000,000 之间的整数。</template>
      <template v-else-if="same">与本班实报相同，无需重复确认。</template>
      <template v-else-if="changed"
        ><strong class="warn">实报已更新，请核对最新数量和本次输入。</strong></template
      >
      <template v-else-if="text.trim() && Number(text) === 0">确认后将记录本班未生产。</template>
      <template v-else>{{
        cell.pending ? '填写扣除废品后的实报，未生产填 0。' : '填写本班合计，系统按差额更正。'
      }}</template>
    </div>
    <div v-if="stale || invalidated" class="ic-alert warn" role="alert">
      {{
        invalidated ? '班次或任务已变化，不能将输入转到其他任务。' : '排期有更新，保留了你的输入。'
      }}
      <button v-if="stale" class="ic-btn" :disabled="busy" @click="emit('refresh')">
        刷新核对
      </button>
    </div>
    <div v-else-if="ready && result" class="ic-q-result" aria-live="polite">
      <div class="ic-q-pair">
        <span>欠数</span
        ><b
          >{{ format(Math.max(0, row.left)) }} <ArrowRight />
          {{ format(Math.max(0, result.left)) }} 啤</b
        >
        <strong v-if="result.left <= 0" class="ic-good">自动完工</strong
        ><strong v-else-if="row.left <= 0" class="warn">恢复欠数</strong>
      </div>
      <div v-if="result.left > 0" class="ic-q-pair">
        <span>预计完工</span
        ><b>{{ time(previous?.end) }} <ArrowRight /> {{ time(result.slot?.end) }}</b>
        <strong v-if="delivery" class="risk">晚 {{ delivery }} 天</strong>
        <strong v-else-if="delivery == null" class="warn">交期待核</strong>
      </div>
      <div v-if="lead" class="ic-q-lead">
        <div class="ic-q-name">
          <b>{{ lead.row.machine }} · {{ lead.row.name || lead.row.mold }}准备</b>
          <span :class="{ warn: lead.delta?.early }">{{ lead.delta?.label || '时间待核' }}</span>
        </div>
        <div class="ic-q-source">{{ lead.row.mold }} · {{ lead.row.bill }}</div>
        <div v-if="lead.delta?.changed" class="ic-q-switch">
          {{ lead.delta.from.label }} <ArrowRight />
          <strong>{{ lead.delta.to.label }}</strong>
        </div>
        <div v-if="lead.scale && lead.start !== lead.next" class="ic-q-rail">
          <ShiftRail :scale="lead.scale" axis />
          <ShiftRail :scale="lead.scale" :from="lead.start" :to="lead.next" />
        </div>
        <div class="ic-q-ends" :class="{ 'is-early': lead.delta?.early && lead.scale }">
          <span>原准备 {{ time(lead.start) }}</span
          ><b>确认后 {{ time(lead.next) }}</b>
        </div>
        <div class="ic-q-pair">
          <span>预计入库</span
          ><b>{{ time(lead.row.slot?.stock) }} <ArrowRight /> {{ time(lead.slot?.stock) }}</b>
          <strong v-if="lead.after == null" class="warn">交期待核</strong>
          <strong v-else-if="lead.after" class="risk">晚 {{ lead.after }} 天</strong>
          <strong v-else class="ic-good">{{ lead.gained ? '恢复按期' : '按期' }}</strong>
        </div>
      </div>
      <small v-else>后续排期无变化</small>
      <details
        v-if="others.length"
        :open="others.some((d) => d.lost || d.uncertain || d.delta?.changed)"
      >
        <summary>另有 {{ others.length }} 条排期变化</summary>
        <div v-for="d in others" :key="d.row.id" class="ic-q-more">
          <b>{{ d.row.machine }} · {{ d.row.name }} {{ d.row.mold }} · {{ d.row.bill }}</b>
          <span
            >准备 {{ time(d.start) }} → {{ time(d.next) }}
            <strong v-if="d.delta?.changed" class="warn">{{ d.delta.to.label }}</strong></span
          >
          <span
            >完工 {{ time(d.from) }} → {{ time(d.to) }}
            <strong :class="{ risk: d.after, warn: d.after == null }">{{
              d.after == null ? '交期待核' : d.after ? '晚 ' + d.after + ' 天' : '按期'
            }}</strong></span
          >
        </div>
      </details>
      <p v-for="c in checks" :key="c" class="warn">{{ c }}</p>
    </div>
    <p v-else-if="message" role="status">
      {{ message }}
      <button v-if="!loading && !stale" class="ic-btn" :disabled="busy" @click="emit('retry')">
        重新试算
      </button>
    </p>
  </div>
  <footer>
    <span class="ic-actual-note">班产记入实报，排期另行发布</span>
    <button type="button" class="ic-btn" :disabled="busy" @click="emit('cancel')">
      {{ invalidated ? '关闭' : '取消' }}
    </button>
    <button
      type="button"
      ref="submit"
      class="ic-btn primary"
      :disabled="!enabled"
      @click="emit('confirm')"
    >
      {{ cell.pending ? '确认产量' : '确认更正' }}
    </button>
  </footer>
</template>

<style scoped>
.ic-quick-shift {
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}
.ic-q-name,
.ic-q-pair,
.ic-q-entry,
.ic-q-ends,
.ic-q-switch {
  display: flex;
  align-items: center;
  gap: 5px 12px;
  flex-wrap: wrap;
}
.ic-q-name,
.ic-q-ends {
  justify-content: space-between;
}
.ic-q-ends.is-early {
  flex-direction: row-reverse;
}
.ic-q-name b {
  font-size: 16px;
}
.ic-q-name span {
  font-size: 13px;
}
.ic-q-source,
.ic-q-help,
.ic-q-ends,
.ic-actual-note {
  color: #516781;
  font-size: 12px;
  line-height: 1.55;
}
.ic-q-source {
  margin: 4px 0 12px;
}
.ic-q-source,
.ic-q-name b,
.ic-q-more b {
  overflow-wrap: anywhere;
}
.ic .ic-q-entry label {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 0;
  font-weight: 600;
  flex-wrap: wrap;
}
.ic-q-entry small {
  font-size: 12px;
  color: #536880;
  font-weight: 400;
}
.ic .ic-quick-shift .ic-q-entry input {
  width: 185px;
  height: 40px;
  text-align: right;
  font-size: 19px;
  font-weight: 600;
}
.ic-q-help {
  margin: 6px 0;
}
.ic-q-result {
  margin-top: 14px;
  border-top: 1px solid var(--line);
  padding-top: 8px;
}
.ic-q-pair {
  margin: 8px 0;
}
.ic-q-pair span {
  color: #4a6079;
  min-width: 58px;
  font-size: 13px;
}
.ic-q-pair b {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 550;
  flex-wrap: wrap;
}
.ic-q-pair strong {
  font-size: 12px;
}
.ic-q-pair svg,
.ic-q-switch svg {
  width: 14px;
  color: #617990;
}
.ic-q-lead {
  background: #f7faff;
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 12px 14px 5px;
  margin: 15px 0 6px;
}
.ic-q-lead .ic-q-name b {
  font-size: 14px;
}
.ic-q-lead .ic-q-source {
  margin-bottom: 6px;
}
.ic-q-switch {
  font-size: 13px;
  margin: 6px 0;
  color: #334d6e;
}
.ic-q-switch strong,
.ic-q-ends b {
  color: #1851b5;
}
.ic-q-rail {
  margin: 4px 0;
}
.ic-q-more {
  display: grid;
  gap: 3px;
  font-size: 12px;
  padding-block: 9px;
  border-top: 1px solid var(--line);
}
.ic-q-ends b::before,
.ic-q-ends span::before {
  content: '';
  display: inline-block;
  vertical-align: middle;
  width: 2px;
  height: 12px;
  margin-right: 4px;
  background: #52687f;
}
.ic-q-ends b::before {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #225bd0;
}
.ic-quick-shift + footer {
  flex-wrap: wrap;
}
.ic-actual-note {
  margin-right: auto;
}
@media (max-width: 520px) {
  .ic .ic-quick-shift .ic-q-entry input {
    width: 100%;
  }
  .ic-q-lead {
    padding: 10px 9px 4px;
  }
  .ic-q-ends {
    gap: 3px;
    font-size: 11.5px;
  }
  .ic-q-name b {
    font-size: 15px;
  }
  .ic-quick-shift + footer .ic-actual-note {
    width: 100%;
    line-height: 1.2;
  }
}
</style>
