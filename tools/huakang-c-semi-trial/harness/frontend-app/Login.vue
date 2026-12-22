<script setup lang="ts">
import {ref} from 'vue'
import {useAuthStore} from '@/stores/auth'
import {useRouter,useRoute} from 'vue-router'
import {resolvePostLoginRedirect} from '@/lib/postLoginRedirect'
const auth=useAuthStore(),router=useRouter(),route=useRoute(),username=ref('supervisor'),password=ref(''),error=ref('')
async function login(){try{error.value='';await auth.login({username:username.value,password:password.value});password.value='';await router.push(route.query.redirect ? resolvePostLoginRedirect(router,route.query.redirect) : '/modules/pmc-warehouse/semi-finished-warehouse/overview?factory=huakang-c')}catch(e){error.value=String((e as Error).message)}}
</script>
<template><main style="max-width:420px;margin:60px auto;padding:24px"><h1>R3 隔离模拟身份登录</h1><p>真实 FastAPI /api/auth/login</p><form @submit.prevent="login"><label>账号<input aria-label="账号" v-model="username" required /></label><br><label>密码<input aria-label="密码" type="password" v-model="password" required /></label><br><button type="submit">登录</button><p role="alert">{{error}}</p></form></main></template>
