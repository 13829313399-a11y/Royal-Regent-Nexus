<script setup lang="ts">
import { ref, watch } from 'vue'
import { Cpu, ChevronDown, ArrowRight, SlidersHorizontal } from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import { failure } from './dailyTypes'
import { stateName, hourMinute, type Candidates } from './assistTypes'
const props = defineProps<{
  api: PlanningApi
  demand: string
  plan: string | null
  revision: number
  asOf?: string
  editable: boolean
  candidate?: string | null
  mold?: string | null
  process?: string | null
}>()
const emit = defineEmits<{ choose: [machine: string] }>()
const offset = ref(0),
  data = ref<Candidates>(),
  loading = ref(false),
  error = ref(''),
  retry = ref(0)
watch(
  () => [props.demand, props.plan, props.candidate, props.mold, props.process],
  () => {
    offset.value = 0
  },
)
watch(
  () => [
    props.demand,
    props.plan,
    props.revision,
    props.asOf,
    props.candidate,
    props.mold,
    props.process,
    offset.value,
    retry.value,
  ],
  async (_, __, cleanup) => {
    let live = true
    cleanup(() => (live = false))
    data.value = undefined
    error.value = ''
    if (!props.demand) return
    loading.value = true
    try {
      const result = await props.api.post<Candidates>('/assist/recommendations', {
        demand_id: props.demand,
        as_of: props.asOf ?? null,
        candidate_id: props.candidate ?? null,
        plan_id: props.plan,
        mold_id: props.mold ?? null,
        process_version: props.process ?? null,
        offset: offset.value,
        limit: 6,
      })
      if (live) data.value = result
    } catch (e) {
      if (live) error.value = failure(e)
    } finally {
      if (live) loading.value = false
    }
  },
  { immediate: true },
)
</script>
<template>
  <section class="p3-match" aria-label="候选机台">
    <header>
      <h3><SlidersHorizontal :size="16" />机台推荐</h3>
      <small v-if="data">{{ offset + 1 }}–{{ Math.min(offset + 6, data.total) }} / {{ data.total }}</small>
    </header>
    <p v-if="loading" role="status">正在校验同厂机台及完整队列…</p>
    <p v-else-if="error" role="alert">{{ error }} <button @click="retry++">重试</button></p>
    <template v-if="data">
      <p class="p3-window-note">
        实体模 {{ data.mold_code || '待核' }} · {{ data.mold_version ? 'v' + data.mold_version : '待核'
        }}<br />工程 {{ data.process_code || '待核' }} ·
        {{ data.process_version_no ? 'v' + data.process_version_no : '待核' }}
      </p>
      <p v-if="!data.total">本厂暂无机台档案。</p>
      <details v-for="m in data.data" :key="m.resource_id" class="p3-match-item">
        <summary>
          <Cpu :size="14" /><strong>{{ m.code }}</strong
          ><span class="p3-verdict" :class="m.status">{{ stateName[m.status] }}</span
          ><ChevronDown :size="12" />
        </summary>
        <div class="p3-checks">
          <p>机台 {{ m.code }} · {{ m.version_no ? 'v' + m.version_no : '版本待核' }}</p>
          <p>
            {{ m.current ? '保留原队位' : '按队尾试排' }} #{{ m.sequence }} · 预计完工
            {{ hourMinute(m.forecast.end) }}
          </p>
          <div v-for="(c, i) in m.checks" :key="i" :class="c.status">
            <b>{{ c.rule }}</b
            ><span
              >{{ c.label }}<small>{{ c.reason }}</small></span
            >
          </div>
          <small v-if="m.blockers > 12">共 {{ m.blockers }} 项全队列阻断，可在方案差异中查阅。</small>
          <button
            v-if="editable"
            :disabled="m.status !== 'compatible'"
            @click="emit('choose', m.resource_id)"
          >
            在此机台预览 <ArrowRight :size="13" />
          </button>
        </div>
      </details>
      <footer v-if="data.total > 6">
        <button :disabled="!offset" @click="offset -= 6">上一组</button
        ><button :disabled="offset + 6 >= data.total" @click="offset += 6">下一组</button>
      </footer>
    </template>
  </section>
</template>
