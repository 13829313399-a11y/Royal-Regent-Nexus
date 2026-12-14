import type { Model } from './kit'
export const quality: Record<string, Model> = {
  'supplier-quality': ({ g, move, path, plate, line, rect, disc, tick, cube }) => [
    // The parcel slides off the score sheet as the checks and seal come into view.
    move('score-board', 9, -6, 9, 85, 78, [
      g(
        'rotate(-6 85 78)',
        plate(35, 21, 98, 121, 'jade', 12, 5, '#064e4c'),
        plate(42, 29, 84, 104, 'paper', 6, 3, '#749396'),
        rect(61, 26, 47, 14, '#11263c24', 4),
        plate(60, 20, 48, 14, 'steel', 4, 3),
        disc(84, 20, 9, 'steel', '#334c5b'),
        disc(84, 20, 4, '#153d49'),
        line('M66 30h36', '#eefaff', 1.5),
        rect(52, 45, 38, 6, 'jade', 3),
        ...['hinge', 'leaf1', 'leaf2'].map((phase, i) =>
          g(
            `translate(0 ${i * 20})`,
            rect(52, 60, 13, 13, '#d2efe9', 3, '#519d96'),
            move('score-check-' + i, 0, 0, 0, 59, 67, [tick(59, 66, 12, '#006e60')], phase, 1.25, 1.25),
            rect(71, 60, i === 1 ? 34 : 44, 4, '#4e7184'),
            rect(71, 68, i === 2 ? 22 : 30, 3, '#a4bbca'),
          ),
        ),
      ),
    ]),
    move('delivery', -19, 3, -5, 45, 109, [
      cube(11, 75, 70, 'amber', 'kraft'),
      g(
        'translate(16 103) skewY(28)',
        rect(0, 0, 23, 15, '#fffff9', 1),
        line('M4 3v9m3-9v9m6-9v9m6-9v9', '#203953', 1.3),
        line('M10 3v9m6-9v9', '#203953', 2.3),
      ),
    ], 'spread'),
    move('inspection-seal', 14, -14, 13, 114, 115, [
      disc(114, 119, 32, '#053d3a'),
      disc(114, 115, 32, 'brass', '#79521c'),
      disc(114, 115, 28, 'jade', '#fff4bf', 2),
      disc(114, 115, 23, 'none', '#cdfff788'),
      path('M90 108A25 25 0 0 1 135 101Q112 100 92 124Z', '#ffffff30'),
      move('seal-check', 0, 0, -5, 114, 115, [tick(114, 115, 27)], 'leaf2', 1.2, 1.2),
    ], 'leaf1', 1.1, 1.1),
  ],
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
