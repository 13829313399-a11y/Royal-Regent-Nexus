export const clamp = (n: number) => Math.max(0, Math.min(1, n))
export function ease(a: number, b: number, t: number) {
  const x = clamp((t - a) / (b - a))
  return x * x * (3 - 2 * x)
}
export const liftAt = (t: number) => 1 - (1 - clamp(t / 0.32)) ** 2.4
export function pose(model: HTMLElement, t: number) {
  for (const [name, value] of Object.entries({
    spread: ease(0.48, 0.89, t),
    sweep: Math.sin(5 * Math.PI * ease(0.35, 0.9, t)),
    park: ease(0.9, 1, t),
    snip: Math.sin(Math.PI * 3 * ease(0.52, 0.92, t)) ** 2,
    hinge: ease(0.43, 0.85, t),
    leaf1: ease(0.52, 0.92, t),
    leaf2: ease(0.6, 1, t),
    lift: liftAt(t),
    glint: ease(0.01, 0.49, t),
  }))
    model.style.setProperty('--' + name, value.toFixed(4))
}
