"""Exercise Wi-Fi renumbering with real mobile HTTP listeners on loopback only."""
import asyncio
from errno import EADDRINUSE
import socket
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from app.services import qc_mobile_wifi as wifi


@pytest.mark.parametrize(("assigned", "expected"), [
    ("192.168.5.5", "192.168.5.5"), ("10.8.2.9", "10.8.2.9"), ("172.31.0.2", "172.31.0.2"),
    ("", None), ("169.254.2.3", None), ("127.0.0.1", None), ("0.0.0.0", None), ("1.2.3.4", None),
])
def test_only_advertise_private_ipv4_on_configured_interface(monkeypatch, assigned, expected):
    def ipconfig(command, **_):
        assert command == ["/usr/sbin/ipconfig", "getifaddr", "en7"]
        return SimpleNamespace(stdout=assigned + "\n")

    monkeypatch.setattr(wifi.subprocess, "run", ipconfig)
    assert wifi.wifi_address("en7") == expected


def test_managed_wifi_rebinds_recovers_and_releases_only_its_socket(monkeypatch, caplog):
    # Translate the two simulated DHCP leases to one real loopback endpoint;
    # opening it a second time requires the old server to have let go first.
    first, second = "192.168.5.5", "192.168.110.123"
    assigned = first
    attempts = []

    class LocalSocket(socket.socket):
        def bind(self, address):
            host, port = address
            assert host == assigned
            attempts.append(host)
            return super().bind(("127.0.0.1", port))

    monkeypatch.setattr(wifi, "socket", SimpleNamespace(
        socket=LocalSocket, AF_INET=socket.AF_INET, SOCK_STREAM=socket.SOCK_STREAM,
        SOL_SOCKET=socket.SOL_SOCKET, SO_REUSEADDR=socket.SO_REUSEADDR,
    ))
    monkeypatch.setattr(wifi, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(wifi, "wifi_address", lambda interface: assigned)
    from app.api import qc_mobile

    async def wait_for(condition):
        async with asyncio.timeout(6):
            while not condition():
                await asyncio.sleep(0.05)

    async def verify():
        nonlocal assigned
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            config = SimpleNamespace(qc_department_managed=True, qc_mobile_lan_interface="en7",
                                     qc_mobile_lan_port=port, qc_mobile_require_https=False,
                                     app_env="development", qc_mobile_public_origin="",
                                     _qc_mobile_lan_bind_errno=None)
            monkeypatch.setattr(qc_mobile, "settings", config)
            async with wifi.managed_mobile_wifi(config):
                await wait_for(lambda: config._qc_mobile_lan_bind_errno == EADDRINUSE)
                assert not config.qc_mobile_public_origin and other.fileno() >= 0
                with pytest.raises(HTTPException, match="端口被占用") as occupied:
                    qc_mobile.configured_origin()
                assert occupied.value.status_code == 503
                assert any("QC mobile could not listen" in record.message for record in caplog.records)
                assigned = None
                await wait_for(lambda: config._qc_mobile_lan_bind_errno is None)
                with pytest.raises(HTTPException, match="等待 Wi-Fi") as disconnected:
                    qc_mobile.configured_origin()
                assert disconnected.value.status_code == 503
                other.close()
                assigned = first
                await wait_for(lambda: config.qc_mobile_public_origin == f"http://{first}:{port}")
                assert attempts[0] == first
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                    assert (await client.get("/api/qc-mobile/ready")).json()["ready"]
                    assigned = None
                    await wait_for(lambda: not config.qc_mobile_public_origin)
                    assigned = second
                    await wait_for(lambda: config.qc_mobile_public_origin == f"http://{second}:{port}")
                    assert (await client.get("/api/qc-mobile/app/")).status_code == 200
                    assert (await client.get("/api/auth/me")).status_code == 404
            assert not config.qc_mobile_public_origin
            with pytest.raises(OSError):
                socket.create_connection(("127.0.0.1", port), timeout=1)

    asyncio.run(verify())


def test_fixed_https_does_not_start_wifi_listener(monkeypatch):
    monkeypatch.setattr(wifi, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(wifi, "follow_wifi", lambda _: pytest.fail("Unexpected LAN listener"))
    config = SimpleNamespace(qc_mobile_lan_interface="en7", qc_department_managed=True,
                             qc_mobile_require_https=True, app_env="development",
                             qc_mobile_public_origin="https://qc.example.test")

    async def verify():
        async with wifi.managed_mobile_wifi(config):
            assert config.qc_mobile_public_origin == "https://qc.example.test"

    asyncio.run(verify())
