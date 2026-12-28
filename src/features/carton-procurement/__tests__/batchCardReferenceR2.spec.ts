import { describe,expect,it } from 'vitest'
import { overridesAfterPaperRemoval,batchPaperPreview,restoreBatchPaperMode,restoreBatchRowPaperMode,newBatchCardRule,batchCartonParents,batchCartonChoiceLines,batchCartonReferenceError,removeBatchCartonPaper,type BatchPaper } from '../scheduleBatch'
const source={quantity:100,carton_rule:'10/20'} as any
const paper=(packaging_type:string,unit='个'):BatchPaper=>({packaging_type,paper_quality:'A33',specification:'30*20*15',dimension_unit:'cm',unit,usage_quantity:null})
const both=(reversed:boolean)=>reversed?[paper('内箱'),paper('外箱')]:[paper('外箱'),paper('内箱')]
const card=(parent:number|null):BatchPaper=>({...paper('啤卡','张'),quantity_rule:{mode:'PER_CARTON',carton_line_no:parent,per_carton_quantity:1}})
describe('PACK-R2 mixed batch carton parent',()=>{
 for(const reversed of [false,true]){
  it('two-box add and switch start unselected; explicit outer 5 and inner 10: '+(reversed?'内外':'外内'),()=>{
   const boxes=both(reversed)
   // New blank paper uses the same legal parent function as a type switch.
   expect(newBatchCardRule(boxes).carton_line_no).toBeNull()
   const lines=[...boxes,{...paper('啤卡','张'),quantity_rule:{mode:'PACKING',manual_quantity:17} as const}]
   restoreBatchPaperMode(lines,2)
   expect(lines[2]!.quantity_rule?.carton_line_no).toBeNull()
   expect(lines[2]!.quantity_rule?.manual_quantity).toBeNull()
   expect(batchCartonParents(lines,2)).toEqual([1,2])
   expect(batchCartonReferenceError(lines)).toContain('请选择有效的对应纸箱')
   expect(batchPaperPreview(source,lines)[2]?.error).toBe('请选择对应纸箱')
   const outer=lines.findIndex(l=>l.packaging_type==='外箱')+1,inner=lines.findIndex(l=>l.packaging_type==='内箱')+1
   lines[2]!.quantity_rule={mode:'PER_CARTON',carton_line_no:outer,per_carton_quantity:1}
   restoreBatchPaperMode(lines,2)
   expect(lines[2]!.quantity_rule?.carton_line_no).toBe(outer)
   expect(batchPaperPreview(source,lines)[2]?.actual).toBe(5)
   lines[2]!.quantity_rule={mode:'PER_CARTON',carton_line_no:inner,per_carton_quantity:1}
   restoreBatchPaperMode(lines,2)
   expect(lines[2]!.quantity_rule?.carton_line_no).toBe(inner)
   expect(batchPaperPreview(source,lines)[2]?.actual).toBe(10)
   expect(batchCartonReferenceError(lines)).toBe('')
   console.log(reversed?'内外':'外内','未选 → 外5张 → 内10张')
  })
 }
 it('one real independent box only; no box/box marked per-carton cannot default; selector keeps original line number',()=>{
  const rows=[{...paper('平卡','张'),quantity_rule:{mode:'PACKING'} as const},paper('外箱'),paper(''),{...paper('内箱'),quantity_rule:{mode:'PER_CARTON'} as const},paper('啤卡','张')]
  expect(batchCartonParents(rows,4)).toEqual([2])
  expect(newBatchCardRule(rows,4).carton_line_no).toBe(2)
  const projected=batchCartonChoiceLines(rows)
  expect(projected.map(l=>l.packaging_type)).toEqual(rows.map(l=>l.packaging_type))
  expect(projected.map((l,i)=>l.quantity_rule?.mode!=='PER_CARTON'&&i!==4?i+1:null).filter(Boolean)).toEqual([2])
  expect(rows[0]!.quantity_rule?.mode).toBe('PACKING') // projection does not alter source
  expect(newBatchCardRule([paper('平卡'),paper('')]).carton_line_no).toBeNull()
  expect(newBatchCardRule([paper('外箱')],0).carton_line_no).toBeNull()
 })
  it('keeps extra cartons separate from the schedule count and filters independently counted cards', () => {
    const lines = [
      paper('外箱'), { ...paper('Z型箱'), usage_quantity: 24 },
      { ...paper('平卡', '张'), usage_quantity: 10 }, card(2),
    ]
    expect(batchCartonParents(lines, 3)).toEqual([1, 2])
    expect(newBatchCardRule(lines, 3).carton_line_no).toBeNull()
    expect(batchCartonReferenceError(lines)).toBe('')
    expect(batchPaperPreview({ ...source, carton_rule: '10' }, lines).map(row => row.actual)).toEqual([10, 5, 10, 5])
    lines[1]!.packaging_type = '外箱用啤卡'
    expect(batchCartonParents(lines, 3)).toEqual([1])
    expect(batchCartonReferenceError(lines)).toContain('第 4 项')
    expect(batchPaperPreview({ ...source, carton_rule: '10' }, lines)[3]!.error).toBe('请选择对应纸箱')
  })
 it('explicit valid choice retained, bad self/card references clear and never silently rebind',()=>{
  const rows=[paper('外箱'),paper('内箱'),{...paper('平卡'),quantity_rule:{mode:'PACKING'} as const},card(2)]
  rows[3]!.quantity_rule={mode:'PER_CARTON',carton_line_no:2,per_carton_quantity:2,manual_quantity:93}
  restoreBatchPaperMode(rows,3)
  expect(rows[3]!.quantity_rule).toMatchObject({carton_line_no:2,per_carton_quantity:2,manual_quantity:null})
  expect(batchPaperPreview(source,rows)[3]?.actual).toBe(20)
  for(const invalid of [3,4,9]){
   rows[3]!.quantity_rule={mode:'PER_CARTON',carton_line_no:invalid,per_carton_quantity:1}
   expect(batchCartonReferenceError(rows)).not.toBe('')
   restoreBatchPaperMode(rows,3)
   expect(rows[3]!.quantity_rule?.carton_line_no).toBeNull()
  }
  const unique=[paper('外箱'),card(2)]
  restoreBatchPaperMode(unique,1)
  expect(unique[1]!.quantity_rule?.carton_line_no).toBeNull()
 })
 it('moves notes, weights and quantities with surviving papers, clearing only the invalid parent quantity', () => {
  const rows = [paper('内箱'), paper('外箱'), card(2)]
  const overrides = [
    {line_no: 1, manual_quantity: 10}, {line_no: 2, manual_quantity: 12, net_weight_kg: 3, gross_weight_kg: 4},
    {line_no: 3, manual_quantity: 39, process_note: '保留配卡备注'},
  ]
  expect(overridesAfterPaperRemoval(rows, 0, overrides)).toEqual([
    {...overrides[1], line_no: 1}, {...overrides[2], line_no: 2},
  ])
  expect(overridesAfterPaperRemoval(rows, 1, overrides)).toEqual([
    overrides[0], {line_no: 2, process_note: '保留配卡备注'},
  ])
  expect(overrides[2]?.manual_quantity).toBe(39)
 })
 it('deleting the selected box unbinds without jumping to remaining box; deleting other box remaps same selected box',()=>{
  for(const reversed of [false,true]){
   const selected=both(reversed).findIndex(l=>l.packaging_type==='外箱')
   const rows=[...both(reversed),{...card(selected+1),quantity_rule:{...card(selected+1).quantity_rule!,manual_quantity:99}}]
   removeBatchCartonPaper(rows,selected)
   expect(rows[1]!.quantity_rule?.carton_line_no).toBeNull()
   expect(rows[1]!.quantity_rule?.manual_quantity).toBeNull()
   expect(batchCartonReferenceError(rows)).not.toBe('')
   const keep=[...both(reversed),card(selected+1)]
   removeBatchCartonPaper(keep,1-selected)
   expect(keep[0]!.packaging_type).toBe('外箱')
   expect(keep[1]!.quantity_rule?.carton_line_no).toBe(1)
   expect(batchPaperPreview(source,keep)[1]?.actual).toBe(5)
  }
 })
 it('inner -> card -> inner clears embedded and row manual override; dependent child does not jump to other box',()=>{
  const rows=[paper('外箱'),{...paper('内箱'),quantity_rule:{mode:'PACKING',manual_quantity:19} as const},card(2)]
  const untouched={line_no:1,manual_quantity:5},inner={line_no:2,manual_quantity:27},dependent={line_no:3,manual_quantity:32}
  rows[1]!.packaging_type='啤卡'
  let overrides=restoreBatchRowPaperMode(rows,1,[untouched,inner,dependent])
  expect(rows[1]!.quantity_rule).toMatchObject({mode:'PER_CARTON',carton_line_no:1,manual_quantity:null})
  expect(rows[2]!.quantity_rule?.carton_line_no).toBeNull()
  expect(overrides).toEqual([untouched])
  rows[1]!.quantity_rule={mode:'PER_CARTON',carton_line_no:1,per_carton_quantity:1,manual_quantity:77}
  rows[1]!.packaging_type='内箱'
  overrides=restoreBatchRowPaperMode(rows,1,[...overrides,{line_no:2,manual_quantity:88}])
  expect(rows[1]!.quantity_rule).toEqual({mode:'PACKING'})
  expect(rows[1]!.usage_quantity).toBeNull()
  expect(batchPaperPreview(source,rows,overrides)[1]?.actual).toBe(10)
  expect(rows[2]!.quantity_rule?.carton_line_no).toBeNull()
  expect(overrides).toEqual([untouched])
 })
})
