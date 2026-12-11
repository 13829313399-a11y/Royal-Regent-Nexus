export function decodeImage(image: HTMLImageElement, src: string): Promise<void> {
  image.decoding = 'async'
  if (typeof image.decode === 'function') {
    image.src = src
    return image.decode()
  }
  return new Promise((resolve, reject) => {
    image.onload = () => resolve()
    image.onerror = reject
    image.src = src
  })
}

// Start decorative work after first paint, and skip speculation on constrained devices.
export function warmWhenIdle(task: () => void) {
  if (
    typeof window === 'undefined' ||
    window.matchMedia?.('(hover: none), (prefers-reduced-motion: reduce)').matches ||
    (navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData
  )
    return () => {}
  if (typeof window.requestIdleCallback === 'function') {
    const handle = window.requestIdleCallback(task, { timeout: 750 })
    return () => window.cancelIdleCallback(handle)
  }
  const handle = window.setTimeout(task, 80)
  return () => window.clearTimeout(handle)
}
