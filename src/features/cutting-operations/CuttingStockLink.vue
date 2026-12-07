<script setup lang="ts">
import { inject } from 'vue'
import { RouterLink, routerKey, type RouteLocationRaw } from 'vue-router'
import { navigateStockLocation } from './location'

defineOptions({inheritAttrs:false})
const props=defineProps<{to:RouteLocationRaw}>()
const emit=defineEmits<{follow:[]}>()
const router=inject(routerKey,undefined)
function follow(event:MouseEvent){
  if(!router||event.defaultPrevented||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return
  event.preventDefault()
  emit('follow')
  navigateStockLocation(router,current=>{
    const {path,query,hash}=router.resolve(props.to)
    return {path,hash,query:{...query,stock_q:current.stock_q,stock_page:current.stock_page,stock_positive:current.stock_positive}}
  })
}
</script>

<template>
  <RouterLink :to="to" custom v-slot="{href}">
    <a v-bind="$attrs" :href="href" @click="follow"><slot /></a>
  </RouterLink>
</template>
