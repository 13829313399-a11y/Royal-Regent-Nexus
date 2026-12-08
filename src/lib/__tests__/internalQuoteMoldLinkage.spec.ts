import { describe, expect, it } from 'vitest'
import { linkEngineeringMolding, normalizeEngineeringMoldIdentities } from '../internalQuoteMoldLinkage'
import { canonicalizeMoldingReferences, moldingMaterialOptions, selectedMoldingMaterial } from '../internalQuoteMoldingReferences'
import { normalizeInternalQuotePayload, type EngineeringPayload, type MoldingPayload } from '../internalQuoteSectionPayload'

const engineering = (molds: unknown[]) => normalizeInternalQuotePayload('engineering', { molds }) as unknown as EngineeringPayload
const molding = (injection_lines: unknown[] = []) => normalizeInternalQuotePayload('molding', { injection_lines }) as unknown as MoldingPayload

describe('stable whole mold linkage', () => {
  it('keeps the larger EDU default and an edited machine through form reloads', () => {
    const src = engineering([{ mold_id: 'm1', edu_runs: [{ id: 'shot', item: '球',
      machine_code: '7A-9A', machine_tons: '80T', parts: [] }] }])
    const prices = { machine_prices: [
      { range: '4A-6A', machine: '80T', shift_price_hkd: 940 },
      { range: '7A-9A', machine: '80T', shift_price_hkd: 1050 },
    ] }
    const draft = linkEngineeringMolding(src, molding(), 'huaxing')
    const first = draft.injection_lines[0]!
    first.machine_name = '80T'
    canonicalizeMoldingReferences(draft, prices)
    expect(first.machine_code).toBe('7A-9A')
    first.machine_code = '4A-6A'
    const reloaded = linkEngineeringMolding(src, molding(draft.injection_lines), 'huaxing')
    expect(reloaded.injection_lines[0]).toMatchObject({ machine_code: '4A-6A', engineering_machine_hint: '7A-9A' })
    src.molds[0]!.edu_runs![0]!.machine_code = '18A'
    expect(linkEngineeringMolding(src, reloaded, 'huaxing').injection_lines[0]!.machine_code).toBe('4A-6A')
    first.machine_code = '7A-9A'
    expect(linkEngineeringMolding(src, draft, 'huaxing').injection_lines[0]!.machine_code).toBe('18A')
  })

  it.each([
    ['导电PP', ['导电'], '导电'],
    ['导电', ['导电', '加强'], '导电'],
    ['导电PP', ['导电', '加强'], ''],
    ['未登记', ['导电'], '未登记'],
    ['导电PP', ['导电PP', '导电'], '导电PP'],
  ] as const)('binds the quote grade on a legacy linked row (%s, %j)', (grade, grades, expected) => {
    const src = engineering([{ mold_id: 'm1', material_type: '导电PP' }])
    const draft = molding([{ engineering_mold_id: 'm1', material: '导电PP', grade }])
    const snapshot = { material_prices: Object.fromEntries(grades.map(value => [`导电PP|${value}`, 11.6])) }
    const saved = linkEngineeringMolding(src, draft, 'huaxing', snapshot)
    expect(linkEngineeringMolding(src, saved).injection_lines[0]).toMatchObject({
      material: '导电PP', grade: expected, material_choice_for: ['', '导电PP'],
    })
  })
  it.each([
    ['C-PP', 'C-PP', '5090T'], ['C-PP', '透明PP', '5090T'],
    ['C-ABS', 'C-ABS', 'TR558/920'], ['C-ABS', '透明ABS', 'TR558/920'],
  ])('retains the selected %s grade through repeated engineering refreshes', (hint, material, grade) => {
    for (const sourceField of ['material', 'material_type']) {
      const source = engineering([{ mold_id: 'resin-mold', item: '船身', [sourceField]: hint,
        net_weight_g: 75, quantity: 2, target_output: 14142.8571 }])
      const selected = molding([{ engineering_mold_id: 'resin-mold', material, grade, quantity: 3,
        target_output: 14142.8571, sets: 2, net_weight_g: 75 }])
      const saved = linkEngineeringMolding(source, selected)
      const refreshed = linkEngineeringMolding(source, saved)
      expect(refreshed.injection_lines[0]).toMatchObject({ material, grade, quantity: 3,
        target_output: 14142.8571, sets: 2, net_weight_g: 75 })
      expect(refreshed.injection_lines[0]!.engineering_synced_fields).not.toContain('grade')
      expect(selected.injection_lines[0]).toMatchObject({ material, grade })
    }
  })

  it('keeps an explicit price pair through save and clears it when the engineering resin changes', () => {
    const source = engineering([{ mold_id: 'm1', material_type: '导电PP', net_weight_g: 34 }])
    const draft = linkEngineeringMolding(source, molding())
    Object.assign(draft.injection_lines[0]!, { material: '1#PP', grade: '7032 E3', material_choice_for: [] })
    const saved = linkEngineeringMolding(source, molding(draft.injection_lines))
    expect(saved.injection_lines[0]).toMatchObject({ material: '1#PP', grade: '7032 E3', material_choice_for: ['', '导电PP'] })
    source.molds[0]!.net_weight_g = 35
    expect(linkEngineeringMolding(source, saved).injection_lines[0]).toMatchObject({ grade: '7032 E3', net_weight_g: 35 })
    source.molds[0]!.material_type = 'PVC'
    const changed = linkEngineeringMolding(source, saved).injection_lines[0]!
    expect(changed).toMatchObject({ material: 'PVC', grade: '' })
    expect(changed.material_choice_for).toBeUndefined()
  })

  it.each(['C-PP', 'C-ABS'])('clears a legacy %s family-as-grade for explicit frozen selection', hint => {
    const source = engineering([{ mold_id: 'resin-mold', material_type: hint }])
    const selected = molding([{ engineering_mold_id: 'resin-mold', material: hint, grade: hint,
      engineering_synced_fields: ['grade'] }])
    expect(linkEngineeringMolding(source, selected).injection_lines[0]).toMatchObject({ material: hint, grade: '' })
    selected.injection_lines[0]!.grade = 'unknown-explicit-grade'
    expect(linkEngineeringMolding(source, selected).injection_lines[0]!.grade).toBe('unknown-explicit-grade')
    selected.injection_lines[0]!.material = hint === 'C-PP' ? 'PP' : 'ABS'
    expect(linkEngineeringMolding(source, selected).injection_lines[0]).toMatchObject({ material: hint, grade: '' })
  })

  it('selects the sole frozen grade and requires a new choice after engineering changes to a multi-grade resin', () => {
    const snapshot = { material_prices: { 'ABS|750SW': '6.5', '1#PP|A': '6', '1#PP|B': '7', '透明ABS|TR558/920': '10.07' } }
    const source = engineering([{ mold_id: 'm1', item: '公仔头', material_type: 'ABS' }])
    let draft = linkEngineeringMolding(source, molding())
    canonicalizeMoldingReferences(draft, snapshot)
    expect(draft.injection_lines[0]).toMatchObject({ material: 'ABS', grade: '750SW' })
    source.molds[0]!.material_type = 'PP'
    draft = linkEngineeringMolding(source, draft)
    canonicalizeMoldingReferences(draft, snapshot)
    expect(draft.injection_lines[0]).toMatchObject({ material: 'PP', grade: '' })
    Object.assign(draft.injection_lines[0]!, { material: '1#PP', grade: 'B' })
    draft = linkEngineeringMolding(source, draft)
    canonicalizeMoldingReferences(draft, snapshot)
    expect(draft.injection_lines[0]).toMatchObject({ material: '1#PP', grade: 'B' })
    source.molds[0]!.material_type = '透明ABS'
    draft = linkEngineeringMolding(source, draft)
    canonicalizeMoldingReferences(draft, snapshot)
    expect(draft.injection_lines[0]).toMatchObject({ material: '透明ABS', grade: 'TR558/920' })
  })

  it('retains explicit unknown grades and does not guess a missing resin family', () => {
    const draft = molding([{ material: 'ABS', grade: 'unknown' }, { material: '', grade: '' }, { material: 'PP', grade: '' }])
    canonicalizeMoldingReferences(draft, { material_prices: { 'ABS|750SW': '6.5', '1#PP|A': '6' } })
    expect(draft.injection_lines).toMatchObject([{ material: 'ABS', grade: 'unknown' }, { material: '', grade: '' }, { material: '1#PP', grade: 'A' }])
  })

  it('retains the group cost once and carries real children after rename/reorder', () => {
    const source = normalizeEngineeringMoldIdentities(engineering([{ mold_id: 'm1', item: '外壳', mold_no: 'A', net_weight_g: 100, parts: [{ part_id: 'p1', name: '左', unit_net_weight_g: 40 }, { part_id: 'p2', name: '右', unit_net_weight_g: 60 }] }]))
    const first = linkEngineeringMolding(source, molding())
    source.molds[0]!.mold_no = 'B'
    source.molds[0]!.parts.reverse()
    const next = linkEngineeringMolding(source, first)
    expect(next.injection_lines).toHaveLength(1)
    expect(next.injection_lines[0]).toMatchObject({ line_id: 'injection:m1', mold_no: 'B', net_weight_g: 100, cost_scope: 'whole_mold', engineering_parts: [{ part_id: 'p2', unit_net_weight_g: 60 }, { part_id: 'p1', unit_net_weight_g: 40 }] })
    expect(first.injection_lines[0]!.mold_no).toBe('A')
  })
  it('preserves orphan department work for explicit resolution and keeps independent rows', () => {
    const linked = linkEngineeringMolding(engineering([{ mold_id: 'm1', item: '外壳' }]), molding([{ item: '独立', engineering_sync_disabled: true }]))
    const removed = linkEngineeringMolding(engineering([]), linked)
    expect(removed.injection_lines).toHaveLength(2)
    expect(removed.injection_lines[0]!.engineering_source_missing).toBe(true)
    expect(removed.injection_lines[1]!.item).toBe('独立')
  })
  it('never matches opaque ABS to transparent ABS or substitutes an unknown grade', () => {
    const references = [{ material: 'ABS', grade: '750', priceHkdLb: 8 }, { material: '透明ABS', grade: '750', priceHkdLb: 12 }, { material: '1#PP', grade: '7032 E3', priceHkdLb: 6.8 }]
    expect(selectedMoldingMaterial({ material: 'PP', grade: '7032 E3' }, references)?.material).toBe('1#PP')
    expect(moldingMaterialOptions({ material: 'ABS', grade: '' }, references)).toHaveLength(1)
    expect(selectedMoldingMaterial({ material: 'ABS', grade: 'unknown' }, references)).toBeUndefined()
    expect(selectedMoldingMaterial({ material: 'ABS', grade: '' }, references)).toBeUndefined()
  })
  it('keeps detached values and suppression identity through reload, source edits and deletion', () => {
    const source = engineering([{ mold_id: 'm1', item: '外壳', mold_no: 'A', net_weight_g: 100, parts: [{ part_id: 'p1', name: '左' }] }])
    const draft = linkEngineeringMolding(source, molding())
    const detached = draft.injection_lines[0]!
    detached.engineering_sync_disabled = true
    detached.engineering_synced_fields = []
    detached.engineering_parts = []
    delete detached.cost_scope
    detached.item = '独立外壳'
    detached.net_weight_g = 77
    const expected = JSON.parse(JSON.stringify(detached))
    const reloaded = molding(JSON.parse(JSON.stringify(draft.injection_lines)))
    source.molds[0]!.item = '改名'
    source.molds[0]!.mold_no = 'B'
    source.molds[0]!.net_weight_g = 999
    source.molds[0]!.parts[0]!.name = '新部件'
    const refreshed = linkEngineeringMolding(source, reloaded)
    expect(refreshed.injection_lines).toHaveLength(1)
    expect(refreshed.injection_lines[0]).toMatchObject(expected)
    expect(refreshed.injection_lines[0]!.engineering_parts).toEqual([])
    expect(refreshed.injection_lines[0]!.cost_scope).toBeUndefined()
    refreshed.injection_lines[0]!.engineering_source_missing = true
    const removed = linkEngineeringMolding(engineering([]), refreshed)
    expect(removed.injection_lines[0]!.engineering_source_missing).toBeUndefined()
    const added = linkEngineeringMolding(engineering([{ mold_id: 'm2', item: '新模具' }]), removed)
    expect(added.injection_lines).toHaveLength(2)
    expect(added.injection_lines.map((row) => row.line_id)).toEqual(['injection:m2', 'injection:m1'])
    expect(added.injection_lines[1]).toMatchObject(expected)
  })
  it('matches detached stable mold identity and keeps copies without source identity independent', () => {
    const source = engineering([{ mold_id: 'm1', item: '外壳', mold_no: 'A' }])
    const detached = molding([{ line_id: 'kept', engineering_mold_id: 'm1', engineering_source_key: 'legacy-key', engineering_sync_disabled: true, item: '独立', net_weight_g: 77, engineering_parts: [] }])
    expect(linkEngineeringMolding(source, detached).injection_lines).toEqual(detached.injection_lines)
    const linked = linkEngineeringMolding(source, molding())
    linked.injection_lines.push(molding([{ line_id: 'manual-copy', engineering_sync_disabled: true, item: '复制', mold_no: 'A', net_weight_g: 77 }]).injection_lines[0]!)
    source.molds[0]!.item = '改名'
    const refreshed = linkEngineeringMolding(source, linked)
    expect(refreshed.injection_lines).toHaveLength(2)
    expect(refreshed.injection_lines[0]!.item).toBe('改名')
    expect(refreshed.injection_lines[1]).toMatchObject({ line_id: 'manual-copy', item: '复制', net_weight_g: 77 })
  })
  it('migrates a genuine detached legacy source key when stable IDs are first allocated', () => {
    const legacy = engineering([{ mold_no: 'M1', item: '外壳', net_weight_g: 100 }])
    const draft = linkEngineeringMolding(legacy, molding())
    const row = draft.injection_lines[0]!
    expect(row.engineering_mold_id).toBeUndefined()
    expect(row.engineering_source_key).toBe('mold-no:M1#1')
    Object.assign(row, { line_id: 'legacy-line', engineering_sync_disabled: true, engineering_synced_fields: [], engineering_parts: [], item: '独立', net_weight_g: 77 })
    const adopted = normalizeEngineeringMoldIdentities(legacy)
    const savedEngineering = engineering(JSON.parse(JSON.stringify(adopted.molds)))
    expect(savedEngineering.molds[0]!.legacy_source_key).toBe('mold-no:M1#1')
    const saved = linkEngineeringMolding(savedEngineering, molding(JSON.parse(JSON.stringify(draft.injection_lines))))
    expect(saved.injection_lines).toHaveLength(1)
    expect(saved.injection_lines[0]).toMatchObject({ line_id: 'legacy-line', engineering_mold_id: adopted.molds[0]!.mold_id, engineering_source_key: `mold-id:${adopted.molds[0]!.mold_id}`, item: '独立', net_weight_g: 77, engineering_parts: [] })
    const withoutLineId = molding(JSON.parse(JSON.stringify(draft.injection_lines)))
    delete withoutLineId.injection_lines[0]!.line_id
    expect(linkEngineeringMolding(savedEngineering, withoutLineId).injection_lines[0]!.line_id).toBe(`injection:${adopted.molds[0]!.mold_id}`)
    savedEngineering.molds[0]!.mold_no = 'renamed'
    savedEngineering.molds[0]!.net_weight_g = 999
    const renamed = linkEngineeringMolding(savedEngineering, saved)
    expect(renamed.injection_lines).toEqual(saved.injection_lines)
    expect(linkEngineeringMolding(engineering([]), renamed).injection_lines).toEqual(saved.injection_lines)
    const manual = molding([{ line_id: 'copy', mold_no: 'M1', item: '独立', engineering_sync_disabled: true }])
    expect(linkEngineeringMolding(adopted, manual).injection_lines).toHaveLength(2)
  })
  it('blocks duplicate legacy associations without inventing replacement rows and clears resolved conflicts', () => {
    const adopted = normalizeEngineeringMoldIdentities(engineering([{ mold_no: 'M1', item: '外壳' }]))
    const first = { line_id: 'legacy-1', engineering_source_key: 'mold-no:M1#1', engineering_sync_disabled: true, item: '独立1' }
    const second = { ...first, line_id: 'legacy-2', item: '独立2' }
    const ambiguous = linkEngineeringMolding(adopted, molding([first, second]))
    expect(ambiguous.injection_lines.map((row) => row.line_id)).toEqual(['legacy-1', 'legacy-2'])
    expect(ambiguous.injection_lines.every((row) => row.engineering_linkage_conflict)).toBe(true)
    const reloaded = molding(JSON.parse(JSON.stringify(ambiguous.injection_lines)))
    expect(reloaded.injection_lines.every((row) => row.engineering_linkage_conflict)).toBe(true)
    const resolved = linkEngineeringMolding(adopted, molding([reloaded.injection_lines[0]]))
    expect(resolved.injection_lines).toHaveLength(1)
    expect(resolved.injection_lines[0]!.engineering_linkage_conflict).toBeUndefined()
    const duplicateAliases = engineering([{ ...adopted.molds[0], mold_id: 'a' }, { ...adopted.molds[0], mold_id: 'b' }])
    const conflict = linkEngineeringMolding(duplicateAliases, molding([first]))
    expect(conflict.injection_lines).toHaveLength(1)
    expect(conflict.injection_lines[0]!.engineering_linkage_conflict).toBe(true)
    expect(linkEngineeringMolding(engineering([]), conflict).injection_lines[0]!.engineering_linkage_conflict).toBeUndefined()
    const stable = linkEngineeringMolding(adopted, molding()).injection_lines[0]!
    const mixed = linkEngineeringMolding(adopted, molding([first, stable]))
    expect(mixed.injection_lines).toHaveLength(2)
    expect(mixed.injection_lines.every((row) => row.engineering_linkage_conflict)).toBe(true)
  })
})


it('keeps an unselected molding department empty until engineering prefill is explicitly resumed', () => {
  const source = engineering([{ mold_id: 'm1', item: '外壳', net_weight_g: 100 }])
  const blank = normalizeInternalQuotePayload('molding', { engineering_prefill_paused: true }) as unknown as MoldingPayload
  expect(linkEngineeringMolding(source, blank).injection_lines).toEqual([])
  const reloaded = normalizeInternalQuotePayload('molding', JSON.parse(JSON.stringify(blank))) as unknown as MoldingPayload
  expect(linkEngineeringMolding(source, reloaded).injection_lines).toEqual([])
  reloaded.engineering_prefill_paused = false
  expect(linkEngineeringMolding(source, reloaded).injection_lines).toHaveLength(1)
  expect(blank.injection_lines).toEqual([])
})
