<script setup lang="ts">
import { CraftObject, models } from './models'
import WorkshopObject from './WorkshopObject.vue'
import LeafPrint from './LeafPrint.vue'
import './objects.css'
defineProps<{ kind: string }>()
</script>
<template>
  <span class="mo" :data-kind="kind" aria-hidden="true">
    <span class="mo-space">
      <CraftObject v-if="models[kind]" :kind="kind" />
      <span v-else-if="kind === 'carton-mark-check'" class="mo-box">
        <i
          v-for="(side, i) in ['front', 'right', 'back', 'left']"
          :key="side"
          class="mo-wall"
          :class="'mo-' + side"
          :style="{ '--side': i }"
        >
          <i class="mo-flap"></i><i v-if="!i" class="mo-label"></i><i v-if="i === 1" class="mo-up">↑↑</i>
        </i>
        <i class="mo-slip"><LeafPrint :kind="kind" /></i>
      </span>
      <span v-else-if="kind === 'three-d-printing'" class="mo-machine">
        <i class="mo-feed"></i><i class="mo-spool"></i><i class="mo-rails"></i><i class="mo-bed"></i
        ><i class="mo-part"></i><i class="mo-head"><b></b></i><i class="mo-door"></i>
      </span>
      <WorkshopObject v-else-if="kind !== 'production-plan'" :kind="kind" />
      <span v-else class="mo-book">
        <i class="mo-boards"></i><i class="mo-ribbon"></i>
        <i class="mo-paper"><LeafPrint :kind="kind" /></i>
        <i class="mo-cover">
          <i class="mo-out">
            <i class="mo-stitch"></i>

            <i class="mo-bands"></i>
            <i class="mo-emblem">
              <svg viewBox="0 0 48 48" fill="none">
                <rect x="4" y="8" width="40" height="35" rx="6" fill="#f8fcff" />
                <path d="M4 17v-3q0-6 6-6h28q6 0 6 6v3" fill="#bbdcff" />
                <path d="M14 5v7M34 5v7" stroke="#ffcc66" stroke-width="4.5" stroke-linecap="round" />
                <path d="M11 23h11" stroke="#2565ce" stroke-width="4.5" stroke-linecap="round" />
                <path d="M18 30h14" stroke="#10a79d" stroke-width="4.5" stroke-linecap="round" />
                <path d="M27 37h10" stroke="#ed941d" stroke-width="4.5" stroke-linecap="round" />
              </svg>
            </i>
            <i class="mo-title-lines"></i>
          </i>
          <i class="mo-lining"><LeafPrint :kind="kind" left /></i>
        </i>
        <i v-for="i in 2" :key="i" class="mo-turn" :class="'mo-turn-' + i">
          <i class="mo-page-front"><LeafPrint :kind="kind" /></i>
          <i class="mo-page-back"><LeafPrint :kind="kind" left /></i>
        </i>
      </span>
    </span>
  </span>
</template>
