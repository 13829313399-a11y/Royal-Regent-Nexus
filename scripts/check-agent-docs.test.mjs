import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'
import { checkAgentDocs } from './check-agent-docs.mjs'

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rr-agent-docs-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  execFileSync('git', ['-C', root, 'init', '-q'])
  function write(file, text) {
    const name = path.join(root, file)
    fs.mkdirSync(path.dirname(name), { recursive: true })
    fs.writeFileSync(name, text)
  }
  fs.copyFileSync(new URL('../.gitignore', import.meta.url), path.join(root, '.gitignore'))
  for (const file of ['AGENTS.md', 'DESIGN.md', 'docs/frontend/WORKFLOWS.md', 'docs/frontend/UI_BRIEF_TEMPLATE.md']) write(file, '# Rules\n')
  write('PROJECT_MEMORY.md', '# Map\n[Topic](docs/project-memory/example.md#业务规则)\n')
  write('docs/project-memory/example.md', '# 业务规则\n[Contract](../business/demo-contract.md#api)\n')
  write('docs/business/demo-contract.md', '<a id="api"></a>\n## 合同\n[File](../../src/test.ts)\n')
  write('src/test.ts', 'export const field = 1\n')
  return { root, write, check: () => checkAgentDocs(root) }
}

test('follows live knowledge into contracts and reports missing targets or anchors without writing', t => {
  const f = fixture(t)
  assert.deepEqual(f.check().errors, [])
  f.write('docs/business/demo-contract.md', '## wrong\n[Missing](absent.ts)\n')
  const { errors } = f.check()
  assert.ok(errors.some(e => e.includes('Missing anchor') && e.includes('#api')))
  assert.ok(errors.some(e => e.includes('Missing target') && e.includes('absent.ts')))
  assert.equal(fs.existsSync(path.join(f.root, '.task-work')), false)
})

test('ignored shared documents and unprotected private paths are errors, client forks and length are advice', t => {
  const f = fixture(t)
  f.write('some-module/CLAUDE.md', '# Extra client rules')
  f.write('some-module/.github/copilot-instructions.md', '# Nested client rules')
  const localRules = ['.codex/rules/fixture.rules', 'AGY.md', 'module/AGENTS.override.md',
    'module/.agent/rules/nested/example.md', '.agents/rules/shared.md']
  for (const file of localRules) f.write(file, '# Local instructions')
  f.write('AGENTS.md', '# Oversize\n' + 'line\n'.repeat(60))
  const before = f.check()
  assert.deepEqual(before.errors, [])
  assert.ok(before.warnings.some(s => s.includes('some-module/CLAUDE.md')))
  assert.ok(before.warnings.some(s => s.includes('some-module/.github/copilot-instructions.md')))
  for (const file of localRules) assert.ok(before.warnings.includes('Review client-specific instructions: ' + file), file)
  assert.ok(before.warnings.some(s => s.includes('Review length: AGENTS.md')))
  execFileSync('git', ['-C', f.root, 'add', '--', 'docs/business/demo-contract.md'])
  f.write('docs/business/unlinked-contract.md', '# Independent business contract')
  fs.appendFileSync(path.join(f.root, '.gitignore'), '\n/docs/business/unlinked-contract.md\n')
  assert.ok(f.check().errors.some(e => e.includes('Shared document ignored') && e.includes('unlinked-contract.md')))
  fs.appendFileSync(path.join(f.root, '.gitignore'), '\n/docs/business/*-contract.md\n!/docs/business/notes/\n!/docs/business/notes/example.md\n')
  const { errors } = f.check()
  assert.ok(errors.some(e => e.includes('Shared document ignored') && e.includes('demo-contract.md')))
  assert.ok(errors.some(e => e.includes('Private path no longer ignored') && e.includes('notes/example.md')))
})

test('shared knowledge discovery stays inside the repository when an ancestor is a junction', t => {
  const f = fixture(t)
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), 'rr-docs-outside-'))
  t.after(() => fs.rmSync(outside, { recursive: true, force: true }))
  fs.mkdirSync(path.join(outside, 'skills'))
  fs.writeFileSync(path.join(outside, 'skills', 'external-marker.md'), '# external')
  fs.symlinkSync(outside, path.join(f.root, '.agents'), process.platform === 'win32' ? 'junction' : 'dir')
  const { errors } = f.check()
  assert.ok(errors.some(e => e.includes('Shared directory leaves repository: .agents/skills')))
  assert.ok(errors.every(e => !e.includes('external-marker')))
})

test('project-memory line and character budgets are independent, advisory and insensitive to CRLF', t => {
  const f = fixture(t)
  const topic = 'docs/project-memory/example.md'
  const heading = '# 业务规则\n'
  function lengthWarnings(content) {
    f.write(topic, content)
    const { errors, warnings } = f.check()
    assert.deepEqual(errors, [])
    return warnings.filter(w => w.startsWith('Review length: ' + topic + ' '))
  }
  const eightyLines = heading + '段落\n'.repeat(79)
  assert.deepEqual(lengthWarnings(eightyLines), [])
  assert.match(lengthWarnings(eightyLines + '\n')[0], /81 lines/)
  const exact = heading + '📦'.repeat(8000 - [...heading].length - 1) + '\n'
  assert.deepEqual(lengthWarnings(exact.replaceAll('\n', '\r\n')), [])
  assert.match(lengthWarnings(exact + '字')[0], /8001 characters/)
  const output = execFileSync(process.execPath, [path.join(import.meta.dirname, 'check-agent-docs.mjs')], {
    cwd: f.root, encoding: 'utf8',
  })
  assert.ok(JSON.parse(output).warnings.some(w => w.includes('8001 characters')))
})

test('Git-ignored source and test links in navigation are advisory, including tracked targets', t => {
  const f = fixture(t)
  f.write('docs/project-memory/example.md', '# 业务规则\n[源](../../src/test.ts) [用例](../../backend/tests/test_acl.py)\n')
  f.write('backend/tests/test_acl.py', 'pass\n')
  f.write('docs/agent-routing/repo-map.md', '# Repo\n[命令](../../scripts/local.ps1)')
  f.write('scripts/local.ps1', '# fixture\n')
  execFileSync('git', ['-C', f.root, 'add', '--', 'src/test.ts'])
  const entries = ['src/test.ts', 'backend/tests/test_acl.py', 'scripts/local.ps1']
  fs.appendFileSync(path.join(f.root, '.gitignore'), '\n' + entries.join('\n') + '\n')
  const { errors, warnings } = f.check()
  assert.deepEqual(errors, [])
  for (const file of entries) assert.ok(warnings.includes('Review Git-ignored source or test entry: ' + file))
})
