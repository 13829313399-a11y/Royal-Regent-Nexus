"""Checks for the seven-day, factory-scoped retention job."""

import importlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_three_d_event_archive import row


@pytest.fixture
def archive(monkeypatch):
    original = sys.path.copy()
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[2] / "deploy" / "three-d-printing")
    )
    try:
        yield importlib.import_module("event_rolling")
    finally:
        sys.path[:] = original


def test_both_utc_dates_and_pinned_rows(archive):
    cutoff = datetime(2026, 11, 18, 7, 5, tzinfo=UTC)
    rows = [row(i) for i in range(1, 305)]
    rows[1] = rows[1]._replace(observed_at=archive.stamp(cutoff))
    rows[2] = rows[2]._replace(received_at=archive.stamp(cutoff))
    rows[3] = rows[3]._replace(received_at="bad+00:00")
    rows[4] = rows[4]._replace(state="ERROR")
    rows[5] = rows[5]._replace(payload_version=2)
    rows[6] = rows[6]._replace(error_code="12")
    rows[7] = rows[7]._replace(temperatures_json='{"bed":131,"nozzle":100}')
    rows[8] = rows[8]._replace(payload_version=1)
    rows[9] = rows[9]._replace(received_at="2026-11-18T15:00:10.000+08:00")
    groups = list(archive.groups(rows[::-1], {rows[0].id}, cutoff))
    assert [len(g) for g in groups] == [256, 33]
    assert [
        r for g in groups for r in archive.cold.decode(archive.cold.encode(g))
    ] == rows[10:299]


def test_do_not_mix_factories_or_sessions(archive):
    rows = [row(i) for i in range(1, 15)]
    assert not list(
        archive.groups(
            rows[:7] + [r._replace(connection_session_id="other") for r in rows[7:]],
            set(),
            archive.BASE,
        )
    )
    with pytest.raises(RuntimeError, match="scope"):
        list(
            archive.groups(
                rows + [row(22)._replace(factory_id="huakang-b")], set(), archive.BASE
            )
        )


def test_rolling_frontier_during_expansion(archive):
    from unittest.mock import Mock

    now = datetime(2026, 12, 15, 10, 30, tzinfo=UTC)
    old = archive.stamp(now - timedelta(days=20))
    new = archive.stamp(now - timedelta(days=1))
    boundary = archive.stamp(now - timedelta(days=3))
    regular = (old, boundary, None)
    pending = (new, None, new)
    c = Mock()
    rows = c.execute.return_value.fetchall
    rows.return_value = [regular] * 18 + [pending] * 8
    assert archive.eligible_end(c, now) == datetime(2026, 12, 8, 10, tzinfo=UTC)
    rows.return_value = [regular] * 25 + [("2026-12-14T18:30:00+08:00", None, new)]
    assert archive.eligible_end(c, now) == datetime(2026, 12, 8, 10, tzinfo=UTC)
    rows.return_value = [regular] * 25 + [(old, archive.stamp(archive.BASE), None)]
    assert archive.eligible_end(c, now) == archive.BASE
    for created, first in (
        ("2026-07-29 00:00:00", old),
        ("2026-12-14 10:00:00", new),
        (new, "2026-12-14 10:25:00"),
        ("bad", new),
        (boundary, new),
        (old, old),
        (new, old),
        (new, None),
        (None, new),
        (new, archive.stamp(now + timedelta(seconds=1))),
    ):
        rows.return_value = [regular] * 25 + [(created, None, first)]
        with pytest.raises(archive.Deferred, match="retention_not_ready"):
            archive.eligible_end(c, now)
    rows.return_value = [regular] * 25
    with pytest.raises(RuntimeError, match="retention fleet"):
        archive.eligible_end(c, now)


@pytest.mark.skipif(sys.platform == "win32", reason="systemd host is Linux")
def test_writes_only_in_night_window(archive):
    host = importlib.import_module("event_rolling_host")
    first = datetime(2026, 12, 16, 2, 15, tzinfo=host.LOCAL)
    assert not host.in_window(first - timedelta(seconds=1))
    assert host.in_window(first)
    assert host.in_window(first + timedelta(minutes=94))
    assert not host.in_window(first + timedelta(minutes=95))
