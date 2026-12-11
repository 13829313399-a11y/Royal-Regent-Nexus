<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { useAppStore } from '@/stores/app'

const app = useAppStore()
const phase = ref<'idle' | 'loading' | 'finish'>('idle')
const flight = ref(0)
let timer: ReturnType<typeof setTimeout> | undefined
// Follow the router's real start/end signal. The moving light carries no numeric percentage.
// Navigation never waits for the tail to fade. A new trip cancels the previous fade.
watch(
  () => app.isRouteLoading,
  (loading) => {
    clearTimeout(timer)
    if (loading) {
      flight.value++
      phase.value = 'loading'
    } else if (phase.value === 'loading') {
      phase.value = 'finish'
      timer = setTimeout(() => {
        phase.value = 'idle'
      }, 520)
    }
  },
  { immediate: true, flush: 'sync' },
)
onBeforeUnmount(() => clearTimeout(timer))
</script>
<template>
  <div class="dn-route-light" aria-hidden="true" :data-phase="phase">
    <div v-if="phase !== 'idle'" :key="flight" class="dn-beam"><i /></div>
  </div>
</template>
<style>
.dn-route-light {
  --trail: #00806f;
  --edge: #02d6ae;
  --tip: #9bffed;
  height: 3px;
  position: relative;
  pointer-events: none;
  overflow: clip;
  overflow-clip-margin: 0;
}
.dn-route-light:not([data-phase='idle']) {
  overflow: visible;
}
.dn-beam {
  position: absolute;
  inset: 0;
  overflow: clip;
  /* Leave room for the soft light without creating horizontal scroll or shifting the header. */
  height: 25px;
  top: -11px;
}
.dn-beam i {
  position: absolute;
  top: 11px;
  left: 0;
  width: 100%;
  height: 3px;
  border-radius: 0 5px 5px 0;
  background: linear-gradient(
    90deg,
    transparent 0%,
    var(--trail) 30%,
    var(--edge) 79%,
    var(--tip) 97%,
    white 100%
  );
  box-shadow: 0 0 5px #00c89855;
  transform: translate3d(-14%, 0, 0);
  transition: transform 1.65s cubic-bezier(0.09, 0.63, 0.19, 0.99);
}
@starting-style {
  .dn-beam i {
    transform: translate3d(-101%, 0, 0);
  }
}
.dn-beam i::before {
  content: '';
  position: absolute;
  right: 0;
  top: 50%;
  width: clamp(80px, 16vw, 260px);
  height: 20px;
  transform: translateY(-50%);
  background: radial-gradient(ellipse at 95% 50%, #35ffcd85, transparent 68%);
  animation: dn-flare 1.3s ease-in-out infinite alternate;
}
.dn-beam i::after {
  content: '';
  position: absolute;
  right: 0;
  top: 50%;
  transform: translate(32%, -50%);
  width: 8px;
  height: 6px;
  border-radius: 100%;
  background: white;
  box-shadow:
    0 0 0 1px var(--edge),
    0 0 4px 2px var(--tip),
    0 0 12px 4px var(--edge);
}
.dn-route-light[data-phase='finish'] .dn-beam {
  opacity: 0;
  transition: opacity 0.24s 0.25s ease-out;
}
.dn-route-light[data-phase='finish'] i {
  transform: translate3d(0, 0, 0);
  transition: transform 0.35s cubic-bezier(0.19, 0.72, 0.32, 1);
}
@keyframes dn-flare {
  to {
    opacity: 0.44;
  }
}
.app-shell[data-home-motion='off'] .dn-route-light .dn-beam i {
  transform: none;
  transition: none;
  background: #00856e;
  box-shadow: none;
}
.app-shell[data-home-motion='off'] .dn-route-light .dn-beam i::before,
.app-shell[data-home-motion='off'] .dn-route-light .dn-beam i::after {
  display: none;
}
@media (prefers-reduced-motion: reduce) {
  .dn-route-light .dn-beam i {
    transform: none;
    transition: none;
    background: #00856e;
    box-shadow: none;
  }
  .dn-beam i::before,
  .dn-beam i::after {
    display: none;
  }
}
</style>
