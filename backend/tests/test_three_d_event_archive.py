"""Old 3D retained evidence is a reversible representation, never a resample."""

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

# isort: split
from app.services import three_d_event_archive as cold
from app.services import three_d_telemetry_storage as history


def row(i):
    stamp = (datetime(2026, 11, 18, 7, tzinfo=UTC) + timedelta(seconds=i)).isoformat(
        timespec="milliseconds"
    )
    original = json.dumps(
        {"connected": True, "device_job_key": "中文 file 01", "sequence": i}
    )
    return cold.Event(
        str(UUID(int=i)),
        "huakang-a",
        "worker-a",
        "printer-a",
        12,
        "sess",
        i,
        stamp,
        stamp,
        "RUNNING",
        15,
        46,
        "文件 01.3mf",
        '{"nozzle":220.0, "bed":70.0}',
        "0",
        "",
        3,
        history.compact_payload(original),
    )


def test_roundtrip_all_fields_sparse_sequences_and_retry_digest():
    rows = [row(i) for i in range(1, 2049, 2)]
    block = cold.encode(rows)
    assert block.seqs == list(range(1, 2049, 2))
    assert cold.decode(block) == rows
    original = json.dumps(
        {"connected": True, "device_job_key": "中文 file 01", "sequence": 1}
    )
    assert history.body_matches(cold.decode(block)[0], original)
    assert not history.body_matches(cold.decode(block)[0], original + " ")


@pytest.mark.parametrize(
    "invalid",
    [
        {"error_code": "11"},
        {"error_text": "异常"},
        {"state": "FAILED"},
        {"payload_version": 1},
        {"payload_version": 2},
        {"factory_id": "other"},
        {"observed_at": ""},
        {"id": "noncanonical"},
        {"temperatures_json": '{"bed":131, "nozzle":123}'},
        {"temperatures_json": '{"bed":88, "nozzle":321}'},
        {"temperatures_json": "{}"},
        {"raw_payload_json": "{}"},
        {"raw_payload_json": history.compact_payload('{"connected":false}')},
        {
            "raw_payload_json": history.compact_payload(
                '{"connected":true,"state":"ERROR","nozzle_target":260}'
            )
        },
    ],
)
def test_do_not_archive_alarms_or_ambiguous_evidence(invalid):
    with pytest.raises(ValueError):
        cold.encode([row(1)._replace(**invalid)])


@pytest.mark.parametrize(
    "change",
    [
        {"id": row(1).id},
        {"sequence": 1},
        {"printer_id": "p2"},
        {"machine_no": 13},
        {"connection_session_id": "another"},
        {"connector_instance_id": "agent-b"},
        {"state": "FINISH"},
        {"observed_at": row(3601).observed_at},
    ],
)
def test_do_not_mix_unrelated_rows(change):
    with pytest.raises(ValueError):
        cold.encode([row(1), row(2)._replace(**change)])


def test_tampering_is_detected():
    block = cold.encode([row(0), row(2)])
    for override in (
        {"ids": list(reversed(block.ids))},
        {"received": ["", ""]},
        {"checksum": b"x" * 32},
        {"plain_size": cold.LIMIT + 1},
        {"seqs": [0, 1]},
        {"hour_at": "2026-10-01T00"},
        {"machine_no": 13},
    ):
        with pytest.raises(ValueError):
            cold.decode(block._replace(**override))
