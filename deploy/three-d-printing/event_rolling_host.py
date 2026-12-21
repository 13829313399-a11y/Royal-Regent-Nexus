"""Host-side timer supervisor. No secrets on the command line or in receipts."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path("/opt/royal-regent")
BASE = Path(__file__).resolve().parent
DATA = Path("/var/lib/rr-three-d-cold")
FLAGS = ROOT / "royal-regent-nexus/.deployment-notice"
NAME = "rr-three-d-cold-worker"
API = "royal-regent-nexus-api-1"
DB = "royal-regent-nexus-db-1"
OBSERVER = "rr-three-d-printer-connector-1"
WORKER_IMAGE = "sha256:484f17f2e69c3bde8154ba132616c0218bf56993025cefbec81c1e632b8f5ba5"
# API rebuilds for other modules can continue. Revalidate the archive before changing these dependencies.
EXPECTED = {
    "three_d_event_archive": "51c787e399b56f662f65c07d052d00057e7e585c8d697ddc91abe7d639b646f4",
    "three_d_telemetry_storage": "7501cd1336b114f18cf3d5fe73962ced884822bb5805b0f5af6a2317ff776e85",
    "three_d_telemetry_packs": "797f7f4a078ae5f84b249afd20fcc88e3700b401541eb0c71f33494880943bdf",
    "three_d_telemetry_retention": "08bae7307adf02d2917fc4124856fd2823eab477226adf6b8a198bec9cc08960",
    "three_d_connector": "d874e4606059583f8144c436b2cfc0d1686768b7b0f66ab435cbd875ca70fa09",
}
LOCAL = ZoneInfo("Asia/Shanghai")


def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def write(file, data):
    tmp = file.with_suffix(".new")
    with tmp.open("w", encoding="utf-8") as out:
        json.dump(data, out, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(file)


def docker(*args):
    return sp.check_output(["docker", *args], timeout=12).decode().strip()


def in_window(now):
    return (2, 15) <= (now.hour, now.minute) < (3, 50)


def stopped(mode):
    if mode == "--daily" and not in_window(datetime.now(LOCAL)):
        return True
    if (DATA / "PAUSE").exists() or (FLAGS / "active").exists():
        return True
    return (FLAGS / "status.json").exists() and read(FLAGS / "status.json").get(
        "phase"
    ) in ("maintenance", "scheduled")


def inspect_services():
    rows = json.loads(docker("inspect", API, DB, OBSERVER))
    check(
        all(
            row["State"]["Running"]
            and row["State"].get("Health", {}).get("Status", "healthy") == "healthy"
            for row in rows
        ),
        "service unavailable",
    )
    return rows


def identity(rows):
    return [(row["Id"], row["State"]["StartedAt"]) for row in rows]


def dependencies(rows):
    api, db, _ = rows
    env = dict(s.split("=", 1) for s in api["Config"]["Env"])
    check(
        env.get("THREE_D_REQUIRE_COLD") == env.get("THREE_D_REQUIRE_PACKS") == "1"
        and env.get("THREE_D_CONNECTOR_CONTROL_ENABLED") == "false",
        "settings drift",
    )
    check(
        db["Image"]
        == "sha256:e013e867e712fec275706a6c51c966f0bb0c93cfa8f51000f85a15f9865a28cb",
        "database image changed",
    )
    files = {
        "/app/backend/app/services/" + name + ".py": value
        for name, value in EXPECTED.items()
    }
    result = docker("exec", api["Id"], "sha256sum", *files)
    check(
        {line.split()[1]: line.split()[0] for line in result.splitlines()} == files,
        "service code drift",
    )
    credentials = dict(s.split("=", 1) for s in db["Config"]["Env"])
    return {
        k: credentials["POSTGRES_" + key]
        for k, key in (("dbname", "DB"), ("user", "USER"), ("password", "PASSWORD"))
    }


def verified_fleet_size(config, status):
    rows = sorted(config["printers"], key=lambda row: row["machine_no"])
    size = len(rows)
    numbers = list(range(1, size + 1))
    check(size in (26, 28) and [row["machine_no"] for row in rows] == numbers,
          "incomplete network inventory")
    mapping = "\n".join(
        f"{row['machine_no']}|{row['ip']}|{row['cert_sha256'].lower()}" for row in rows
    )
    check(
        [row["n"] for row in status["printers"]] == numbers
        and status["mapping"] == hashlib.sha256(mapping.encode("ascii")).hexdigest(),
        "gateway inventory changed",
    )
    return size


def guard(mode, started):
    now = time.time()
    check(identity(inspect_services()) == started, "a service restarted")
    g = read(Path("/run/rr-three-d-gateway-health/status.json"))
    size = verified_fleet_size(read(ROOT / "three-d/network.json"), g)
    fresh = (
        abs(now - g["timestamp"]) < 50
        and g["routes_ok"]
        and g["collector_ok"]
        and all(row["fresh"] for row in g["printers"])
    )
    io, cpu, mem = [
        float(Path("/proc/pressure/" + n).read_text().split()[1].split("=")[1])
        for n in ("io", "cpu", "memory")
    ]
    stop = stopped(mode) or shutil.disk_usage(ROOT).free < 35 * 2**30
    return {
        "at": now,
        "fleet_size": size,
        "ok": bool(fresh and io < 9 and cpu < 28 and mem < 1.8 and not stop),
        "stop": stop,
    }


def monitor(mode, started, file, done):
    while not done.wait(3):
        try:
            state = guard(mode, started)
        except (ValueError, KeyError, OSError, RuntimeError, sp.SubprocessError):
            state = {"at": time.time(), "ok": False, "stop": True}
        write(file, state)
        if state["stop"]:
            break


def validate():
    check(__debug__ and os.geteuid() == 0, "execution context")
    check(
        BASE == ROOT / "three-d/rolling" and DATA.is_dir() and not DATA.is_symlink(),
        "wrong location",
    )
    proof = read(BASE / "verified.json")
    manifest = BASE / "SHA256SUMS"
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    check(
        proof["candidate"] == digest and proof["restore"] and proof["test"] == "passed",
        "unverified release",
    )
    for line in manifest.read_text().splitlines():
        want, f = line.split("  ")
        check(
            (BASE / f).resolve().parent == BASE
            and hashlib.sha256((BASE / f).read_bytes()).hexdigest() == want,
            "archive build drift",
        )
    return digest


def job(mode, version):
    rows = inspect_services()
    started = identity(rows)
    config = dependencies(rows)
    initial = guard(mode, started)
    if initial["stop"]:
        return 75
    if mode == "--check":
        print("preflight", version, initial["ok"], flush=True)
        return 0
    progress = DATA / "through.json"
    if mode == "--pilot":
        check(
            not progress.exists() and not (DATA / "pilot.json").exists(),
            "pilot already done",
        )
    through = read(progress)["at"] if progress.exists() else None
    with tempfile.TemporaryDirectory(dir=DATA) as folder:
        gate = Path(folder) / "guard.json"
        write(gate, initial)
        done = threading.Event()
        watch = threading.Thread(
            target=monitor, args=(mode, started, gate, done), daemon=True
        )
        cmd = [
            "docker",
            "run",
            "-i",
            "--rm",
            "--pull",
            "never",
            # This batch worker serves no HTTP endpoint. Keep probing the actual API.
            "--no-healthcheck",
            "--name",
            NAME,
            "--network",
            "container:" + rows[1]["Id"],
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=40",
            "--memory=384m",
            "--memory-swap=384m",
            "--cpus=.50",
            "--mount",
            "type=bind,source=" + folder + ",target=/run/health,readonly",
            "--mount",
            "type=bind,source=" + str(BASE) + ",target=/opt/rr/rolling,readonly",
            "--entrypoint",
            "python",
            WORKER_IMAGE,
            "-B",
            "-u",
            "/opt/rr/rolling/event_rolling.py",
            mode,
        ]
        print("launch", mode, version, flush=True)
        final = None
        watch.start()
        try:
            with sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE) as worker:
                worker.stdin.write(
                    json.dumps({"db": config, "through": through,
                                "fleet_size": initial["fleet_size"]}).encode() + b"\n"
                )
                worker.stdin.close()
                for line in worker.stdout:
                    msg = json.loads(line)
                    kind = msg["kind"]
                    msg.update(version=version, time=int(time.time()))
                    print(json.dumps(msg, sort_keys=True), flush=True)
                    if (
                        kind == "through"
                        and mode == "--daily"
                        and (not through or msg["at"] > through)
                    ):
                        write(progress, msg)
                        through = msg["at"]
                    if kind == "pilot" and mode == "--pilot":
                        write(DATA / "pilot.json", msg)
                    final = kind
                rc = worker.wait()
        finally:
            done.set()
            watch.join(timeout=14)
        if rc == 75 and final == "deferred":
            return 75
        check(rc == 0 and final in ("complete", "caught_up"), "worker failed")
        return 0


def main():
    os.umask(0o077)
    check(
        len(sys.argv) == 2 and sys.argv[1] in ("--check", "--daily", "--pilot"),
        "mode required",
    )
    version = validate()
    mode = sys.argv[1]
    if stopped(mode):
        print("deferred by window or maintenance")
        return 75
    with (ROOT / ".rr-production-release.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("deferred by release")
            return 75
        return job(mode, version)


if __name__ == "__main__":
    sys.exit(main())
