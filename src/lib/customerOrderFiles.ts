/** Preserve successive selections; metadata alone cannot prove identical contents. */
export function appendOrderFiles(existing: File[], incoming: File[]): File[] {
  const seen = new Set(existing)
  return [...existing, ...incoming.filter(file => {
    if (seen.has(file)) return false
    seen.add(file)
    return true
  })]
}
