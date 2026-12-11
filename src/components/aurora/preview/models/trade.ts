import type { Model } from './kit'
export const trade: Record<string, Model> = {
  'material-planning': ({ move, g, plate, rect, line, disc }) => [
    // An abacus groups requirement, allowance and purchase quantity.
    g(
      'rotate(-9 80 80)',
      plate(21, 25, 118, 110, 'rose', 10, 4),
      rect(29, 33, 102, 94, 'paper', 5),
      ...['rose', 'amber', 'teal', 'violet'].map((c, i) =>
        g(
          'translate(0 ' + (47 + 22 * i) + ')',
          line('M30 0h100', 'steel', 4),
          ...[0, 1, 2, 3, 4].map((j) =>
            move(
              'bead-' + i + '-' + j,
              j === i ? 23 : j > i ? 0 : 4,
              0,
              0,
              0,
              0,
              [plate(35 + j * 13 + (j > i ? 28 : 0), -8, 11, 15, c, 5, 2)],
              i % 2 ? 'leaf1' : 'hinge',
            ),
          ),
        ),
      ),
      ...[33, 127].map((x) => disc(x, 30, 2, 'brass')),
    ),
  ],
  'internal-quote-desk': ({ move, g, plate, rect, line, rows, oval }) => [
    g(
      'rotate(-8 80 80)',
      plate(22, 23, 96, 116, 'rose', 10, 4),
      rect(31, 27, 82, 108, 'paper', 5),
      rect(37, 27, 5, 108, 'rose'),
      rows(51, 41, 3, 44),
      line('M50 79h52', '#9caabe', 1.7),
      ...[0, 1, 2].map((i) =>
        move('cost-section-' + i, 6 + i * 5, 0, 0, 0, 0, [
          plate(49, 86 + i * 13, 46 + i * 6, 7, ['rose', 'blue', 'jade'][i]!, 2, 1),
        ]),
      ),
    ),
    ...[0, 1, 2].map((i) =>
      move(
        'coin-' + i,
        4 * i,
        -12 * i,
        0,
        0,
        0,
        [
          g(
            'translate(111 ' + (121 - 9 * i) + ')',
            rect(-21, -9, 42, 12, 'brass', 3),
            oval(0, 2, 21, 6, 'brass'),
            oval(0, -8, 21, 7, 'brass', '#ffe7a3', 1.7),
            oval(0, -8, 14, 4, 'none', '#a66519', 1.3),
          ),
        ],
        'leaf1',
      ),
    ),
  ],
  'customer-price-conversion': ({ move, g, sheet, plate, path, line, rect, tick }) => [
    g(
      'rotate(-7 80 80)',
      move('internal-input', -11, -11, -6, 70, 63, [
        sheet(34, 25, 68, 86, 'rose'),
        rect(40, 59, 53, 21, 'ink', 3),
      ]),
      path('M17 62H101L74 94V110H48V94Z', 'steel', '#476279', 1.5),
      line('M25 66h65', 'white', 2),
      move(
        'customer-output',
        15,
        10,
        8,
        101,
        97,
        [
          plate(62, 63, 64, 69, 'jade', 6, 3),
          rect(69, 73, 50, 50, 'paper'),
          ...Array.from({ length: 3 }, (_, i) => line('M72 ' + (87 + i * 12) + 'h43', '#0a896f', 2)),
          line('M88 76v44', '#0a896f', 2),
          tick(106, 81, 11, 'jade'),
        ],
        'leaf1',
      ),
    ),
  ],
  'indonesia-shipping': ({ move, g, plate, line, rect, path, disc }) => [
    // A ribbed freight container with its own customs papers and opening door.
    g(
      'rotate(-5 80 80)',
      plate(22, 48, 114, 82, 'rose', 5, 4),
      rect(28, 54, 101, 69, 'ink'),
      ...[0, 1, 2, 3, 4, 5].map((i) => rect(30 + i * 9, 55, 7, 67, 'rose', 1)),
      move(
        'manifest',
        0,
        -28,
        -5,
        102,
        86,
        [
          plate(81, 66, 43, 54, 'paper', 3, 1),
          rect(86, 72, 33, 10, 'rose'),
          line('M87 91h29m-29 7h18m-18 7h26', 'ink', 2.4),
        ],
        'leaf2',
      ),
      move(
        'customs-door',
        23,
        1,
        6,
        128,
        90,
        [
          plate(78, 53, 51, 70, 'rose', 2, 3),
          ...[88, 117].map((x) => line('M' + x + ' 57v61', 'steel', 4)),
          line('M94 96h16', 'brass', 4),
        ],
        'hinge',
        0.59,
        1,
      ),
      line('M35 47V16', 'steel', 4),
      path('M36 16Q55 9 74 16V38Q55 31 36 38Z', 'paper'),
      path('M36 16Q55 9 74 16V27Q55 20 36 27Z', 'rose'),
      disc(35, 15, 3, 'brass'),
    ),
  ],
  'po-schedule-intake': ({ move, g, plate, rect, line, sheet, path }) => [
    move(
      'order',
      0,
      22,
      -7,
      80,
      70,
      [
        g(
          'rotate(7 76 60)',
          sheet(44, 14, 75, 81, 'rose'),
          rect(53, 46, 55, 22, 'frost'),
          line('M61 58h15m4 4h19', 'white', 4),
        ),
      ],
      'hinge',
    ),
    path('M19 75H141V129H19Z', 'ink'),
    path('M19 75L32 54H47V75M141 75L129 54H115V75', 'steel'),
    plate(18, 82, 124, 52, 'rose', 8, 4),
    rect(29, 93, 102, 30, 'paper', 5),
    ...['teal', 'blue', 'amber'].map((c, i) =>
      move('schedule-' + i, 15 - i * 2, 0, 0, 0, 0, [rect(36 + 22 * i, 97 + 8 * i, 26, 6, c)], 'leaf2'),
    ),
  ],
  'indonesia-invoice-reconciliation': ({ move, g, sheet, line, disc, tick, rect }) => [
    move('customer-bill', -8, 4, 7, 58, 80, [
      g('rotate(-7 53 80)', sheet(24, 26, 56, 103, 'blue'), rect(31, 85, 42, 12, 'frost')),
    ]),
    move('supplier-bill', 8, -4, -7, 106, 80, [
      g('rotate(7 106 80)', sheet(80, 32, 56, 103, 'jade'), rect(87, 85, 42, 12, 'mint')),
    ]),
    move(
      'match-row',
      0,
      -23,
      0,
      0,
      0,
      [line('M29 112h102', 'teal', 3), disc(80, 112, 19, 'jade', 'paper', 3), tick(80, 112, 19)],
      'leaf2',
    ),
  ],
  'mainland-invoice': ({ move, plate, rect, line, disc, rows, path }) => [
    plate(27, 49, 107, 64, 'teal', 11, 5),
    plate(37, 19, 86, 45, 'paper', 5, 2),
    rows(47, 30, 2, 60, '#ae5553'),
    rect(33, 57, 95, 47, 'steel', 8),
    disc(118, 67, 4, 'mint'),
    rect(40, 77, 82, 14, 'ink', 5),
    move(
      'invoice',
      0,
      22,
      0,
      0,
      0,
      [
        path(
          'M45 84H117V117L108 113 99 117 90 113 81 117 72 113 63 117 54 113 45 117Z',
          'paper',
          '#b38480',
          1,
        ),
        rect(51, 88, 58, 20, 'none', 1, '#b55a53', 1.5),
        line('M51 96h58M76 88v20', '#b55a53', 1.3),
        disc(96, 101, 8, 'none', '#e15444', 2),
      ],
      'hinge',
    ),
  ],
}
