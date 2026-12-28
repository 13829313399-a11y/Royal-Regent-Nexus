import { toRaw } from 'vue'

export function mailContractKey(value: unknown) {
  const key = String(value ?? '').normalize('NFKC').replace(/[\s\u200b\ufeff]+/g, '')
    .replace(/[‐‑‒–—−]/g, '-').toUpperCase()
  return /^(?:[-/]+|未填|未填合同号|未识别|未知|N\/A|NULL)$/.test(key) ? '' : key
}

export function sameMailContract(a: unknown, b: unknown) {
  const key = mailContractKey(a)
  return !!key && key === mailContractKey(b)
}

export type MailSoLink = { contract: string; so: string }

// Validate the entire selection before applying any part of a combined shipment.
export function mailSoByContract(links: readonly MailSoLink[]) {
  if (!links.length) return null
  const numbers = new Map<string, string>()
  for (const { contract, so } of links) {
    const key = mailContractKey(contract)
    const value = so?.trim()
    if (!key || !value || (numbers.has(key) && numbers.get(key) !== value)) return null
    numbers.set(key, value)
  }
  return numbers
}

type Detail = { contract: string; so?: string; soEdited?: boolean }
type Choice = { key: string; value: string; original?: string; edited?: boolean }

// Keep only explicit selections in the current sheet. Historical rows can legitimately have different SOs.
export function createContractMailSo<T extends Detail>(getLines: () => readonly T[], markEdited = false) {
  const choices = new WeakMap<T, Choice>()
  let hasSelections = false

  function forget(line: T) {
    choices.delete(toRaw(line))
  }

  function set(line: T, key: string, value: string) {
    const raw = toRaw(line)
    const prior = choices.get(raw)
    if (prior?.key === key) prior.value = value
    else choices.set(raw, { key, value, original: line.so, edited: line.soEdited })
    line.so = value
    if (markEdited) line.soEdited = true
  }

  function apply(line: T, number: string) {
    return getLines().includes(line) && applyMany([{ contract: line.contract, so: number }])
  }

  function applyMany(links: readonly MailSoLink[]) {
    const numbers = mailSoByContract(links)
    if (!numbers) return false
    const lines = getLines()
    const existing = new Set(lines.map(line => mailContractKey(line.contract)))
    for (const key of numbers.keys()) if (!existing.has(key)) return false
    hasSelections = true
    for (const target of lines) {
      const key = mailContractKey(target.contract)
      const value = numbers.get(key)
      if (value) set(target, key, value)
    }
    return true
  }

  // A row can be edited in place, or replaced with a schedule match after an async lookup.
  function inherit(line: T, previous?: T) {
    if (!hasSelections) return false
    const key = mailContractKey(line.contract)
    const prior = previous && choices.get(toRaw(previous))
    if (prior && line !== previous && line.so === prior.value) choices.set(toRaw(line), { ...prior })
    const current = choices.get(toRaw(line))
    if (current && current.key !== key) {
      if (line.so === current.value) {
        if (current.original === undefined) delete line.so
        else line.so = current.original
        if (markEdited) {
          if (current.edited === undefined) delete line.soEdited
          else line.soEdited = current.edited
        }
      }
      forget(line)
    }
    if (!key) return !!current
    const own = current?.key === key ? current : prior?.key === key ? prior : undefined
    let value = own?.value
    if (!value) {
      for (const other of getLines()) {
        const choice = choices.get(toRaw(other))
        if (choice?.key === key && mailContractKey(other.contract) === key) {
          value = choice.value
          break
        }
      }
    }
    if (!value) return !!current
    set(line, key, value)
    return true
  }

  return { apply, applyMany, inherit, forget, isSelected: (line: T) => choices.has(toRaw(line)) }
}
