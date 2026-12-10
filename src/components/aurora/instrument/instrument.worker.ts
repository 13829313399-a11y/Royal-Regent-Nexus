import { mountInstrument, type Instrument } from './renderer'

type Request = { kind: Instrument; size: number; x: number; y: number; open: number }
const port = globalThis as unknown as {
  onmessage: (e: MessageEvent<Request>) => void
  postMessage: (value: ImageBitmap | null, transfer?: Transferable[]) => void
}
let surface: OffscreenCanvas | undefined
let scene: Awaited<ReturnType<typeof mountInstrument>>
port.onmessage = async ({ data }) => {
  try {
    if (!surface) {
      surface = new OffscreenCanvas(data.size, data.size)
      surface.addEventListener('webglcontextlost', () => port.postMessage(null))
      scene = await mountInstrument(surface, data.kind)
    }
    if (!scene) {
      port.postMessage(null)
      return
    }
    if (surface.width !== data.size) surface.width = surface.height = data.size
    scene.draw(data.x, data.y, data.open)
    const frame = surface.transferToImageBitmap()
    port.postMessage(frame, [frame])
  } catch {
    port.postMessage(null)
  }
}
