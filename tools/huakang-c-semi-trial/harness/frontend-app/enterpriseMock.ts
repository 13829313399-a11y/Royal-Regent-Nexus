// Peripheral shell fixtures only: labels and empty approval list; no warehouse data or permissions.
export type Tone='teal'|'blue'|'amber'|'red'|'slate'|'green'
export type DepartmentId=string
export type ModuleDepartmentId=string
export type FactoryContextId=string
export type ProductionFactoryContextId=string
export const approvalRows: {id:string}[]=[]
export const departments=[{id:'overview',name:'总览'},{id:'pmc-warehouse',name:'模拟仓库'},{id:'engineering',name:'工程'}]
export const factoryContexts=[{id:'group',name:'模拟集团'},{id:'huakang-c',name:'华康 C'},{id:'huakang-a',name:'华康 A'},{id:'huaxing',name:'模拟华兴'}]
export const productionFactoryContextIds=factoryContexts.filter(x=>x.id!=='group').map(x=>x.id)
export const isFactoryContextId=(id:unknown)=>typeof id==='string'&&factoryContexts.some(x=>x.id===id)
