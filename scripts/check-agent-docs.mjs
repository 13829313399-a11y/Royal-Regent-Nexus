import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import MarkdownIt from 'markdown-it'
import { run as task } from './close-task.mjs'

const md = new MarkdownIt({ html: true })
const entrypoints = ['AGENTS.md', 'PROJECT_MEMORY.md', 'DESIGN.md', 'docs/frontend/WORKFLOWS.md', 'docs/frontend/UI_BRIEF_TEMPLATE.md']
const sharedTrees = ['docs/agent-routing', 'docs/project-memory', '.agents/skills']
const privatePart = /(?:^|\/)(?:private|originals|notes|secrets)(?:\/|$)|\.local\.md$/i
const clientRules = [
  'AGENT.md', 'AGENTS.md', 'AGENTS.override.md', 'CODEX.md', 'AGY.md', 'ANTIGRAVITY.md', 'CLAUDE.md', 'GEMINI.md',
  '.codex/rules/*.rules', '.agent/rules/**/*.md', '.agents/rules/**/*.md', '.claude/rules/**/*.md',
  '.cursorrules', '.cursor/rules/*.mdc', '.github/copilot-instructions.md', '.github/instructions/*.instructions.md',
].map(pattern => '**/' + pattern)
const budgets = new Map([['AGENTS.md', 50], ['PROJECT_MEMORY.md', 45], ['DESIGN.md', 130], ['docs/frontend/WORKFLOWS.md', 60]])
const posix = p => p.split(path.sep).join('/')

function git(root, args, input) {
  const p = spawnSync('git', ['-C', root, ...args], { encoding: 'utf8', input, maxBuffer: 16 * 1024 * 1024,
    env: { ...process.env, GIT_OPTIONAL_LOCKS: '0' } })
  if (p.error || (p.status !== 0 && !(args[0] === 'check-ignore' && p.status === 1))) throw Error(p.error?.message ?? p.stderr)
  return p.stdout.split('\0').filter(Boolean)
}

function insideRoot(root, absolute) {
  const relative = path.relative(root, fs.realpathSync(absolute))
  return relative !== '..' && !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative)
}

function sharedMarkdown(root, dir, errors) {
  const absolute = path.join(root, dir)
  if (!fs.existsSync(absolute)) return []
  if (!insideRoot(root, absolute)) { errors.push('Shared directory leaves repository: ' + dir); return [] }
  if (fs.lstatSync(absolute).isSymbolicLink()) return []
  return fs.readdirSync(absolute, { withFileTypes: true }).flatMap(entry => {
    const file = dir + '/' + entry.name
    if (privatePart.test(file) || entry.isSymbolicLink()) return []
    if (entry.isDirectory()) return sharedMarkdown(root, file, errors)
    return entry.isFile() && file.endsWith('.md') ? [file] : []
  })
}

function parse(text) {
  const links = [], anchors = new Set(), counts = new Map()
  const tokens = md.parse(text, {})
  for (const [i, token] of tokens.entries()) {
    if (token.type === 'heading_open') {
      const title = (tokens[i + 1].children ?? []).map(child => child.content).join('')
      const slug = title.trim().toLowerCase().replace(/[^\p{L}\p{N}\p{M}\s_-]/gu, '').replace(/\s/g, '-')
      const n = counts.get(slug) ?? 0
      anchors.add(n ? slug + '-' + n : slug)
      counts.set(slug, n + 1)
    }
    for (const child of [token, ...(token.children ?? [])]) {
      if (child.type === 'link_open') links.push(child.attrGet('href'))
      if (child.type === 'image') links.push(child.attrGet('src'))
      if (child.type.startsWith('html')) {
        for (const match of child.content.matchAll(/<(?:a|span)\b[^>]*?\b(?:id|name)=["']([^"']+)["']/gi)) anchors.add(match[1])
        for (const match of child.content.matchAll(/<(?:a|img)\b[^>]*?\b(?:href|src)=["']([^"']+)["']/gi)) links.push(match[1])
      }
    }
  }
  return { links, anchors }
}

export function checkAgentDocs(directory) {
  const root = fs.realpathSync(directory)
  const errors = [], warnings = [], cache = new Map()
  const docs = new Set([...entrypoints, ...sharedTrees.flatMap(dir => sharedMarkdown(root, dir, errors))])
  const primary = new Set(docs), topics = new Set(), tests = new Set(), sources = new Set()
  const indexedCode = new Set()
  const businessFiles = git(root, ['ls-files', '-co', '--exclude-standard', '-z', '--', 'docs/business/*.md'])
  for (const file of businessFiles) if (fs.existsSync(path.join(root, file))) docs.add(file)
  const business = path.join(root, 'docs/business')
  if (fs.existsSync(business) && insideRoot(root, business)) {
    for (const entry of fs.readdirSync(business, { withFileTypes: true })) {
      if (entry.isFile() && entry.name.endsWith('-contract.md')) docs.add('docs/business/' + entry.name)
    }
  }
  const pages = file => {
    if (!cache.has(file)) {
      const text = fs.readFileSync(path.join(root, file), 'utf8')
      cache.set(file, { text, ...parse(text) })
    }
    return cache.get(file)
  }
  for (const file of docs) {
    if (!fs.existsSync(path.join(root, file))) { errors.push(`Missing document: ${file}`); continue }
    if (!insideRoot(root, path.join(root, file))) { errors.push('Document leaves repository: ' + file); continue }
    const { text, links } = pages(file)
    const normalized = text.replaceAll('\r\n', '\n')
    const lines = normalized.split('\n')
    if (lines.at(-1) === '') lines.pop()
    const limit = budgets.get(file) ?? (file.endsWith('/SKILL.md') ? 50 : null)
    if (limit && lines.length > limit) warnings.push('Review length: ' + file + ' (guide ' + limit + ' lines)')
    const isTopic = file.startsWith('docs/project-memory/')
    if (isTopic) topics.add(file)
    if (/^docs\/project-memory\/[^/]+\.md$/.test(file)) {
      const characters = [...normalized].length
      if (lines.length > 80 || characters > 8000) warnings.push(
        'Review length: ' + file + ' (' + lines.length + ' lines, ' + characters + ' characters; guide 80 lines / 8000 characters)')
    }
    for (const href of links) {
      if (!href || /^(?:[a-z][a-z\d+.-]*:|\/\/)/i.test(href)) continue
      // Site routes in business manuals are application links. Repository links are relative.
      if (href.startsWith('/') && !/^\/(?:docs|src|backend|services|scripts)\//.test(href)) continue
      let target, fragment
      try {
        const hash = href.indexOf('#'), name = decodeURIComponent((hash < 0 ? href : href.slice(0, hash)).split('?')[0])
        fragment = hash < 0 ? '' : decodeURIComponent(href.slice(hash + 1))
        const absolute = name.startsWith('/') ? path.resolve(root, '.' + name) : path.resolve(root, path.dirname(file), name || path.basename(file))
        target = posix(path.relative(root, absolute))
        if (target === '..' || target.startsWith('../') || path.isAbsolute(target)) { warnings.push(`External workspace reference: ${file} → ${href}`); continue }
        if (!fs.existsSync(absolute)) { errors.push(`Missing target: ${file} → ${href}`); continue }
        if (!insideRoot(root, absolute)) { errors.push(`Target leaves repository: ${file} → ${href}`); continue }
        if (fragment && target.endsWith('.md') && !pages(target).anchors.has(fragment)) errors.push(`Missing anchor: ${file} → ${href}`)
      } catch (e) { errors.push(`Invalid reference: ${file} → ${href} (${e.message})`); continue }
      const isTest = /(?:^|\/)(?:tests|__tests__)(?:\/|$)/.test(target)
      const isSource = /^(?:src|backend|edge|services|scripts|tools|shinobu-web)\//.test(target) && !target.endsWith('.md')
      if ((isTopic || file === 'docs/agent-routing/repo-map.md') && (isSource || isTest)) indexedCode.add(target)
      if (isTopic && isTest) tests.add(target)
      else if (isTopic && isSource) sources.add(target)
      if (primary.has(file) && target.endsWith('.md') && target.startsWith('docs/') && !target.startsWith('docs/archive/')) docs.add(target)
    }
    if (primary.has(file)) {
      for (const line of lines) {
        if (/(?:必须|须先|先读|必须遵循|以.{0,12}为准).*(?:archive\/|\.task-work\/[^<])/.test(line) && !/仅供追溯|仅用于追溯/.test(line)) warnings.push(`Check historical dependency: ${file}`)
      }
    }
  }
  const probes = ['.agents/skills/example/references/example.md', 'docs/project-memory/example/topic.md', 'docs/agent-routing/example/topic.md',
    'docs/business/example-contract.md']
  const ignored = (files, ...options) => files.length ? git(root, ['check-ignore', ...options, '-z', '--stdin'], files.join('\0') + '\0') : []
  const formal = [...docs].filter(f => f.startsWith('docs/business/') || sharedTrees.some(dir => f.startsWith(dir + '/')))
  for (const file of [...ignored([...docs]), ...ignored([...formal, ...probes], '--no-index')]) errors.push(`Shared document ignored by Git: ${file}`)
  for (const file of ignored([...indexedCode], '--no-index')) warnings.push('Review Git-ignored source or test entry: ' + file)
  const secrets = ['.task-work/example/reports/notes.md', 'backend/data/example.db', 'docs/business/notes/example.md',
    'docs/business/originals/example.xlsx', 'services/three-d-printer-connector/config.json', 'deploy/three-d-printing/secrets/example.key']
  const protectedSet = new Set(ignored(secrets))
  for (const file of secrets) if (!protectedSet.has(file)) errors.push(`Private path no longer ignored: ${file}`)

  // Report named instruction files, including locally ignored Markdown. Keep private trees pruned.
  const clients = git(root, ['ls-files', '-co', '--exclude-standard', '--exclude=!**/.codex/rules/',
    ...clientRules.map(p => '--exclude=!' + p), '-z', '--', ...clientRules.map(p => ':(glob,icase)' + p)])
  for (const file of clients) {
    if (!fs.existsSync(path.join(root, file)) || file === 'AGENTS.md') continue
    if (file === 'shinobu-web/CLAUDE.md' && insideRoot(root, path.join(root, file)) && pages(file).links.includes('../AGENTS.md')) continue
    warnings.push(`Review client-specific instructions: ${file}`)
  }
  if (fs.existsSync(path.join(root, '.task-work'))) {
    try {
      const { tasks } = task(root, ['list'])
      const stale = tasks.filter(t => t.candidateStatus === 'STALE').length, invalid = tasks.filter(t => t.state === 'INVALID_MANIFEST').length
      if (stale || invalid) warnings.push(`task:list: ${stale} stale candidate(s), ${invalid} invalid manifest(s)`)
    } catch (error) { warnings.push('Task inventory unavailable: ' + error.message) }
  }
  return { documents: docs.size, topics: topics.size, sourceEntries: sources.size, testEntries: tests.size,
    errors: [...new Set(errors)], warnings: [...new Set(warnings)] }
}

if (process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) {
  try {
    const result = checkAgentDocs(process.cwd())
    console.log(JSON.stringify(result, null, 2))
    if (result.errors.length) process.exitCode = 1
  } catch (error) { console.error(error.message); process.exitCode = 1 }
}
