<script setup lang="ts">
import { computed } from 'vue'
import { delayText } from './delivery'
import { largeChange } from './productionChecks'
import { format, time } from './model'
import { describeLine, balance, type WarehouseReview } from './warehouse'

const props = withDefaults(
  defineProps<{ review: WarehouseReview; at: string; updating?: boolean }>(),
  { updating: true },
)
const risks = computed(() =>
  props.review.effects.filter((e) => (e.new.late || 0) > (e.old.late || 0)),
)
const held = computed(() => props.review.items.length - props.review.count)
</script>
<template>
  <section class="ic-revision" aria-label="仓库改单对照">
    <div v-if="!review.items.length" class="ic-revision-same" role="status">
      已导入的 {{ review.unchanged }} 条明细没有变化，无需重复导入。
    </div>
    <template v-else>
      <div class="ic-revision-top">
        <h3>仓库改单对照</h3>
        <b v-if="review.count">{{ review.count }} 条可更新</b>
        <b v-if="held" class="warn">{{ held }} 项仅对照</b>
        <small v-if="review.unchanged">{{ review.unchanged }} 条相同已略过</small>
      </div>
      <details
        v-if="review.effects.length"
        :open="updating && !!risks.length"
        class="ic-revision-effects"
      >
        <summary :class="{ warn: updating && risks.length }">
          {{ updating ? '采用改单后' : '若更新已有草稿' }}，预计
          {{ review.effects.length }} 条排期变化
          <b v-if="risks.length">，{{ risks.length }} 条迟交增加</b>
          <small> 按 {{ time(at) }} 排期基准</small>
        </summary>
        <div v-for="e in review.effects" :key="e.id" class="ic-revision-impact">
          <strong
            >{{ e.machine }} · {{ e.mold }} {{ e.name }} <small>{{ e.bill }}</small></strong
          >
          <span>完工 {{ time(e.old.end) }} → {{ time(e.new.end) }}</span>
          <span :class="{ warn: (e.new.late || 0) > (e.old.late || 0) }"
            >{{ delayText(e.old.late) }} → {{ delayText(e.new.late) }}</span
          >
        </div>
      </details>
      <div class="ic-revision-line ic-revision-label" aria-hidden="true">
        <span>原单 / 已啤进度</span><span>当前值 → 仓库新版</span><span>处理方式</span>
      </div>
      <article v-for="(item, index) in review.items" :key="index" class="ic-revision-line">
        <div>
          <small
            >{{ item.bill }}
            <template v-if="item.new[0]?.warehouseId">
              · 明细 {{ item.new[0].warehouseId }}</template
            >
            <template v-if="item.new[0]"> · 第 {{ item.new[0].row }} 行</template></small
          >
          <b>{{ (item.old[0] || item.new[0])?.mold }} {{ (item.old[0] || item.new[0])?.name }}</b>
          <small>{{
            [(item.old[0] || item.new[0])?.sku, item.old[0]?.machine].filter(Boolean).join(' · ')
          }}</small>
          <small v-if="balance(item)">{{ balance(item) }}</small>
        </div>
        <div>
          <div
            v-if="
              !item.fields.length ||
              item.old[0]?.mold !== item.new[0]?.mold ||
              item.old[0]?.sku !== item.new[0]?.sku
            "
            class="ic-revision-uncertain"
          >
            <div v-for="r in item.old" :key="r.id">
              原单　{{ describeLine(r) }} · 已啤 {{ format(r.done) }}
            </div>
            <div v-for="r in item.new" :key="r.row">第 {{ r.row }} 行　{{ describeLine(r) }}</div>
          </div>
          <div v-for="d in item.fields" :key="d.key" class="ic-revision-field">
            <span>{{ d.label }}</span>
            <div>
              {{ format(d.old) }} <span class="ic-revision-arrow">→</span>
              <strong>{{ format(d.value) }}</strong>
              <small v-if="d.key === 'qty' && largeChange(d.old, d.value)" class="ic-check-note"
                >需啤数变化较大，请核对位数。</small
              >
              <small v-if="d.old !== d.prior">上次仓库值 {{ format(d.prior) }}</small>
            </div>
          </div>
        </div>
        <div v-if="item.reason" class="ic-revision-hold">
          <b>仅对照</b><small>{{ item.reason }}</small>
        </div>
        <div v-else class="ic-good">可更新草稿</div>
      </article>
    </template>
  </section>
</template>
