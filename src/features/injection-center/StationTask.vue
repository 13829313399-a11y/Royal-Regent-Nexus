<script setup lang="ts">
import { type Line, format, time } from './model'
import { deliveryTitle, type LinkKind } from './overview'

const props = defineProps<{
  row: Line
  current?: boolean
  identifier?: string
  changed?: string
  linked?: boolean
}>()
const emit = defineEmits<{
  detail: [row: Line]
  relate: [row: Line, kind: LinkKind]
}>()
function description() {
  const r = props.row
  return [
    r.name,
    r.mold,
    r.tool && r.tool !== r.mold && '实物 ' + r.tool,
    r.bill,
    props.identifier || r.sku,
    r.color,
    r.powder,
    r.material,
    '欠 ' + format(r.left) + ' 啤',
    r.slot?.start && '开工 ' + time(r.slot.start),
    deliveryTitle(r),
    props.changed,
  ]
    .filter(Boolean)
    .join(' · ')
}
</script>

<template>
  <div class="ic-job" :class="{ 'is-related': linked }" :title="description()">
    <div class="ic-job-top">
      <button
        class="ic-job-name"
        @click.stop="emit('detail', row)"
        :aria-label="['查看', row.mold, row.name, identifier, '明细'].filter(Boolean).join(' ')"
      >
        <b v-if="current && row.status === '生产中'" class="ic-running">生产中</b>
        <b v-else-if="row.urgent" class="ic-urgent">急</b>
        <span v-if="identifier" class="ic-task-identifier">{{ identifier }}</span>
        <span>{{ row.name || row.mold }}</span>
      </button>
      <span class="ic-job-material">{{
        [row.color, row.material].filter(Boolean).join(' · ')
      }}</span>
    </div>
    <div class="ic-job-id">
      <button @click.stop="emit('relate', row, 'mold')" :aria-label="'关联工模 ' + row.mold">
        <i
          v-if="changed"
          class="ic-draft-dot"
          :title="'未发布 · ' + changed"
          aria-label="未发布调整"
        />{{ row.mold }}
      </button>
      <button @click.stop="emit('relate', row, 'bill')" :aria-label="'关联单号 ' + row.bill">
        {{ row.bill }}
      </button>
    </div>
  </div>
</template>
