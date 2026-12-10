<script setup lang="ts">
import { Check, Radio, RotateCw, ArrowLeft } from '@lucide/vue'
import PassageChart from './PassageChart.vue'
defineProps<{ name: string; mode: 'checking' | 'mounting' | 'error'; error?: string }>()
defineEmits<{ retry: []; back: [] }>()
const steps = ['账号权限核验', '厂区侧车服务连接', '挂载跨境工作区']
</script>
<template>
  <section class="connection-stage">
    <div class="connection-panel">
      <header>
        <span>
          <Radio :size="14" />
          服务连接
        </span>
        <small>GATEWAY / {{ name }}</small>
      </header>
      <template v-if="mode === 'error'">
        <svg class="signal" viewBox="0 0 140 75" fill="none" aria-hidden="true">
          <path d="M4 59h38l9-13 7 7 8-36 10 43h12m9-1h39" stroke="#ebb770" stroke-width="2" />
          <path d="m81 17 14 11-9 6 15 12" stroke="#f1b889" stroke-dasharray="3 3" />
          <circle cx="70" cy="38" r="32" stroke="#eac295" opacity=".35" />
        </svg>
        <h2>工作区暂不可用</h2>
        <p role="alert">{{ error || '请登录后重新进入业务部。' }}</p>
        <div class="actions">
          <button @click="$emit('retry')">
            <RotateCw :size="15" />
            重新连接
          </button>
          <button @click="$emit('back')">
            <ArrowLeft :size="15" />
            返回业务部
          </button>
        </div>
      </template>
      <template v-else>
        <PassageChart :origin="'河源 · ' + name" moving />
        <h2>{{ mode === 'checking' ? '正在连接印尼走货工作区' : '正在打开跨境工作区' }}</h2>
        <p role="status">
          {{
            mode === 'checking'
              ? '正在核对当前账号权限及厂区服务状态…'
              : '已核对权限及服务，正在等待工作区文档载入…'
          }}
        </p>
        <ol>
          <li
            v-for="(step, i) in steps"
            :key="step"
            :class="{ done: mode === 'mounting' && i < 2, active: mode === 'checking' ? i < 2 : i === 2 }"
          >
            <b>
              <Check v-if="mode === 'mounting' && i < 2" :size="13" />
              <template v-else>{{ i + 1 }}</template>
            </b>
            {{ step }}
          </li>
        </ol>
      </template>
    </div>
  </section>
</template>
<style scoped>
.connection-stage {
  min-height: 0;
  flex: 1;
  display: grid;
  place-items: center;
  overflow: auto;
  padding: clamp(12px, 3vw, 48px);
  background: radial-gradient(ellipse at center, #15413f, #081f25 74%);
  color: #e2f2ee;
}
.connection-panel {
  margin: auto;
  width: min(100%, 620px);
  padding: clamp(18px, 3vw, 32px);
  border: 1px solid #416763;
  border-radius: 9px;
  background: linear-gradient(145deg, #113238, #0c272e);
  box-shadow: 0 18px 60px #00101455;
}
.connection-panel header,
.connection-panel header span,
.actions,
.actions button,
ol,
li,
li b {
  display: flex;
  align-items: center;
}
.connection-panel header {
  justify-content: space-between;
  border-bottom: 1px solid #355552;
  padding-bottom: 12px;
  color: #a6d3c9;
  font-size: 13px;
  gap: 8px;
}
.connection-panel header span,
.actions button {
  gap: 7px;
}
.connection-panel small {
  font:
    10px ui-monospace,
    monospace;
  letter-spacing: 0.08em;
}
.connection-panel h2 {
  margin: 16px 0 7px;
  font-size: clamp(20px, 3vw, 27px);
  font-weight: 650;
}
.connection-panel p {
  color: #b7d4ce;
  font-size: 14px;
  overflow-wrap: anywhere;
}
.signal {
  height: 76px;
  margin-top: 25px;
}
ol {
  padding: 16px 0 0;
  flex-wrap: wrap;
  gap: 12px;
}
li {
  color: #96ada8;
  gap: 6px;
  font-size: 12px;
}
li b {
  justify-content: center;
  width: 22px;
  height: 22px;
  border: 1px solid #4e6c6c;
  border-radius: 100%;
  font:
    12px ui-monospace,
    monospace;
}
.active b {
  color: #ffdb96;
  border-color: #9d814e;
}
.done b {
  background: #286557;
  color: #b7f4d9;
}
.actions {
  gap: 10px;
  margin-top: 22px;
  flex-wrap: wrap;
}
.actions button {
  border-radius: 6px;
  padding: 8px 14px;
  background: #91e6cc;
  color: #073129;
  font-weight: 600;
  cursor: pointer;
}
.actions button + button {
  background: transparent;
  color: #cae5dc;
  border: 1px solid #4d746e;
}
.actions button:focus-visible {
  outline: 2px solid #f1c98d;
  outline-offset: 3px;
}
</style>
