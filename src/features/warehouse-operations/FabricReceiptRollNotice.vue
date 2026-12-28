<script setup lang="ts">
import type { ReceiptRollCheck } from '@/api/fabricReceiving'

defineProps<{ check?: ReceiptRollCheck; unavailable: boolean }>()
</script>

<template>
  <div class="receipt-roll-notice" aria-live="polite">
    <p v-for="message in check?.duplicates" :key="message" class="fabric-intake-error">{{ message }}</p>
    <p v-for="message in check?.warnings" :key="message" class="fabric-intake-alert" role="note">{{ message }}</p>
    <p v-if="unavailable" role="status">暂未读到卷号预查结果，保存时会再次核对。</p>
  </div>
</template>

<style scoped>
.receipt-roll-notice { max-height: min(18dvh, 130px); overflow: auto; overflow-wrap: anywhere; }
.receipt-roll-notice .fabric-intake-alert { padding-top: 0; }
</style>
