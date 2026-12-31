<script setup lang="ts">
import { computed } from 'vue'
import { itemLimitLabel, itemValueLabel } from './catalog'
import type { QaItemResult, QaTestItem } from './types'

const props = defineProps<{
  item: QaTestItem
  readonly: boolean
}>()

const emit = defineEmits<{
  value: [value: number | null]
  result: [result: QaItemResult | null]
}>()

const resultLabel = computed(() => {
  if (props.item.result === 'pass') return '合格'
  if (props.item.result === 'fail') return '不合格'
  return '待判定'
})

const resultTone = computed(() => props.item.result ?? 'pending')

function onNumericInput(event: Event) {
  const raw = (event.target as HTMLInputElement).value
  emit('value', raw === '' ? null : Number(raw))
}

function toggleVisual(result: QaItemResult) {
  emit('result', props.item.result === result ? null : result)
}
</script>

<template>
  <li class="qae-item" :data-result="resultTone">
    <div class="qae-item__name">
      <span class="qae-item__title">{{ item.name }}</span>
      <span class="qae-item__clause">条款 {{ item.clause }}</span>
    </div>

    <div class="qae-item__limit">
      <span class="qae-item__limit-label">判定依据</span>
      <span>{{ itemLimitLabel(item) }}</span>
    </div>

    <div class="qae-item__control">
      <template v-if="item.kind === 'numeric'">
        <span v-if="readonly" class="qae-item__value">{{ itemValueLabel(item) }}</span>
        <label v-else class="qae-measure">
          <span class="sr-only">{{ item.name }}实测值{{ item.unit ? `，单位${item.unit}` : '' }}</span>
          <input
            type="number"
            inputmode="decimal"
            step="any"
            :value="item.value ?? ''"
            :placeholder="item.limit !== undefined ? `限值 ${item.limit}` : '输入实测'"
            @input="onNumericInput"
          >
          <span v-if="item.unit" class="qae-measure__unit">{{ item.unit }}</span>
        </label>
      </template>

      <template v-else>
        <span v-if="readonly" class="qae-item__value">{{ resultLabel }}</span>
        <div v-else class="qae-visual" role="group" :aria-label="`${item.name}判定`">
          <button
            type="button"
            class="qae-visual__button"
            :class="{ 'is-pass': item.result === 'pass' }"
            :aria-pressed="item.result === 'pass'"
            @click="toggleVisual('pass')"
          >
            合格
          </button>
          <button
            type="button"
            class="qae-visual__button"
            :class="{ 'is-fail': item.result === 'fail' }"
            :aria-pressed="item.result === 'fail'"
            @click="toggleVisual('fail')"
          >
            不合格
          </button>
        </div>
      </template>
    </div>

    <div class="qae-item__result">
      <span class="qae-result-chip" :data-result="resultTone">
        <span class="qae-result-chip__dot" aria-hidden="true" />
        {{ resultLabel }}
      </span>
    </div>
  </li>
</template>
