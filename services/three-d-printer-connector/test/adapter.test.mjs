import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { BambuAdapter } from '../src/bambu/BambuAdapter.mjs';
import { Decoder, mqttString, packet, publishBody, publishPacket } from '../src/bambu/mqtt.mjs';
import { initialStatus, mergeReport } from '../src/bambu/status.mjs';

test('download and preparation stay distinct from printing across partial reports and job changes', () => {
  const finished = mergeReport(initialStatus(), {
    gcode_state: 'FINISH', subtask_id: 'old-job', mc_percent: 100,
  }, 'before');
  for (const gcode_state of ['PREPARE', 'PREPARING', 'DOWNLOADING', 'SLICING']) {
    const preparing = mergeReport(finished, {
      gcode_state, subtask_id: 'new-job', subtask_name: 'part.3mf',
    }, 'now');
    assert.equal(preparing.state, 'PREPARE');
    assert.equal(preparing.current_file, 'part.3mf');
    assert.equal(preparing.progress_percent, 0);
    const partial = mergeReport(preparing, { nozzle_temper: 60 }, 'later');
    assert.equal(partial.state, 'PREPARE');
    assert.equal(mergeReport(partial, { gcode_state: 'RUNNING', mc_percent: 1 }, 'start').state, 'RUNNING');
    assert.equal(mergeReport(partial, { gcode_state: 'FAILED' }, 'failed').state, 'FAILED');
    assert.equal(mergeReport(partial, { gcode_state: 'IDLE' }, 'cancelled').state, 'IDLE');
  }
});

test('zero device error clears an earlier error while partial reports preserve it', () => {
  const failed = mergeReport(initialStatus(), { print_error: 123 }, 'now');
  assert.equal(failed.error_code, '123');
  assert.equal(mergeReport(failed, { mc_percent: 12 }, 'later').error_code, '123');
  for (const print_error of [0, '0']) {
    assert.equal(mergeReport(failed, { print_error }, 'later').error_code, '');
  }
});
import { simulator, fingerprint, until } from './simulator.mjs';

const config = (n = 1) => ({ factoryId: 'huakang-a', machineNo: n, host: `10.33.30.${100 + n}`,
  printerId: `printer-${n}`, credentialRef: `printer-${String(n).padStart(2, '0')}`,
  certificateFingerprint: fingerprint, controlVerified: true });
const secretStore = { get: () => ({ serial: 'TEST-SERIAL', access_code: 'test-access-code' }) };

async function setup(t, serverOptions = {}, options = {}, printerConfig = config()) {
  const server = await simulator(serverOptions);
  const adapter = new BambuAdapter(printerConfig, { secretStore, leaseValid: () => true,
    transport: server.transport, reconnectBaseMs: 30, reconnectMaxMs: 100, heartbeatMs: 1000,
    ...options });
  t.after(async () => { adapter.stop(); await server.close(); });
  return { server, adapter };
}
const command = (commandId = 'cmd-1', action = 'pause') => ({ commandId, action, leaseId: 'lease-1', valid: () => true, timeoutMs: 300 });
async function running(adapter, server) {
  adapter.start(); await until(() => adapter.ready);
  server.report({ gcode_state: 'RUNNING', subtask_name: 'test.3mf', subtask_id: 'job-1', mc_percent: 10 });
  await until(() => adapter.snapshot().state === 'RUNNING');
}

test('decoder handles split/coalesced frames and rejects oversized/malformed data', () => {
  const a = publishPacket('device/test/report', { print: { gcode_state: 'RUNNING' } });
  const decoder = new Decoder();
  assert.equal(decoder.push(a.subarray(0, 3)).length, 0);
  const frames = decoder.push(Buffer.concat([a.subarray(3), packet(0xd0)]));
  assert.equal(frames.length, 2);
  assert.equal(publishBody(frames[0]).topic, 'device/test/report');
  assert.throws(() => new Decoder().push(Buffer.from([0x30, 0xff, 0xff, 0xff, 0xff])), /limit|malformed/);
  assert.throws(() => publishBody({ header: 0x30, body: Buffer.from([0, 99]) }), /topic/);
  assert.throws(() => mqttString('x'.repeat(65536)), /limit/);
});

test('partial report preserves AMS/material, bounds values and leaves unproven job identity empty', () => {
  const first = mergeReport(initialStatus(), { gcode_state: 'PRINTING', subtask_name: 'file', mc_percent: 999,
    ams: { tray_now: 5, ams: [{ id: '1', tray: [{ id: '1', tray_type: 'PLA' }] }] } }, '2026-01-01T00:00:00Z');
  assert.equal(first.progress_percent, 100);
  assert.equal(first.live_material, 'PLA');
  assert.equal(first.device_job_key, '');
  const next = mergeReport(first, { nozzle_temper: 210 }, '2026-01-01T00:00:01Z');
  assert.equal(next.live_material, 'PLA');
  assert.equal(next.state, 'RUNNING');
  assert.throws(() => mergeReport(first, { mc_percent: 'NaN' }, ''), /number/);
  assert.equal(mergeReport(first, { gcode_state: 'FIRMWARE_NEW_STATE' }, '').state, 'UNKNOWN');
});

test('external spool 254 uses the reported material and preserves an explicitly unset type', () => {
  for (const tray_now of [254, '254']) {
    const state = mergeReport(initialStatus(), { ams: { tray_now }, vt_tray: { id: '254', tray_type: 'PETG' } }, 'now');
    assert.equal(state.live_material, 'PETG');
    const unset = mergeReport(state, { vt_tray: { tray_type: '' } }, 'later');
    assert.equal(unset.live_material, '');
  }
});

test('external spool metadata and selection may arrive separately in either order', () => {
  const reports = [{ ams: { tray_now: '254' } }, { vt_tray: { tray_type: 'PLA' } }];
  for (const sequence of [reports, [...reports].reverse()]) {
    const state = sequence.reduce((value, report) => mergeReport(value, report, 'now'), initialStatus());
    assert.equal(state.live_material, 'PLA');
    assert.equal(mergeReport(state, { subtask_id: 'new-job' }, 'later').live_material, 'PLA');
    assert.equal(JSON.stringify(state).includes('trays'), false);
  }
});

test('AMS selection resolves cached tray details and does not reuse the previous spool material', () => {
  const loaded = mergeReport(initialStatus(), { ams: { ams: [{ id: '1', tray: [
    { id: '0', tray_type: 'PLA' }, { id: '1', tray_type: 'ABS' }
  ] }] } }, 'now');
  const selected = mergeReport(loaded, { ams: { tray_now: '5' } }, 'later');
  assert.equal(selected.live_material, 'ABS');
  assert.equal(mergeReport(selected, { ams: { tray_now: '4' } }, 'later').live_material, 'PLA');
  for (const tray_now of ['6', '254', '255'])
    assert.equal(mergeReport(selected, { ams: { tray_now } }, 'later').live_material, '');
  assert.equal(selected.live_material, 'ABS');
  assert.equal(mergeReport(initialStatus(), { ams: { tray_now: '5' } }, 'reconnected').live_material, '');
});

test('refuses public destinations, inline secrets and missing leader before opening sockets', () => {
  assert.throws(() => new BambuAdapter({ ...config(), host: '8.8.8.8' }), /config/);
  assert.throws(() => new BambuAdapter({ ...config(), accessCode: 'test-access-code' }), /config/);
  const adapter = new BambuAdapter(config(), { transport: () => assert.fail('must not connect') });
  assert.throws(() => adapter.start(), /lease/);
});

test('certificate mismatch sends no credentials or MQTT CONNECT', async t => {
  const { adapter, server } = await setup(t, {}, { secretStore: { get: () => assert.fail('must not load secret') } },
    { ...config(), certificateFingerprint: '0'.repeat(64) });
  const event = once(adapter, 'state'); adapter.start();
  assert.equal((await event)[0].reason, 'certificate_mismatch');
  assert.equal(server.stats.connects, 0);
});

test('observer suppresses redundant full refresh only with current identified job reports', async t => {
  let now = 100000;
  const {adapter, server} = await setup(t, {}, { heartbeatMs:120, clock:() => now, passiveRefresh:true },
    {...config(), controlVerified:false});
  adapter.start();
  await until(() => adapter.ready && server.requests.length === 1);
  server.report({gcode_state:'RUNNING'}); server.report({gcode_state:'RUNNING'});
  await until(() => server.requests.length >= 2);
  const requests = server.requests.length, pings = server.stats.pings;
  for (let i=0;i<3;i++) server.report({gcode_state:'RUNNING', subtask_id:'job', subtask_name:'test.3mf'});
  await until(() => server.stats.pings > pings);
  assert.equal(server.requests.length, requests);
  now += 8000;
  await until(() => server.requests.length > requests);
  assert.equal(server.commands.length,0);
});

for (const [name, serverOptions] of [['authentication', { connack: 5 }], ['subscription', { suback: 128 }]]) {
  test(`rejects MQTT ${name} failure without readiness/control`, async t => {
    const { adapter, server } = await setup(t, serverOptions);
    const event = once(adapter, 'state'); adapter.start();
    assert.match((await event)[0].reason, /rejected/);
    assert.equal(adapter.ready, false);
    assert.equal(server.commands.length, 0);
  });
}

test('fragmented live events keep timestamps, command waits for evidence and retry sends once', async t => {
  const { adapter, server } = await setup(t, { fragment: true });
  await running(adapter, server);
  const observed = adapter.snapshot().observed_at;
  assert.equal(adapter.snapshot().observed_at, observed);
  const first = adapter.execute(command());
  assert.equal(adapter.execute(command()), first);
  assert.throws(() => adapter.execute({ ...command(), action: 'resume' }), /conflict/);
  const result = await first;
  assert.equal(result.status, 'succeeded');
  assert.equal(result.evidence.state, 'PAUSE');
  assert.equal(server.commands.length, 1);
  assert.match(server.commands[0].sequence_id, /^\d+$/);
  assert.equal(adapter.execute(command()), first);
  assert.equal(JSON.stringify(result).includes('TEST-SERIAL'), false);
  assert.equal(JSON.stringify(result).includes('test-access-code'), false);
  const resumed = await adapter.execute(command('cmd-2', 'resume'));
  assert.equal(resumed.status, 'succeeded');
  assert.notEqual(server.commands[0].sequence_id, server.commands[1].sequence_id);
});

test('retained state cannot enable or acknowledge control; absent evidence is unknown', async t => {
  const { adapter, server } = await setup(t, { acknowledge: false });
  adapter.start(); await until(() => adapter.ready);
  server.report({ gcode_state: 'RUNNING' }, { retained: true });
  await new Promise(resolve => setTimeout(resolve, 30));
  assert.equal(adapter.snapshot().state, 'STALE');
  assert.throws(() => adapter.execute(command()), /permitted/);
  server.report({ gcode_state: 'RUNNING' }); await until(() => adapter.snapshot().state === 'RUNNING');
  const result = adapter.execute(command());
  server.report({ gcode_state: 'PAUSE' }, { retained: true });
  assert.equal((await result).status, 'unknown');
  assert.equal(server.commands.length, 1);
});

test('expired status and unverified firmware capability prevent control', async t => {
  let now = Date.now();
  const { adapter, server } = await setup(t, {}, { clock: () => now });
  await running(adapter, server);
  const observed = adapter.snapshot().observed_at;
  now += 31000;
  assert.equal(adapter.snapshot().state, 'STALE');
  assert.equal(adapter.snapshot().observed_at, observed);
  assert.throws(() => adapter.execute(command()), /permitted/);
  now -= 31000;
  const readonly = new BambuAdapter({ ...config(), controlVerified: false });
  assert.throws(() => readonly.execute(command()), /permitted/);
});

test('unknown firmware report downgrades control, ignores other topics', async t => {
  const { adapter, server } = await setup(t);
  await running(adapter, server);
  server.report({ gcode_state: 'NEW_FIRMWARE_STATE' });
  await until(() => adapter.snapshot().state === 'UNKNOWN');
  server.report({ gcode_state: 'RUNNING' });
  await until(() => adapter.snapshot().state === 'RUNNING');
  assert.throws(() => adapter.execute(command()), /permitted/);
  const broken = once(adapter, 'state');
  server.report({ gcode_state: 'FINISH' }, { topic: 'device/other/report' });
  assert.equal((await broken)[0].reason, 'protocol_error');
});

test('lease loss closes connection and makes pending/late command evidence unknown', async t => {
  let owns = true;
  const { adapter, server } = await setup(t, { acknowledge: false }, { leaseValid: () => owns, leaseCheckMs: 10 });
  await running(adapter, server);
  const result = adapter.execute(command());
  owns = false;
  await until(() => adapter.stopped);
  assert.equal((await result).reason, 'lease_lost');
  await until(() => server.stats.active === 0);
  assert.throws(() => adapter.execute(command('new-command')), /permitted/);
});

test('lost command lease refuses a matching subsequent state as success', async t => {
  let commandLease = true;
  const { adapter, server } = await setup(t, { acknowledge: false });
  await running(adapter, server);
  const result = adapter.execute({ ...command(), valid: () => commandLease });
  commandLease = false;
  server.report({ gcode_state: 'PAUSE' });
  assert.equal((await result).reason, 'lease_lost');
});

test('disconnect/reconnect changes session, requests full status and never fabricates finish', async t => {
  const { adapter, server } = await setup(t);
  const events = []; adapter.on('state', event => events.push(event));
  await running(adapter, server);
  const oldSession = adapter.session;
  server.outage();
  await until(() => adapter.session !== oldSession && adapter.ready);
  assert.equal(adapter.snapshot().state, 'STALE');
  server.report({ gcode_state: 'RUNNING', subtask_id: 'job-1' });
  await until(() => adapter.snapshot().state === 'RUNNING');
  assert.equal(events.some(event => event.state === 'FINISH'), false);
  assert.ok(server.requests.filter(value => value.pushing?.command === 'pushall').length >= 2);
  for (const session of new Set(events.map(event => event.connection_session_id))) {
    const sequences = events.filter(event => event.connection_session_id === session).map(event => event.sequence);
    assert.deepEqual(sequences, [...new Set(sequences)].sort((a, b) => a - b));
  }
});

test('late PINGRESP preserves live progress while silent or acknowledgement-only devices still expire', async t => {
  let now = Date.now();
  const { adapter, server } = await setup(t, { replyToPings: false }, { clock: () => now, heartbeatMs: 20, freshMs: 100 });
  const events = []; adapter.on('state', event => events.push(event));
  await running(adapter, server);
  const session = adapter.session;
  await until(() => server.stats.pings === 1);
  now += 30;
  server.report({ mc_percent: 35 });
  await until(() => adapter.snapshot().progress_percent === 35);
  const observed = adapter.snapshot().observed_at;
  const readRequests = server.requests.length;
  await until(() => server.requests.length >= readRequests + 3);
  assert.equal(adapter.session, session);
  assert.equal(server.stats.pings, 1);
  assert.equal(adapter.snapshot().connected, true);
  server.raw(packet(0xd0));
  await until(() => server.stats.pings === 2);
  now += 60;
  server.report({ command: 'pause', sequence_id: '123', result: 'success' });
  server.report({ mc_percent: 100 }, { retained: true });
  server.raw(packet(0xd0));
  await until(() => server.stats.pings === 3);
  assert.equal(adapter.snapshot().observed_at, observed);
  now += 50;
  await until(() => events.some(event => event.reason === 'status_timeout'));
  const expired = events.find(event => event.reason === 'status_timeout');
  assert.equal(expired.observed_at, observed);
  assert.equal(expired.progress_percent, 35);
  assert.equal(expired.connected, false);
  assert.equal(server.commands.length, 0);
});

test('missing both the first printer report and the ping response triggers reconnect', async t => {
  const { adapter } = await setup(t, { replyToPings: false }, { heartbeatMs: 15, freshMs: 1000 });
  const events = []; adapter.on('state', event => events.push(event));
  adapter.start();
  await until(() => events.some(event => event.reason === 'mqtt_ping_timeout'));
  assert.ok(events.every(event => !event.connected && !event.observed_at));
});

test('responsive MQTT pings cannot keep a connection with no initial telemetry alive forever', async t => {
  const { adapter, server } = await setup(t, {}, { heartbeatMs: 10, freshMs: 35 });
  const events = []; adapter.on('state', event => events.push(event));
  adapter.start(); await until(() => adapter.ready);
  const session = adapter.session;
  await until(() => adapter.session !== session && adapter.ready);
  assert.ok(events.some(event => event.reason === 'status_timeout'));
  assert.ok(events.every(event => !event.connected && !event.observed_at));
  assert.equal(server.commands.length, 0);
});

test('a silent subscribed printer reconnects and recovers without refreshing old evidence', async t => {
  let now = Date.now();
  const { adapter, server } = await setup(t, {}, { clock: () => now, heartbeatMs: 10, freshMs: 100 });
  const events = []; adapter.on('state', event => events.push(event));
  await running(adapter, server);
  const session = adapter.session, observed = adapter.snapshot().observed_at;
  now += 101;
  await until(() => adapter.session !== session && adapter.ready);
  const stale = events.find(event => event.reason === 'status_timeout');
  assert.equal(stale?.state, 'STALE');
  assert.equal(stale?.observed_at, observed);
  assert.equal(events.some(event => event.state === 'FINISH'), false);
  server.report({ gcode_state: 'RUNNING', subtask_id: 'job-1' });
  await until(() => adapter.snapshot().state === 'RUNNING');
  assert.equal(adapter.snapshot().device_job_key, events.find(event => event.state === 'RUNNING').device_job_key);
  assert.equal(server.commands.length, 0);
});

test('28 independent simulated printers connect and recover without duplicate local sessions', async t => {
  const pairs = await Promise.all(Array.from({ length: 28 }, (_, n) => setup(t, {}, {}, config(n + 1))));
  await Promise.all(pairs.map(({ adapter, server }) => running(adapter, server)));
  assert.equal(pairs.filter(({ adapter }) => adapter.snapshot().state === 'RUNNING').length, 28);
  const sessions = pairs.map(({ adapter }) => adapter.session);
  for (const { server } of pairs) server.outage();
  await until(() => pairs.every(({ adapter }, n) => adapter.session !== sessions[n] && adapter.ready));
  for (const { server } of pairs) server.report({ gcode_state: 'RUNNING', subtask_id: 'job-1' });
  await until(() => pairs.every(({ adapter }) => adapter.snapshot().state === 'RUNNING'));
  assert.ok(pairs.every(({ server }) => server.stats.maxActive === 1));
});

test('renumbered printers retain their physical credential reference', () => {
  const adapter = new BambuAdapter({ ...config(9), credentialRef: 'printer-06', controlVerified: false });
  assert.equal(adapter.config.machineNo, 9);
  assert.equal(adapter.config.credentialRef, 'printer-06');
  assert.equal(adapter.config.controlVerified, false);
  for (const number of [17, 18, 19, 26, 27, 28]) {
    assert.equal(new BambuAdapter(config(number)).config.machineNo, number);
  }
  assert.throws(() => new BambuAdapter(config(29)), /invalid_printer_config/);
});
