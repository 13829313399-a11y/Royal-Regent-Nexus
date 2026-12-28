import { gzipSync } from 'node:zlib';

// A batch contains ordinary observations of a single job only. Flush the
// previous boundary first. Never wait for another report to wake the timer.
const edges = ['connection_session_id', 'state', 'device_job_key', 'current_file',
  'live_material', 'progress_percent', 'nozzle_target', 'bed_target', 'total_layers'];
function ordinary(e) {
  return e?.connected && ['RUNNING', 'FINISH', 'IDLE', 'PAUSE', 'PREPARE'].includes(e.state)
    && (!e.error_code || e.error_code === '0') && e.nozzle_temperature <= 320
    && e.bed_temperature <= 130 && Number.isFinite(Date.parse(e.observed_at));
}

export class Observations {
  constructor(send, clock, later = setTimeout, cancel = clearTimeout) {
    this.send = send; this.clock = clock; this.later = later; this.cancel = cancel;
    this.frames = []; this.due = 0;
  }

  push(e) {
    const last = this.last;
    this.last = e;
    const when = Date.parse(e.observed_at);
    const gap = when - Date.parse(last?.observed_at);
    if (!ordinary(e) || !ordinary(last) || edges.some(key => last[key] !== e[key])
        || e.layer_num < last.layer_num || e.sequence !== last.sequence + 1
        || gap <= 0 || gap > 15000 || Math.floor(when / 3600000) !== Math.floor((when - gap) / 3600000)) {
      this.flush();
      this.frames.push(e);
      this.flush();
      return;
    }
    this.frames.push(e);
    const remaining = this.due - this.clock();
    if (remaining <= 0 || this.frames.length >= 12) this.flush();
    else if (!this.timer) this.timer = this.later(() => this.flush(), remaining);
  }

  flush() {
    this.clear();
    if (!this.frames.length) return;
    const frames = this.frames;
    this.frames = [];
    this.due = this.clock() + (['IDLE', 'FINISH'].includes(frames.at(-1).state) ? 15000 : 10000);
    this.send(frames);
  }

  clear() {
    if (this.timer) this.cancel(this.timer);
    this.timer = undefined;
  }
}

export function observationBatch(frames) {
  return gzipSync(JSON.stringify(frames), { level: 3 }).toString('base64');
}
