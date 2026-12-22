<script setup lang="ts">
import { computed, inject, nextTick, ref } from 'vue'
import { jointHintKey } from './joint'
import { ArrowRight, ChevronDown } from '@lucide/vue'
import { type Line, type PaceSuggestion, format } from './model'
import { paceDate } from './pace'

const props = defineProps<{
  row: Line
  option: PaceSuggestion
  through: string
  stock: string
  previous?: Line
  following?: Line
  busy: boolean
  saving: boolean
}>()
defineEmits<{ adopt: [] }>()
const expanded = ref(false)
const joint = inject(jointHintKey, null)
const hasGroup = computed(() => !!joint?.plan.value?.changes.length)
const proof = ref<HTMLElement>()
async function toggleProof() {
  expanded.value = !expanded.value
  await nextTick()
  const target = expanded.value ? proof.value : proof.value?.parentElement
  target?.scrollIntoView?.({ block: 'nearest' })
}
const station = computed(() => props.option.machine.replace(/机?$/, '机'))
const day = (value: string) => paceDate(value, props.through)
const time = (value: string) => paceDate(value, props.through, true)
</script>

<template>
  <div class="ic-pace-offer">
    <div class="ic-offer-route" :id="'pace-route-' + row.id">
      <span
        >{{ hasGroup ? '单条试排 · ' : '' }}{{ row.name || row.mold }} 调至
        <b>{{ station }}</b></span
      >
      <span v-if="previous">接在{{ previous.name || previous.mold }}后</span>
      <span v-else-if="following">排在{{ following.name || following.mold }}前</span>
      <span v-else>排在首位</span>
    </div>
    <div class="ic-offer-result" :id="'pace-result-' + row.id">
      <div>
        推算入库 {{ day(stock) }} <ArrowRight aria-hidden="true" /><b
          >最迟 {{ day(option.stock) }} 按期</b
        >
      </div>
      <small
        >其他订单时间不变<span v-if="option.saved > 0">
          · 省 {{ format(option.saved) }} 分钟准备时间</span
        ></small
      >
    </div>
    <div class="ic-offer-actions">
      <button
        class="ic-order-link"
        :aria-expanded="expanded"
        :aria-controls="'pace-proof-' + row.id"
        @click="toggleProof"
      >
        {{ expanded ? '收起' : '试排详情' }}<ChevronDown aria-hidden="true" />
      </button>
      <button
        class="ic-btn primary"
        :data-adopt="row.id"
        :aria-describedby="
          'pace-name-' + row.id + ' pace-route-' + row.id + ' pace-result-' + row.id + ' pace-draft'
        "
        :disabled="busy"
        title="重新核对后保存到草稿，统一发布后现场生效"
        @click="$emit('adopt')"
      >
        {{ saving ? '核对中…' : hasGroup ? '仅采纳这条' : '采纳到草稿' }}
      </button>
    </div>
    <div ref="proof" v-show="expanded" :id="'pace-proof-' + row.id" class="ic-offer-proof">
      <p>
        {{ station }}
        <template v-if="previous">
          · {{ previous.name || previous.mold }}（{{ previous.bill }}） →
        </template>
        <template v-else> · </template>
        <b>{{ row.name || row.mold }}（{{ row.bill }}）</b>
        <template v-if="following">
          → {{ following.name || following.mold }}（{{ following.bill }}）</template
        >
      </p>
      <p>
        按交班进度推算 · {{ option.change }} {{ format(option.setup) }} 分钟 ·
        {{ time(option.start) }} 开啤 · {{ time(option.end) }} 完工
      </p>
      <p>
        按草稿基准和当前时间复核，按标准日产量或近期班产推算都能按期入库。
        只调这条明细，其他订单的准备、开啤、完工和入库时间与当前草稿一致。
      </p>
    </div>
  </div>
</template>
