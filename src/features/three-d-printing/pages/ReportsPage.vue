<script setup lang="ts">
import { computed } from 'vue'
import { Archive, Boxes, CalendarDays, Download, FileSpreadsheet, LockKeyhole, Wrench } from '@lucide/vue'
import { useWorkspaceContext } from '../context'
import TdpButton from '../components/TdpButton.vue'

const { canExport, saving, dateFrom, dateTo, exportWorkbook } = useWorkspaceContext()
const scope = computed(() => !dateFrom.value && !dateTo.value ? '全部日期' :
  (dateFrom.value || '最早记录') + ' 至 ' + (dateTo.value || '最新记录'))
const sheets = [
  { icon: FileSpreadsheet, title: '每日生产记录' },
  { icon: Boxes, title: '产品库' },
  { icon: Archive, title: '库存' },
  { icon: CalendarDays, title: '排期表' },
  { icon: Wrench, title: '维修记录' },
]
</script>
<template>
  <section class="panel-card export-panel">
    <form @submit.prevent="canExport && !saving && exportWorkbook()">
      <FileSpreadsheet :size="32" aria-hidden="true" />
      <h2>生产报表导出</h2>
      <p>选择每日生产记录的起止日期。留空可导出全部日期的记录。</p>
      <div class="date-range">
        <label>开始日期<input v-model="dateFrom" :max="dateTo" type="date" :disabled="!canExport || saving" /></label>
        <label>结束日期<input v-model="dateTo" :min="dateFrom" type="date" :disabled="!canExport || saving" /></label>
      </div>
      <TdpButton v-if="canExport" tone="primary" type="submit" :busy="saving">
        <template #icon><Download :size="16" /></template>{{ saving ? '正在生成…' : '导出 Excel' }}
      </TdpButton>
      <p v-else role="status" class="no-export"><LockKeyhole :size="16"/>当前账号没有报表导出权限。</p>
    </form>
    <aside>
      <h3>工作簿内容</h3>
      <ul>
        <li v-for="(sheet,index) in sheets" :key="sheet.title">
          <component :is="sheet.icon" :size="17" aria-hidden="true" />
          {{ sheet.title }}<strong>{{ !index ? scope : '不按日期筛选' }}</strong>
        </li>
      </ul>
      <p>导出文件包含业务资料，请按岗位授权保管。</p>
    </aside>
  </section>
</template>
<style scoped>
.export-panel { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); overflow: hidden; }
.export-panel form,.export-panel aside { padding: clamp(20px,2.5vw,40px); }
.export-panel form > svg { color: var(--primary); margin-bottom: 18px; }
.export-panel h2 { font-weight: 660; font-size: 21px; }
.export-panel p { font-size: 14px; color: var(--tdp-muted); margin-top: 10px; }
.date-range { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit,minmax(min(155px,100%),1fr)); margin: 26px 0; }
.date-range input { display: block; }
.export-panel aside { background: linear-gradient(135deg,#103d40,#085147); color: white; }
.export-panel h3 { font-weight: 600; font-size: 17px; }
.export-panel ul { margin: 12px 0 24px; }
.export-panel li { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding-block: 13px; font-size: 14px; border-bottom: 1px solid #ffffff2b; }
.export-panel li strong, .export-panel aside p { font-size: 13px; color: #bfdad9; font-weight: 500; }
.export-panel li strong { margin-left: auto; }
.export-panel li:first-child strong { color: #87ffdb; }
.export-panel .no-export { display: flex; align-items: center; gap: 8px; color: #8a480d; }
@media (max-width: 1023px) { .export-panel { grid-template-columns: minmax(0,1fr); } }
</style>
