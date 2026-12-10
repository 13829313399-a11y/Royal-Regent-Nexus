import outline from './rr-outline.txt?raw'

type Point = [number, number]
const cross = (a: Point, b: Point, c: Point) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
function inward(a: Point, b: Point): Point {
  const dx = b[0] - a[0],
    dy = b[1] - a[1],
    d = Math.hypot(dx, dy)
  return [-dy / d, dx / d]
}
// Both R contours are simple polygons. Ear clipping keeps the open counters intact.
function face(p: Point[]) {
  const remaining = p.map((_, i) => i),
    triangles: number[] = []
  while (remaining.length > 2) {
    const n = remaining.length
    const ear = remaining.findIndex((j, k) => {
      const i = remaining[(k + n - 1) % n]!,
        l = remaining[(k + 1) % n]!
      const a = p[i]!,
        b = p[j]!,
        c = p[l]!
      return (
        cross(a, b, c) > 0 &&
        !remaining.some(
          (m) =>
            m !== i &&
            m !== j &&
            m !== l &&
            cross(a, b, p[m]!) >= 0 &&
            cross(b, c, p[m]!) >= 0 &&
            cross(c, a, p[m]!) >= 0,
        )
      )
    })
    if (ear < 0) throw Error('Invalid brand contour')
    triangles.push(remaining[(ear + n - 1) % n]!, remaining[ear]!, remaining[(ear + 1) % n]!)
    remaining.splice(ear, 1)
  }
  return triangles
}
export function extrudeBrand(data: number[], indices: number[]) {
  for (const path of outline.split('M').slice(1)) {
    const points = Array.from(
      path.matchAll(/(\d+)\s+(\d+)/g),
      (m) => [(Number(m[1]) - 743) * 0.00116, (542 - Number(m[2])) * 0.00116] as Point,
    )
    const n = points.length
    if (points.reduce((a, p, i) => a + cross([0, 0], p, points[(i + 1) % n]!), 0) < 0) points.reverse()
    const normals = points.map((p, i) => inward(p, points[(i + 1) % n]!))
    const edge = points.map(([x, y], i): Point => {
      const a = normals[(i + n - 1) % n]!,
        b = normals[i]!
      const k = 0.01 / Math.max(0.36, 1 + a[0] * b[0] + a[1] * b[1])
      return [x + k * (a[0] + b[0]), y + k * (a[1] + b[1])]
    })
    const start = data.length / 8
    for (const p of edge) data.push(...p, 0.245, 0, 0, 1, 23, 12)
    indices.push(...face(points).map((i) => start + i))
    const base = data.length / 8
    for (const p of points) data.push(...p, 0.065, 0, 0, -1, 20, 12)
    indices.push(
      ...face(points)
        .reverse()
        .map((i) => base + i),
    )
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n,
        [x, y] = normals[i]!
      function band(a: Point[], b: Point[], z: number, h: number, mat: number, nz: number) {
        const k = data.length / 8
        for (const [p, d] of [
          [a[i]!, z],
          [a[j]!, z],
          [b[i]!, h],
          [b[j]!, h],
        ] as const)
          data.push(...p, d, -x, -y, nz, mat, 12)
        indices.push(k, k + 1, k + 2, k + 2, k + 1, k + 3)
      }
      band(points, points, 0.065, 0.089, 20, 0)
      band(points, points, 0.089, 0.195, 21, 0)
      band(points, points, 0.195, 0.207, 22, 0)
      band(points, points, 0.207, 0.233, 21, 0)
      band(points, edge, 0.233, 0.245, 22, 0.92)
    }
  }
}

export function sealCamera(m: Float32Array, x: number, y: number, open: number) {
  const yaw = -0.49 + 0.12 * open + 0.3 * x,
    pitch = -0.34 + 0.09 * open + 0.25 * y,
    roll = 0.115 - 0.09 * open + 0.055 * x
  const a = Math.cos(yaw),
    b = Math.sin(yaw),
    c = Math.cos(pitch),
    d = Math.sin(pitch),
    e = Math.cos(roll),
    f = Math.sin(roll)
  m.set([
    e * a - f * d * b,
    f * a + e * d * b,
    -c * b,
    -f * c,
    e * c,
    d,
    e * b + f * d * a,
    f * b - e * d * a,
    c * a,
  ])
}
