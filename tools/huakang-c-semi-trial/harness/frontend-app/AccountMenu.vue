<script setup lang="ts">
import {useAuthStore} from '@/stores/auth'
import {useRouter} from 'vue-router'
defineProps<{compact?:boolean}>()
const auth=useAuthStore(), router=useRouter()
async function signOut(){await auth.logout();await router.push('/login')}
</script>
<template><div class="r3-harness-account flex gap-2 items-center"><span data-testid="harness-identity">{{auth.currentUser?.display_name}}</span><button type="button" @click="signOut">退出模拟账号</button></div></template>

<style scoped>
@media(max-width:600px){.r3-harness-account{width:94px;max-width:94px;min-width:0;display:grid;gap:2px;justify-items:end}.r3-harness-account span{max-width:94px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11px}.r3-harness-account button{white-space:nowrap;font-size:11px}}
</style>
