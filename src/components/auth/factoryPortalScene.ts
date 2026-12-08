type Point = [number, number, number]
type Material = 'base' | 'top' | 'wall' | 'side' | 'cut' | 'roof' | 'inner' | 'cavity'
type Face = { id: string; corners: Point[]; material: Material }
type Engraving = { id: string; points: Point[]; kind: 'inset' | 'tick' }

type Layer = { faces: Face[]; engravings: Engraving[] }

const square = (radius: number, z: number): Point[] => [
  [-radius, -radius, z], [radius, -radius, z], [radius, radius, z], [-radius, radius, z],
]

function rim(
  id: string, a: Point[], b: Point[], material: Material | ((face: number) => Material),
): Face[] {
  return a.map((point, i) => {
    const next = (i + 1) % a.length
    return {
      id: `${id}-${i}`,
      corners: [point, a[next]!, b[next]!, b[i]!],
      material: typeof material === 'function' ? material(i) : material,
    }
  })
}

const wall = (i: number) => i % 2 ? 'wall' as const : 'side' as const

function plate(id: string, size: number, bottom: number, top: number, ghost = false): Layer {
  const bevel = .043
  const upper = square(size - bevel, top)
  const shoulder = square(size, top - bevel)
  const foot = square(size, bottom + bevel)
  const lower = square(size - bevel, bottom)
  const engraving: Engraving[] = [{
    id: `${id}-engraved`,
    points: square(size - .16, top + .002),
    kind: 'inset',
  }]
  if (!ghost) {
    const z = top + .002
    for (const i of [0, 1, 2, 3]) {
      const x = size * (.20 + i * .085)
      engraving.push({
        id: `${id}-tick-${i}`,
        points: [[x, size - .24, z], [x, size - .35, z]],
        kind: 'tick',
      })
    }
  }
  return {
    faces: [
      ...rim(`${id}-heel`, lower, foot, ghost ? 'base' : 'cut'),
      ...rim(`${id}-wall`, foot, shoulder, ghost ? 'base' : wall),
      ...rim(`${id}-bevel`, shoulder, upper, ghost ? 'base' : 'cut'),
      { id: `${id}-plane`, corners: upper, material: ghost ? 'base' : 'top' },
    ],
    engravings: engraving,
  }
}

function tower(): Layer {
  const bottom = 1.59, top = 3.01
  const outer = square(.785, top - .042)
  const roof = square(.742, top)
  const lip = square(.518, top)
  const throat = square(.474, top - .042)
  const interior = square(.474, bottom + .045)
  return {
    faces: [
      ...rim('tower-wall', square(.785, bottom), outer, wall),
      ...rim('tower-outer-cut', outer, roof, 'cut'),
      ...rim('tower-roof', roof, lip, 'roof'),
      ...rim('tower-inner-cut', lip, throat, 'cut'),
      ...rim('tower-inner', throat, interior, 'inner'),
      { id: 'tower-well', corners: interior, material: 'cavity' },
    ],
    engravings: [{ id: 'tower-inset', points: square(.695, top + .002), kind: 'inset' }],
  }
}

const layers = [
  plate('plinth', 2.05, -.11, .045, true),
  plate('lower', 1.78, .25, .63),
  plate('upper', 1.35, 1.22, 1.47),
  tower(),
]

export function portalFrame(horizontal = 0, vertical = 0, phase = 0, opening = 0) {
  const cycle = phase * Math.PI * 2
  const sway = Math.sin(cycle * 2)
  const drift = Math.sin(cycle * 3)
  const yaw = Math.PI / 4 + horizontal * .32 + sway * .066
  const pitch = .5 - vertical * .20 + drift * .024
  const sy = Math.sin(yaw), cy = Math.cos(yaw)
  const sp = Math.sin(pitch), cp = Math.cos(pitch)
  const lift = [0, .028 * drift, .11 * Math.sin(cycle * 3 + .52) + opening * .12, .18 * drift + opening * .29]

  function projection([u, v, z]: Point, offset: number) {
    const lateral = u * cy - v * sy
    const forward = u * sy + v * cy
    const elevation = z + offset - 1.23
    const depth = forward * cp + elevation * sp
    const zoom = 65 * 24 / (24 - depth)
    return {
      x: 350 + lateral * zoom,
      y: 188 + (forward * sp - elevation * cp) * zoom,
      depth,
    }
  }

  function path(points: ReturnType<typeof projection>[], close: boolean) {
    return points.map(({ x, y }, i) => `${i ? 'L' : 'M'}${x.toFixed(2)} ${y.toFixed(2)}`).join(' ') + (close ? 'Z' : '')
  }

  return layers.map((layer, index) => {
    const offset = lift[index]!
    return {
      faces: layer.faces.map(face => {
        const points = face.corners.map(corner => projection(corner, offset))
        return {
          id: face.id,
          material: face.material,
          path: path(points, true),
          depth: points.reduce((sum, point) => sum + point.depth, 0) / points.length,
        }
      }).sort((a, b) => a.depth - b.depth),
      engravings: layer.engravings.map(mark => ({
        id: mark.id,
        kind: mark.kind,
        path: path(mark.points.map(point => projection(point, offset)), mark.kind === 'inset'),
      })),
    }
  })
}

export const portalRing = { x: 350, y: 223, radius: 190 }
export const portalPeriod = 9.6

export function portalRingPoint(turn: number, extraRadius = 0) {
  const angle = turn * Math.PI * 2
  const radius = portalRing.radius + extraRadius
  return {
    x: portalRing.x + Math.cos(angle) * radius,
    y: portalRing.y + Math.sin(angle) * radius,
  }
}

// Keep the factories in the same order even if a public listing is absent.
// Positions express the illustration's composition, not company geography.
const siteIds = ['group-management', 'huadeng', 'huakang-a', 'huakang-b', 'huaxing', 'huakang-c', 'huakang-d'] as const
export const portalSites = siteIds.map((id, index) => {
  const turn = index / siteIds.length - 128 / 360
  const point = portalRingPoint(turn)
  const text = portalRingPoint(turn, 23)
  return {
    id, turn, ...point,
    labelX: text.x - point.x,
    labelY: text.y - point.y,
  }
})

export function portalAutoSignal(phase: number, sites: readonly { id: string; turn: number }[]) {
  let id = '', seconds = Infinity
  for (const site of sites) {
    const distance = (((phase - site.turn) % 1 + 1) % 1) * portalPeriod
    if (distance < seconds) {
      seconds = distance
      id = site.id
    }
  }
  return { id, progress: Math.min(1, seconds / 1.08) }
}

type ScreenPoint = ReturnType<typeof portalRingPoint>

export function portalLink(site: ScreenPoint) {
  const relay: ScreenPoint = { x: portalRing.x, y: 242 }
  const elbow: ScreenPoint = {
    x: portalRing.x + (site.x - portalRing.x) * .50 + (site.y - portalRing.y) * .14,
    y: relay.y + (site.y - relay.y) * .40,
  }
  return {
    from: site, elbow, relay,
    path: `M${site.x} ${site.y}Q${elbow.x} ${elbow.y} ${relay.x} ${relay.y}`,
  }
}

export function portalPacket(link: ReturnType<typeof portalLink>, progress: number) {
  const t = Math.min(1, Math.max(progress, 0))
  const rest = 1 - t
  return {
    x: rest * rest * link.from.x + 2 * rest * t * link.elbow.x + t * t * link.relay.x,
    y: rest * rest * link.from.y + 2 * rest * t * link.elbow.y + t * t * link.relay.y,
  }
}
