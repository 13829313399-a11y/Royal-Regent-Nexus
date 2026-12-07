"""Serve the restricted mobile app on the Mac's current private Wi-Fi address."""
import asyncio
from contextlib import asynccontextmanager, nullcontext, suppress
from errno import EADDRNOTAVAIL, EIO
from ipaddress import IPv4Address, IPv4Network
import logging
import re
import socket
import subprocess
import sys

import uvicorn

logger = logging.getLogger(__name__)
PRIVATE_NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def wifi_address(interface):
    try:
        result = subprocess.run(
            ["/usr/sbin/ipconfig", "getifaddr", interface],
            capture_output=True, text=True, timeout=2, check=True,
        )
        address = IPv4Address(result.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return str(address) if any(address in network for network in PRIVATE_NETWORKS) else None


class MobileServer(uvicorn.Server):
    def capture_signals(self):
        # The desktop server owns process shutdown; this listener shares its loop.
        return nullcontext()


async def serve_address(settings, listener, host, port):
    from app.qc_mobile_app import app

    # The managed desktop API has already initialized the private QC gateway.
    config = uvicorn.Config(app, log_config=None, lifespan="off", proxy_headers=False,
                            ws="none", timeout_graceful_shutdown=5)
    server = MobileServer(config)
    serving = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        while not server.started and not serving.done():
            await asyncio.sleep(0.05)
        if server.started:
            settings.qc_mobile_public_origin = f"http://{host}:{port}"
            logger.info("QC mobile listening on %s:%s (%s)", host, port, settings.qc_mobile_lan_interface)
        while not serving.done():
            await asyncio.sleep(1)
            if await asyncio.to_thread(wifi_address, settings.qc_mobile_lan_interface) != host:
                break
    finally:
        settings.qc_mobile_public_origin = ""
        server.should_exit = True
        await serving


async def follow_wifi(settings):
    interface = settings.qc_mobile_lan_interface
    port = settings.qc_mobile_lan_port
    while True:
        host = await asyncio.to_thread(wifi_address, interface)
        if host:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    listener.bind((host, port))
                    listener.listen()
                    settings._qc_mobile_lan_bind_errno = None
                    await serve_address(settings, listener, host, port)
                continue
            except OSError as exc:
                failure = None if exc.errno == EADDRNOTAVAIL else exc.errno or EIO
                if failure and failure != settings._qc_mobile_lan_bind_errno:
                    logger.warning("QC mobile could not listen on %s:%s (%s): %s", host, port, interface, exc)
                settings._qc_mobile_lan_bind_errno = failure
        else:
            settings._qc_mobile_lan_bind_errno = None
        await asyncio.sleep(1)


@asynccontextmanager
async def managed_mobile_wifi(settings):
    interface = getattr(settings, "qc_mobile_lan_interface", "")
    if (sys.platform != "darwin" or not interface or not settings.qc_department_managed
            or settings.qc_mobile_require_https or settings.app_env.strip().lower() in {"prod", "production"}):
        yield
        return
    if not re.fullmatch(r"en[0-9]+", interface) or settings.qc_mobile_public_origin:
        raise ValueError("Automatic QC Wi-Fi requires a Mac network interface and no fixed mobile origin")
    task = asyncio.create_task(follow_wifi(settings))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        settings._qc_mobile_lan_bind_errno = None
