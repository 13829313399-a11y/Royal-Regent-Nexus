import { beforeEach,afterEach,describe,it,expect,vi } from 'vitest'
import { mount,flushPromises,type VueWrapper } from '@vue/test-utils'
import { createPinia,setActivePinia } from 'pinia'
import { reactive } from 'vue'
import SemiFeeWorkspace from '../SemiFeeWorkspace.vue'
const apis=vi.hoisted(()=>({view:vi.fn(),submit:vi.fn(),download:vi.fn(),catalog:vi.fn()}))
vi.mock('@/api/semiFees',()=>({semiFeesApi:{view:apis.view,submit:apis.submit,download:apis.download}}))
vi.mock('@/api/semiMaster',()=>({semiMasterApi:{catalog:apis.catalog}}))
const model=vi.hoisted(()=>({auth:undefined as any}))
vi.mock('@/stores/auth',()=>({useAuthStore:()=>model.auth}))
let w:VueWrapper|undefined
const report=(source:string)=>({revision:4,rows:[{id:source,task_id:'T',task_no:source,source_no:source,source_line:'001',item_code:'00017',item_name:'虚构物料',unit:'只',quantity:'7',kind:'NORMAL',business_date:'2026-08-01',
 processor:'模拟加工方',processor_id:'P',rate:'2.5',amount:'17.50',free:false,quote_id:'Q',price_basis:'明确按实际点收',pricing_basis:'按实际点收（待检不等于合格）',quality_status:'PENDING_INSPECTION',price_date:'2026-08-01',confirmed:false,reversed:false}],
 pending_count:0,known_signed_amount:'17.50',confirmed_payable:'0',processing_amount:'17.50',deduction_amount:'0',quotes:[],tasks:[],events:[],permissions:{read:true,maintain:true,confirm:true}})
beforeEach(()=>{
 vi.resetAllMocks();sessionStorage.clear()
 model.auth=reactive({currentUser:{id:'supervisor-a'},authorizationVersion:1,isConfirmingSession:false,role:'supervisor',
   can:(permission:string)=>model.auth.role==='supervisor'||permission==='semi_operations:read'})
 apis.catalog.mockResolvedValue({records:[]})
 const pinia=createPinia();setActivePinia(pinia)
 w=mount(SemiFeeWorkspace,{attachTo:document.body,global:{plugins:[pinia],stubs:{RouterLink:{template:'<a><slot /></a>'}}}})
})
afterEach(()=>{w?.unmount();sessionStorage.clear()})
describe('R4 fee scope',()=>{
 it('does not show a late old fee response after switching employee and read rights',async()=>{
  let resolveOld:(v:unknown)=>void=()=>{}
  apis.view.mockImplementationOnce(()=>new Promise(resolve=>{resolveOld=resolve}))
  await w!.findAll('button').find(b=>b.text()==='查看加工费用')!.trigger('click')
  model.auth.currentUser={id:'keeper-b'};model.auth.role='keeper';model.auth.authorizationVersion++
  await flushPromises()
  resolveOld(report('OLD-PRIVATE'));await flushPromises()
  expect(w!.text()).not.toContain('OLD-PRIVATE')
  expect(w!.text()).not.toContain('确认应付')
  apis.view.mockResolvedValue(report('NEW-ORDER'));model.auth.role='supervisor';model.auth.currentUser={id:'supervisor-c'};model.auth.authorizationVersion++
  await flushPromises()
  expect(w!.text()).toContain('NEW-ORDER')
  expect(w!.text()).not.toContain('OLD-PRIVATE')
  expect(w!.text()).toContain('点收时待检（非合格）')
  expect(apis.submit).not.toHaveBeenCalled()
 })
 it('keeps archived original read-only and does not allow payable confirmation',async()=>{
  apis.view.mockResolvedValue({...report('ARCHIVE-01'),archive_status:'ARCHIVED',archive_current:true,archive_version:'V1',month:'2026-08'})
  await w!.setProps({month:'2026-08',archiveVersion:'V1'})
  await w!.findAll('button').find(b=>b.text()==='查看加工费用')!.trigger('click');await flushPromises()
  expect(w!.text()).toContain('当前有效费用签时原件')
  expect(w!.findAll('button').some(b=>b.text()==='确认应付')).toBe(false)
  expect(w!.findAll('button').some(b=>b.text()==='导出费用明细')).toBe(true)
  expect(apis.submit).not.toHaveBeenCalled()
 })
})
