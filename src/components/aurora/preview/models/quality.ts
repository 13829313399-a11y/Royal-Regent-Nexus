import type { Model } from './kit'
export const quality: Record<string, Model> = {
  'incoming-inspection': ({ g, move, rect, plate, line, cube }) => [
    cube(55, 70, 53, 'mint', 'jade'),
    g(
      'rotate(-8 80 55)',
      plate(14, 36, 132, 15, 'steel', 3, 3),
      ...Array.from({ length: 17 }, (_, i) =>
        line('M' + (22 + 7 * i) + ' 37v' + (i % 4 ? 5 : 9), '#23364c', 1.5),
      ),
      line('M29 28V82L50 99V81L41 72V28', 'steel', 9),
      move('sliding-jaw', -23, 0, 0, 115, 70, [
        line('M125 28V82L108 99V81L117 72V28', 'steel', 9),
        plate(92, 25, 44, 38, 'jade', 5, 3),
        rect(97, 31, 33, 17, 'ink'),
        line('M102 41h6m4 0h6m4 0h3', '#a3ffeb', 3),
      ]),
    ),
  ],
  'qa-inspection': ({ move, plate, rect, line, tick, lens, rows }) => [
    plate(27, 28, 106, 81, 'ink', 10, 5),
    rect(34, 35, 92, 66, 'paper', 6),
    plate(70, 110, 20, 17, 'steel', 2, 1),
    plate(49, 126, 62, 6, 'steel', 3, 2),
    rows(42, 46, 3, 31, '#528496'),
    line('M43 88h23', 'jade', 5),
    ...['mint', 'jade', 'teal'].map((c, i) =>
      move(
        'inspection-column-' + i,
        0,
        0,
        0,
        0,
        89,
        [rect(79 + i * 13, 76 - i * 6, 9, 13 + i * 6, c)],
        'hinge',
        1,
        1.55,
      ),
    ),
    move('audit-lens', -32, -22, -12, 101, 96, [lens(103, 97, 26), tick(103, 97, 17, 'jade')], 'leaf1'),
  ],
  'quality-exception': ({ move, path, line, disc, lens }) => [
    path('M73 25Q81 12 90 25L145 121Q152 137 135 139H25Q8 138 16 121Z', 'brass', '#8b5219', 2),
    path('M75 29Q81 19 87 29L139 119Q144 129 133 130H27Q15 129 21 119Z', 'amber', '#fff3b8', 2),
    line('M81 60v27', 'ink', 10),
    disc(81, 105, 6, 'ink'),
    move('review', -30, -16, -14, 112, 91, [lens(113, 90, 26)], 'hinge'),
  ],
  'quality-reports': ({ g, move, plate, rect, line, disc, rows, path }) => [
    g(
      'rotate(6 80 80)',
      plate(31, 19, 96, 119, 'jade', 8, 4),
      plate(37, 22, 85, 111, 'paper', 6, 2),
      rect(46, 32, 40, 7, 'teal'),
      rows(46, 47, 2, 64),
      ...['teal', 'mint', 'jade', 'brass'].map((c, i) =>
        move(
          'report-bar-' + i,
          0,
          0,
          0,
          0,
          115,
          [rect(47 + i * 17, 101 - i * 4, 12, 14 + i * 4, c)],
          'leaf1',
          1,
          1.85,
        ),
      ),
      line('M44 118h71', '#577483', 2),
    ),
    move('chart-slice', 9, -9, 15, 117, 51, [
      disc(115, 48, 24, 'teal', 'paper', 3),
      line('M115 24V48H139', 'white', 2),
      move('sector', 4, -4, 0, 115, 48, [path('M115 48V24A24 24 0 0 1 139 48Z', 'brass', 'white', 1)]),
    ]),
  ],
}
