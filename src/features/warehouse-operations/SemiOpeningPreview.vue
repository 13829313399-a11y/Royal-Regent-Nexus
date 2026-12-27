<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { SemiOpeningReview } from '@/api/semiInventorySetup'
import { Button } from '@/components/ui/button'
import { bucketName, safeInventoryText as safe } from './semiInventorySetup'
import { semiMatches } from './semiPresentation'
import { sumQuantities } from './operations'

const props = defineProps<{ review: SemiOpeningReview }>()
const query = ref(''),
  group = ref(props.review.error_count ? 'ERROR' : ''),
  page = ref(1)
const pageSize = 40
const labels = { NEW: '新增期初', SKIP: '已登记，跳过', ERROR: '资料有误' }
const summary = computed(() => {
  const byUnit = new Map<string, string[]>()
  for (const { data: d, action } of props.review.rows) {
    if (action !== 'NEW' || !d.unit || !d.quantity) continue
    if (!byUnit.has(d.unit)) byUnit.set(d.unit, [])
    byUnit.get(d.unit)!.push(d.quantity)
  }
  return [...byUnit].map(([unit, values]) => sumQuantities(values) + ' ' + unit).join('、')
})
const rows = computed(() =>
  props.review.rows.filter(
    ({ data: d, row_number, action, errors }) =>
      (!group.value || group.value === action) &&
      (!query.value ||
        semiMatches(
          [
            row_number,
            d.source_line,
            d.item_code,
            d.item_name,
            d.part,
            d.process_state,
            d.label_code,
            d.warehouse,
            d.bin_code,
            d.lot,
            d.production_no,
            d.unit,
            ...errors,
          ]
            .filter(Boolean)
            .join(' '),
          query.value,
        )),
  ),
)
const visible = computed(() => rows.value.slice((page.value - 1) * pageSize, page.value * pageSize))
function clear() {
  query.value = group.value = ''
  page.value = 1
}
watch(
  () => props.review,
  () => {
    clear()
    if (props.review.error_count) group.value = 'ERROR'
  },
)
watch([query, group], () => (page.value = 1))
</script>
<template>
  <div class="opening-preview">
    <div class="opening-controls">
      <label
        >查找明细<input
          v-model="query"
          type="search"
          aria-label="查找期初表明细"
          placeholder="行号 / 产品 / 部位 / 批号 / 仓位"
      /></label>
      <label
        >核对结果<select aria-label="筛选期初核对结果" v-model="group">
          <option value="">全部 {{ review.rows.length }} 行</option>
          <option v-if="review.error_count" value="ERROR">只看报错 {{ review.error_count }}</option>
          <option v-if="review.new_count" value="NEW">只看新增 {{ review.new_count }}</option>
          <option v-if="review.skip_count" value="SKIP">只看跳过 {{ review.skip_count }}</option>
        </select></label
      >
      <Button variant="ghost" :disabled="!query && !group" @click="clear">清空筛选</Button>
      <p v-if="summary">
        {{ review.error_count ? '整表已通过明细' : '整表拟新增' }} <strong>{{ summary }}</strong>
      </p>
    </div>
    <div v-if="visible.length" class="semi-setup-table">
      <table aria-label="期初库存核对明细">
        <thead>
          <tr>
            <th>原表行 / 来源行号</th>
            <th>产品 / 加工状态</th>
            <th>仓位 / 批号</th>
            <th>库存类型 / 期初数量</th>
            <th>核对结果</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in visible" :key="row.row_number">
            <td data-label="原表行 / 来源行号">
              第 {{ row.row_number }} 行<small>{{ safe(row.data.source_line) }}</small>
            </td>
            <td data-label="产品 / 加工状态">
              {{ safe(row.data.item_name) }}<template v-if="row.data.part"> · {{ row.data.part }}</template
              ><small>{{ safe(row.data.item_code) }} · {{ safe(row.data.process_state) }}</small>
              <small v-if="row.data.production_no || row.data.label_code">{{
                [row.data.production_no, row.data.label_code && '布标 ' + row.data.label_code]
                  .filter(Boolean)
                  .join(' · ')
              }}</small>
            </td>
            <td data-label="仓位 / 批号">
              {{ safe(row.data.warehouse) }}／{{ safe(row.data.bin_code) }}<small>{{ safe(row.data.lot) }}</small>
            </td>
            <td data-label="库存类型 / 期初数量">
              {{ row.data.batch_bucket ? bucketName(row.data.batch_bucket) : '类型待核对'
              }}<small>{{ safe(row.data.quantity) }} {{ safe(row.data.unit) }}</small>
            </td>
            <td data-label="核对结果">
              <strong :class="{ 'fabric-row-error': row.errors.length }">{{ labels[row.action] }}</strong>
              <small v-for="issue in row.errors" :key="issue">{{ safe(issue) }}</small>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="semi-setup-empty">没有符合筛选条件的明细。</p>
    <div class="opening-paging" v-if="rows.length > pageSize || query || group">
      <span
        >符合条件 {{ rows.length }} 行。{{
          review.error_count ? '请修正后重新预览。' : '确认入账按整张清单核对。'
        }}</span
      >
      <template v-if="rows.length > pageSize">
        <Button size="sm" variant="outline" :disabled="page === 1" @click="page--">上一页</Button>
        <span>{{ page }} / {{ Math.ceil(rows.length / pageSize) }}</span>
        <Button size="sm" variant="outline" :disabled="page * pageSize >= rows.length" @click="page++">下一页</Button>
      </template>
    </div>
  </div>
</template>
<style scoped>
.opening-controls,
.opening-paging {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  align-items: end;
  padding: 12px var(--semi-gutter);
  background: var(--muted);
  font-size: 13px;
}
.opening-controls label {
  display: grid;
  gap: 5px;
  min-width: 0;
}
.opening-controls label:first-child {
  width: min(20rem, 100%);
}
.opening-controls :is(input, select) {
  width: 100%;
  min-width: 0;
  height: 36px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 0 10px;
  background: var(--card);
}
.opening-controls p {
  margin-left: auto;
  align-self: center;
  overflow-wrap: anywhere;
}
.opening-paging {
  justify-content: end;
  align-items: center;
  background: var(--card);
}
.opening-paging span:first-child {
  margin-right: auto;
  color: var(--muted-foreground);
}
.opening-preview td:last-child {
  max-width: 23rem;
}
.opening-preview td:first-child,
.opening-preview th:first-child {
  padding-left: var(--semi-gutter);
}
.opening-preview td:last-child,
.opening-preview th:last-child {
  padding-right: var(--semi-gutter);
}
@media (min-width: 761px) {
  .opening-controls {
    align-items: center;
    padding-block: 9px;
  }
  .opening-controls label {
    display: flex;
    align-items: center;
    gap: 10px;
    white-space: nowrap;
  }
  .opening-controls label:first-child {
    width: min(23rem, 100%);
  }
  .opening-controls select {
    width: auto;
  }
  .opening-preview td {
    padding-block: 10px;
  }
}
.opening-preview td small {
  font-size: 13px;
}
@media (max-width: 760px) {
  .opening-controls p {
    margin-left: 0;
    width: 100%;
  }
  .opening-preview table,
  .opening-preview tbody {
    display: block;
    min-width: 0;
  }
  .opening-preview thead {
    display: block;
    position: absolute;
    overflow: hidden;
    width: 1px;
    height: 1px;
    clip-path: inset(50%);
  }
  .opening-preview tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    border-top: 1px solid var(--border);
    gap: 10px;
    padding: 12px;
  }
  .opening-preview td {
    display: block;
    min-width: 0;
    border: 0;
    padding: 0;
  }
  .opening-preview td:last-child {
    grid-column: 1/-1;
    padding-right: 0;
  }
  .opening-preview td:first-child {
    padding-left: 0;
  }
  .opening-preview td[data-label]::before {
    content: attr(data-label);
    display: block;
    font-size: 12px;
    color: var(--muted-foreground);
  }
}
</style>
