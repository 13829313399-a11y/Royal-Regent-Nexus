import { expect,it } from 'vitest'
import { exactPackaging, outerCount, packagingChanged } from '../packagingMatch'
import { scheduleBatchConfigurations,batchPaperPreview } from '../scheduleBatch'
import type { MasterRecord } from '@/api/cartonMaster'
const box=(n:number,quality='A33')=>({packaging_type:'外箱',paper_quality:quality,specification:'30*20*15',dimension_unit:'cm',unit:'个',usage_quantity:n})
const record=(id:string,count:number,code='00731',status:'ACTIVE'|'INACTIVE'='ACTIVE',quality='A33')=>({id,code,status,kind:'CONFIG',customer_code:'',revision:1,data:{product_name:'',lines:[box(count,quality)]},preferred:false,maintained:true,sources:[],updated_at:''} as MasterRecord)
it('exact full code and outer count; never prefer first, name, prefix or inactive',()=>{
 const r=[record('a',3),record('b',12),record('c',3,'00731 X'),record('d',3,'00731','INACTIVE'),record('e',3,'00731','ACTIVE','B33')]
 expect(exactPackaging(r,'00731',3).map(x=>x.id)).toEqual(['a','e'])
 expect(exactPackaging(r,'00731',12).map(x=>x.id)).toEqual(['b'])
 expect(exactPackaging(r,'00731 X',3).map(x=>x.id)).toEqual(['c'])
 expect(exactPackaging(r,'00731',6)).toEqual([])
 expect(exactPackaging(r,'00731',null)).toEqual([])
 expect(exactPackaging(r,'731',3)).toEqual([])
 expect(outerCount([box(3),box(12)])).toBeNull()
 expect(packagingChanged(r[0]!,[box(3)],'测试名称')).toBe(true)
 expect(packagingChanged({...r[0]!,data:{...r[0]!.data,product_name:'已知'}},[box(3)],'合同不同品名')).toBe(false)
})
it('compares the actual parent and allowance independently of API key order and per-order overrides', () => {
  const current = record('two-boxes', 10)
  const second = { ...box(24), packaging_type: 'Z型箱' }
  const card = { ...box(1), packaging_type: '啤卡', specification: '20*10', unit: '张', usage_quantity: null }
  current.data.lines.push(second, {
    ...card, quantity_rule: { carton_line_no: 2, manual_quantity: null, mode: 'PER_CARTON', per_carton_quantity: '3.0000' },
  })
  const changed = (parent: number | null, count: string | number | null) => packagingChanged(current, [
    box(10), second, { ...card, quantity_rule: {
      mode: 'PER_CARTON', carton_line_no: parent, per_carton_quantity: count, manual_quantity: 17,
    } },
  ], '')
  expect(changed(2, 3)).toBe(false)
  expect(changed(2, '3.0')).toBe(false)
  expect(changed(1, 3)).toBe(true)
  expect(changed(2, '3.0001')).toBe(true)
  expect(changed(null, 3)).toBe(true)
  expect(changed(2, null)).toBe(true)
})
it('mixed batch each row independently matches and computes its own amounts',()=>{
 const rows=[record('a',3),record('b',12)]
 const three={item_no:'00731',carton_rule:'3',quantity:1500} as any
 const twelve={item_no:'00731',carton_rule:'12',quantity:900} as any
 expect(scheduleBatchConfigurations(rows,three,true).map(x=>x.id)).toEqual(['a'])
 expect(scheduleBatchConfigurations(rows,twelve,true).map(x=>x.id)).toEqual(['b'])
 expect(batchPaperPreview(three,[box(3),{...box(3),packaging_type:'啤卡',unit:'张',usage_quantity:null,quantity_rule:{mode:'PER_CARTON',carton_line_no:1,per_carton_quantity:1}}]).map(p=>p.actual)).toEqual([500,500])
 expect(batchPaperPreview(twelve,[box(12)]).map(p=>p.actual)).toEqual([75])
})
