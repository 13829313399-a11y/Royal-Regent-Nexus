import { execFileSync, spawnSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

const legacyProfiles = {
  docs: ['implementation', 'validation', 'review', 'cross-review'],
  code: ['implementation', 'validation', 'review', 'cross-review'],
  ui: ['implementation', 'validation', 'browser', 'review', 'design-review', 'cross-review'],
  'high-risk': ['implementation', 'validation', 'risk-validation', 'review', 'cross-review'],
  'high-risk-ui': ['implementation', 'validation', 'risk-validation', 'browser', 'review', 'design-review', 'cross-review'],
}
const profiles = {
  docs: ['implementation', 'validation'],
  code: ['implementation', 'validation'],
  ui: ['implementation', 'validation', 'browser', 'design-review'],
  'high-risk': ['implementation', 'validation', 'risk-validation', 'review'],
  'high-risk-ui': ['implementation', 'validation', 'risk-validation', 'browser', 'review', 'design-review'],
}
const independent = new Set(['review', 'design-review', 'cross-review'])
const ensure = (ok, message) => { if (!ok) throw new Error(message) }
const sha = value => createHash('sha256').update(value).digest('hex')
const json = value => JSON.stringify(value, null, 2) + '\n'
const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b)
const canonical = value => process.platform === 'win32' ? value.toLowerCase() : value
const now = () => new Date().toISOString()
const exists = p => { try { fs.lstatSync(p); return true } catch (e) { if (e.code === 'ENOENT') return false; throw e } }
const gitEnv = { ...process.env, GIT_OPTIONAL_LOCKS: '0' }
function git(root, ...args) {
  return execFileSync('git', ['-C', root, ...args], {
    encoding: 'utf8', env: gitEnv, maxBuffer: 32 * 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'],
  })
}
function idCheck(id) {
  ensure(typeof id === 'string' && /^[a-z0-9][a-z0-9-]{0,63}$/.test(id) && !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(id), 'Invalid task ID (lowercase ASCII, digits, hyphens; 1–64 characters).')
}
function label(s, name) {
  ensure(typeof s === 'string' && s.trim() === s && s.length > 0 && s.length <= 300 && !/[\u0000-\u001f]/.test(s), 'Invalid ' + name)
}
function relativeFile(p) {
  ensure(typeof p === 'string' && p.length > 0 && !p.includes('\\') && !path.isAbsolute(p) && p.split('/').every(x =>
    x && x !== '.' && x !== '..' && !/[<>:"|?*\u0000-\u001f]/.test(x) && !/[ .]$/.test(x) && !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(x)), 'Unsafe relative path: ' + p)
  return p
}
function safe(base, rel) {
  let p = base
  for (const part of relativeFile(rel).split('/')) {
    p = path.join(p, part)
    if (exists(p)) ensure(!fs.lstatSync(p).isSymbolicLink(), 'Symlink/junction forbidden: ' + p)
  }
  return p
}
function regular(p) {
  const st = fs.lstatSync(p)
  ensure(st.isFile() && !st.isSymbolicLink() && st.nlink === 1, 'Expected regular file without hardlinks: ' + p)
  return st
}
function digest(p) {
  const before = regular(p), h = createHash('sha256'), fd = fs.openSync(p, 'r'), buf = Buffer.allocUnsafe(128 * 1024)
  try { for (let n; (n = fs.readSync(fd, buf, 0, buf.length, null)) > 0;) h.update(buf.subarray(0, n)) }
  finally { fs.closeSync(fd) }
  const after = regular(p)
  ensure(before.size === after.size && before.mtimeMs === after.mtimeMs && before.ino === after.ino, 'File changed while hashing: ' + p)
  return { sha256: h.digest('hex'), bytes: after.size }
}
function readJson(p) { regular(p); return JSON.parse(fs.readFileSync(p, 'utf8')) }
function saveJson(p, data) {
  const tmp = p + '.tmp-' + randomUUID()
  fs.writeFileSync(tmp, json(data), { flag: 'wx' })
  try { fs.renameSync(tmp, p) } finally { if (exists(tmp)) fs.unlinkSync(tmp) }
}
function locate(cwd) {
  const root = fs.realpathSync(git(cwd, 'rev-parse', '--show-toplevel').trim())
  ensure(canonical(root) === canonical(fs.realpathSync(cwd)), 'Run from the repository root.')
  const common = fs.realpathSync(git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir').trim())
  ensure(path.basename(common) === '.git', 'Expected a normal Git checkout or linked worktree.')
  const primary = path.dirname(common), anchor = fs.realpathSync(path.dirname(primary))
  const archiveRel = ['_archive', path.basename(primary), 'task-lifecycle', sha(canonical(root)).slice(0, 24)].join('/')
  const archive = safe(anchor, archiveRel)
  ensure(!canonical(archive).startsWith(canonical(root) + path.sep), 'Archive must be outside worktree.')
  ensure(!git(root, 'ls-files', '-z', '--', '.task-work'), '.task-work must not contain tracked files.')
  ensure(spawnSync('git', ['-C', root, 'check-ignore', '-q', '--no-index', '--', '.task-work/probe'], { env: gitEnv }).status === 0, '.task-work must be Git ignored.')
  return { root, anchor, archiveRel, stamp: { root, branch: git(root, 'rev-parse', '--abbrev-ref', 'HEAD').trim(), head: git(root, 'rev-parse', 'HEAD').trim() } }
}
function archivePath(repo, id) { return safe(repo.anchor, repo.archiveRel + '/' + id) }
function taskPath(repo, id) { return safe(repo.root, '.task-work/' + id) }
function snapshot(repo) {
  // Keep the v1 representation for worktree edits. For staged paths also bind
  // the index blob and mode, even if the working copy has different bytes.
  const rows = git(repo.root, 'status', '--porcelain=v2', '-z', '--untracked-files=all', '--no-renames', '--ignore-submodules=none')
  const entries = new Map()
  for (const row of rows.split('\0').filter(Boolean)) {
    const unknown = row.startsWith('? ')
    ensure(unknown || row.startsWith('1 '), 'Unmerged or unsupported Git status. Resolve conflicts before sealing.')
    const [, xy, , , mode, , , blob, ...parts] = row.split(' ')
    const name = relativeFile(unknown ? row.slice(2) : parts.join(' '))
    // A staged deletion followed by a recreated untracked file has two rows.
    if (unknown && entries.has(name)) continue
    const status = unknown ? '??' : xy.replaceAll('.', ' ')
    const file = safe(repo.root, name)
    entries.set(name, { path: name, status, ...(!unknown && xy[0] !== '.' ? { index: { mode, blob } } : {}),
      ...(exists(file) ? digest(file) : { sha256: null, bytes: 0 }) })
  }
  return [...entries.values()].sort((a, b) => a.path < b.path ? -1 : a.path > b.path ? 1 : 0)
}
function delta(before, after) {
  const a = new Map(before.map(x => [x.path, x])), b = new Map(after.map(x => [x.path, x]))
  return [...new Set([...a.keys(), ...b.keys()])].filter(k => !equal(a.get(k), b.get(k))).sort()
}
// Only exact paths declared when opening a non-R2 task can vary independently.
// An undeclared change, including an edit to an existing staged file, is visible.
function validateAlongside(profile, paths) {
  ensure(['docs', 'code', 'ui'].includes(profile), 'High-risk tasks require a full workspace snapshot.')
  ensure(Array.isArray(paths) && paths.length && new Set(paths.map(p => canonical(relativeFile(p)))).size === paths.length,
    'Provide distinct parallel file paths after --alongside.')
  ensure(!paths.some(p => p.startsWith('--')), 'Unexpected option in parallel file list.')
}
function partition(t, current) {
  const other = new Set((t.alongside ?? []).map(canonical))
  const parallel = row => other.has(canonical(row.path))
  const included = current.filter(row => !parallel(row))
  const scope = delta(t.baseline.filter(row => !parallel(row)), included)
  const changed = new Set(scope)
  for (const row of [...t.baseline, ...included]) {
    ensure(!row.index || !changed.has(row.path), 'Staged path changed during task: ' + row.path)
  }
  return { scope, included, parallel: current.filter(parallel) }
}
function defaults(t) {
  const table = t.schemaVersion === 1 ? legacyProfiles : profiles
  ensure(Object.hasOwn(table, t.profile), 'Unknown profile: ' + t.profile)
  const keys = new Set(table[t.profile])
  if (t.schemaVersion >= 2 && t.crossReview) { keys.add('review'); keys.add('cross-review') }
  return Object.fromEntries([...keys].map(k => [k, { status: 'NOT_RUN' }]))
}
function lock(repo, id, action) {
  fs.mkdirSync(safe(repo.root, '.task-work/.locks'), { recursive: true })
  const p = safe(repo.root, '.task-work/.locks/' + id)
  try { fs.mkdirSync(p) } catch (e) { ensure(e.code !== 'EEXIST', 'Task lock exists; verify interrupted/concurrent execution: ' + p); throw e }
  try { return action() } finally { fs.rmdirSync(p) }
}
function load(repo, id, historical = false) {
  const folder = taskPath(repo, id)
  ensure(exists(folder), 'Open task not found: ' + id)
  const file = safe(folder, 'task.json'), t = readJson(file)
  ensure([1, 2, 3].includes(t.schemaVersion) && t.id === id && t.state === 'OPEN', 'Invalid task manifest.')
  ensure(t.repo && canonical(t.repo.root) === canonical(repo.root), 'Worktree identity mismatch.')
  ensure(/^[a-f0-9]{40,64}$/.test(t.repo.head), 'Invalid baseline HEAD.')
  if (t.schemaVersion >= 2) ensure(typeof t.crossReview === 'boolean', 'Invalid cross-review selection.')
  if (t.schemaVersion === 3) validateAlongside(t.profile, t.alongside)
  else ensure(!Object.hasOwn(t, 'alongside'), 'Unexpected parallel scope in legacy manifest.')
  if (!historical) ensure(equal(t.repo, repo.stamp), 'Worktree, branch or HEAD changed; inspect list, rebind or abandon explicitly.')
  ensure(equal(Object.keys(t.checks ?? {}).sort(), Object.keys(defaults(t)).sort()), 'Required gates changed.')
  for (const check of Object.values(t.checks)) ensure(['NOT_RUN', 'PASS', 'FAIL', 'BLOCKED'].includes(check?.status), 'Invalid check status.')
  label(t.owner, 'owner')
  ensure(Array.isArray(t.baseline), 'Missing baseline.')
  return { t, folder, file }
}
function reset(t) { t.candidate = null; t.checks = defaults(t) }
function validateKnowledge(t, scope, current) {
  const k = t.knowledge
  ensure(k && ['UNCHANGED', 'UPDATED'].includes(k.status) && Array.isArray(k.paths), 'Record knowledge decision before sealing.')
  label(k.note, 'knowledge reason')
  ensure(new Set(k.paths).size === k.paths.length, 'Duplicate knowledge path.')
  ensure(k.status === 'UNCHANGED' ? !k.paths.length : k.paths.length > 0, 'Knowledge decision/path mismatch.')
  for (const name of k.paths) {
    relativeFile(name)
    ensure(scope.includes(name) && current.some(x => x.path === name && x.sha256 !== null) && !name.startsWith('docs/archive/'), 'Promoted target must be a changed, existing, versionable non-history file: ' + name)
  }
}
function fingerprint(t, current, scope) {
  validateKnowledge(t, scope, current)
  return sha(JSON.stringify({ repo: t.repo, owner: t.owner, profile: t.profile, baseline: t.baseline, knowledge: t.knowledge, scope, current,
    ...(t.schemaVersion >= 2 ? { required: Object.keys(defaults(t)) } : {}), alongside: t.alongside }))
}
function verify(repo, t, current = snapshot(repo)) {
  ensure(t.candidate && Array.isArray(t.candidate.scope), 'Seal candidate first.')
  const { scope, included } = partition(t, current)
  ensure(equal(scope, t.candidate.scope) && fingerprint(t, included, scope) === t.candidate.fingerprint, 'Candidate stale; reseal and revalidate.')
  return t.candidate.fingerprint
}
function evidence(folder, name) {
  relativeFile(name)
  ensure(/^(reports|evidence)\//.test(name), 'Use evidence under reports/ or evidence/.')
  const p = safe(folder, name)
  ensure(exists(p), 'Evidence missing: ' + name)
  const d = digest(p)
  ensure(d.bytes > 0, 'Empty evidence: ' + name)
  return { path: name, ...d }
}
const actorKey = a => a.trim().toLowerCase()
function checkActor(t, key, actor) {
  label(actor, 'actor')
  if (key === 'implementation') ensure(actorKey(actor) === actorKey(t.owner), 'Implementation actor must match owner.')
  if (independent.has(key)) ensure(actorKey(actor) !== actorKey(t.owner), 'Review requires a different actor from implementer.')
  if (['review', 'design-review'].includes(key) && t.checks['cross-review']?.actor)
    ensure(actorKey(actor) !== actorKey(t.checks['cross-review'].actor), 'Cross-review requires a different reviewer.')
  if (key === 'cross-review') for (const prev of ['review', 'design-review']) {
    if (t.checks[prev]?.actor) ensure(actorKey(actor) !== actorKey(t.checks[prev].actor), 'Cross-review requires a different reviewer.')
  }
}
function validatePass(l, key, fp) {
  const c = l.t.checks[key]
  ensure(c.status === 'PASS' && c.candidate === fp, key + ': ' + c.status + ' or stale candidate')
  checkActor(l.t, key, c.actor)
  ensure(Array.isArray(c.evidence) && c.evidence.length > 0, key + ': missing evidence')
  for (const item of c.evidence) ensure(equal(item, evidence(l.folder, item.path)), key + ': evidence changed: ' + item.path)
}
function inventory(folder) {
  const out = []
  function walk(rel = '') {
    const p = rel ? safe(folder, rel) : folder
    for (const e of fs.readdirSync(p, { withFileTypes: true })) {
      const name = rel ? rel + '/' + e.name : e.name, file = safe(folder, name)
      if (e.isDirectory()) { out.push({ path: name, kind: 'dir' }); walk(name) }
      else { ensure(e.isFile(), 'Unsupported task artifact: ' + name); out.push({ path: name, kind: 'file', ...digest(file) }) }
    }
  }
  walk()
  return out.sort((a, b) => a.path < b.path ? -1 : a.path > b.path ? 1 : 0)
}
function activeReferences(repo, id) {
  // A durable file must never depend on the disposable task directory.
  const prefix = '.task-work/' + id
  const result = spawnSync('git', ['-C', repo.root, 'grep', '--untracked', '--exclude-standard', '-I', '-l', '-F',
    '-e', prefix + '/', '-e', prefix + ')', '-e', prefix.replaceAll('/', '\\') + '\\',
    '--', '.', ':!docs/archive/**'], { encoding: 'utf8', env: gitEnv, maxBuffer: 8 * 1024 * 1024 })
  ensure(!result.error && [0, 1].includes(result.status), 'Unable to check active task references.')
  return result.stdout.trim() ? result.stdout.trim().split(/\r?\n/) : []
}
function candidateStatus(repo, t, current) {
  if (!t.candidate) return 'UNSEALED'
  if (!equal(t.repo, repo.stamp)) return 'STALE'
  try { verify(repo, t, current()); return 'CURRENT' }
  catch (error) { return error.message.startsWith('Candidate stale') ? 'STALE' : 'UNVERIFIED: ' + error.message }
}
function listTasks(repo) {
  const base = safe(repo.root, '.task-work')
  if (!exists(base)) return []
  let current
  return fs.readdirSync(base, { withFileTypes: true })
    .filter(e => !['.locks', '.recovered'].includes(e.name))
    .sort((a, b) => a.name.localeCompare(b.name))
    .map(({ name: id }) => {
      try {
        idCheck(id)
        const { t } = load(repo, id, true)
        return { id, state: t.state, branch: t.repo.branch, head: t.repo.head, candidate: t.candidate?.fingerprint ?? null,
          ...(t.alongside ? { alongside: t.alongside } : {}),
          candidateStatus: candidateStatus(repo, t, () => current ??= snapshot(repo)),
          unfinished: Object.fromEntries(Object.entries(t.checks).filter(([, c]) => c.status !== 'PASS').map(([k, c]) => [k, c.status])) }
      } catch (error) { return { id, state: 'INVALID_MANIFEST', reason: error.message } }
    })
}

function historyIssues(l) {
  const issues = [], t = l.t
  for (const entry of t.rebindings ?? []) {
    ensure(/^history\/[a-f0-9-]{36}$/.test(entry.history), 'Invalid history location.')
    const copy = safe(l.folder, entry.history)
    if (!exists(copy) || sha(JSON.stringify(inventory(copy))) !== entry.historyDigest) {
      issues.push('Historical evidence changed: ' + entry.history)
    }
  }
  return issues
}

function preview(repo, l, reason) {
  ensure(equal(readJson(l.file), l.t), 'Task manifest changed during inspection.')
  const t = l.t, current = reason ? null : snapshot(repo)
  const fp = reason ? t.candidate?.fingerprint ?? null : verify(repo, t, current)
  const blockers = [], usedPaths = new Map(), evidenceIssues = []
  const historyProblems = historyIssues(l)
  if (reason) evidenceIssues.push(...historyProblems)
  else blockers.push(...historyProblems)
  for (const key of Object.keys(defaults(t))) {
    if (reason) {
      const check = t.checks[key]
      if (check.status === 'NOT_RUN') continue
      try {
        ensure(fp && check.candidate === fp, key + ': stale recorded candidate')
        ensure(Array.isArray(check.evidence) && check.evidence.length, key + ': missing evidence')
        for (const item of check.evidence) ensure(equal(item, evidence(l.folder, item.path)), key + ': evidence changed: ' + item.path)
      } catch (error) { evidenceIssues.push(error.message) }
      continue
    }
    try {
      validatePass(l, key, fp)
      for (const item of l.t.checks[key].evidence) {
        const p = canonical(item.path), previous = usedPaths.get(p)
        ensure(!previous || (!independent.has(key) && !independent.has(previous)), 'Independent reviews require separate evidence files.')
        usedPaths.set(p, key)
      }
    } catch (e) { blockers.push(e.message) }
  }
  for (const name of activeReferences(repo, l.t.id)) blockers.push('Active file references disposable task: ' + name)
  const archive = archivePath(repo, l.t.id)
  if (exists(archive)) blockers.push('Archive already exists.')
  const result = { id: l.t.id, candidate: fp, scope: t.candidate?.scope ?? [], archive, blockers, files: inventory(l.folder),
    ...(current && t.alongside ? { alongside: t.alongside, parallelAtClose: partition(t, current).parallel } : {}),
    ...(reason ? { reason, originalRepo: t.repo, currentRepo: repo.stamp, candidateStatus: candidateStatus(repo, t, () => snapshot(repo)),
      checks: t.checks, evidenceIssues } : {}) }
  return { ...result, ready: !blockers.length, planDigest: sha(JSON.stringify(result)) }
}
// A changed HEAD can be rebound only when the original candidate can still be reproduced.
function rebind(repo, l, reason) {
  label(reason, 'rebind reason')
  const t = l.t, old = t.repo
  ensure(old.branch === repo.stamp.branch && old.branch !== 'HEAD' && old.head !== repo.stamp.head, 'Rebind requires the same named branch and a new HEAD.')
  ensure(spawnSync('git', ['-C', repo.root, 'merge-base', '--is-ancestor', old.head, repo.stamp.head], { env: gitEnv }).status === 0, 'Previous HEAD is not a known ancestor.')
  const current = snapshot(repo)
  verify(repo, t, current)
  const changed = git(repo.root, 'diff', '--no-renames', '--name-only', '-z', old.head, repo.stamp.head, '--').split('\0').filter(Boolean)
  const protectedPaths = [...t.candidate.scope, ...t.baseline.map(row => row.path)].map(canonical)
  for (const file of changed.map(canonical)) ensure(!protectedPaths.some(p => p === file || p.startsWith(file + '/') || file.startsWith(p + '/')), 'HEAD changes overlap original work: ' + file)
  for (const check of Object.values(t.checks)) {
    if (check.status === 'NOT_RUN') continue
    ensure(check.candidate === t.candidate.fingerprint && Array.isArray(check.evidence) && check.evidence.length, 'Invalid historical evidence.')
    for (const item of check.evidence) ensure(equal(item, evidence(l.folder, item.path)), 'Historical evidence changed: ' + item.path)
  }
  const problems = historyIssues(l)
  ensure(!problems.length, problems.join('; '))
  const source = inventory(l.folder).filter(e => e.path !== 'history' && !e.path.startsWith('history/'))
  const rel = 'history/' + randomUUID(), dest = safe(l.folder, rel)
  fs.mkdirSync(safe(l.folder, 'history'), { recursive: true })
  fs.mkdirSync(dest)
  const owned = fs.lstatSync(dest, { bigint: true })
  try {
    for (const item of source) {
      const out = safe(dest, item.path)
      if (item.kind === 'dir') fs.mkdirSync(out)
      else fs.copyFileSync(safe(l.folder, item.path), out, fs.constants.COPYFILE_EXCL)
    }
    ensure(equal(source, inventory(dest)) && equal(readJson(l.file), t), 'Historical copy changed during rebind.')
    const from = t.candidate
    t.repo = repo.stamp
    const { included, parallel } = partition(t, current)
    t.candidate = { scope: from.scope, fingerprint: fingerprint(t, included, from.scope), sealedAt: now(),
      ...(t.alongside ? { parallelAtSeal: parallel } : {}) }
    const entry = { reason, from: old, to: repo.stamp, oldCandidate: from.fingerprint, newCandidate: t.candidate.fingerprint,
      changedPaths: changed, history: rel, historyDigest: sha(JSON.stringify(source)), reboundAt: now() }
    t.rebindings = [...(t.rebindings ?? []), entry]
    t.checks = defaults(t)
    ensure(equal(locate(repo.root).stamp, repo.stamp) && equal(current, snapshot(repo)), 'Worktree changed during rebind.')
    saveJson(l.file, t)
    return { id: t.id, ...entry, requiredChecks: Object.keys(t.checks) }
  } catch (error) {
    // This UUID belongs to this attempt. Never touch another snapshot or the original evidence.
    try {
      const target = safe(taskPath(repo, t.id), rel)
      if (exists(target)) {
        const actual = fs.lstatSync(target, { bigint: true })
        ensure(actual.isDirectory() && actual.dev === owned.dev && actual.ino === owned.ino
          && canonical(fs.realpathSync(target)) === canonical(dest), 'History destination changed during cleanup.')
        fs.rmSync(target, { recursive: true })
      }
    } catch (cleanupError) {
      console.warn('Rebind history cleanup skipped: ' + cleanupError.message)
    }
    throw error
  }
}

export function run(cwd, argv) {
  const [cmd, id, ...args] = argv
  const repo = locate(cwd)
  if (cmd === 'list') { ensure(argv.length === 1, 'list takes no arguments'); return { tasks: listTasks(repo) } }
  idCheck(id)
  let reason, options = args
  if (cmd === 'abandon') {
    reason = args[0]
    options = args.slice(1)
    label(reason, 'abandon reason')
    if (!options.length || equal(options, ['--dry-run'])) return preview(repo, load(repo, id, true), reason)
  }
  if (cmd === 'close' && (!args.length || equal(args, ['--dry-run']))) return preview(repo, load(repo, id))
  return lock(repo, id, () => {
    const folder = taskPath(repo, id), archive = archivePath(repo, id)
    if (cmd === 'open') {
      const [profile, owner, ...options] = args
      const crossReview = options.includes('--cross-review')
      if (crossReview) options.splice(options.indexOf('--cross-review'), 1)
      ensure(!options.length || options[0] === '--alongside', 'open <id> <profile> <owner> [--cross-review] [--alongside <files...>]')
      const alongside = options.length ? options.slice(1).sort() : null
      if (alongside) validateAlongside(profile, alongside)
      const policy = { schemaVersion: alongside ? 3 : 2, profile, crossReview, ...(alongside ? { alongside } : {}) }
      const checks = defaults(policy)
      label(owner, 'owner')
      ensure(!exists(folder) && !exists(archive), 'Task ID already exists.')
      const baseline = snapshot(repo)
      fs.mkdirSync(folder)
      for (const name of ['inputs', 'reports', 'evidence']) fs.mkdirSync(safe(folder, name))
      const t = { ...policy, state: 'OPEN', id, owner, repo: repo.stamp, createdAt: now(), baseline, knowledge: null, candidate: null, checks }
      fs.writeFileSync(safe(folder, 'task.json'), json(t), { flag: 'wx' })
      fs.writeFileSync(safe(folder, 'inputs/PLAN.md'), '# Task plan\n\nPending: user goal, scope, acceptance criteria, risks and references. Task-only document.\n', { flag: 'wx' })
      return { id, folder, profile, requiredChecks: Object.keys(checks), existingDirtyPaths: baseline.length,
        stagedPaths: baseline.filter(row => row.index).map(row => row.path), ...(alongside ? { alongside } : {}) }
    }
    if (cmd === 'restore') {
      ensure(equal(args, ['--apply']), 'restore <id> --apply')
      const receipt = readJson(safe(archive, 'receipt.json')), source = safe(archive, 'task')
      ensure(((receipt.schemaVersion === 1 && receipt.state === 'CLOSED') || (receipt.schemaVersion === 2 && ['CLOSED', 'INCOMPLETE'].includes(receipt.state))) && receipt.id === id && canonical(receipt.repo.root) === canonical(repo.root), 'Archive identity mismatch.')
      ensure(equal(receipt.files, inventory(source)), 'Archive content changed; restore blocked.')
      const target = safe(repo.root, '.task-work/.recovered/' + id)
      ensure(!exists(target), 'Recovered copy already exists.')
      fs.mkdirSync(path.dirname(target), { recursive: true })
      const temp = safe(repo.root, '.task-work/.recovered/.copy-' + randomUUID())
      fs.mkdirSync(temp)
      try {
        for (const item of receipt.files) {
          const p = safe(temp, item.path)
          if (item.kind === 'dir') fs.mkdirSync(p)
          else fs.copyFileSync(safe(source, item.path), p, fs.constants.COPYFILE_EXCL)
        }
        ensure(equal(receipt.files, inventory(temp)), 'Recovery hash mismatch.')
        fs.copyFileSync(safe(archive, 'receipt.json'), safe(temp, 'ARCHIVE_RECEIPT.json'), fs.constants.COPYFILE_EXCL)
        ensure(!exists(target), 'Recovery destination appeared.')
        fs.renameSync(temp, target)
      } catch (e) { throw new Error('Recovery incomplete; original retained, isolated copy: ' + temp + '; ' + e.message) }
      return { id, recovered: target, archive, note: 'Historical copy, not an active task.' }
    }
    const l = load(repo, id, ['rebind', 'abandon'].includes(cmd)), t = l.t
    if (cmd === 'rebind') { ensure(args.length === 1, 'rebind <id> <reason>'); return rebind(repo, l, args[0]) }
    if (cmd === 'knowledge') {
      const [status, note, ...paths] = args
      ensure(['UNCHANGED', 'UPDATED'].includes(status) && (status === 'UPDATED' ? paths.length > 0 : !paths.length), 'knowledge <id> <UNCHANGED|UPDATED> <reason> [paths...]')
      label(note, 'knowledge reason'); paths.forEach(relativeFile)
      ensure(new Set(paths).size === paths.length, 'Duplicate knowledge path.')
      const knowledge = { status, note, paths: paths.sort() }
      if (equal(t.knowledge, knowledge)) return { id, knowledge }
      t.knowledge = knowledge; reset(t)
      saveJson(l.file, t)
      return { id, knowledge: t.knowledge }
    }
    if (cmd === 'seal') {
      if (t.schemaVersion >= 2 && args[0] === '--cross-review') { t.crossReview = true; args.shift() }
      args.forEach(relativeFile)
      const { scope, included, parallel } = partition(t, snapshot(repo))
      ensure(equal(args.sort(), scope), 'Declared scope differs from actual changes: ' + JSON.stringify(scope))
      ensure(scope.length || t.profile === 'docs', 'No changed paths (only docs profile permits read-only audit).')
      const fp = fingerprint(t, included, scope)
      const unchanged = fp === t.candidate?.fingerprint
      if (!unchanged) {
        t.candidate = { scope, fingerprint: fp, sealedAt: now(), ...(t.alongside ? { parallelAtSeal: parallel } : {}) }
        t.checks = defaults(t); saveJson(l.file, t)
      }
      return { id, ...t.candidate, unchanged, requiredChecks: Object.keys(t.checks), ...(t.alongside ? { alongside: t.alongside } : {}) }
    }
    if (cmd === 'record') {
      const [key, status, actor, ...paths] = args, keys = Object.keys(defaults(t))
      ensure(keys.includes(key) && ['PASS', 'FAIL', 'BLOCKED'].includes(status) && paths.length && new Set(paths).size === paths.length, 'record <id> <check> <PASS|FAIL|BLOCKED> <actor> <evidence paths...>')
      const fp = verify(repo, t); checkActor(t, key, actor)
      t.checks[key] = { status, actor, candidate: fp, evidence: paths.map(p => evidence(folder, p)), recordedAt: now() }
      saveJson(l.file, t)
      return { id, key, status, candidate: fp }
    }
    if (cmd === 'close' || cmd === 'abandon') {
      ensure(options.length === 3 && options[0] === '--apply' && options[1] === '--expect' && /^[a-f0-9]{64}$/.test(options[2]), 'Preview first, then --apply --expect <planDigest>')
      const plan = preview(repo, l, reason)
      ensure(plan.ready, 'Close blocked: ' + plan.blockers.join('; '))
      ensure(plan.planDigest === options[2], 'Plan changed; preview again.')
      fs.mkdirSync(path.dirname(archive), { recursive: true })
      ensure(equal(repo.stamp, locate(repo.root).stamp) && preview(repo, l, reason).planDigest === plan.planDigest, 'Task changed during close.')
      fs.mkdirSync(archive)
      const receipt = safe(archive, 'receipt.json'), state = reason ? 'INCOMPLETE' : 'CLOSED'
      try {
        fs.writeFileSync(receipt, json({ schemaVersion: 2, state, id, closedAt: now(), repo: t.repo,
          ...(plan.alongside ? { alongside: plan.alongside, parallelAtClose: plan.parallelAtClose } : {}),
          ...(reason ? { reason, archivedAtRepo: repo.stamp, candidateStatus: plan.candidateStatus, checks: t.checks, evidenceIssues: plan.evidenceIssues } : {}), candidate: plan.candidate, planDigest: plan.planDigest, files: plan.files }), { flag: 'wx' })
        fs.renameSync(folder, safe(archive, 'task'))
      } catch (e) {
        if (exists(receipt)) fs.unlinkSync(receipt)
        fs.rmdirSync(archive)
        throw e
      }
      return { id, state, archive, candidate: plan.candidate, files: plan.files.length }
    }
    throw new Error('Unknown command. See docs/agent-routing/task-lifecycle.md.')
  })
}
if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  try {
    const result = run(process.cwd(), process.argv.slice(2))
    console.log(json(result).trimEnd())
    if (result.ready === false) process.exitCode = 2
  } catch (e) { console.error('Task lifecycle blocked: ' + e.message); process.exitCode = 1 }
}
