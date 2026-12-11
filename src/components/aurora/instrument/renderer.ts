import { sealCamera } from './brand'
import { geometry } from './geometry'
import { vertex, fragment } from './shaders'
import outline from './rr-outline.txt?raw'

export type Instrument = 'production' | 'qc' | 'group'

// All pieces are indexed in one buffer. The GPU moves the plates, guide posts and
// focus ring along their own axes. No scene traversal or geometry allocation per frame.
export async function mountInstrument(canvas: OffscreenCanvas, kind: Instrument) {
  const gl = canvas.getContext('webgl2', {
    alpha: true,
    antialias: true,
    premultipliedAlpha: true,
    powerPreference: 'low-power',
  })
  if (!gl) return null
  const program = gl.createProgram()!
  function shader(type: number, source: string) {
    const s = gl!.createShader(type)!
    gl!.shaderSource(s, source)
    gl!.compileShader(s)
    gl!.attachShader(program, s)
    gl!.deleteShader(s)
  }
  shader(gl.VERTEX_SHADER, vertex)
  shader(gl.FRAGMENT_SHADER, fragment)
  // A synchronous status query can serialize the browser's entire GPU queue,
  // even in a worker. Let the driver finish both shaders before checking the link.
  const parallel = gl.getExtension('KHR_parallel_shader_compile')
  gl.linkProgram(program)
  if (parallel) {
    gl.flush()
    while (!gl.getProgramParameter(program, parallel.COMPLETION_STATUS_KHR)) {
      if (gl.isContextLost()) return null
      await new Promise((resolve) => setTimeout(resolve, 12))
    }
  }
  if (!gl.getProgramParameter(program, gl.LINK_STATUS))
    throw Error(gl.getProgramInfoLog(program) || 'Link failed')
  gl.useProgram(program)
  const optics = kind === 'qc'
  const mesh = geometry(kind),
    vb = gl.createBuffer(),
    ib = gl.createBuffer()
  gl.bindBuffer(gl.ARRAY_BUFFER, vb)
  gl.bufferData(gl.ARRAY_BUFFER, mesh.vertices, gl.STATIC_DRAW)
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib)
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, mesh.indices, gl.STATIC_DRAW)
  for (const [i, size, offset] of [
    [0, 3, 0],
    [1, 3, 12],
    [2, 1, 24],
    [3, 1, 28],
  ] as const) {
    gl.enableVertexAttribArray(i)
    gl.vertexAttribPointer(i, size, gl.FLOAT, false, 32, offset)
  }
  const tex = gl.createTexture()
  gl.bindTexture(gl.TEXTURE_2D, tex)
  const mask = new OffscreenCanvas(512, 512)
  mask.width = mask.height = optics ? 1 : 512
  if (!optics) {
    const ctx = mask.getContext('2d')!
    ctx.fillStyle = '#fff'
    ctx.translate(256, 256)
    ctx.scale(512 / 1564, 512 / 1564)
    ctx.translate(-743, -542)
    ctx.fill(new Path2D(outline), 'evenodd')
  }
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, mask)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR)
  gl.generateMipmap(gl.TEXTURE_2D)
  gl.enable(gl.DEPTH_TEST)
  gl.clearColor(0, 0, 0, 0)
  gl.uniform1i(gl.getUniformLocation(program, 'optics'), Number(optics))
  const camera = gl.getUniformLocation(program, 'camera')
  const motion = gl.getUniformLocation(program, 'motion')
  const framing = gl.getUniformLocation(program, 'framing')
  const view = new Float32Array(9)
  return {
    draw(x: number, y: number, open: number) {
      // Orthographic camera basis. A slight roll keeps the lens's optical axis diagonal.
      const az = optics ? -2.49 + 0.29 * x : -0.902 + 0.45 * x
      const el = optics ? 0.84 - 0.19 * y + 0.075 * open : 0.49 - 0.166 * open - 0.13 * y
      const roll = optics ? 0.83 + 0.045 * x : 0
      const c = Math.cos(az),
        s = Math.sin(az),
        a = Math.cos(el),
        b = Math.sin(el),
        u = Math.cos(roll),
        v = Math.sin(roll)
      view[0] = -s * u - c * b * v
      view[1] = s * v - c * b * u
      view[2] = c * a
      view[3] = c * u - s * b * v
      view[4] = -c * v - s * b * u
      view[5] = s * a
      view[6] = a * v
      view[7] = a * u
      view[8] = b
      const extent = (0.69 * (Math.abs(s) + Math.abs(c)) + 0.105) * b + (0.657 + 0.31 * open) * a
      if (kind === 'group') sealCamera(view, x, y, open)
      const scale = kind === 'group' ? 0.845 + 0.076 * open : optics ? 0.965 : Math.min(0.841, 0.91 / extent)
      gl.viewport(0, 0, canvas.width, canvas.height)
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      gl.uniformMatrix3fv(camera, false, view)
      gl.uniform3f(motion, x, y, open)
      gl.uniform2f(framing, scale, kind === 'group' ? -0.012 : optics ? -0.025 : 0.022)
      gl.drawElements(gl.TRIANGLES, mesh.indices.length, gl.UNSIGNED_INT, 0)
    },
    dispose() {
      gl.deleteBuffer(vb)
      gl.deleteBuffer(ib)
      gl.deleteTexture(tex)
      gl.deleteProgram(program)
    },
  }
}
