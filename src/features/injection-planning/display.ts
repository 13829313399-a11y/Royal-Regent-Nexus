const formatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})
export function shanghaiTime(value: string) {
  const time = new Date(value)
  return Number.isNaN(time.valueOf()) ? '待核实' : formatter.format(time) + '（上海）'
}
