import { onMounted, onScopeDispose, ref, watch, type Ref } from 'vue'
import { scenes, type Scene } from './scenes'
import { decodeImage, warmWhenIdle } from '../warm'
const clamp = (n: number) => Math.min(1, Math.max(-1, n))

function createWorker() {
  return new Worker(new URL('./instrument.worker.ts', import.meta.url), { type: 'module' })
}

// Compile the seal while the user fills the login form. Only geometry goes to
// the worker. Transfer ownership on mount, including any frame still in flight.
let warmSeal: { worker: Worker; busy: boolean; timeout: number } | undefined
export function prepareWelcomeSeal() {
  if (warmSeal || document.hidden || typeof Worker === 'undefined' || typeof OffscreenCanvas === 'undefined' ||
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ||
      (navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData) return
  try {
    const worker = createWorker()
    const release = () => {
      if (warmSeal?.worker !== worker) return
      clearTimeout(warmSeal.timeout)
      worker.terminate()
      warmSeal = undefined
    }
    warmSeal = { worker, busy: true, timeout: window.setTimeout(release, 45_000) }
    worker.onerror = release
    worker.onmessage = ({ data }: MessageEvent<ImageBitmap | null>) => {
      if (!data) return release()
      data.close()
      if (warmSeal?.worker === worker) warmSeal.busy = false
    }
    worker.postMessage({ kind: 'group', size: 256, x: 0, y: 0, open: 0 })
  } catch { /* The dashboard can still use its static artwork. */ }
}

type Axis = { value: number; velocity: number; target: number }
const axis = (): Axis => ({ value: 0, velocity: 0, target: 0 })

// Exact critically damped spring step. A change of direction preserves velocity,
// including when the pointer leaves and immediately comes back.
function step(a: Axis, dt: number, rate: number) {
  const error = a.value - a.target,
    b = a.velocity + rate * error,
    decay = Math.exp(-rate * dt)
  a.value = a.target + (error + b * dt) * decay
  a.velocity = (a.velocity - rate * b * dt) * decay
  if (Math.abs(a.value - a.target) < 0.0006 && Math.abs(a.velocity) < 0.01) {
    a.value = a.target
    a.velocity = 0
    return false
  }
  return true
}

export function useInstrument(kind: Ref<Scene>, motion: Ref<string>, enabled: Ref<boolean>) {
  const canvas = ref<HTMLCanvasElement>()
  const horizontal = axis(),
    vertical = axis(),
    spread = axis()
  let worker: Worker | undefined,
    busy = false,
    dirty = false,
    prepared = false,
    epoch = 0,
    raf = 0,
    last = 0,
    pixels = 1
  let sheet: HTMLImageElement | undefined,
    columns = 1,
    previous = -1
  let cancelWarm = () => {}
  let arrival: { elapsed: number } | undefined
  const wrap = () => canvas.value?.parentElement
  const allowed = () => enabled.value && motion.value !== 'off' && !document.hidden
  function schedule() {
    if (!raf) raf = requestAnimationFrame(paint)
  }
  function reset() {
    cancelAnimationFrame(raf)
    raf = last = 0
    arrival = undefined
    dirty = false
    previous = -1
    for (const a of [horizontal, vertical, spread]) Object.assign(a, axis())
    const w = wrap()
    if (w) {
      delete w.dataset.live
      for (const key of ['--turn', '--pitch', '--spread']) w.style.removeProperty(key)
    }
  }
  function dispose() {
    epoch++
    cancelWarm()
    reset()
    worker?.terminate()
    worker = undefined
    sheet = undefined
    busy = prepared = false
  }
  function resize(width: number) {
    pixels = Math.max(1, Math.min(824, Math.round(width * Math.max(2, window.devicePixelRatio))))
  }
  async function atlas(src: string, cols: number) {
    const token = epoch
    try {
      const image = new Image()
      await decodeImage(image, src)
      if (token !== epoch) return
      sheet = image
      columns = cols
      drawSheet(spread.value)
      if (spread.target || spread.value) schedule()
    } catch {
      /* The poster still responds immediately to the pointer. */
    }
  }
  function fallback() {
    worker?.terminate()
    worker = undefined
    busy = dirty = false
    const w = wrap()
    if (w) delete w.dataset.live
    if (kind.value === 'qc' || kind.value === 'production')
      void atlas('/brand/portal/' + (kind.value === 'qc' ? 'lens' : 'mould') + '-motion.webp', 1)
  }
  // Only one GPU frame may be in flight. During compilation or rapid movement,
  // send the newest spring position instead of replaying stale pointer events.
  function send() {
    if (!worker) return
    if (busy) {
      dirty = true
      return
    }
    busy = true
    dirty = false
    worker.postMessage({
      kind: kind.value,
      size: pixels,
      x: horizontal.value,
      y: vertical.value,
      open: spread.value,
    })
  }
  function prepare() {
    const el = canvas.value
    if (prepared || !el || !allowed()) return
    prepared = true
    resize(el.getBoundingClientRect().width)
    // The vector ship uses the same live tilt and highlight without a 3D atlas.
    if (kind.value === 'shipping') return
    const n = kind.value === 'group' ? 0 : scenes[kind.value].art
    if (n) {
      void atlas('/brand/portal/banner' + n + '.webp', 6)
      return
    }
    if (typeof Worker === 'undefined' || typeof OffscreenCanvas === 'undefined') {
      fallback()
      return
    }
    try {
      const warmed = kind.value === 'group' ? warmSeal : undefined
      if (warmed) {
        clearTimeout(warmed.timeout)
        warmSeal = undefined
        busy = warmed.busy
      }
      const w = warmed?.worker ?? createWorker()
      worker = w
      w.onerror = () => {
        if (worker === w) fallback()
      }
      w.onmessage = ({ data }: MessageEvent<ImageBitmap | null>) => {
        if (worker !== w) {
          data?.close()
          return
        }
        if (!data) {
          fallback()
          return
        }
        busy = false
        const parent = wrap()
        if (parent && allowed()) {
          if (el.width !== data.width) el.width = el.height = data.width
          const ctx = el.getContext('2d')
          if (!ctx) {
            data.close()
            fallback()
            return
          }
          ctx.clearRect(0, 0, el.width, el.height)
          ctx.drawImage(data, 0, 0)
          if (spread.target || spread.value) parent.dataset.live = 'true'
        }
        data.close()
        if (dirty) send()
      }
      send()
    } catch {
      fallback()
    }
  }
  function drawSheet(k: number) {
    const el = canvas.value,
      w = wrap(),
      image = sheet
    if (!el || !image || !w) return
    const side = image.naturalWidth / columns
    const index = Math.round(k * ((columns * image.naturalHeight) / side - 1))
    if (index === previous) {
      if (spread.target || spread.value) w.dataset.live = 'strip'
      return
    }
    if (el.width !== side) el.width = el.height = side
    const ctx = el.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, side, side)
    ctx.drawImage(
      image,
      (index % columns) * side,
      Math.floor(index / columns) * side,
      side,
      side,
      0,
      0,
      side,
      side,
    )
    previous = index
    if (spread.target || spread.value) w.dataset.live = 'strip'
  }
  function paint(now: number) {
    raf = 0
    const w = wrap()
    if (!w || !allowed()) {
      reset()
      return
    }
    const dt = last ? Math.min(0.06, (now - last) / 1000) : 1 / 60
    // The opening owns rendered spring time, not wall time spent decoding an
    // atlas or painting the new route. A stalled first frame cannot eat the cue.
    if (arrival) {
      arrival.elapsed += dt
      if (arrival.elapsed >= 0.5) horizontal.target = vertical.target = spread.target = 0
    }
    last = now
    const ax = step(horizontal, dt, 16),
      ay = step(vertical, dt, 16),
      az = step(spread, dt, 10)
    w.style.setProperty('--turn', horizontal.value.toFixed(4))
    w.style.setProperty('--pitch', vertical.value.toFixed(4))
    w.style.setProperty('--spread', spread.value.toFixed(4))
    if (sheet) drawSheet(spread.value)
    else send()
    if (ax || ay || az) schedule()
    else if (!spread.value) reset()
    else last = 0
  }
  // Route arrival drives the very same spread spring, atlas and poster as hover.
  // Actual pointer intent takes over without clearing the spring's velocity.
  function arrive(welcome = false) {
    const el = canvas.value
    if (!el || !allowed() || motion.value !== 'expressive' || spread.target || arrival) return
    const width = el.getBoundingClientRect().width
    if (!width) return
    const pulse = { elapsed: 0 }
    arrival = pulse
    resize(width)
    horizontal.target = welcome ? -.78 : 0
    vertical.target = welcome ? .28 : 0
    spread.target = 1
    prepare()
    schedule()
    return () => { if (arrival === pulse) reset() }
  }
  function leave() {
    if (arrival) return
    horizontal.target = vertical.target = spread.target = 0
    if (spread.value || raf) schedule()
  }
  function aim(e: PointerEvent) {
    const el = canvas.value
    if (!el || !allowed() || e.pointerType === 'touch' || e.buttons) return
    const r = el.getBoundingClientRect()
    if (!r.width || !r.height) return
    const x = (2 * (e.clientX - r.left)) / r.width - 1,
      y = (2 * (e.clientY - r.top)) / r.height - 1
    const t = Math.min(1, Math.max(0, (1.75 - Math.hypot(x, y * 0.77)) / 0.86))
    if (!t) {
      if (spread.target) leave()
      return
    }
    arrival = undefined
    resize(r.width)
    spread.target = t * t * (3 - 2 * t)
    horizontal.target = clamp(x) * spread.target
    vertical.target = clamp(y) * spread.target
    prepare()
    schedule()
  }
  function restart() {
    dispose()
    if (canvas.value && allowed()) cancelWarm = warmWhenIdle(prepare)
  }
  function visibility() {
    if (document.hidden) reset()
    else if (!prepared) {
      cancelWarm()
      cancelWarm = warmWhenIdle(prepare)
    }
  }
  watch([canvas, kind, enabled, motion], restart, { flush: 'post' })
  function blur() {
    if (arrival) reset()
    else leave()
  }
  onMounted(() => {
    window.addEventListener('blur', blur)
    document.addEventListener('visibilitychange', visibility)
  })
  onScopeDispose(() => {
    window.removeEventListener('blur', blur)
    document.removeEventListener('visibilitychange', visibility)
    dispose()
  })
  return { canvas, aim, leave, arrive, lost: restart }
}
