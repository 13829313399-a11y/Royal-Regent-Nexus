import { unzlibSync, zlibSync } from 'fflate'
import { verdictInk } from './application'

// The six bundled WPS footer pictures are RGBA8 PNGs with a single IDAT.
// They include the caption, so a control-wide background would also tint its text.
function paeth(left: number, up: number, diagonal: number) {
  const a = Math.abs(up - diagonal)
  const b = Math.abs(left - diagonal)
  const c = Math.abs(left + up - 2 * diagonal)
  return a <= b && a <= c ? left : b <= c ? up : diagonal
}

function crc32(bytes: Uint8Array) {
  let crc = -1
  for (const byte of bytes) {
    crc ^= byte
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0)
  }
  return ~crc
}

// The 20px square fits before all three captions. Sample the two diagonal
// strokes at four points per pixel to keep the white tick crisp when printed.
const sizePx = 20
function tickCoverage(x: number, y: number) {
  let hits = 0
  for (const dx of [0.25, 0.75]) {
    for (const dy of [0.25, 0.75]) {
      const sum = x + dx + y + dy
      const diff = y + dy - x - dx
      if (sum >= 12 && sum <= 24.5 && diff >= -12 && diff <= 9.5 && (sum >= 19.5 || diff >= 4.5)) hits++
    }
  }
  return hits / 4
}

export function verdictPicture(png: Uint8Array, fill: string, checked: boolean) {
  const header = new DataView(png.buffer, png.byteOffset, png.length)
  const width = header.getUint32(16)
  const height = header.getUint32(20)
  const size = header.getUint32(33)
  const stride = width * 4 + 1
  if (header.getUint32(37) !== 0x49444154 || png[24] !== 8 || png[25] !== 6 || png[28] !== 0
    || png.length !== size + 57 || width < sizePx || height < sizePx) throw new Error('申请表判定框模板格式不符。')
  const rows = unzlibSync(png.subarray(41, 41 + size))
  // Undo the row filters before touching pixels so the caption remains byte-for-byte intact.
  for (let y = 0; y < height; y++) {
    const start = y * stride
    const filter = rows[start]
    rows[start] = 0
    for (let i = start + 1; i < start + stride; i++) {
      const left = i > start + 4 ? rows[i - 4]! : 0
      const up = y ? rows[i - stride]! : 0
      const diagonal = y && i > start + 4 ? rows[i - stride - 4]! : 0
      const prediction = filter === 1 ? left : filter === 2 ? up : filter === 3 ? (left + up) >> 1
        : filter === 4 ? paeth(left, up, diagonal) : 0
      rows[i] = rows[i]! + prediction
    }
  }
  const rgb = [1, 3, 5].map(i => parseInt(fill.slice(i, i + 2), 16))
  const ink = verdictInk(fill) === '#ffffff' ? 255 : 0
  const top = Math.floor((height - sizePx) / 2)
  for (let y = 0; y < sizePx; y++) {
    for (let x = 0; x < sizePx; x++) {
      const pixel = (top + y) * stride + 1 + x * 4
      const edge = x === 0 || y === 0 || x === sizePx - 1 || y === sizePx - 1
      const coverage = checked ? tickCoverage(x, y) : 0
      for (const [i, channel] of rgb.entries()) {
        rows[pixel + i] = Math.round(edge ? channel * 0.72 : channel + (ink - channel) * coverage)
      }
      rows[pixel + 3] = 255
    }
  }
  const data = zlibSync(rows)
  const result = new Uint8Array(data.length + 57)
  result.set(png.subarray(0, 41))
  result.set(data, 41)
  result.set(png.subarray(-12), 45 + data.length)
  const output = new DataView(result.buffer)
  output.setUint32(33, data.length)
  output.setUint32(41 + data.length, crc32(result.subarray(37, 41 + data.length)))
  return result
}
