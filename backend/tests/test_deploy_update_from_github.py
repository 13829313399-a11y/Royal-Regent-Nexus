from pathlib import Path
import os
import shutil
import subprocess
import sys

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "deploy" / "update-from-github.sh"
PROJECT_ROOT = SCRIPT_PATH.parents[1]


def test_deploy_script_tags_a_reachable_rollback_image() -> None:
    script = SCRIPT_PATH.read_text(encoding="utf-8")

    assert 'docker image inspect "$image_id"' in script
    assert 'docker tag "$image_id" "$rollback_tag"' in script
    assert "kind=tagged-existing-image" in script


def test_deploy_script_recovers_when_the_source_image_was_pruned() -> None:
    script = SCRIPT_PATH.read_text(encoding="utf-8")

    assert 'capture_container_metadata "$container_id" > "$metadata_path"' in script
    assert 'docker inspect "$container_id" >' not in script
    assert 'docker export "$container_id" > "$rootfs_path"' in script
    assert 'sha256sum "$rootfs_name" > "$rootfs_name.sha256"' in script
    assert 'sha256sum -c "$rootfs_name.sha256"' in script
    assert (
        'import_rootfs_rollback_image "$service_label" "$rootfs_path" "$rollback_tag"'
        in script
    )
    assert 'docker image inspect "$rollback_tag"' in script
    assert "kind=imported-rootfs-image" in script


def test_deploy_script_no_longer_tags_unchecked_container_image_ids() -> None:
    script = SCRIPT_PATH.read_text(encoding="utf-8")

    assert 'docker tag "$old_api_image"' not in script
    assert 'docker tag "$old_web_image"' not in script


def test_production_web_waits_for_a_healthy_api() -> None:
    compose = (PROJECT_ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")

    web_section = compose.split("\n  web:\n", maxsplit=1)[1].split(
        "\nvolumes:\n", maxsplit=1
    )[0]
    assert "condition: service_healthy" in web_section
    assert "condition: service_started" not in web_section


def test_web_healthcheck_covers_the_api_proxy_path() -> None:
    dockerfile = (PROJECT_ROOT / "Dockerfile.frontend").read_text(encoding="utf-8")

    assert "wget --quiet --spider http://127.0.0.1/health" in dockerfile


def run_release_shell(code, directory, **env):
    shell = shutil.which("sh")
    if not shell and os.name == "nt" and shutil.which("git"):
        bundled_shell = Path(shutil.which("git")).resolve().parents[1] / "bin" / "sh.exe"
        if bundled_shell.is_file():
            shell = str(bundled_shell)
    if not shell:
        pytest.skip("release shell unavailable")
    return subprocess.run([shell, "-s"], input=code, text=True, cwd=directory,
                          capture_output=True, env={**os.environ, **env}, timeout=15)


@pytest.mark.parametrize(("previous", "flag", "live", "events"), [
    ("enabled", "missing", "ok", []),
    ("enabled", "false", "ok", []),
    ("enabled", "true", "config-error", []),
    ("unreadable", "true", "ok", []),
    ("disabled", "false", "ok", ["switch", "disabled", "open"]),
    ("enabled", "true", "failed", ["switch", "enabled"]),
    ("enabled", "true", "ok", ["switch", "enabled", "open"]),
])
def test_cutting_release_gate(tmp_path, previous, flag, live, events):
    script = SCRIPT_PATH.read_text(encoding="utf-8")
    functions, update = script.split('\ncd "$APP_DIR"\n', 1)
    assert update.index("\ncutting_preflight\n") < update.index("\nbegin_maintenance_notice\n") < update.index("compose stop api")
    assert update.count('wait_for_healthy "$api_id" "API"\n  verify_cutting_api >') == 2
    assert update.rindex("verify_cutting_api >") < update.index("notice probe")
    assert "cutting_preflight\n  verify_cutting_api" in update.split('git merge-base')[0]
    harness = r'''
cutting_check="$PROBE"
api_id=old
python3() { "$PYTHON" "$@"; }
docker() {
    case "$*" in
        "exec -i old python -B - current") echo "$PREVIOUS";;
        "exec -i new python -B - live --expected "*) echo "$9" >> events; test "$LIVE" = ok;;
        *) return 1;;
    esac
}
compose() {
    test "$*" = "config --format json" || return 1
    if [ "$FLAG" = missing ]; then echo '{"services":{"api":{"environment":{}}}}'
    else printf '{"services":{"api":{"environment":{"CUTTING_OPS_ENABLED":"%s"}}}}' "$FLAG"; fi
    test "$LIVE" != config-error
}
touch events
cutting_preflight
echo switch >> events
api_id=new
verify_cutting_api
echo open >> events
'''
    probe = PROJECT_ROOT / "backend/scripts/check_cutting_release.py"
    result = run_release_shell(functions + harness, tmp_path, PREVIOUS=previous, FLAG=flag, LIVE=live,
                               PYTHON=Path(sys.executable).as_posix(), PROBE=probe.as_posix())
    assert (tmp_path / "events").read_text().splitlines() == events, result.stderr
    assert (result.returncode == 0) == ("open" in events)


@pytest.mark.parametrize(("notice", "outcome"), [
    ("1", "match"), ("1", "mismatch"), ("1", "http-error"), ("1", "signal"),
    ("0", "match"), ("0", "mismatch"), ("0", "http-error"), ("0", "superseded"),
])
def test_served_iam_failure_recloses_or_restores_web_only(tmp_path, notice, outcome):
    script = SCRIPT_PATH.read_text(encoding="utf-8")
    functions = script.split('\ncd "$APP_DIR"\n', 1)[0]
    final_check = script.split("docker image prune -f >/dev/null\n", 1)[1].split('echo "Deployment completed', 1)[0]
    # Run the actual release finalization and cleanup. Stub Docker, the
    # HTTP client and the on-disk notice (its lock/state has separate tests).
    harness = r'''
mkdir receipts
backup_dir=receipts
printf 'new\n' > receipts/iam-web-candidate.txt
printf 'previous\n' > receipts/iam-web-before.txt
web_id=current
prior_project=production
[ "$MAINTENANCE_NOTICE_ENABLED" = 0 ] || { notice_id=ours; notice_entered=1; touch active; }
notice() {
    printf '%s\n' "$1" >> notices
    case "$1" in probe|complete) rm -f active;; fail) touch active;; esac
}
compose() {
    case "$*" in
        "ps -a -q web") if [ "$RESULT" = superseded ]; then echo another; else echo current; fi;;
        "ps -q web") echo restored;;
        *) return 42;;
    esac
}
docker() { printf '%s\n' "$*" >> docker-events; touch restored; }
wait_for_healthy() { [ "$1" = restored ]; }
python3() {
    if [ -f restored ]; then echo previous; return; fi
    case "$RESULT" in
        match) echo new;;
        http-error) echo unavailable >&2; return 1;;
        signal) kill -TERM "$$";;
        *) echo wrong;;
    esac
}
'''
    result = run_release_shell(functions + harness + final_check, tmp_path,
                               MAINTENANCE_NOTICE_ENABLED=notice, RESULT=outcome)
    assert (result.returncode == 0) == (outcome == "match"), result.stderr
    if notice == "1":
        assert (tmp_path / "notices").read_text().splitlines() == ["probe", "complete" if outcome == "match" else "fail"]
        assert (tmp_path / "active").exists() == (outcome != "match")
        assert not (tmp_path / "docker-events").exists()
    else:
        assert not (tmp_path / "notices").exists()
        if outcome in {"mismatch", "http-error"}:
            events = (tmp_path / "docker-events").read_text().splitlines()
            assert len(events) == 1 and events[0].endswith("up -d --no-deps --no-build --pull never web")
            assert (tmp_path / "receipts/iam-web-restored.txt").read_text().strip() == "previous"
        else:
            assert not (tmp_path / "docker-events").exists()
    if outcome == "http-error":
        assert "unavailable" in (tmp_path / "receipts/iam-web-served.txt.stderr").read_text()


@pytest.mark.parametrize(("config_files", "success"), [("compose.yml", True), ("compose.yml,private.yml", False)])
def test_no_notice_fallback_requires_original_compose_stack(tmp_path, config_files, success):
    script = SCRIPT_PATH.read_text(encoding="utf-8")
    functions = script.split('\ncd "$APP_DIR"\n', 1)[0]
    check = script.split('|| fail "Production HEAD cannot be fast-forwarded to $UPSTREAM"\n', 1)[1].split('\ntimestamp=', 1)[0]
    harness = r'''
APP_DIR="$PWD"
COMPOSE_FILE=compose.yml
touch "$COMPOSE_FILE"
web_id=original
docker() {
    case "$*" in *working_dir*) echo "$PWD";; *) echo "$PWD/$STACK";; esac
}
'''
    result = run_release_shell(functions + harness + check, tmp_path, MAINTENANCE_NOTICE_ENABLED="0", STACK=config_files)
    assert (result.returncode == 0) == success, result.stderr
