<script setup lang="ts">
import UserAvatar from '@/components/common/UserAvatar.vue'
import type { PresenceState } from '@/api/directory'
defineProps<{ name: string; avatar?: string; presence?: PresenceState | null; large?: boolean }>()
</script>
<template>
  <span class="connect-avatar" :class="{ 'connect-avatar--large': large }">
    <UserAvatar :name="name" :src="avatar" :size="large ? 'xl' : 'md'" shape="rounded" />
    <i
      v-if="presence"
      :data-presence="presence"
      :aria-label="{ online: '在线', away: '最近在线', offline: '离线' }[presence]"
    />
  </span>
</template>
