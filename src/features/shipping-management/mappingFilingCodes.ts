// Only mapping keys are adjusted. Never rewrite a schedule or shipping line.
export function mappingLookupCode(code: string) {
  return code.replace(/^(\d+)-(?:[1379]|7\/-8|1\/-2)$/, '$1')
}

export function mappingFilingCodes(value: string) {
  const code = String(value ?? '').trim()
  // This is a confirmed pair, not a general separator for numeric item codes.
  if (code === '950590-2171173340') return ['950590', '2171173340']
  const lookup = mappingLookupCode(code)
  return [lookup === code ? value : lookup]
}
