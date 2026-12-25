"""Run from the repo root with the backend Python environment. No live services."""
import argparse
from multiprocessing import get_context
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"

# Separate processes in CI keep the test databases and application imports independent.
SUITES = {
    "matrix": ["sales_journey"],
    "pricing": ["calculator", "business_rules", "whole_save_fx", "justplay_components",
                "projection_lifecycle", "electronic_groups_api"],
    "copy": ["document_clone", "history", "series_workflow"],
    "output": ["series_overview", "series_export", "alternative_export", "component_export",
               "manual_freeze", "output_layout", "edu_output", "edu_bom"],
}


def frontend():
    # Run the repository's installed Vitest only. Never download packages or start a dev server.
    env = dict(os.environ, CI="true", VITE_API_BASE_URL="http://127.0.0.1:1/api", VITE_DEV_SERVER_URL="")
    return subprocess.call([
        "node", "node_modules/vitest/vitest.mjs", "run", "--maxWorkers=1", "--testTimeout=30000",
        "--reporter=dot", "internalQuote", "internal-quote", "quotePrefill", "eduCustomerPriceConverter",
    ], cwd=ROOT, env=env)


def isolate(tmp):
    from pydantic_settings import BaseSettings

    # Settings is recreated by each API test after it reloads app.*.
    original = BaseSettings.__init__

    def without_dotenv(self, **kwargs):
        kwargs["_env_file"] = None
        original(self, **kwargs)

    BaseSettings.__init__ = without_dotenv
    os.environ.update(
        APP_ENV="test", DATABASE_URL=f"sqlite:///{tmp / 'empty.db'}",
        QC_DEPARTMENT_MANAGED="false", SHIPPING_MAIL_IMAP_ENABLED="false",
        SHIPPING_SCHEDULE_IMPORT_ENABLED="false", ASSISTANT_STORAGE_DIR=str(tmp / "assistant"),
        COLLABORATION_STORAGE_DIR=str(tmp / "collaboration"), THREE_D_ASSET_DIR=str(tmp / "assets"),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_ADDOPTS="", TEMP=str(tmp), TMP=str(tmp),
    )
    tempfile.tempdir = str(tmp)
    sys.dont_write_bytecode = True

    def guard(event, args):
        if event == "sqlite3.connect" and str(args[0]) != ":memory:":
            if not Path(args[0]).resolve().is_relative_to(tmp):
                raise RuntimeError("Quote tests require a temporary database")
        if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
            raise RuntimeError("External connections are disabled in quote tests")
        if event == "open" and isinstance(args[0], (str, bytes)):
            if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC):
                name = os.fsdecode(args[0])
                if name != os.devnull and not Path(name).resolve().is_relative_to(tmp):
                    raise RuntimeError(f"Quote test write outside temporary storage: {name}")

    sys.addaudithook(guard)


def run_pytest(tmp, group):
    os.chdir(BACKEND)
    sys.path[:0] = [str(BACKEND), str(BACKEND / "tests")]
    isolate(tmp)
    import pytest
    import test_auth_api
    import test_internal_quote_api

    test_internal_quote_api.TEST_TMP_DIR = tmp / "quotes"
    test_auth_api.TEST_TMP_DIR = tmp / "users"
    paths = [f"tests/test_internal_quote_{name}.py" for name in SUITES[group]]
    result = pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short",
                          "--basetemp", str(tmp / "pytest"), "--log-file", str(tmp / "pytest.log"), *paths])
    raise SystemExit(result)


def backend(group):
    # The API fixtures reload app.db many times. Let all connection pools exit
    # before the parent removes the directory, including on Windows and failures.
    with tempfile.TemporaryDirectory(prefix="internal-quote-") as work:
        process = get_context("spawn").Process(target=run_pytest, args=(Path(work).resolve(), group))
        process.start()
        process.join()
        return process.exitcode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["all", "frontend", *SUITES], default="all")
    suite = parser.parse_args().suite
    if suite in ("frontend", "all"):
        result = frontend()
        if result or suite == "frontend":
            return result
    for group in SUITES if suite == "all" else [suite]:
        result = backend(group)
        if result:
            return result
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
