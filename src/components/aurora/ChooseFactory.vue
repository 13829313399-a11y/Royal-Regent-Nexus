<script setup lang="ts">
import { ArrowRight } from '@lucide/vue'
import { factoryContexts } from '@/data/enterpriseMock'
import { useAppStore } from '@/stores/app'
import FactoryPicker from './FactoryPicker.vue'
import { useFactorySwitch } from './switchFactory'
defineProps<{ expanded?: boolean }>()
const app = useAppStore(),
  choose = useFactorySwitch()
const factories = factoryContexts
  .filter((f) => f.id !== 'group')
  .sort((a, b) => Number(b.id === 'huaxing') - Number(a.id === 'huaxing'))
</script>
<template>
  <button v-if="app.activeFactoryId !== 'group'" class="av-confirm" @click="choose(app.activeFactoryId)">
    确认使用{{ app.activeFactory.shortName }}
  </button>
  <div v-else-if="expanded" class="av-factory-list" role="group" aria-label="选择业务厂区">
    <button v-for="factory in factories" :key="factory.id" type="button" @click="choose(factory.id)">
      {{ factory.name }}<ArrowRight :size="17" aria-hidden="true" />
    </button>
  </div>
  <FactoryPicker v-else prompt :items="factories" value="group" @select="choose" />
</template>
