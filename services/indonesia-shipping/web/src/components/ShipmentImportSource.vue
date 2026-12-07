<script setup lang="ts">
import { ref } from 'vue'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent, PopoverClose } from 'reka-ui'
import { FileSearch, X } from '@lucide/vue'
import type { ShipmentImportSource, ShipmentSourceCell } from '../api/client'
defineProps<{ source?: ShipmentImportSource }>()
const all = ref(false)
const populated = (v: ShipmentSourceCell) => (v.value != null && v.value !== '') || !!v.formula || !!v.error
</script>
<template>
  <PopoverRoot v-if="source">
    <PopoverTrigger class="data-link" aria-label="查看原表资料">
      <FileSearch :size="14" />
      原表资料
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent class="ship-source" :side-offset="6" aria-label="原表资料">
        <header>
          <strong>{{ source.sheet }} · 第 {{ source.row }} 行</strong>
          <PopoverClose aria-label="关闭原表资料"><X :size="16" /></PopoverClose>
        </header>
        <p>
          {{ source.file || 'Excel' }} · {{ source.cells.length }} 列，{{ source.cells.filter(populated).length }}
          列有内容。原始缓存用于核对，公式不会执行，整柜设置不会被覆盖。
        </p>
        <label>
          <input name="show-empty-import-columns" v-model="all" type="checkbox" />
          显示空白列
        </label>
        <table>
          <thead>
            <tr>
              <th>位置</th>
              <th>原表字段</th>
              <th>原表内容</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="cell in all ? source.cells : source.cells.filter(populated)"
              :key="cell.address + cell.label"
            >
              <td>{{ cell.address }}</td>
              <td>{{ cell.label }}</td>
              <td>
                {{
                  cell.error ? '公式无有效结果' : cell.display || (cell.value == null ? '—' : String(cell.value))
                }}
                <small v-if="cell.formula">源公式 {{ cell.formula }}</small>
              </td>
            </tr>
          </tbody>
        </table>
        <details v-if="source.context.length">
          <summary>表头备注及设置</summary>
          <div v-for="cell in source.context" :key="cell.address">
            {{ cell.address }} · {{ cell.error ? '公式无有效结果' : cell.display }}
          </div>
        </details>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
