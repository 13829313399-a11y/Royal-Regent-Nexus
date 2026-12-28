<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, Plus } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { WarehouseLocation } from '@/api/warehouseOperations'

const props = defineProps<{
  all: WarehouseLocation[]
  visible: WarehouseLocation[]
  manage: boolean
  allowAdd?: boolean
}>()
defineEmits<{ add: [warehouse: string]; edit: [item: WarehouseLocation] }>()
const folded = ref<string[]>([])
const groups = computed(() => {
  const visible = new Set(props.visible.map((x) => x.id))
  const data = new Map<string, { name: string; items: WarehouseLocation[]; total: number; active: number }>()
  for (const bin of props.all) {
    let group = data.get(bin.warehouse)
    if (!group) {
      group = { name: bin.warehouse, items: [], total: 0, active: 0 }
      data.set(bin.warehouse, group)
    }
    group.total++
    if (bin.status === 'ACTIVE') group.active++
    if (visible.has(bin.id)) group.items.push(bin)
  }
  const collator = new Intl.Collator('zh-CN', { numeric: true })
  return [...data.values()]
    .filter((g) => g.items.length)
    .map((g) => ({ ...g, items: g.items.sort((a, b) => collator.compare(a.code, b.code)) }))
})
function fold(name: string) {
  folded.value = folded.value.includes(name) ? folded.value.filter((n) => n !== name) : [...folded.value, name]
}
</script>
<template>
  <div class="semi-bin-groups">
    <section v-for="(g, i) in groups" :key="g.name">
      <header>
        <button
          type="button"
          :aria-expanded="!folded.includes(g.name)"
          :aria-controls="'semi-bins-' + i"
          @click="fold(g.name)"
        >
          <strong>{{ g.name }}</strong
          ><ChevronDown aria-hidden="true" :size="15" />
          <span
            >{{ g.total }} 个仓位 · {{ g.active }} 个启用<span v-if="g.items.length !== g.total">
              · 显示 {{ g.items.length }} 个</span
            ></span
          >
        </button>
        <Button
          v-if="manage && allowAdd !== false"
          variant="ghost"
          size="sm"
          class="add"
          :aria-label="g.name + ' 添加仓位'"
          @click="$emit('add', g.name)"
          ><Plus :size="15" />添加仓位</Button
        >
      </header>
      <div v-show="!folded.includes(g.name)" :id="'semi-bins-' + i" class="bins">
        <component
          v-for="b in g.items"
          :key="b.id"
          :is="manage ? 'button' : 'div'"
          :type="manage ? 'button' : undefined"
          class="bin"
          :class="{ off: b.status !== 'ACTIVE' }"
          :aria-label="
            manage
              ? '维护状态 ' + b.warehouse + ' ' + b.code + ' ' + (b.status === 'ACTIVE' ? '启用' : '停用')
              : undefined
          "
          @click="manage && $emit('edit', b)"
        >
          <b>{{ b.code }}</b
          ><span
            >{{ b.status === 'ACTIVE' ? '启用' : '停用'
            }}{{ b.status !== 'ACTIVE' && b.usage?.stock_batches ? ' · 有余货' : '' }}</span
          >
        </component>
      </div>
    </section>
    <p v-if="!groups.length" role="status">{{ all.length ? '没有匹配的仓位。' : '暂无仓位。' }}</p>
  </div>
</template>
<style scoped>
.semi-bin-groups {
  padding: 14px var(--semi-gutter) 20px;
  display: grid;
  gap: 12px;
  font-size: 13px;
}
section {
  border: 1px solid var(--border);
  border-radius: 9px;
  min-width: 0;
}
header,
header > button:first-child,
.bin {
  display: flex;
  align-items: center;
  gap: 8px;
  justify-content: space-between;
}
header {
  padding: 7px 12px;
  background: var(--muted);
  border-radius: 9px 9px 0 0;
  flex-wrap: wrap;
}
header > button:first-child {
  flex-wrap: wrap;
  min-height: 30px;
  justify-content: start;
  text-align: left;
  overflow-wrap: anywhere;
}
header button[aria-expanded='false'] svg {
  transform: rotate(-90deg);
}
strong {
  font-size: 15px;
}
span {
  font-size: 12px;
  color: var(--muted-foreground);
}
.bins {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(175px, 100%), 1fr));
  gap: 9px;
  padding: 12px;
  border-top: 1px solid var(--border);
}
.bin {
  min-height: 44px;
  border-radius: 6px;
  padding: 8px 12px;
  border: 1px solid var(--border);
  text-align: left;
}
.bin b {
  font-size: 14px;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
}
.bin span {
  white-space: nowrap;
  display: flex;
  align-items: center;
  gap: 5px;
}
.bin span::before {
  content: '';
  width: 6px;
  height: 6px;
  background: var(--primary);
  border-radius: 50%;
}
.off span::before {
  background: var(--muted-foreground);
}
.off {
  color: var(--muted-foreground);
}
button.bin:hover {
  background: var(--accent);
  border-color: var(--primary);
}
button {
  cursor: pointer;
}
button:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.add {
  color: var(--primary);
}
@media (max-width: 520px) {
  .bins {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    padding: 8px;
  }
  .bin {
    padding: 7px 8px;
    flex-wrap: wrap;
    gap: 3px;
  }
}
</style>
