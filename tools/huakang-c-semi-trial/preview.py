"""Run the R4 F1 sample on loopback, with a fresh, disposable test ledger."""
import os
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "harness/frontend-app/dist"
HOST = "127.0.0.19"
PORT = 17695


def main():
    if not (DIST / "index.html").is_file():
        raise SystemExit("Build harness/frontend-app first. See README.md.")
    if not __debug__:
        raise SystemExit("Run without -O so that test fixture checks are enabled.")
    backend = ROOT / "candidate/backend"
    if (backend / ".env").exists() or (ROOT / "db").resolve() != ROOT / "db":
        raise SystemExit("Use a clean preview checkout without .env or redirected db.")
    (ROOT / "db").mkdir(exist_ok=True)
    sys.path[:0] = [str(ROOT / "harness"), str(backend), str(backend / "tests")]
    os.environ.update(
        DATABASE_URL="sqlite:///:memory:",
        SEED_DEFAULT_ACCOUNTS="false",
        R3_TEST_PASSWORD=secrets.token_urlsafe(16),
        SESSION_COOKIE_SECURE="false",
    )

    import pytest
    import uvicorn
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from test_molding_sample_api import TEST_PASSWORD, create_app, login_as
    from test_semi_r4_fees import arrive, command, order, partner, point
    from warehouse_location_fixtures import make_client

    # Use the tested fixture and router, never an existing preview database.
    with pytest.MonkeyPatch.context() as patch, make_client(patch) as client:
        login_as(client, "supervisor")
        processor = partner(client)
        command(client, "QUOTE", day="2026-08-01", processor_id=processor["id"],
                item_code="00099", process_state="待包装", unit="只", purpose="缝制", amount="2.5")
        task, sent = order(client, processor, "R4-FEE-01")
        arrival = arrive(client, task, "25", "ARR-FEE-01")
        point(client, task, sent, arrival, "7", "12", "POINT-FEE-01")

        app = create_app()
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST])
        app.mount("/assets", StaticFiles(directory=DIST / "assets"))

        @app.get("/favicon.ico", status_code=204)
        def favicon():
            return None

        @app.get("/")
        @app.get("/login")
        @app.get("/modules/{path:path}")
        def preview():
            return FileResponse(DIST / "index.html")

        print(f"Preview http://{HOST}:{PORT}/login   supervisor   {TEST_PASSWORD}", flush=True)
        uvicorn.run(app, host=HOST, port=PORT, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
