import test from 'node:test';
import assert from 'node:assert/strict';
import { gunzipSync } from 'node:zlib';
import { Observations, observationBatch } from '../src/observations.mjs';

function fixture() {
  let now = 0, timer, sequence = 0;
  const sent = [];
  const buffered = new Observations(frames => sent.push(frames), () => now,
    (fn, delay) => timer = { fn, delay }, () => timer = null);
  function emit(ms, fields = {}) {
    now = ms;
    buffered.push({ state: 'RUNNING', connected: true, sequence: ++sequence,
      device_job_key: 'job', connection_session_id: 'session', current_file: 'item.3mf',
      layer_num: 1, progress_percent: 2, nozzle_temperature: 252, bed_temperature: 70,
      observed_at: new Date(now).toISOString(), ...fields });
  }
  return { sent, emit, timer: () => timer, buffered };
}

test('a quiet window submits all original timestamps even if no further report arrives', () => {
  const f = fixture();
  f.emit(0); f.emit(2000); f.emit(4000, { nozzle_temperature: 253 });
  assert.equal(f.sent.length, 1);
  assert.equal(f.timer().delay, 8000);
  f.timer().fn();
  assert.deepEqual(f.sent[1].map(r => r.sequence), [2, 3]);
  assert.deepEqual(JSON.parse(gunzipSync(Buffer.from(observationBatch(f.sent[1]), 'base64'))), f.sent[1]);
  f.emit(8000, {state:'FINISH'}); f.emit(10000, {state:'FINISH'});
  assert.equal(f.timer().delay, 13000);
  f.buffered.flush();
  assert.equal(f.timer(), null);
});

test('a boundary flushes ordinary input first, and immediate events are never collapsed', () => {
  for (const edge of [{ state:'PAUSE' }, { state:'FINISH' }, { state:'ERROR' }, { connected:false },
    { error_code:'9' }, { nozzle_temperature:321 }, { bed_temperature:131 }, { progress_percent:3 },
    { layer_num:0 }, { live_material:'PETG' }, { device_job_key:'next' }, { current_file:'b' },
    { connection_session_id:'reconnected' }]) {
    const f = fixture();
    f.emit(0); f.emit(1000); f.emit(2000); f.emit(3000, edge);
    assert.deepEqual(f.sent.map(group => group.map(r => r.sequence)), [[1],[2,3],[4]]);
    assert.equal(f.timer(), null);
  }
});

test('quiet frames are bounded and cannot straddle an hour or a silence gap', () => {
  const f = fixture();
  for (let n = 0; n < 13; n++) f.emit(n * 100);
  f.emit(3599000); f.emit(3600000);
  assert.deepEqual(f.sent.map(group => group.length), [1,12,1,1]);
});
