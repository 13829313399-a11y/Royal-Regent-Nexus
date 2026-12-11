"""Run the complete Nexus stack against a private local IQC development database."""
import hashlib
from http.client import HTTPConnection
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
API, WEB, QC = 18241, 15241, 13421
TAG = hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:12]
DATA = Path.home() / ".local" / "share" / "nexus-iqc-dev" / TAG


def main():
    if any((ROOT / p).is_file() for p in (
        "backend/.env", ".env", ".env.local", ".env.development", ".env.development.local"
    )):
        sys.exit("独立 IQC 工作区不能加载外部 .env；请保留现有配置并使用干净的 worktree。")
    python = Path(os.getenv("IQC_PYTHON", ROOT / "backend/.venv/bin/python")).absolute()
    if not python.is_file():
        sys.exit("需要 backend/.venv 或通过 IQC_PYTHON 指定安装了 backend/requirements.txt 的 Python。")
    for port in (API, WEB, QC):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                sys.exit(f"端口 {port} 已占用；请先核实进程。")
    os.umask(0o077)
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    if DATA.resolve() != DATA:
        sys.exit("本地数据目录不接受符号链接。")
    password_file = DATA / "admin-password"
    try:
        with password_file.open("x") as f:
            f.write(secrets.token_urlsafe(24))
    except FileExistsError:
        pass
    env = {key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TMPDIR") if key in os.environ}
    env.update(APP_ENV="development", DATABASE_URL="sqlite:///" + str(DATA / "nexus.sqlite3"),
               IQC_ARCHIVE_DIR=str(DATA / "archives"), QC_DEPARTMENT_MANAGED="true",
               QC_DEPARTMENT_DATA_DIR=str(DATA / "qc/companies"), QC_DEPARTMENT_URL=f"http://127.0.0.1:{QC}",
               SEED_ADMIN_PASSWORD=password_file.read_text(), VITE_API_PROXY_TARGET=f"http://127.0.0.1:{API}",
               PYTHONNOUSERSITE="1")
    vite = ROOT / "node_modules/.bin/vite"
    if not vite.exists():
        subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=ROOT, env=env, check=True)
    children = []
    try:
        children.append(subprocess.Popen([python, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                           "--port", str(API)], cwd=ROOT / "backend", env=env))
        for _ in range(180):
            if children[0].poll() is not None:
                sys.exit("集团 API 启动失败。")
            try:
                conn = HTTPConnection("127.0.0.1", API, timeout=1)
                conn.request("GET", "/health")
                if conn.getresponse().status == 200:
                    break
            except OSError:
                time.sleep(.5)
            finally:
                conn.close()
        else:
            sys.exit("集团 API 未就绪。")
        children.append(subprocess.Popen([vite, "--host", "127.0.0.1", "--port", str(WEB), "--strictPort"],
                                         cwd=ROOT, env=env))
        base = f"http://iqc.localhost:{WEB}/supplier-quality"
        print(f"Web: {base}?factory=huaxing\n手机: {base}/mobile?factory=huaxing\n"
              f"本地账号 admin，密码文件：{password_file}", flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(.5)
        sys.exit("本地子服务已退出。")
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                child.wait()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    main()
