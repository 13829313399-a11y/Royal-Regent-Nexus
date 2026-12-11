import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { parseArgs } from 'node:util'
import ts from 'typescript'

const project = fileURLToPath(new URL('../', import.meta.url))
const read = file => fs.readFileSync(file, 'utf8').replaceAll('\r\n', '\n')

function checkShape(value, spec, defs, key, issues) {
  if (spec.$ref) return checkShape(value, defs[spec.$ref.split('/').pop()], defs, key, issues)
  if (spec.enum) {
    if (!spec.enum.includes(value)) issues.push(`${key}: invalid value`)
  } else if (spec.type === 'string') {
    if (typeof value !== 'string' || !value.trim()) issues.push(`${key}: expected nonempty string`)
  } else if (spec.type === 'array' && Array.isArray(value)) {
    value.forEach((item, i) => checkShape(item, spec.items, defs, `${key}[${i}]`, issues))
  } else if (spec.type === 'object' && value && typeof value === 'object' && !Array.isArray(value)) {
    for (const field of spec.required) if (!Object.hasOwn(value, field)) issues.push(`${key}: missing ${field}`)
    for (const [field, item] of Object.entries(value)) {
      if (Object.hasOwn(spec.properties, field)) checkShape(item, spec.properties[field], defs, `${key}.${field}`, issues)
      else if (spec.additionalProperties === false) issues.push(`${key}: unknown field ${field}`)
    }
  } else issues.push(`${key}: expected ${spec.type}`)
}

function routeNames(root) {
  const names = new Set()
  function ast(file) {
    return ts.createSourceFile(file, read(path.join(root, file)), ts.ScriptTarget.Latest, true)
  }
  function declarations(file) {
    return file.statements.filter(ts.isVariableStatement).flatMap(s => [...s.declarationList.declarations])
  }
  const router = ast('src/router/index.ts')
  const imports = new Map()
  for (const stmt of router.statements.filter(ts.isImportDeclaration)) {
    const bindings = stmt.importClause?.namedBindings
    if (!bindings || !ts.isNamedImports(bindings) || !(stmt.moduleSpecifier.text.startsWith('@/features/') && stmt.moduleSpecifier.text.endsWith('/routes'))) continue
    for (const item of bindings.elements) imports.set(item.name.text, stmt.moduleSpecifier.text.replace('@/', 'src/') + '.ts')
  }
  function collect(node) {
    if (ts.isSpreadElement(node) && ts.isIdentifier(node.expression) && imports.has(node.expression.text)) {
      const definition = declarations(ast(imports.get(node.expression.text))).find(d => d.name.getText() === node.expression.text)
      if (definition?.initializer) collect(definition.initializer)
      return
    }
    if (ts.isObjectLiteralExpression(node)) {
      const fields = new Map(node.properties.filter(ts.isPropertyAssignment).map(p => [p.name.getText(), p.initializer]))
      if (!fields.has('path') || !['component', 'redirect', 'children'].some(k => fields.has(k))) return
      const name = fields.get('name')
      if (name && ts.isStringLiteral(name)) names.add(name.text)
      // The fabric router registers section names from its navigation map.
      if (name && ts.isConditionalExpression(name) && name.whenTrue.getText() === 'fabricWarehouseRouteNames[section.path]') {
        const navigation = ast('src/features/warehouse-operations/navigation.ts')
        const map = declarations(navigation).find(d => d.name.getText() === 'fabricWarehouseRouteNames')?.initializer
        if (map && ts.isObjectLiteralExpression(map)) for (const item of map.properties) {
          if (ts.isPropertyAssignment(item) && ts.isStringLiteral(item.initializer)) names.add(item.initializer.text)
        }
      }
      if (fields.has('children')) collect(fields.get('children'))
      return
    }
    ts.forEachChild(node, collect)
  }
  const routes = declarations(router).find(d => d.name.getText() === 'routes')?.initializer
  if (routes) collect(routes)
  return names
}

export function checkHelp(directory = project, { strict = false, module: selected } = {}) {
  const root = fs.realpathSync(directory), help = path.join(root, 'shared/assistant-help')
  const schema = JSON.parse(read(path.join(help, 'schema.json'))), routes = routeNames(root)
  const ids = new Set(), issues = [], drift = [], partial = [], cache = new Map()
  let articles = 0
  for (const file of fs.readdirSync(path.join(help, 'modules')).filter(f => f.endsWith('.json')).sort()) {
    let entries
    try { entries = JSON.parse(read(path.join(help, 'modules', file))) }
    catch { issues.push(`${file}: invalid JSON`); continue }
    if (!Array.isArray(entries) || !entries.length) { issues.push(`${file}: expected a nonempty article list`); continue }
    for (const [i, article] of entries.entries()) {
      // Envelope and ID uniqueness are registry-wide. Semantic/source checks can target a module.
      const key = `${file}[${i}]`, before = issues.length
      checkShape(article, schema, schema.$defs, key, issues)
      if (issues.length !== before) continue
      if (ids.has(article.id)) issues.push(`${key}: duplicate ID ${article.id}`)
      ids.add(article.id)
      if (selected && article.module_id !== selected) continue
      articles++
      if (article.status !== 'verified') partial.push(article.id)
      for (const name of article.route_names) if (!routes.has(name)) issues.push(`${article.id}: route missing ${name}`)
      if (!article.route_names.length || !article.source_refs.length) issues.push(`${article.id}: routes and source references required`)
      const sources = []
      for (const source of article.source_refs) {
        if (!/^[a-f\d]{64}$/.test(source.sha256)) { issues.push(`${article.id}: invalid fingerprint ${source.path}`); continue }
        try {
          if (path.isAbsolute(source.path) || source.path.split(/[\\/]/).includes('..')) throw Error()
          const target = fs.realpathSync(path.resolve(root, source.path))
          const rel = path.relative(root, target)
          if (!rel || rel.startsWith('..' + path.sep) || path.isAbsolute(rel) || !fs.statSync(target).isFile()) throw Error()
          if (!cache.has(target)) {
            const content = read(target)
            cache.set(target, { content, hash: createHash('sha256').update(content).digest('hex') })
          }
          const { content, hash } = cache.get(target)
          sources.push(content)
          if (!content.includes(source.symbol)) issues.push(`${article.id}: source symbol missing ${source.symbol}`)
          if (hash !== source.sha256) drift.push(`${article.id}: review ${source.path}`)
        } catch { issues.push(`${article.id}: invalid source ${source.path}`) }
      }
      for (const field of article.field_keys ?? []) if (!sources.some(content => content.includes(field))) issues.push(`${article.id}: field missing ${field}`)
    }
  }
  if (!articles) issues.push(selected ? `Unknown or empty module: ${selected}` : 'No help articles')
  return { articles, partial, issues, drift, ok: !issues.length && !(strict && drift.length) }
}

if (process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) {
  try {
    const { values } = parseArgs({ options: { strict: { type: 'boolean' }, module: { type: 'string' } } })
    const result = checkHelp(project, values)
    console.log(JSON.stringify(result, null, 2))
    if (!result.ok) process.exitCode = 1
  } catch (error) { console.error(error.message); process.exitCode = 1 }
}
