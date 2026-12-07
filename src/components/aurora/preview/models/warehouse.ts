import type { Model } from './kit'
export const warehouse: Record<string, Model> = {
  'material-purchasing': ({ g, move, sheet, rect, oval, plate, tick, line }) => [
    g(
      'rotate(-10 70 80)',
      sheet(21, 22, 91, 113, 'violet'),
      rect(35, 94, 43, 23, 'none', 5, '#079579', 3),
      move('approval', 0, 0, 0, 57, 105, [tick(57, 105, 16, 'jade')], 'leaf2', 1.4, 1.28),
    ),
    move(
      'stamp',
      -21,
      24,
      -10,
      103,
      64,
      [
        plate(77, 71, 58, 11, 'ink', 4, 3),
        plate(81, 63, 50, 10, 'brass', 4, 2),
        rect(97, 36, 18, 30, 'violet', 5),
        oval(106, 33, 20, 21, 'violet', 'steel', 1),
        line('M96 27q4 -8 11 -7', '#f0ceff', 2.8),
      ],
      'snip',
    ),
  ],
  'process-material-dates': ({ g, move, plate, rect, line, disc }) => [
    g(
      'rotate(-5 80 80)',
      plate(20, 27, 119, 106, 'violet', 11, 5),
      rect(25, 48, 109, 79, 'paper', 7),
      ...[42, 111].map((x) => plate(x, 18, 9, 26, 'steel', 4, 1)),
      ...[55, 74, 93, 112].map((x) => line('M' + x + ' 58v60', '#c2cada', 1.5)),
      ...['blue', 'violet', 'jade'].map((c, i) =>
        move(
          'due-' + i,
          [12, -8, 9][i]!,
          0,
          0,
          80,
          80,
          [disc(37, 66 + 21 * i, 4, c), plate(47 + i * 17, 61 + i * 21, 36, 10, c, 4, 1)],
          'leaf1',
        ),
      ),
      move('date-marker', -27, 0, 0, 110, 59, [line('M111 55v65', '#c47717', 2), disc(111, 56, 5, 'brass')]),
    ),
  ],
  'fabric-warehouse': ({ g, move, rect, oval, path, line }) => [
    ...['violet', 'teal', 'rose'].map((c, i) =>
      g(
        'translate(' + i * 21 + ' ' + -i * 22 + ') rotate(-18 61 103)',
        move('bolt-' + i, i * 3 - 5, -i * 3, 0, 0, 0, [
          ...(i === 0
            ? [
                move(
                  'unroll',
                  0,
                  0,
                  0,
                  55,
                  112,
                  [
                    path('M29 103H94V128Q73 120 29 129Z', 'violet'),
                    line('M33 113v11M89 113v9', '#ffdfc6', 1.4),
                  ],
                  'hinge',
                  1,
                  1.75,
                ),
              ]
            : []),
          oval(93, 104, 17, 20, c, 'ink', 1),
          rect(29, 84, 65, 40, c, 1),
          oval(30, 104, 17, 20, c, 'paper', 1.2),
          oval(30, 104, 12, 15, 'none', '#ffffff9a', 1.2),
          oval(30, 104, 7, 9, 'kraft', 'paper', 2),
          oval(30, 104, 4, 6, 'ink'),
          path('M65 84H77V124H65Z', '#fff2ccbd'),
          line('M43 89H92', '#ffffff70', 2),
          ...[0, 1, 2].map((j) => line('M' + (51 + j * 7) + ' 116l3 5', '#ffffff61', 1.1)),
        ]),
      ),
    ),
  ],
  'material-handover': ({ g, move, sheet, rect, line, plate, tick }) => [
    g(
      'rotate(-8 64 76)',
      sheet(19, 22, 83, 110, 'teal'),
      ...Array.from({ length: 16 }, (_, i) => rect(31 + i * 3.6, 89, i % 3 ? 1.8 : 3, 28, 'ink', 0)),
    ),
    move(
      'reader',
      -13,
      -13,
      -18,
      115,
      78,
      [
        g(
          'rotate(19 116 95)',
          plate(104, 77, 22, 61, 'ink', 9, 4),
          plate(79, 55, 62, 42, 'teal', 12, 3),
          rect(86, 63, 48, 18, 'ink', 6),
          line('M92 72h36', '#74ffff', 4),
          tick(115, 88, 9, 'white'),
        ),
      ],
      'hinge',
    ),
    move(
      'scan-line',
      0,
      -19,
      0,
      0,
      0,
      [line('M27 115l65 -9', '#e1fffe', 5), line('M27 115l65 -9', '#00d6d9', 2.8)],
      'snip',
    ),
  ],
  'semi-finished-warehouse': ({ move, g, plate, rect, gear, line, path }) => [
    plate(22, 36, 116, 95, 'ink', 9, 5),
    rect(28, 43, 104, 76, '#233148', 4),
    ...[0, 1].map((i) =>
      move('parts-bin-' + i, i ? -7 : 7, i ? 10 : -13, 0, 0, 0, [
        g(
          'translate(0 ' + i * 42 + ')',
          plate(29, 51, 102, 26, 'blue', 4, 4),
          move(
            'returned-part',
            0,
            -12,
            i ? -60 : 55,
            54,
            53,
            [gear(55, 52, 16, 'steel'), gear(83, 51, 12, 'brass')],
            'leaf1',
          ),
          path('M28 56H59L64 63H97L103 56H132V78H28Z', 'violet', '#cab0ff', 1),
          line('M72 70h17', '#dbecff', 3),
        ),
      ]),
    ),
    ...[24, 124].map((x) => rect(x, 134, 11, 5, 'steel')),
  ],
  'carton-procurement': ({ move, g, cube, plate, rect, line }) => [
    g(
      'rotate(-6 80 80)',
      cube(37, 29, 85, 'kraft', 'kraft'),
      move('width-stop', 15, 0, 0, 0, 0, [
        line('M114 28V115H105', 'steel', 8),
        plate(110, 116, 10, 17, 'ink', 3, 1),
      ]),
      move('height-stop', 0, -10, 0, 0, 0, [
        line('M30 49H127', 'steel', 5),
        plate(23, 43, 12, 13, 'brass', 2, 1),
      ]),
      plate(16, 115, 127, 17, 'amber', 3, 3),
      ...Array.from({ length: 20 }, (_, i) => rect(22 + 6 * i, 115, 1.7, i % 5 ? 5 : 10, 'ink', 0)),
      rect(49, 80, 19, 15, 'paper', 1),
      line('M53 84h11m-11 4h7', '#70502f', 1.5),
    ),
  ],
  'carton-supplier': ({ move, g, rect, plate, disc, line, cube, tick }) => [
    plate(16, 101, 128, 12, 'ink', 4, 3),
    plate(20, 47, 73, 55, 'violet', 7, 3),
    line('M29 57h53', '#e1ccff', 2),
    g(
      '',
      plate(94, 66, 43, 37, 'amber', 8, 3),
      rect(101, 71, 29, 16, 'frost', 4),
      line('M124 96h7', 'white', 3),
    ),
    ...[43, 116].map((x) =>
      move('axle-' + x, 0, 0, 150, x, 116, [
        disc(x, 116, 15, 'ink'),
        disc(x, 116, 8, 'steel'),
        line('M' + x + ' 112v7', 'ink', 2),
      ]),
    ),
    move(
      'dispatch',
      20,
      -9,
      0,
      0,
      0,
      [cube(29, 31, 39), disc(68, 70, 12, 'jade', 'white', 2), tick(68, 70, 12)],
      'leaf1',
    ),
  ],
  'carton-artwork': ({ move, g, sheet, rect, line, plate, tick }) => [
    move('customer-sheet', -13, -5, -8, 55, 91, [
      g(
        'rotate(-10 70 80)',
        sheet(35, 27, 75, 99, 'jade'),
        rect(42, 54, 59, 46, 'mint'),
        ...Array.from({ length: 4 }, (_, i) => line('M43 ' + (62 + i * 10) + 'h57', '#068579', 1.5)),
        line('M61 54v46M81 54v46', '#068579', 1.5),
      ),
    ]),
    move('print-proof', 13, 3, 8, 99, 98, [
      g(
        'rotate(7 98 82)',
        sheet(56, 38, 73, 96, 'rose'),
        rect(66, 61, 52, 42, 'none', 2, 'ink', 2),
        line('M75 73h32m-32 8h21m-21 9h29', 'ink', 3),
        ...['#02b7cc', '#ef4787', '#f9be30', '#1c3450'].map((c, i) => rect(67 + i * 12, 112, 9, 8, c, 0)),
      ),
    ]),
    move('proof-match', 0, 8, 0, 0, 0, [plate(53, 93, 31, 25, 'jade', 8, 2), tick(68, 105, 17)], 'leaf2'),
  ],
  'raw-material-management': ({ move, path, rect, disc, oval, line, plate }) => [
    // A metering hopper dispenses pellets into a labelled batch bin.
    path('M36 22H124L97 66V79H63V66Z', 'steel', '#465669', 1),
    oval(80, 22, 44, 11, 'steel'),
    oval(80, 22, 36, 7, 'ink'),
    ...Array.from({ length: 10 }, (_, i) =>
      disc(50 + i * 6.5, 21 + Math.sin(i * 2) * 3, 4, i % 2 ? 'mint' : 'teal'),
    ),
    rect(62, 69, 36, 10, 'teal'),
    move('gate', 16, 0, 0, 0, 0, [plate(54, 75, 52, 4, 'brass', 2, 1)], 'hinge'),
    ...[0, 1, 2, 3, 4].map((i) =>
      move(
        'pellet-' + i,
        (i - 2) * 5,
        17 + i * 3,
        0,
        0,
        0,
        [disc(69 + 6 * i, 83 + (i % 2) * 6, 4, i % 2 ? 'mint' : 'teal')],
        i % 2 ? 'leaf2' : 'leaf1',
      ),
    ),
    path('M31 100H129L119 140H41Z', 'jade', '#145750', 1),
    plate(29, 98, 102, 7, 'teal', 2, 1),
    rect(56, 111, 48, 19, 'paper', 3),
    line('M63 117h33m-33 6h18', 'ink', 2),
  ],
  'shipping-management': ({ move, g, rect, plate, line, path, disc }) => [
    move('vessel', 6, -3, 3, 80, 100, [
      plate(30, 43, 31, 44, 'paper', 4, 2),
      rect(26, 39, 39, 11, 'teal'),
      line('M33 57h21', 'ink', 4),
      line('M41 38V24', 'steel', 4),
      disc(41, 23, 4, 'amber'),
      ...['rose', 'brass', 'blue'].map((c, i) =>
        move(
          'container-' + i,
          0,
          i === 2 ? -17 : 0,
          0,
          0,
          0,
          [
            g(
              'translate(' + (i === 1 ? 103 : 65) + ' ' + (i === 2 ? 43 : 66) + ')',
              plate(0, 0, 34, 20, c, 2, 2),
              ...[6, 12, 18, 24, 30].map((x) => line('M' + x + ' 4v12', '#ffffff65', 1.6)),
            ),
          ],
          'leaf1',
        ),
      ),
      path('M14 85H96L106 76H147L126 119H33Z', 'blue', 'ink', 1.6),
      path('M27 108H131L126 119H33Z', 'rose'),
      ...[44, 60, 76].map((x) => disc(x, 97, 4, 'paper')),
    ]),
    move(
      'wake',
      -8,
      0,
      0,
      0,
      0,
      [
        line('M27 127q11 -9 22 0t22 0t22 0t22 0t22 0', 'teal', 5),
        line('M51 139q11 -8 22 0t22 0t22 0', 'frost', 3),
      ],
      'hinge',
    ),
  ],
}
