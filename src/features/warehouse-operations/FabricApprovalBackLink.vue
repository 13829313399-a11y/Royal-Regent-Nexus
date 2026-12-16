<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ArrowLeft, History } from '@lucide/vue'
import { closingRoot } from '@/api/fabricMonthClose'
import { fabricApprovalLink, withApprovalFilters } from './fabricApprovalLinks'

const route = useRoute()
const from = computed(() => typeof route?.query?.from_approval === 'string' ? route.query.from_approval : '')
const monthReturn = computed(() => typeof route?.query?.month_return === 'string' && route.query.month_return.startsWith(closingRoot + '?') ? route.query.month_return : '')
const mode = computed(() => route?.query?.approval_mode === 'mine' ? 'mine' : route?.query?.approval_mode === 'review' ? 'review' : 'audit')
</script>

<template>
  <RouterLink v-if="monthReturn" class="fabric-approval-return" :to="monthReturn"><ArrowLeft :size="16" />返回月底交账</RouterLink>
  <RouterLink v-else-if="from" class="fabric-approval-return"
    :to="withApprovalFilters(fabricApprovalLink(mode, from), route.query)">
    <History :size="16" aria-hidden="true" />返回该审批记录
  </RouterLink>
</template>

<style scoped>
.fabric-approval-return { display: inline-flex; align-items: center; gap: 6px; color: var(--primary); font-size: .83rem; font-weight: 620; min-height: 34px; width: fit-content; }
.fabric-approval-return:hover { text-decoration: underline; }
</style>
