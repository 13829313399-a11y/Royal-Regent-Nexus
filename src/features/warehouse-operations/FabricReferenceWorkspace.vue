<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { BookOpen, RefreshCw } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { purchaseSearchKey } from './purchaseSearch'
import { departments, pastLinks, recentRecipients, uniqueNames, useOptions } from './fabricCatalog'
import { fabricCustomerInventoryApi } from '@/api/fabricCustomerInventory'

const props = defineProps<{ view: string }>()
const header = inject(purchaseSearchKey, undefined)
const search = header?.search ?? ref('')
const groups = computed(() => props.view === 'recipients')
const customers = computed(() => props.view === 'customers')
const title = computed(() => groups.value ? '领用部门与班组' : '客户资料')
const help = computed(() => groups.value ? '部门来自华康 C 成员目录。班组按已有委外领用记录对应，尚未确认归属的名称单独列出。'
  : '按原单上的客户名称查找，显示最多 60 个匹配名称。相似名称需人工核对。')
const orgs = useOptions('departments', departments, () => groups.value)
const history = useOptions('requests', recentRecipients, () => groups.value)
const links = useOptions('pastLinks', pastLinks, () => groups.value)
const names = useOptions('customer-search', () => fabricCustomerInventoryApi.suggestions(search.value.trim()), () => customers.value, () => search.value.trim())
const sources = [orgs, history, links, names]
const failed = computed(() => sources.some(source => source.failed.value))
const loading = computed(() => sources.some(source => source.loading.value))
const refresh = () => sources.forEach(source => source.reload())
const filter = ref('')
const choices = computed(() => groups.value ? ['部门', '已用去向', '待核对'] : [])
type Row = { name: string; category: string; link: string; source: string }
const rows = computed<Row[]>(() => {
  if (customers.value) return uniqueNames(names.items.value).map(name => ({ name, category: '客户名称', link: '客供来源、入库资料更正', source: '历史单据' }))
  const entries = links.items.value
  const departments = uniqueNames(orgs.items.value.map(d => d.name))
  const result = departments.map(name => ({ name, category: '部门', source: '华康 C 成员目录',
    link: uniqueNames(entries.filter(e => e.department === name).map(e => e.destination)).join('、') || '暂无已用去向' }))
  for (const name of uniqueNames(entries.map(e => e.destination))) result.push({ name, category: '已用去向', source: '委外领用',
    link: uniqueNames(entries.filter(e => e.destination === name).map(e => e.department)).join('、') })
  for (const name of history.items.value) if (!result.some(r => r.name === name)) {
    result.push({ name, category: '待核对', source: '领料申请', link: '尚未确认所属部门' })
  }
  return result
})
const shown = computed(() => rows.value.filter(row => (!filter.value || row.category === filter.value)
  && (customers.value || Object.values(row).join(' ').toLowerCase().includes(search.value.trim().toLowerCase()))))
const page = ref(0)
const limit = 12
watch([search, filter, rows], () => { page.value = 0 })
watch(() => header?.submitted.value, () => { if (customers.value) void names.reload() })
watch(search, value => { if (customers.value && !value) void names.reload() })
</script>

<template>
  <section class="reference-book" :aria-label="title">
    <div class="fabric-master-card-heading">
      <div><h2><BookOpen :size="18" />{{ title }}</h2><p>{{ help }}</p></div>
      <div class="fabric-master-tools">
        <select v-if="choices.length" v-model="filter" aria-label="筛选资料范围">
          <option value="">全部{{ groups ? '类别' : '业务' }}</option>
          <option v-for="item in choices" :key="item" :value="item">{{ item }}</option>
        </select>
        <Button v-if="groups || customers" size="sm" variant="outline" :disabled="loading" @click="refresh"><RefreshCw :size="14" />刷新</Button>
      </div>
    </div>
    <p v-if="failed" class="message" role="alert">部分资料暂时无法读取，请刷新重试。</p>
    <div class="records">
      <div class="record heading"><span>{{ customers ? '客户名称' : '部门 / 去向' }}</span><span>{{ customers ? '类别' : '类别' }}</span><span>来源</span><span>对应部门 / 去向</span></div>
      <div v-for="row in shown.slice(page * limit, (page + 1) * limit)" :key="row.category + row.name" class="record">
        <strong>{{ row.name }}</strong><span :class="{pending: row.category === '待核对'}">{{ row.category }}</span><span>{{ row.source }}</span><span>{{ row.link }}</span>
      </div>
    </div>
    <p class="message" v-if="!shown.length" role="status">{{ loading ? '正在读取资料…' : failed ? '暂时没有可显示的资料' : search || filter ? '没有匹配的资料' : '暂无记录' }}</p>
    <footer v-else><span>共 {{ shown.length }} 条</span>
      <template v-if="shown.length > limit"><Button variant="outline" size="sm" :disabled="!page" @click="page--">上一页</Button>
      <Button variant="outline" size="sm" :disabled="(page+1)*limit >= shown.length" @click="page++">下一页</Button></template>
    </footer>
  </section>
</template>

<style scoped>
.reference-book { font-size:14px; color:var(--foreground); }
.reference-book select { min-height:34px; border:1px solid var(--input); border-radius:7px; background:var(--background); padding:4px 10px; }
.record { display:grid; grid-template-columns:1.2fr .85fr 1fr 1.4fr; padding:13px 20px; gap:12px; border-bottom:1px solid var(--border); overflow-wrap:anywhere; align-items:center; }
.record.heading { background:var(--muted); font-size:12px; }
.record span,.message,footer { color:var(--muted-foreground); }
.record:hover:not(.heading) { background:var(--accent); }
.record .pending { color:#995813; }
.message,footer { padding:16px 20px; font-size:13px; }
footer { display:flex; gap:8px; align-items:center; }
footer span { margin-right:auto; }
@media(max-width:700px){
 .record.heading { display:none; }
 .record { grid-template-columns:minmax(0,1fr) auto; padding:14px 16px; gap:6px; }
 .record span { font-size:12px; }
 .record span:last-child { grid-column:1/-1; }
 .reference-book select { min-height:44px; }
}
</style>
