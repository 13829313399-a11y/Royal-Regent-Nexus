<script setup lang="ts">
import { ShieldAlert } from '@lucide/vue'
import { useAuth } from '../auth/useAuth'
import { nexusBase, nexusBusinessUrl } from '../deployment'
import IndoButton from '../components/ui/IndoButton.vue'
const auth = useAuth()
</script>
<template>
  <main class="access-wrap">
    <section class="access-panel" role="alert">
      <ShieldAlert class="access-mark" />
      <p class="kicker">WORKSPACE ACCESS</p>
      <h1>{{ auth.session.value ? '暂无业务页权限' : '当前工作区无法进入' }}</h1>
      <p>
        {{
          auth.session.value
            ? '当前账号尚未获授具体业务页权限，请联系管理员分配印尼走货模块权限。'
            : '当前 Nexus 会话或印尼走货权限不可用，请返回业务部重新进入。'
        }}
      </p>
      <a v-if="nexusBase()" class="indo-btn" data-variant="primary" :href="nexusBusinessUrl()" target="_top">
        返回业务部
      </a>
      <IndoButton v-else @click="auth.logout">退出登录</IndoButton>
    </section>
  </main>
</template>
