<script setup lang="ts">
import { CircleAlert, CircleCheck, Info, X } from '@lucide/vue'
import { notices, dismissToast } from './toast'
</script>
<template>
  <Teleport to="body">
    <div class="notice-host">
      <div
        v-for="n in notices"
        :key="n.id"
        class="indo-notice"
        :data-tone="n.tone"
        :role="n.tone === 'error' ? 'alert' : 'status'"
      >
        <component
          :is="n.tone === 'success' ? CircleCheck : n.tone === 'info' ? Info : CircleAlert"
          :size="18"
          aria-hidden="true"
        />
        <span>{{ n.text }}</span>
        <button type="button" aria-label="关闭通知" @click="dismissToast(n.id)"><X :size="15" /></button>
      </div>
    </div>
  </Teleport>
</template>
