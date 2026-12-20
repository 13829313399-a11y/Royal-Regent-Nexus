import type { LocationQuery, Router } from 'vue-router'

// Both the label and the picker use the published view. Never copy draft or session query fields.
export function floorLocation(factory: string, machine?: string) {
  return { name: 'injection-scheduling', query: { factory, view: 'floor', machine } }
}

// Only traverse history entries that this workspace created. A scanned label
// can be the first page in a browser, with no safe in-app predecessor.
export function enterFloor(router: Router, factory: string) {
  return router.push({ ...floorLocation(factory), state: { icDesk: factory, icList: null } })
}

export function fromMachineList(router: Router, factory: string) {
  return router.options.history.state.icList === factory
}

export function pickMachine(router: Router, factory: string, machine: string) {
  const target = floorLocation(factory, machine)
  if (router.currentRoute.value.query.machine !== undefined) return router.replace(target)
  const icDesk = router.options.history.state.icDesk === factory ? factory : null
  return router.push({ ...target, state: { icDesk, icList: factory } })
}

export function allMachines(router: Router, factory: string) {
  if (fromMachineList(router, factory)) return router.back()
  return router.replace({ ...floorLocation(factory), state: { icList: null } })
}

export function returnToDesk(router: Router, factory: string) {
  if (router.options.history.state.icDesk === factory) {
    router.go(fromMachineList(router, factory) ? -2 : -1)
    return
  }
  return router.replace({
    name: 'injection-scheduling',
    query: { factory },
    state: { icDesk: null, icList: null },
  })
}

export function machineUrl(router: Router, factory: string, machine: string) {
  return new URL(router.resolve(floorLocation(factory, machine)).href, window.location.origin).href
}

// Only an absent parameter means all. A damaged or ambiguous label must not expand the selection.
export function floorMachine(value: LocationQuery['machine'] | undefined) {
  if (value === undefined) return undefined
  if (typeof value !== 'string' || !value || value !== value.trim() || /[\r\n\t]/.test(value))
    return null
  return value
}

export function isLocalAddress(host: string) {
  return /^(?:127\..*|0\.0\.0\.0|\[::1?\]|(?:.*\.)?localhost\.?)$/i.test(host)
}
