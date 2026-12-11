import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { test } from 'node:test'
import { run } from './close-task.mjs'

function fixture(t) {
  const parent = fs.mkdtempSync(path.join(os.tmpdir(), 'rr-task-lifecycle-'))
  t.after(() => fs.rmSync(parent, { recursive: true, force: true }))
  const root = path.join(parent, 'repo')
  fs.mkdirSync(root)
  const git = (...args) => execFileSync('git', ['-C', root, ...args], { stdio: ['ignore', 'pipe', 'pipe'], encoding: 'utf8' })
  const write = (name, content) => { const p = path.join(root, name); fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, content) }
  const read = name => fs.readFileSync(path.join(root, name), 'utf8')
  git('init', '-q')
  git('config', 'user.name', 'Synthetic Fixture')
  git('config', 'user.email', 'fixture@example.invalid')
  git('config', 'commit.gpgsign', 'false')
  git('config', 'core.hooksPath', path.join(parent, 'no-hooks'))
  write('.gitignore', '/.task-work/\n')
  write('a.txt', 'original')
  write('unrelated.txt', 'original unrelated')
  git('add', '.'); git('commit', '-qm', 'fixture')
  const cli = (...args) => run(root, args), id = 'fixture-task'
  const taskPath = name => '.task-work/' + id + '/' + name
  const task = () => JSON.parse(read(taskPath('task.json')))
  const open = (profile = 'code', cross = true) => cli('open', id, profile, 'developer', ...(cross ? ['--cross-review'] : []))
  const seal = () => { write('a.txt', 'changed'); cli('knowledge', id, 'UNCHANGED', 'No durable contract changed'); return cli('seal', id, 'a.txt') }
  const pass = (key, actor, file = 'reports/' + key + '.md') => {
    write(taskPath(file), 'Synthetic fixture evidence for ' + key)
    return cli('record', id, key, 'PASS', actor, file)
  }
  const all = (profile = 'code') => {
    pass('implementation', 'developer'); pass('validation', 'developer')
    if (profile.includes('high-risk')) pass('risk-validation', 'developer')
    if (profile.includes('ui')) pass('browser', 'developer')
    pass('review', 'reviewer')
    if (profile.includes('ui')) pass('design-review', 'designer')
    pass('cross-review', 'external-reviewer')
  }
  return { parent, root, git, write, read, cli, id, taskPath, task, open, seal, pass, all }
}

test('task closure preserves pre-existing edits; dry run, archive, restore and duplicate protection', t => {
  const f = fixture(t)
  f.write('unrelated.txt', 'pre-existing uncommitted work')
  assert.equal(f.open('ui').existingDirtyPaths, 1)
  f.seal(); f.all('ui')
  const before = f.git('status', '--porcelain'), manifest = f.read(f.taskPath('task.json'))
  const preview = f.cli('close', f.id, '--dry-run')
  assert.equal(preview.ready, true)
  assert.equal(fs.existsSync(preview.archive), false)
  assert.equal(f.read(f.taskPath('task.json')), manifest)
  const closed = f.cli('close', f.id, '--apply', '--expect', preview.planDigest)
  assert.equal(closed.state, 'CLOSED')
  assert.equal(fs.existsSync(path.join(f.root, f.taskPath('task.json'))), false)
  assert.equal(f.read('unrelated.txt'), 'pre-existing uncommitted work')
  assert.equal(f.read('a.txt'), 'changed')
  assert.equal(f.git('status', '--porcelain'), before)
  const receipt = JSON.parse(fs.readFileSync(path.join(closed.archive, 'receipt.json'), 'utf8'))
  assert.equal(receipt.candidate, preview.candidate)
  const recovered = f.cli('restore', f.id, '--apply')
  assert.equal(fs.readFileSync(path.join(recovered.recovered, 'reports/review.md'), 'utf8'), 'Synthetic fixture evidence for review')
  assert.ok(fs.existsSync(path.join(closed.archive, 'task/task.json')))
  assert.throws(() => f.cli('restore', f.id, '--apply'), /already exists/)
  assert.throws(() => f.open(), /already exists/)
})

test('required gates, review independence, evidence and tampered gate list', t => {
  const f = fixture(t); f.open('high-risk-ui'); f.seal()
  assert.equal(f.cli('close', f.id).ready, false)
  assert.throws(() => f.cli('record', f.id, 'implementation', 'PASS', 'developer', 'reports/missing.md'), /missing/i)
  f.pass('implementation', 'developer'); f.pass('validation', 'developer')
  assert.throws(() => f.pass('review', 'developer'), /different/)
  f.pass('review', 'reviewer')
  assert.equal(f.task().checks['risk-validation'].status, 'NOT_RUN')
  f.pass('risk-validation', 'developer'); f.pass('browser', 'developer'); f.pass('review', 'reviewer'); f.pass('design-review', 'designer')
  assert.throws(() => f.pass('cross-review', 'reviewer'), /different/)
  f.pass('cross-review', 'external')
  const task = f.task(); delete task.checks['risk-validation']; f.write(f.taskPath('task.json'), JSON.stringify(task))
  assert.throws(() => f.cli('close', f.id), /Required gates/)
})

test('stale code, modified evidence, dry-run digest and reseal', t => {
  const f = fixture(t); f.open(); f.seal(); f.all()
  const preview = f.cli('close', f.id)
  f.write(f.taskPath('reports/review.md'), 'modified evidence')
  assert.equal(f.cli('list').tasks[0].candidateStatus, 'CURRENT')
  assert.equal(f.cli('close', f.id).ready, false)
  assert.throws(() => f.cli('close', f.id, '--apply', '--expect', preview.planDigest), /blocked/i)
  f.pass('review', 'reviewer'); f.pass('cross-review', 'external-reviewer')
  assert.throws(() => f.cli('close', f.id, '--apply', '--expect', preview.planDigest), /Plan changed/)
  f.write('a.txt', 'changed again')
  assert.throws(() => f.cli('close', f.id), /stale/)
  f.cli('seal', f.id, 'a.txt')
  assert.equal(f.task().checks.review.status, 'NOT_RUN')
  assert.equal(f.cli('close', f.id).ready, false)
})

test('declared scope includes untracked paths; staged files protected', t => {
  const f = fixture(t); f.open(); f.write('a.txt', 'new'); f.write('new.txt', 'untracked')
  f.cli('knowledge', f.id, 'UPDATED', 'New asset', 'new.txt')
  assert.throws(() => f.cli('seal', f.id, 'a.txt'), /scope differs/)
  assert.deepEqual(f.cli('seal', f.id, 'a.txt', 'new.txt').scope, ['a.txt', 'new.txt'])
  f.git('add', 'new.txt')
  assert.throws(() => f.cli('close', f.id), /Staged/)
  assert.ok(f.git('diff', '--cached', '--name-only').includes('new.txt'))
})

test('deletions, invalid paths, missing promotion and unknown gates', t => {
  const f = fixture(t)
  assert.throws(() => f.cli('open', '../escape', 'docs', 'dev'), /task ID/)
  f.open('docs')
  fs.unlinkSync(path.join(f.root, 'a.txt'))
  f.cli('knowledge', f.id, 'UPDATED', 'Deleted file cannot be promoted', 'a.txt')
  assert.throws(() => f.cli('seal', f.id, 'a.txt'), /changed, existing/)
  f.cli('knowledge', f.id, 'UNCHANGED', 'No new durable fact')
  assert.deepEqual(f.cli('seal', f.id, 'a.txt').scope, ['a.txt'])
  assert.throws(() => f.cli('record', f.id, 'made-up', 'PASS', 'dev', 'reports/a.md'), /record <id>/)
  assert.throws(() => f.cli('record', f.id, 'implementation', 'PASS', 'developer', 'reports/../task.json'), /Unsafe relative path/)
})

test('archive collision and changed HEAD prevent close without altering source', t => {
  const f = fixture(t); f.open(); f.seal(); f.all()
  const p = f.cli('close', f.id)
  fs.mkdirSync(p.archive, { recursive: true })
  assert.equal(f.cli('close', f.id).ready, false)
  fs.rmdirSync(p.archive)
  f.git('commit', '--allow-empty', '-qm', 'new HEAD')
  assert.throws(() => f.cli('close', f.id), /HEAD changed/)
  assert.ok(fs.existsSync(path.join(f.root, f.taskPath('task.json'))))
})

test('FAIL and BLOCKED prevent closure while other candidate checks stay recorded', t => {
  const f = fixture(t); f.open(); f.seal(); f.all()
  f.write(f.taskPath('reports/fail.md'), 'Synthetic unresolved defect')
  f.cli('record', f.id, 'review', 'FAIL', 'reviewer', 'reports/fail.md')
  assert.ok(f.cli('close', f.id).blockers.some(x => x.includes('review: FAIL')))
  assert.equal(f.task().checks['cross-review'].status, 'PASS')
  f.cli('record', f.id, 'review', 'BLOCKED', 'reviewer', 'reports/fail.md')
  assert.equal(f.cli('close', f.id).ready, false)
})

test('rejects symlink/junction artifacts and tampered archives', t => {
  const f = fixture(t); f.open(); f.seal(); f.all()
  const outside = path.join(f.parent, 'outside'); fs.mkdirSync(outside)
  fs.writeFileSync(path.join(outside, 'synthetic.txt'), 'synthetic data')
  const link = path.join(f.root, f.taskPath('evidence/linked'))
  fs.symlinkSync(outside, link, process.platform === 'win32' ? 'junction' : 'dir')
  assert.throws(() => f.cli('close', f.id), /Symlink|junction/)
  fs.unlinkSync(link)
  const p = f.cli('close', f.id)
  const closed = f.cli('close', f.id, '--apply', '--expect', p.planDigest)
  fs.writeFileSync(path.join(closed.archive, 'task/reports/review.md'), 'tampered')
  assert.throws(() => f.cli('restore', f.id, '--apply'), /content changed/)
})

test('independent reviews need separate files; preview is read only', t => {
  const f = fixture(t); f.open(); f.seal(); f.pass('implementation', 'developer'); f.pass('validation', 'developer'); f.pass('review', 'reviewer')
  f.cli('record', f.id, 'cross-review', 'PASS', 'external', 'reports/review.md')
  const p = f.cli('close', f.id)
  assert.equal(p.ready, false)
  assert.ok(p.blockers.some(x => x.includes('separate evidence')))
  assert.equal(fs.existsSync(p.archive), false)
})

test('linked worktrees use separate tasks and archive namespaces', t => {
  const f = fixture(t); f.open(); f.seal(); f.all()
  const other = path.join(f.parent, 'second')
  f.git('worktree', 'add', '-qb', 'second-task', other)
  const otherRun = (...args) => run(other, args)
  otherRun('open', f.id, 'docs', 'developer')
  otherRun('knowledge', f.id, 'UNCHANGED', 'Read only')
  otherRun('seal', f.id)
  assert.notEqual(otherRun('close', f.id).archive, f.cli('close', f.id).archive)
  assert.equal(f.cli('close', f.id).ready, true)
  assert.equal(otherRun('close', f.id).ready, false)
})

test('blocks durable documents that link to the disposable task folder', t => {
  const f = fixture(t); f.open()
  f.write('a.txt', 'Current reference: .task-work/fixture-task/inputs/PLAN.md')
  f.cli('knowledge', f.id, 'UNCHANGED', 'No durable change')
  f.cli('seal', f.id, 'a.txt'); f.all()
  assert.ok(f.cli('close', f.id).blockers.some(x => x.includes('Active file references disposable task')))
})

test('list is read only and classifies missing, unsealed, changed and current candidates', t => {
  const f = fixture(t)
  assert.deepEqual(f.cli('list').tasks, [])
  assert.equal(fs.existsSync(path.join(f.root, '.task-work')), false)
  fs.mkdirSync(path.join(f.root, '.task-work/orphan'), { recursive: true })
  assert.equal(f.cli('list').tasks[0].state, 'INVALID_MANIFEST')
  assert.equal(fs.existsSync(path.join(f.root, '.task-work/.locks')), false)
  f.open('ui', false)
  const row = () => f.cli('list').tasks.find(x => x.id === f.id)
  assert.equal(row().candidateStatus, 'UNSEALED')
  f.seal()
  assert.equal(row().candidateStatus, 'CURRENT')
  f.write(f.taskPath('reports/browser.md'), 'No authorized browser in this fixture')
  f.cli('record', f.id, 'browser', 'BLOCKED', 'tester', 'reports/browser.md')
  f.pass('design-review', 'independent-designer')
  f.pass('validation', 'tester')
  assert.deepEqual(row().unfinished, { implementation: 'NOT_RUN', browser: 'BLOCKED' })
  f.write('a.txt', 'modified')
  assert.equal(row().candidateStatus, 'STALE')
})

test('cross-review is opt-in, and role independence works in either recording order', t => {
  const f = fixture(t); f.open('high-risk-ui'); f.seal()
  f.pass('cross-review', 'outside')
  assert.throws(() => f.pass('design-review', 'outside'), /different/)
  assert.throws(() => f.pass('review', 'outside'), /different/)
  f.pass('design-review', 'designer')
  const g = fixture(t); g.open('code', false); g.seal()
  g.pass('validation', 'tester'); g.pass('implementation', 'developer')
  assert.equal(g.cli('close', g.id).ready, true)
  g.cli('seal', g.id, '--cross-review', 'a.txt')
  assert.deepEqual(Object.keys(g.task().checks), ['implementation', 'validation', 'review', 'cross-review'])
  assert.equal(g.task().checks.validation.status, 'NOT_RUN')
})

test('rebind retains original evidence, names changed paths and resets every gate', t => {
  const f = fixture(t); f.write('unrelated.txt', 'existing dirty edit')
  f.open('high-risk', false); f.seal(); f.pass('validation', 'tester')
  const old = f.task(), oldProof = f.read(f.taskPath('reports/validation.md'))
  f.write('outside-scope.txt', 'new upstream'); f.git('add', 'outside-scope.txt'); f.git('commit', '-qm', 'disjoint')
  const copy = fs.copyFileSync
  try {
    fs.copyFileSync = () => { throw new Error('fixture copy error') }
    assert.throws(() => f.cli('rebind', f.id, 'Retry copy'), /fixture copy error/)
  } finally { fs.copyFileSync = copy }
  assert.deepEqual(fs.readdirSync(path.join(f.root, f.taskPath('history'))), [])
  assert.deepEqual(f.task(), old)
  const bound = f.cli('rebind', f.id, 'Disjoint baseline advance')
  assert.equal(bound.from.head, old.repo.head)
  assert.equal(bound.to.head, f.git('rev-parse', 'HEAD').trim())
  assert.notEqual(bound.oldCandidate, bound.newCandidate)
  assert.deepEqual(bound.changedPaths, ['outside-scope.txt'])
  assert.deepEqual(f.task().baseline, old.baseline)
  assert.ok(Object.values(f.task().checks).every(c => c.status === 'NOT_RUN'))
  const history = rel => f.taskPath(bound.history + '/' + rel)
  assert.deepEqual(JSON.parse(f.read(history('task.json'))), old)
  f.write(f.taskPath('reports/validation.md'), 'new verification')
  assert.equal(f.read(history('reports/validation.md')), oldProof)
  assert.equal(f.cli('close', f.id).ready, false)
  assert.equal(f.read('unrelated.txt'), 'existing dirty edit')
  f.write(history('reports/validation.md'), 'history changed')
  assert.match(f.cli('close', f.id).blockers.join(' '), /Historical evidence changed/)
  f.git('commit', '--allow-empty', '-qm', 'second advance')
  assert.throws(() => f.cli('rebind', f.id, 'Corrupt old copy'), /Historical evidence changed/)
})

test('rebind preserves the original failure and never removes a replaced history directory', t => {
  const f = fixture(t)
  f.open(); f.seal()
  const originalManifest = f.task()
  f.git('commit', '--allow-empty', '-qm', 'advance fixture')
  const history = path.join(f.root, f.taskPath('history'))
  const failure = new Error('fixture copy failed')
  const warnings = []
  t.mock.method(console, 'warn', message => warnings.push(message))
  let action = 'missing'
  let attempt
  t.mock.method(fs, 'copyFileSync', (_source, target) => {
    const id = path.relative(history, target).split(path.sep)[0]
    assert.match(id, /^[a-f0-9-]{36}$/)
    attempt = path.join(history, id)
    if (action !== 'locked') fs.renameSync(attempt, path.join(f.parent, 'moved-' + id))
    if (action === 'replaced') {
      fs.mkdirSync(attempt)
      fs.writeFileSync(path.join(attempt, 'keep.txt'), 'other evidence')
    }
    throw failure
  })
  const rebind = () => assert.throws(() => f.cli('rebind', f.id, 'copy interrupted'), error => error === failure)
  rebind()
  assert.equal(fs.existsSync(attempt), false)
  assert.deepEqual(warnings, [])
  action = 'replaced'
  rebind()
  assert.equal(fs.readFileSync(path.join(attempt, 'keep.txt'), 'utf8'), 'other evidence')
  assert.match(warnings[0], /destination changed/)
  action = 'locked'
  const originalRm = fs.rmSync
  const rm = t.mock.method(fs, 'rmSync', (target, options) => {
    if (target === attempt) throw new Error('fixture cleanup denied')
    return originalRm(target, options)
  })
  try { rebind() } finally { rm.mock.restore() }
  assert.match(warnings[1], /cleanup denied/)
  assert.deepEqual(f.task(), originalManifest)
})

test('unknown worktree, changed branch, overlap and stale evidence cannot be rebound', t => {
  const f = fixture(t); f.open(); f.seal(); f.pass('validation', 'tester')
  const old = f.task(), file = f.taskPath('task.json')
  f.git('switch', '-qc', 'different'); f.git('commit', '--allow-empty', '-qm', 'advance')
  assert.throws(() => f.cli('rebind', f.id, 'branch'), /same named branch/)
  f.write(file, JSON.stringify({ ...old, repo: { ...old.repo, root: f.parent } }))
  assert.throws(() => f.cli('rebind', f.id, 'root'), /identity mismatch/)
  f.write(file, JSON.stringify(old)); f.git('switch', '-q', old.repo.branch)
  f.git('commit', '--allow-empty', '-qm', 'advance')
  f.write(f.taskPath('reports/validation.md'), 'replacement')
  assert.throws(() => f.cli('rebind', f.id, 'tampered'), /evidence changed/)
  f.git('add', 'a.txt'); f.git('commit', '-qm', 'overlap')
  assert.throws(() => f.cli('rebind', f.id, 'overlap'), /stale|overlap/)
  assert.deepEqual(f.task(), old)
})

test('abandon archives an unfinished stale candidate honestly, protects digest and restores only a copy', t => {
  const f = fixture(t); f.open('ui', false); f.seal()
  f.write(f.taskPath('reports/browser.md'), 'Browser unavailable')
  f.cli('record', f.id, 'browser', 'BLOCKED', 'tester', 'reports/browser.md')
  const old = f.task(); f.git('commit', '--allow-empty', '-qm', 'new HEAD')
  const reason = 'Work stopped pending browser validation'
  const p = f.cli('abandon', f.id, reason)
  assert.equal(p.ready, true); assert.equal(p.candidateStatus, 'STALE'); assert.equal(p.checks.browser.status, 'BLOCKED')
  assert.equal(fs.existsSync(p.archive), false)
  f.write(f.taskPath('reports/browser.md'), 'Later note')
  assert.throws(() => f.cli('abandon', f.id, reason, '--apply', '--expect', p.planDigest), /Plan changed/)
  const revised = f.cli('abandon', f.id, reason)
  assert.match(revised.evidenceIssues[0], /evidence changed/)
  const closed = f.cli('abandon', f.id, reason, '--apply', '--expect', revised.planDigest)
  assert.equal(closed.state, 'INCOMPLETE')
  const receipt = JSON.parse(fs.readFileSync(path.join(closed.archive, 'receipt.json'), 'utf8'))
  assert.equal(receipt.reason, reason); assert.equal(receipt.repo.head, old.repo.head)
  assert.deepEqual(receipt.checks, old.checks)
  const copy = f.cli('restore', f.id, '--apply')
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(copy.recovered, 'task.json'), 'utf8')), old)
})

test('unsealed and legacy manifests keep original gates and closed v1 receipts remain recoverable', t => {
  const f = fixture(t); f.open('docs', false)
  assert.equal(f.cli('abandon', f.id, 'Stopped before seal').candidateStatus, 'UNSEALED')
  f.seal()
  const old = f.task()
  delete old.crossReview; old.schemaVersion = 1
  old.checks.review = { status: 'NOT_RUN' }; old.checks['cross-review'] = { status: 'NOT_RUN' }
  const bytes = Buffer.from('changed')
  const current = [{ path: 'a.txt', status: ' M', sha256: createHash('sha256').update(bytes).digest('hex'), bytes: bytes.length }]
  old.candidate.fingerprint = createHash('sha256').update(JSON.stringify({ repo: old.repo, owner: old.owner, profile: old.profile,
    baseline: old.baseline, knowledge: old.knowledge, scope: old.candidate.scope, current })).digest('hex')
  f.write(f.taskPath('task.json'), JSON.stringify(old))
  assert.equal(f.cli('list').tasks[0].candidateStatus, 'CURRENT')
  assert.match(f.cli('close', f.id).blockers.join(' '), /cross-review/)
  f.all()
  const p = f.cli('close', f.id)
  const closed = f.cli('close', f.id, '--apply', '--expect', p.planDigest)
  const file = path.join(closed.archive, 'receipt.json'), receipt = JSON.parse(fs.readFileSync(file, 'utf8'))
  receipt.schemaVersion = 1; fs.writeFileSync(file, JSON.stringify(receipt))
  assert.ok(f.cli('restore', f.id, '--apply').recovered)
})
