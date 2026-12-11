import type { Model } from './kit'
export const engineering: Record<string, Model> = {
  'molding-sample': ({ g, move, plate, pin, disc, rect, line }) => [
    // Fan out the actual colour chips around a single brass pivot.
    ...['rose', 'amber', 'jade', 'blue'].map((c, i) =>
      move(
        'colour-' + i,
        0,
        0,
        [-29, -11, 10, 28][i]!,
        78,
        121,
        [
          g(
            'rotate(' + (-18 + i * 12) + ' 78 121)',
            plate(55, 31, 46, 102, 'paper', 7, 3, '#526179'),
            rect(58, 34, 40, 50, c, 5),
            rect(59, 89, 38, 12, c),
            line('M63 107h21', '#8aa2b8', 3),
            line('M62 41h30', '#ffffff86', 2),
          ),
        ],
        'hinge',
      ),
    ),
    disc(78, 121, 9, 'brass', 'ink', 1),
    pin(78, 121),
  ],
  'bom-process': ({ move, cube, line, disc, plate }) => [
    line('M80 55V81M31 98V81H129V98M80 81V99', 'ink', 7),
    line('M80 52V79M31 97V79H129V97M80 79V99', 'steel', 3),
    disc(80, 79, 5, 'brass'),
    move('assembly', 0, -13, 0, 80, 46, [
      cube(51, 19, 58, 'frost', 'blue'),
      plate(70, 42, 17, 7, 'paper', 2, 1),
    ]),
    ...['violet', 'jade', 'amber'].map((c, i) =>
      move(
        'component-' + i,
        (i - 1) * 6,
        9,
        0,
        80,
        100,
        [cube(12 + i * 49, 92, 38, c, c)],
        'leaf' + (i === 2 ? 2 : 1),
      ),
    ),
  ],
  ecn: ({ g, move, sheet, line, plate, tick, path }) => [
    g(
      'rotate(-8 80 80)',
      move('previous', -11, 0, -9, 68, 95, [sheet(38, 25, 73, 95, 'ink')]),
      move('revision', 13, -6, 13, 85, 83, [
        sheet(54, 37, 73, 95, 'jade'),
        plate(65, 101, 35, 11, 'mint', 3, 1),
      ]),
    ),
    move(
      'revision-arrow',
      0,
      6,
      -22,
      54,
      101,
      [
        line('M68 116A25 25 0 1 1 72 86', 'blue', 10),
        path('M57 92L80 96 80 72Z', 'blue'),
        tick(47, 99, 19, 'jade'),
      ],
      'leaf1',
    ),
  ],
  drawings: ({ g, move, plate, line, rect, disc, oval, pin }) => [
    g(
      'rotate(-10 80 80)',
      plate(25, 30, 105, 99, 'blue', 6, 4),
      ...Array.from({ length: 6 }, (_, i) =>
        line('M' + (39 + 15 * i) + ' 35v87M31 ' + (41 + 15 * i) + 'h93', '#d5f7ff48', 1),
      ),
      disc(80, 78, 25, 'none', '#e6fcff', 2.6),
      disc(80, 78, 12, 'none', 'white', 2),
      line('M43 78h75M80 45v65M47 115h62', '#d4feff', 1.6),
      move('rolled-print', -11, 0, 0, 43, 80, [
        rect(28, 24, 24, 107, 'paper', 6),
        oval(40, 29, 12, 5, 'steel'),
        oval(40, 29, 6, 2.5, 'ink'),
      ]),
      move('set-square', 13, 7, 10, 104, 106, [
        line('M69 128H128V67Z', 'brass', 10),
        ...Array.from({ length: 5 }, (_, i) => line('M' + (83 + 9 * i) + ' 126v5', '#633812', 1.6)),
        pin(128, 128),
      ]),
    ),
  ],
  maintenance: ({ move, gear, g, line, path, disc }) => [
    move('drive', 0, 0, 76, 61, 65, [gear(61, 65, 47, 'steel')]),
    move('idler', 0, 0, -102, 103, 107, [gear(103, 107, 32, 'brass')]),
    move(
      'spanner',
      7,
      -9,
      18,
      78,
      81,
      [
        g(
          'rotate(42 80 80)',
          line('M80 48V132', 'ink', 21),
          line('M80 47V130', 'blue', 17),
          line('M78 70v39', '#88deff', 3),
          disc(80, 129, 12, 'steel'),
          disc(80, 129, 6, 'ink'),
          path('M67 17V39L80 47 93 39V17C117 32 107 63 80 64C53 63 43 32 67 17Z', 'steel', 'ink', 1.5),
        ),
      ],
      'leaf1',
    ),
  ],
}
