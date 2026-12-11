import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'
import { checkHelp } from './check-assistant-help.mjs'

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rr-help-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  function write(file, content) {
    const name = path.join(root, file)
    fs.mkdirSync(path.dirname(name), { recursive: true })
    fs.writeFileSync(name, content)
  }
  write('src/router/index.ts', "const routes = [{ path: '/home', name: 'home', component: Home }, { path: '/old', redirect: { name: 'retired' } }] // name: 'removed'")
  write('shared/assistant-help/schema.json', fs.readFileSync(new URL('../shared/assistant-help/schema.json', import.meta.url)))
  write('field.ts', 'subtotal')
  const article = { id: 'a', module_id: 'sales', title: 'A', kind: 'field', audience: 'internal', route_names: ['home'], anchor_id: 'a', summary: 'A', content: 'A', field_keys: ['subtotal'], source_refs: [{ path: 'field.ts', symbol: 'subtotal', sha256: createHash('sha256').update('subtotal').digest('hex') }], knowledge_version: '1', verified_commit: 'fixture', status: 'verified' }
  const save = entries => write('shared/assistant-help/modules/mixed.json', JSON.stringify(entries))
  save([article])
  return { root, write, article, save }
}

test('the optional check reports hash drift and strict mode fails within the selected module', t => {
  const { root, article, save } = fixture(t)
  const stale = { ...article, id: 'b', module_id: 'print', source_refs: [{ ...article.source_refs[0], sha256: 'f'.repeat(64) }] }
  save([article, stale])
  assert.equal(checkHelp(root).ok, true)
  assert.equal(checkHelp(root).drift.length, 1)
  assert.equal(checkHelp(root, { strict: true }).ok, false)
  assert.equal(checkHelp(root, { strict: true, module: 'sales' }).ok, true)
  assert.equal(checkHelp(root, { strict: true, module: 'print' }).ok, false)
  assert.equal(checkHelp(root, { module: 'typo' }).ok, false)
})

test('bad formats, fields, route and source references remain hard failures', t => {
  const { root, article, save, write } = fixture(t)
  for (const override of [{ title: '' }, { steps: [{}] }, { route_names: ['missing'] }, { route_names: ['retired'] }, { route_names: ['removed'] }, { field_keys: ['absent'] }, { source_refs: [] },
    ...[{ sha256: 'x' }, { symbol: 'absent' }, { path: '../outside' }, { path: 'missing.ts' }].map(ref => ({ source_refs: [{ ...article.source_refs[0], ...ref }] }))]) {
    save([{ ...article, ...override }])
    assert.equal(checkHelp(root).ok, false, JSON.stringify(override))
  }
  save([article, article])
  assert.equal(checkHelp(root).ok, false)
  write('shared/assistant-help/modules/mixed.json', '[')
  assert.equal(checkHelp(root).ok, false)
})
