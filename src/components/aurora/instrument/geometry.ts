import { extrudeBrand } from './brand'
// Local orthographic models. Every vertex carries a material, a moving part and a finish.
// Z is the assembly axis. Parts with the same joint share one draw call.
type V = [number, number, number]
const tau = 2 * Math.PI
const { sin, cos, PI } = Math
const steel = 1,
  black = 2,
  chrome = 3,
  copper = 4,
  light = 5,
  emblem = 6
const rubber = 7,
  dial = 8,
  glass = 9,
  blue = 10,
  screw = 11,
  core = 12,
  amber = 13
export function geometry(kind: 'production' | 'qc' | 'group') {
  const data: number[] = [],
    indices: number[] = []
  let part = 0
  // Symmetric rounded profiles, including the milled chamfer around both faces.
  function slab(
    x: number,
    y: number,
    z: number,
    a: number,
    b: number,
    r: number,
    h: number,
    bevel: number,
    mat: number,
    segments = 8,
  ) {
    const profiles: [number, number, number, number][] = []
    const steps = bevel ? 4 : 1
    for (const side of [-1, 1])
      for (let j = 0; j <= steps; j++) {
        const t = ((side < 0 ? j - steps : j) * PI) / (2 * steps)
        profiles.push([
          Math.max(0.00001, r - bevel + bevel * cos(t)),
          z + side * (h - bevel) + bevel * sin(t),
          cos(t),
          sin(t),
        ])
      }
    const round = a === r && b === r
    const N = round ? segments * 4 : (segments + 1) * 4
    const first = data.length / 8
    for (let j = 0; j < profiles.length; j++) {
      const [radius, height, slope, nz] = profiles[j]!
      for (let i = 0; i < N; i++) {
        const quadrant = Math.floor(i / (segments + 1))
        const t = round ? (tau * i) / N : ((quadrant + (i % (segments + 1)) / segments) * PI) / 2
        const cx = cos(t),
          cy = sin(t)
        const px = x + (quadrant === 0 || quadrant === 3 ? 1 : -1) * (a - r) + radius * cx
        const py = y + (quadrant < 2 ? 1 : -1) * (b - r) + radius * cy
        data.push(px, py, height, cx * slope, cy * slope, nz, mat, part)
        const p = first + j * N + i,
          q = first + j * N + ((i + 1) % N)
        if (j > 0) indices.push(p - N, q - N, p, p, q - N, q)
      }
    }
    const top = first + (profiles.length - 1) * N
    for (let i = 1; i < N - 1; i++) indices.push(first, first + i + 1, first + i, top, top + i, top + i + 1)
  }
  function disc(x: number, y: number, z: number, r: number, h: number, m: number, bevel = 0.004, n = 8) {
    slab(x, y, z, r, r, r, h, Math.min(bevel, h * 0.95), m, n)
  }
  // Closed annuli have open centres so the iris and the sliding pins stay visible.
  function ring(z: number, ri: number, ro: number, h: number, m: number, bevel = 0.005, n = 112) {
    const b = Math.min(bevel, (ro - ri) * 0.41, h * 0.82)
    const path: [number, number, number, number][] = [
      [ri + b, z - h, 0, -1],
      [ro - b, z - h, 0, -1],
      [ro, z - h + b, 1, 0],
      [ro, z + h - b, 1, 0],
      [ro - b, z + h, 0, 1],
      [ri + b, z + h, 0, 1],
      [ri, z + h - b, -1, 0],
      [ri, z - h + b, -1, 0],
      [ri + b, z - h, 0, -1],
    ]
    const start = data.length / 8
    for (let j = 0; j < path.length; j++) {
      const [r, zz, nr, nz] = path[j]!
      for (let i = 0; i < n; i++) {
        const x = cos((tau * i) / n),
          y = sin((tau * i) / n)
        data.push(x * r, y * r, zz, x * nr, y * nr, nz, m, part)
        const p = start + j * n + i,
          q = start + j * n + ((i + 1) % n)
        if (j > 0) indices.push(p - n, q - n, p, p, q - n, q)
      }
    }
  }
  function bolt(x: number, y: number, z: number, r: number) {
    disc(x, y, z, r, 0.006, black)
    disc(x, y, z + 0.006, r * 0.85, 0.007, chrome)
    disc(x, y, z + 0.011, r * 0.68, 0.009, screw)
    // Hex socket, with the lip cut in bright steel.
    const start = data.length / 8
    for (let i = 0; i < 6; i++) {
      const a = (tau * i) / 6 + 0.26
      data.push(x + r * 0.38 * cos(a), y + r * 0.38 * sin(a), z + 0.021, 0, 0, 1, black, part)
    }
    for (let i = 1; i < 5; i++) indices.push(start, start + i, start + i + 1)
  }
  if (kind === 'group') {
    part = 10
    disc(0, 0, -0.096, 0.965, 0.124, 20, 0.025, 48)
    ring(-0.083, 0.947, 0.995, 0.06, 22, 0.013, 192)
    ring(-0.015, 0.936, 1, 0.017, 21, 0.008, 192)
    disc(0, 0, 0.019, 0.914, 0.024, 24, 0.012, 48)
    part = 11
    ring(0.036, 0.835, 0.985, 0.039, 21, 0.01, 192)
    ring(0.074, 0.949, 0.979, 0.006, 22, 0.003, 192)
    ring(0.077, 0.848, 0.941, 0.006, 25, 0.002, 192)
    ring(0.073, 0.832, 0.846, 0.009, 26, 0.003, 192)
    part = 13
    ring(0.049, 0.787, 0.811, 0.008, 22, 0.003, 192)
    ring(0.058, 0.791, 0.805, 0.004, 26, 0.002, 192)
    extrudeBrand(data, indices)
  } else if (kind === 'production') {
    for (const level of [-1, 0, 1]) {
      part = level
      const z = level * 0.505,
        h = level === 0 ? 0.08 : 0.103
      // Ground tool steel, a polished lower shoulder and an insulated copper parting line.
      slab(0, 0, z, 0.795, 0.795, 0.105, h, 0.024, level === 0 ? amber : steel, 10)
      slab(0, 0, z - h - 0.008, 0.783, 0.783, 0.1, 0.012, 0.006, black)
      slab(0, 0, z - h - 0.024, 0.774, 0.774, 0.1, 0.008, 0.004, level === 0 ? light : copper)
      slab(0, 0, z - h - 0.042, 0.756, 0.756, 0.1, 0.011, 0.005, level === 0 ? copper : steel)
      slab(0, 0, z + h - 0.012, 0.7955, 0.7955, 0.106, 0.003, 0.001, level === 0 ? light : chrome)
      const face = z + h
      // Replaceable insert with two thin, separately bevelled seating edges.
      slab(0, 0, face, 0.48, 0.425, 0.101, 0.007, 0.004, black)
      slab(0, 0, face + 0.007, 0.464, 0.409, 0.09, 0.007, 0.004, level === 0 ? chrome : copper)
      slab(0, 0, face + 0.013, 0.448, 0.393, 0.082, 0.008, 0.004, level === 1 ? emblem : core)
      for (const sx of [-1, 1])
        for (const sy of [-1, 1]) {
          const x = sx * 0.602,
            y = sy * 0.602
          if (level === 1) bolt(x, y, face, 0.108)
          else {
            disc(x, y, face, 0.119, 0.01, black)
            disc(x, y, face + 0.022, 0.102, 0.022, copper)
            disc(x, y, face + 0.049, 0.088, 0.009, chrome)
            disc(x, y, face + 0.056, 0.072, 0.004, black)
          }
          disc(x, y, z - h - 0.063, 0.092, 0.022, level === 0 ? copper : steel)
          bolt(sx * 0.353, sy * 0.647, face, 0.037)
          if (level === -1) {
            // Moving upper/lower guide sleeves overlap at full travel.
            part = 3
            disc(x, y, 0, 0.05, 0.503, chrome, 0.002)
            part = -1
            disc(x, y, face + 0.109, 0.065, 0.067, steel)
            disc(x, y, face + 0.166, 0.068, 0.009, copper)
          }
        }
      if (level === -1) {
        disc(0, 0, face + 0.023, 0.244, 0.008, black)
        disc(0, 0, face + 0.032, 0.224, 0.009, chrome)
        disc(0, 0, face + 0.04, 0.169, 0.006, black)
        disc(0, 0, face + 0.046, 0.105, 0.006, copper)
      }
      if (level === 0) {
        disc(0, 0, face + 0.051, 0.215, 0.038, steel)
        disc(0, 0, face + 0.122, 0.153, 0.041, chrome)
        disc(0, 0, face + 0.166, 0.112, 0.007, copper)
      }
    }
  } else {
    // Lens barrel, stepped knurling, front retaining ring and moving focus scale.
    part = 0
    disc(0, 0, -0.39, 0.73, 0.157, black, 0.035, 28)
    ring(-0.272, 0.53, 0.825, 0.098, chrome, 0.018)
    ring(-0.195, 0.55, 0.857, 0.03, steel)
    ring(-0.151, 0.55, 0.863, 0.01, blue)
    ring(-0.125, 0.55, 0.86, 0.014, chrome)
    part = 4
    ring(0.048, 0.541, 0.893, 0.16, rubber, 0.023)
    ring(-0.079, 0.55, 0.901, 0.011, chrome)
    ring(0.18, 0.58, 0.902, 0.009, blue)
    ring(0.207, 0.58, 0.914, 0.014, chrome)
    ring(0.269, 0.647, 0.91, 0.055, dial, 0.014)
    ring(0.325, 0.868, 0.912, 0.012, chrome)
    ring(0.325, 0.648, 0.664, 0.009, chrome)
    part = 0
    for (let j = 0; j < 6; j++)
      ring(0.128 + j * 0.033, 0.525 + j * 0.02, 0.553 + j * 0.02, 0.018, black, 0.003)
    ring(0.143, 0.522, 0.542, 0.006, blue)
    disc(0, 0, 0.114, 0.534, 0.013, glass, 0.003, 32)
    part = 4
    for (let i = 0; i < 3; i++) {
      const a = (tau * i) / 3 + 0.17
      bolt(0.692 * cos(a), 0.692 * sin(a), 0.324, 0.022)
    }
  }
  return {
    vertices: new Float32Array(data),
    indices: new Uint32Array(indices),
  }
}
