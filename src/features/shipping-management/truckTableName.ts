export function formatTruckTableName(transportValue: unknown, portValue: unknown): string {
  const transport = String(transportValue ?? '').trim().replace(/[，,\s]+$/, '')
  const carrier = transport ? (transport.endsWith('运输') ? transport : `${transport}运输`) : ''
  const port = String(portValue ?? '').trim()
  if (carrier && port) return `${carrier}，出${port}`
  return port ? `出${port}` : carrier
}

export function manualTruckTableName(value: unknown, edited: unknown, transport: unknown, port: unknown): string {
  const name = String(value ?? '').trim()
  if (!name || edited === false) return ''
  if (edited === true) return name
  // Older documents can contain a generated carrier name or a vehicle label as their title.
  const generated = name === formatTruckTableName(transport, port) || name === formatTruckTableName(transport, '')
  return generated || /^[盐蛇](?:田|口)?客上车\s*W?\d+车$/i.test(name) ? '' : name
}
