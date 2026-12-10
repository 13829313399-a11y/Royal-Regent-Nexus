import { h, type VNode } from 'vue'

// Each material is defined only when a visible part uses it. The card and
// its moving twin can coexist without sharing document-global SVG ids.
const finishes: Record<string, string[]> = {
  steel: ['#334860', '#aec6da', '#f5ffff', '#7489a1', '#25364d', '#adbecf', '#f4fbff', '#435b75'],
  brass: ['#995014', '#ffe193', '#ffc54c', '#b46513', '#fff2af', '#efa127', '#965117'],
  ink: ['#4f7294', '#193b59', '#0c203d', '#234463'],
  paper: ['#fffefa', '#fff', '#edf3fb', '#b8cbdf'],
  frost: ['#f8ffff', '#97e3fc', '#2b99c8', '#125982'],
  jade: ['#59f5ce', '#00b89e', '#007466', '#07463f'],
  blue: ['#7ed4ff', '#2183e9', '#0751ac', '#093263'],
  violet: ['#dda7ff', '#9760ea', '#5e2aba', '#34105c'],
  rose: ['#ffada0', '#ef5550', '#bd2238', '#6b1126'],
  amber: ['#ffe596', '#ffbc30', '#f28119', '#b04407'],
  kraft: ['#ffdda0', '#e6ad61', '#bb763a', '#90542b'],
  mint: ['#eefffa', '#a3f7d7', '#37d6a3', '#099576'],
  teal: ['#79f7f4', '#07b5c3', '#057589', '#083550'],
}
type Nodes = VNode[]
export function kit(id: string) {
  const used = new Set<string>()
  const paint = (s: string) => {
    if (!finishes[s]) return s
    used.add(s)
    return 'url(#' + id + s + ')'
  }
  const g = (transform: string, ...nodes: Nodes) => h('g', { transform }, nodes)
  const path = (d: string, c: string, edge = 'none', w = 1) =>
    h('path', {
      d,
      fill: paint(c),
      stroke: paint(edge),
      'stroke-width': w,
      'stroke-linejoin': 'round',
      'stroke-linecap': 'round',
    })
  const line = (d: string, c: string, w = 3) => path(d, 'none', c, w)
  const rect = (
    x: number,
    y: number,
    width: number,
    height: number,
    fill: string,
    rx = 2,
    stroke = 'none',
    w = 1,
  ) => h('rect', { x, y, width, height, rx, fill: paint(fill), stroke: paint(stroke), 'stroke-width': w })
  const oval = (cx: number, cy: number, rx: number, ry: number, c: string, stroke = 'none', w = 1) =>
    h('ellipse', { cx, cy, rx, ry, fill: paint(c), stroke: paint(stroke), 'stroke-width': w })
  const disc = (x: number, y: number, r: number, c: string, stroke = 'none', w = 1) =>
    oval(x, y, r, r, c, stroke, w)
  const plate = (x: number, y: number, w: number, h: number, c: string, r = 6, depth = 5, side = '#192d47') =>
    g(
      '',
      rect(x + 1, y + depth, w, h, side, r),
      rect(x, y + depth * 0.57, w, h, c, r, side, 0.7),
      rect(x, y, w, h, c, r, '#ffffffa6', 1.2),
      line('M' + (x + r) + ' ' + (y + 1.6) + 'h' + Math.max(0, w - 2 * r), '#ffffff7a', 1),
    )
  const pin = (x: number, y: number) =>
    g(
      '',
      disc(x, y + 1, 3.5, 'ink'),
      disc(x, y, 3, 'steel'),
      line('M' + (x - 1.2) + ' ' + (y + 1.2) + 'l2.4 -2.4', '#233146', 1),
    )
  const tick = (x: number, y: number, size: number, c = 'white') =>
    g('translate(' + x + ' ' + y + ') scale(' + size / 20 + ')', line('M-9 0l6 6L10 -7', c, 4))
  const rows = (x: number, y: number, n: number, w: number, c = '#477795', gap = 9) =>
    g(
      '',
      ...Array.from({ length: n }, (_, i) =>
        rect(x, y + i * gap, w * [1, 0.73, 0.92, 0.58][i % 4]!, 3.6, c, 1.8),
      ),
    )
  const move = (
    name: string,
    x: number,
    y: number,
    angle: number,
    cx: number,
    cy: number,
    nodes: Nodes,
    phase = 'spread',
    sx = 1,
    sy = 1,
  ) => {
    const f = 'var(--' + phase + ',0)'
    return h(
      'g',
      {
        'data-part': name,
        style: {
          transformOrigin: cx + 'px ' + cy + 'px',
          transform:
            'translate(calc(' +
            x +
            'px * ' +
            f +
            '),calc(' +
            y +
            'px * ' +
            f +
            ')) rotate(calc(' +
            angle +
            'deg * ' +
            f +
            ')) scale(calc(1 + ' +
            (sx - 1) +
            ' * ' +
            f +
            '),calc(1 + ' +
            (sy - 1) +
            ' * ' +
            f +
            '))',
        },
      },
      nodes,
    )
  }
  const sheet = (x: number, y: number, w: number, height: number, c = 'blue') =>
    g(
      '',
      plate(x, y, w, height, 'paper', 4, 2, '#698097'),
      rect(x + 6, y + 8, w * 0.52, 5, c),
      rows(x + 6, y + 20, Math.min(4, Math.floor((height - 20) / 9)), w - 14, '#7594a9'),
    )
  const cube = (x: number, y: number, s: number, top = 'amber', side = 'kraft') =>
    g(
      'translate(' + x + ' ' + y + ') scale(' + s / 40 + ')',
      path('M0 10L20 0 40 10 20 21Z', top, '#ffeac0', 1),
      path('M0 10L20 21V42L0 31Z', side),
      path('M20 21L40 10V31L20 42Z', side),
      path('M20 21L40 10V31L20 42Z', '#05182b40'),
      path('M8 6l5 -2 20 10v10l-5 2V16Z', '#ffffff96'),
    )
  const gear = (x: number, y: number, r: number, c = 'brass') =>
    g(
      'translate(' + x + ' ' + y + ') scale(' + r / 25 + ')',
      ...Array.from({ length: 10 }, (_, i) => g('rotate(' + i * 36 + ')', rect(-4, -25, 8, 10, c, 1))),
      disc(0, 0, 20, c, '#ffffff88', 1.5),
      disc(0, 0, 12, 'ink', 'steel', 3),
      disc(0, 0, 6, 'steel'),
    )
  const lens = (x: number, y: number, r: number) =>
    g(
      'translate(' + x + ' ' + y + ') scale(' + r / 25 + ')',
      line('M14 16L35 38', 'ink', 12),
      line('M16 17L34 36', 'steel', 7),
      disc(0, 2, 26, 'ink'),
      disc(0, 0, 24, '#80e5ff55', 'steel', 5),
      disc(0, 0, 20, 'none', '#176597', 2),
      line('M-14 -5Q-12 -14 -2 -15', '#ffffffcf', 3),
    )
  const render = (nodes: Nodes, kind: string) =>
    h('svg', { viewBox: '0 0 160 160', class: 'mo-craft', 'data-model': kind, 'aria-hidden': 'true' }, [
      h(
        'defs',
        {},
        [...used].map((key) =>
          h(
            'linearGradient',
            {
              id: id + key,
              x1: '0',
              y1: '0',
              x2: ['steel', 'brass'].includes(key) ? '1' : '.66',
              y2: ['steel', 'brass'].includes(key) ? '.19' : '1',
            },
            finishes[key]!.map((c, i) =>
              h('stop', { offset: i / (finishes[key]!.length - 1), 'stop-color': c }),
            ),
          ),
        ),
      ),
      ...nodes,
    ])
  return { g, path, line, rect, oval, disc, plate, pin, tick, rows, move, sheet, cube, gear, lens, render }
}
export type Kit = ReturnType<typeof kit>
export type Model = (k: Kit) => Nodes
