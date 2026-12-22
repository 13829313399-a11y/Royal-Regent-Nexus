import { createApp, h, ref, watch } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory, RouterView } from 'vue-router'
import { warehouseOperationsRoutes } from '@/features/warehouse-operations/routes'
import { useAuthStore } from '@/stores/auth'
import Login from './Login.vue'
import { installUnauthorizedSessionHandler } from '@/lib/sessionExpiryHandler'
import { installIdentitySync } from '@/lib/identitySync'
import '@/style.css'
const pinia=createPinia()
const router=createRouter({history:createWebHistory(),routes:[...warehouseOperationsRoutes,{path:'/login',name:'login',component:Login,meta:{requiresAuth:false}},{path:'/',redirect:'/login'},{path:'/modules/pmc-warehouse',redirect:'/modules/pmc-warehouse/semi-finished-warehouse/overview?factory=huakang-c'}]})
const boundary=ref(0)
const app=createApp({render:()=>auth?.isConfirmingSession ? h('p',{role:'status'},'正在核对身份，暂停显示原业务') : h(RouterView,{key:boundary.value})})
app.use(pinia);app.use(router)
const auth=useAuthStore()
installUnauthorizedSessionHandler(router,pinia)
installIdentitySync(router,pinia)
watch(()=>auth.currentUser?.id,(id,old)=>{if(id!==old)boundary.value++})
router.beforeEach(async to=>{if(to.path==='/login')return true;if(to.meta.requiresAuth&&!await auth.ensureSession())return '/login';return true})
app.mount('#app')
