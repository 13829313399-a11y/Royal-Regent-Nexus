<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { ChartNoAxesCombined, ChevronDown, Boxes, ClipboardList, Factory, ShieldAlert } from '@lucide/vue'
import { overviewMetrics, factoryHeatmap, crossFactoryItems, moduleHealth } from '@/data/enterpriseMock'
import { registerAssistantTarget } from '@/features/assistant/anchors'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'
defineProps<{ title: string }>()
const auth = useAuthStore(),
  app = useAppStore()
const expanded = ref(true),
  factories = ref<HTMLElement>()
const key = computed(() =>
  auth.currentUser?.id ? 'rrn:home:examples:' + encodeURIComponent(auth.currentUser.id) : '',
)
watch(
  key,
  (k) => {
    expanded.value = true
    try {
      if (k) expanded.value = localStorage.getItem(k) !== 'closed'
    } catch {
      /* Storage is optional. */
    }
  },
  { immediate: true, flush: 'sync' },
)
function toggle() {
  expanded.value = !expanded.value
  try {
    if (key.value) localStorage.setItem(key.value, expanded.value ? 'open' : 'closed')
  } catch {
    /* In-memory preference. */
  }
}
const unregister = registerAssistantTarget({
  helpId: 'portal.dashboard.factories',
  element: () => factories.value ?? null,
  async reveal() {
    expanded.value = true
    await nextTick()
  },
})
onUnmounted(unregister)
const icons = [ClipboardList, Factory, ShieldAlert, Boxes]
</script>
<template>
  <section class="av-examples" data-yl-help="portal.dashboard.examples" :aria-label="title">
    <h2>
      <button :aria-expanded="expanded" aria-controls="av-examples-body" @click="toggle">
        <ChartNoAxesCombined />运营态势预览 <span>静态示例视图 · 非实时数据</span><ChevronDown class="av-caret" />
      </button>
    </h2>
    <div v-show="expanded" id="av-examples-body">
      <h3 class="sr-only">{{ title }}</h3>
      <div class="av-metrics">
        <article v-for="(metric, i) in overviewMetrics" :key="metric.label" :data-tone="metric.tone">
          <component :is="icons[i]" aria-hidden="true" />
          <h4>{{ metric.label }}</h4>
          <strong>{{ metric.value }}</strong>
          <p>{{ metric.detail }}</p>
        </article>
      </div>
      <section ref="factories" class="av-panel av-factories" data-yl-help="portal.dashboard.factories">
        <h3>厂区运行态势 <small>示例 · 仅展示有样例的厂区</small></h3>
        <div>
          <article
            v-for="f in factoryHeatmap"
            :key="f.factoryId"
            :data-tone="f.statusTone"
            :data-current="app.activeFactoryId === f.factoryId"
          >
            <div class="av-dial-score" role="img" :aria-label="f.name + ' ' + f.score + ' 分 / 100 · 示例'">
              <svg viewBox="0 0 64 64" aria-hidden="true">
                <circle cx="32" cy="32" r="27" />
                <circle cx="32" cy="32" r="27" pathLength="100" :stroke-dasharray="f.score + ' 100'" />
              </svg>
              <strong>{{ f.score }}</strong>
            </div>
            <div>
              <h4>{{ f.name }}</h4>
              <small>{{ f.status }} · 满分 100</small>
            </div>
            <p>{{ f.metrics }}</p>
            <small
              ><template v-for="(part, i) in f.summary.split(' · ')" :key="part"
                ><span v-if="i"> · </span><span class="whitespace-nowrap">{{ part }}</span></template
              ></small
            >
          </article>
        </div>
      </section>
      <div class="av-extras">
        <section class="av-panel">
          <h3>跨厂事项时间轴 <small>静态示例</small></h3>
          <ol>
            <li v-for="item in crossFactoryItems" :key="item.title" :data-tone="item.tone">
              <strong>{{ item.title }}</strong>
              <p>{{ item.meta }}</p>
            </li>
          </ol>
        </section>
        <section class="av-panel">
          <h3>部门模块健康度 <small>示例 · 百分比</small></h3>
          <div v-for="item in moduleHealth" :key="item.name" class="av-health" :data-tone="item.tone">
            {{ item.name }}
            <div
              role="progressbar"
              :aria-label="item.name + '模块健康度示例'"
              :aria-valuenow="item.value"
              aria-valuemin="0"
              aria-valuemax="100"
            >
              <i :style="{ width: item.value + '%' }" />
            </div>
            <strong>{{ item.value }}%</strong>
          </div>
        </section>
      </div>
    </div>
  </section>
</template>
