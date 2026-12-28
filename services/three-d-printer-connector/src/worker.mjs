import { performance } from 'node:perf_hooks';
import { BambuAdapter, maxMachineNo } from './bambu/BambuAdapter.mjs';
import { Observations, observationBatch } from './observations.mjs';

const stateFields = ['event_id', 'sequence', 'observed_at', 'connected', 'state', 'current_file',
  'device_job_key', 'progress_percent', 'remaining_minutes', 'live_material', 'nozzle_temperature',
  'bed_temperature', 'nozzle_target', 'bed_target', 'layer_num', 'total_layers', 'error_code'];

// Emit only fixed diagnostic codes, never exception bodies, URLs or credentials.
function apiFailure(error) {
  if (/^connector_api_[1-5]\d\d$/.test(error?.message)) return error.message;
  if (['TimeoutError', 'AbortError'].includes(error?.name)) return 'api_timeout';
  return 'api_request_failed';
}
const connectionReasons = new Set(['device_report', 'tcp_connect_timeout', 'tls_handshake_timeout',
  'mqtt_handshake_timeout', 'certificate_mismatch', 'authentication_setup_failed', 'transport_error',
  'transport_closed', 'protocol_error', 'mqtt_auth_rejected', 'mqtt_subscription_rejected',
  'mqtt_ping_timeout', 'status_timeout']);

// Event ingestion serializes business-record writes for the factory. Leave capacity for leases and heartbeats.
const maxObserverUploads = 4;
const observerRequestMs = 8000;
const maxAcquisitionsPerTick = 3;

/** One boot ID per process, bounded per-printer queues, no disk command replay. */
export class ConnectorWorker {
  constructor({ client, secretStore, adapterFactory = (config, options) => new BambuAdapter(config, options),
    clock = () => performance.now(), safetyMs = 3000, pollMs = 1000, log = (_entry) => {}, batchObservers = false }) {
    this.batchObservers = batchObservers;
    this.client = client; this.secretStore = secretStore; this.adapterFactory = adapterFactory;
    this.clock = clock; this.safetyMs = safetyMs; this.pollMs = pollMs; this.log = log;
    this.slots = new Map(); this.stopped = true; this.busy = false; this.heartbeatAt = -Infinity;
    this.apiRetryAt = 0; this.apiFailures = 0;
    this.observerUploads = 0; this.uploadWaiters = [];
    this.acquireCursor = 0;
  }

  deadline(grant, started) {
    const duration = Date.parse(grant.leased_until) - Date.parse(grant.server_time);
    if (!Number.isFinite(duration) || duration <= this.safetyMs || duration > 30000) return 0;
    return started + duration - this.safetyMs;
  }

  valid(slot) { return !this.stopped && !slot.closed && this.clock() < slot.deadline; }
  canUpload(slot) {
    return this.valid(slot) || (slot.draining && !slot.controlVerified && !slot.closed && this.clock() < slot.deadline);
  }
  observationTimeout(slot) {
    if (slot.controlVerified) return undefined;
    return Math.max(1, Math.floor(Math.min(observerRequestMs, slot.deadline - this.clock())));
  }
  ref(slot) { return { printer_id: slot.id, leader_lease_id: slot.lease,
    connection_session_id: slot.session }; }

  async start() {
    if (!this.stopped) return;
    this.stopped = false;
    await this.tick();
    if (!this.stopped) this.timer = setInterval(() => void this.tick(), this.pollMs);
  }

  close(slot, reason = 'lease_lost') {
    if (slot.closed) return;
    slot.closed = true; slot.deadline = 0;
    slot.observations?.clear();
    slot.adapter?.stop('lease_lost');
    this.log({ code: 'printer_session_closed', printer_id: slot.id, reason });
  }

  async stop() {
    this.stopped = true;
    clearInterval(this.timer);
    const slots = [...this.slots.values()];
    // Gracefully drain only read-only observations, under the original lease.
    const observers = [];
    for (const slot of slots) {
      if (slot.observations && !slot.closed && !slot.controlVerified && this.clock() < slot.deadline) {
        slot.draining = true;
        slot.adapter.stop('lease_lost');
        slot.observations.flush();
        observers.push(slot);
      } else this.close(slot);
    }
    await Promise.allSettled(observers.map(slot => slot.queue));
    for (const slot of slots) this.close(slot);
    await Promise.allSettled(slots.map(async slot => {
      await slot.queue;
      await this.client.post('/leases/release', { printer_id: slot.id, leader_lease_id: slot.lease });
    }));
    this.slots.clear();
  }

  async tick() {
    if (this.busy || this.stopped || this.clock() < this.apiRetryAt) return;
    this.busy = true;
    try {
      if (this.clock() - this.heartbeatAt >= 10000) {
        await this.client.post('/heartbeat', { version: 'pr06-v1' });
        const { printers } = await this.client.post('/printers');
        const ids = new Set(printers.map(printer => printer.printer_id));
        for (const slot of this.slots.values()) if (!ids.has(slot.id)) this.close(slot);
        this.ids = [...ids].slice(0, maxMachineNo); this.heartbeatAt = this.clock();
        if (this.apiFailures) this.log({ code: 'connector_api_recovered' });
        this.apiFailures = 0; this.apiRetryAt = 0;
      }
      const ids = this.ids || [];
      const active = [], waiting = [];
      for (let offset = 0; offset < ids.length; offset++) {
        const index = (this.acquireCursor + offset) % ids.length;
        const slot = this.slots.get(ids[index]);
        if (slot && this.valid(slot)) active.push(ids[index]);
        else if (waiting.length < maxAcquisitionsPerTick) waiting.push(index);
      }
      // Stagger TLS/MQTT handshakes following a gateway recovery.
      // Rotate acquisition attempts so an unreachable printer cannot delay renewal or starve the rest.
      if (waiting.length) this.acquireCursor = (waiting.at(-1) + 1) % ids.length;
      await Promise.allSettled([...active, ...waiting.map(index => ids[index])].map(id => this.tickPrinter(id)));
    } catch (error) {
      // Failure of the shared API closes all sessions immediately, before server expiry.
      for (const slot of this.slots.values()) this.close(slot, 'shared_api_unavailable');
      const retryMs = Math.min(15000, 1000 * 2 ** Math.min(this.apiFailures++, 4));
      this.apiRetryAt = this.clock() + retryMs;
      this.log({ code: 'connector_api_unavailable', reason: apiFailure(error), retry_ms: retryMs });
    } finally { this.busy = false; }
  }

  async tickPrinter(id) {
    if (this.stopped) return;
    let slot = this.slots.get(id);
    let operation = 'acquire';
    try {
      if (slot && !this.valid(slot)) {
        this.close(slot);
        // Do not reuse a still-live grant with unknown prior session generation.
        await this.client.post('/leases/release', { printer_id: id, leader_lease_id: slot.lease }).catch(() => {});
        this.slots.delete(id); slot = null;
      }
      if (this.stopped) return;
      if (!slot) {
        const started = this.clock();
        const grant = await this.client.post('/leases/acquire', { printer_id: id });
        if (!grant.acquired) return;
        if (this.stopped) {
          await this.client.post('/leases/release', { printer_id: id, leader_lease_id: grant.leader_lease_id });
          return;
        }
        const deadline = this.deadline(grant, started);
        if (this.clock() >= deadline || grant.port !== 8883) return;
        slot = { id, lease: grant.leader_lease_id, deadline, generation: grant.generation || 0,
          session: '', closed: false, queue: Promise.resolve(), queued: 0, commanding: false,
          adapter: null, revision: grant.connection_revision, controlVerified: grant.control_verified === true,
          diagnosticKey: '', diagnosticAt: -Infinity };
        this.slots.set(id, slot);
        const current = slot;
        slot.adapter = this.adapterFactory({ factoryId: 'huakang-a', printerId: id, machineNo: grant.machine_no,
          host: grant.host, credentialRef: grant.credential_ref, certificateFingerprint: grant.certificate_fingerprint,
          controlVerified: grant.control_verified === true },
        { secretStore: this.secretStore, leaseValid: () => this.valid(current),
          passiveRefresh: this.batchObservers && grant.batch_observer === true && !slot.controlVerified });
        if (this.batchObservers && grant.batch_observer === true && !slot.controlVerified)
          slot.observations = new Observations(events => this.enqueue(current, events.at(-1), events), this.clock);
        slot.adapter.on('state', event => {
          if (current.draining || !this.valid(current)) return;
          if (current.queued + (current.observations?.frames.length || 0) >= 256)
            return this.close(current, 'event_queue_overflow');
          if (current.observations) current.observations.push(event);
          else this.enqueue(current, event);
        });
        slot.adapter.start();
        return;
      }
      if (slot.deadline - this.clock() < 20000) {
        operation = 'renew';
        const started = this.clock();
        const grant = await this.client.post('/leases/renew', { printer_id: id, leader_lease_id: slot.lease },
          this.observationTimeout(slot));
        if (!this.canUpload(slot) || grant.connection_revision !== slot.revision) return this.close(slot);
        if (slot.draining) return;
        slot.deadline = this.deadline(grant, started);
      }
      if (this.valid(slot) && slot.controlVerified && slot.adapter.ready && slot.session && !slot.queued && !slot.commanding) {
        slot.commanding = true;
        // Commands never block leader renewal or the other printers.
        void this.command(slot).catch(error => {
          this.log({ code: 'printer_api_failed', printer_id: id, operation: 'command', reason: apiFailure(error) });
          this.close(slot, 'command_api_failed');
        }).finally(() => { slot.commanding = false; });
      }
    } catch (error) {
      this.log({ code: 'printer_api_failed', printer_id: id, operation, reason: apiFailure(error) });
      if (slot) this.close(slot, 'printer_api_failed');
    }
  }

  async uploadEvent(slot, payload, path = '/events') {
    if (!slot.controlVerified) {
      if (this.observerUploads < maxObserverUploads) this.observerUploads++;
      else await new Promise(resolve => this.uploadWaiters.push(resolve));
    }
    try {
      if (!this.canUpload(slot)) return;
      try { await this.client.post(path, payload, this.observationTimeout(slot)); }
      catch {
        if (this.canUpload(slot)) await this.client.post(path, payload, this.observationTimeout(slot));
      }
    } finally {
      if (!slot.controlVerified) {
        const next = this.uploadWaiters.shift();
        if (next) next();
        else this.observerUploads--;
      }
    }
  }

  enqueue(slot, event, events = [event]) {
    if (!this.canUpload(slot)) return;
    const reason = connectionReasons.has(event.reason) ? event.reason : 'device_state';
    const key = `${event.connected === true}:${reason}`;
    if (key !== slot.diagnosticKey || (event.connected !== true && this.clock() - slot.diagnosticAt >= 60000)) {
      this.log({ code: event.connected === true ? 'printer_telemetry_recovered' : 'printer_connection_failed',
        printer_id: slot.id, reason });
      slot.diagnosticKey = key; slot.diagnosticAt = this.clock();
    }
    slot.queued += events.length;
    if (slot.queued > 256) return this.close(slot, 'event_queue_overflow');
    slot.queue = slot.queue.then(async () => {
      if (!this.canUpload(slot)) return;
      if (slot.session !== event.connection_session_id) {
        slot.session = event.connection_session_id;
        await this.client.post('/sessions/start', { ...this.ref(slot), generation: ++slot.generation },
          this.observationTimeout(slot));
      }
      const frames = events.map(frame => {
        /** @type {Record<string, any>} */
        const fields = {};
        for (const key of stateFields) fields[key] = frame[key];
        fields.observed_at ||= null;
        fields.progress_percent = Math.floor(fields.progress_percent);
        fields.remaining_minutes = Math.floor(fields.remaining_minutes);
        return fields;
      });
      // State evidence is durable before any result ACK. Lost responses are retried identically.
      if (frames.length === 1) await this.uploadEvent(slot, { ...this.ref(slot), ...frames[0] });
      else await this.uploadEvent(slot, { ...this.ref(slot), gzip_frames: observationBatch(frames) }, '/events/batch');
    }).catch(error => {
      this.log({ code: 'printer_api_failed', printer_id: slot.id, operation: 'event', reason: apiFailure(error) });
      this.close(slot, 'event_upload_failed');
    }).finally(() => { slot.queued -= events.length; });
  }

  async command(slot) {
    const ref = this.ref(slot), started = this.clock();
    const { commands, server_time } = await this.client.post('/commands/claim', ref);
    const command = commands[0];
    if (!command || !this.valid(slot) || slot.session !== ref.connection_session_id) return;
    const deadline = this.deadline({ leased_until: command.leased_until, server_time }, started);
    const valid = () => this.valid(slot) && this.clock() < deadline && slot.session === ref.connection_session_id &&
      slot.adapter.session === ref.connection_session_id;
    if (!valid()) return;
    await slot.queue;
    if (!valid()) return;
    const commandRef = { ...ref, command_id: command.command_id, command_lease_id: command.command_lease_id };
    const dispatch = await this.client.post('/commands/dispatch', commandRef);
    if (!dispatch.send_permitted || !valid()) return;
    let result;
    try {
      result = await slot.adapter.execute({ commandId: command.command_id, leaseId: command.command_lease_id,
        action: command.action, valid, timeoutMs: Math.max(10, Math.min(3000, deadline - this.clock() - 500)) });
    } catch { result = { status: 'unknown', reason: 'send_uncertain' }; }
    await slot.queue;
    if (!valid()) return;
    const success = result.status === 'succeeded';
    const ack = { ...commandRef, status: success ? 'succeeded' : 'unknown',
      reason: success ? 'state_evidence' : ['evidence_timeout', 'lease_lost', 'send_uncertain'].includes(result.reason)
        ? result.reason : 'disconnected', evidence_event_id: success ? result.evidence.event_id : null };
    try { await this.client.post('/commands/ack', ack); }
    catch { if (valid()) await this.client.post('/commands/ack', ack); }
  }
}
