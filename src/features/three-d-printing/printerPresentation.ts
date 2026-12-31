import type { ThreeDPrinter } from "@/types/threeDPrinting";
// Historical, offset-less printer timestamps use the workshop clock.
export function observationTime(value: string) {
  if (!value) return NaN;
  const iso = value.trim().replace(" ", "T");
  return Date.parse(/(?:z|[+-]\d\d:?\d\d)$/i.test(iso) ? iso : iso + "+08:00");
}
export function freshestPrinter(live?: ThreeDPrinter, fetched?: ThreeDPrinter) {
  if (!live) return fetched;
  if (!fetched) return live;
  const left = observationTime(live.last_seen_at) || 0,
    right = observationTime(fetched.last_seen_at) || 0;
  if (left !== right) return left > right ? live : fetched;
  // Staleness can change without a new device timestamp.
  return live.status_stale || !live.connected ? live : fetched;
}
// A stale snapshot from the API normally has connected=false and state=STALE.
export function isStaleObservation(printer: ThreeDPrinter) {
  return !!printer.status_stale && (printer.state === "STALE" || printer.connected);
}
export const hasReading = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);
export const hasProgress = (value: unknown): value is number =>
  hasReading(value) && value >= 0 && value <= 100;
export const temperature = (value: unknown) => hasReading(value) ? Math.round(value) + "°" : "—";

export interface PrinterEvent {
  id: string;
  state: string;
  observed_at: string;
  received_at?: string;
  progress?: number;
  current_file?: string;
  error_text?: string;
  connection_session_id?: string;
}
export const isPrinterPreparing = (state: string) =>
  ["PREPARE", "PREPARING", "DOWNLOADING", "SLICING"].includes(state);
export const printerPreparationText = "正在下载文件或进行打印前准备，请稍候。";
export const printerStateText = (state: string) =>
  ({
    RUNNING: "正在打印",
    PAUSE: "打印已暂停",
    IDLE: "空闲待机",
    FINISH: "打印已完成",
    FAILED: "打印失败",
    ERROR: "设备异常",
    OFFLINE: "设备离线",
    STALE: "等待状态更新",
    PREPARE: "准备中",
    PREPARING: "准备中",
    DOWNLOADING: "准备中",
    SLICING: "准备中",
    UNKNOWN: "等待设备状态",
  })[state] || "待确认状态";
const shanghaiClock: Intl.DateTimeFormatOptions = {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
};
const clock = new Intl.DateTimeFormat("zh-CN", shanghaiClock);
const calendar = new Intl.DateTimeFormat("zh-CN", { ...shanghaiClock, year: "numeric" });
export function chinaTime(value: string, includeYear = false) {
  if (!value) return "暂无上报";
  const time = observationTime(value);
  if (!Number.isFinite(time)) return "时间未记录";
  return (includeYear ? calendar : clock).format(time);
}
export function groupPrinterEvents(events: PrinterEvent[]) {
  const groups: (PrinterEvent & { count: number; first_at: string })[] = [];
  for (const event of [...events].sort(
    (a, b) =>
      Date.parse(b.received_at || b.observed_at) -
      Date.parse(a.received_at || a.observed_at),
  )) {
    const last = groups.at(-1);
    const gap = last
      ? Date.parse(last.first_at) - Date.parse(event.observed_at)
      : Infinity;
    if (
      last &&
      gap >= 0 &&
      gap <= 90000 &&
      last.state === event.state &&
      last.current_file === event.current_file &&
      last.error_text === event.error_text &&
      last.connection_session_id === event.connection_session_id
    ) {
      last.count++;
      last.first_at = event.observed_at;
    } else groups.push({ ...event, count: 1, first_at: event.observed_at });
  }
  return groups;
}

export const effectiveState = (p: ThreeDPrinter) =>
  isStaleObservation(p) ? 'STALE' : !p.connected ? 'OFFLINE' : p.state || 'UNKNOWN';
export const needsAttention = (state: string) =>
  !['RUNNING', 'IDLE', 'FINISH'].includes(state) && !isPrinterPreparing(state);
// Bambu HMS 03008004 is reported as a decimal print_error by the connector.
// A pause with depleted filament is actionable even when the operator is loading a new spool.
export const isRunoutPause = (p: ThreeDPrinter) =>
  effectiveState(p) === 'PAUSE' && /^(?:50364420|(?:0x)?03008004)$/i.test(String(p.error_text ?? '').trim());
export const machineStatusText = (p: ThreeDPrinter) =>
  isRunoutPause(p) ? '缺料暂停' : printerStateText(effectiveState(p));
export const taskActive = (p: ThreeDPrinter) => ['RUNNING', 'PAUSE'].includes(effectiveState(p));
export const machineTone = (state: string) => {
  if (['FAILED', 'ERROR'].includes(state)) return 'fault';
  if (state === 'RUNNING') return 'running';
  if (state === 'PAUSE') return 'paused';
  if (state === 'FINISH') return 'complete';
  if (isPrinterPreparing(state)) return 'preparing';
  if (state === 'OFFLINE') return 'offline';
  if (state === 'IDLE') return 'idle';
  return 'uncertain';
};
export const hasRemaining = (v: unknown): v is number => hasReading(v) && v >= 0;
export function hasLayers(p: ThreeDPrinter): p is ThreeDPrinter & { layer_num: number; total_layers: number } {
  return hasRemaining(p.layer_num) && Number.isInteger(p.layer_num) &&
    hasReading(p.total_layers) && Number.isInteger(p.total_layers) && p.total_layers > 0 && p.layer_num <= p.total_layers;
}
export const remainingText = (minutes: number) =>
  minutes >= 60 ? Math.floor(minutes / 60) + ' 小时 ' + minutes % 60 + ' 分钟' : minutes + ' 分钟';
export const machineNumber = (no: number) => String(no).padStart(2, '0');
