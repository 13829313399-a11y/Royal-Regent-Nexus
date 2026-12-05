from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.services import carton_file_jobs, carton_procurement


def test_large_batch_numbers_do_not_drop_the_unique_part(monkeypatch):
    # Every UUID has the same six-character prefix and the clock is unchanged.
    values = iter(UUID(int=i) for i in range(5000))
    monkeypatch.setattr(carton_procurement, "uuid4", lambda: next(values))
    numbers = [carton_procurement._new_number("EX") for _ in range(5000)]
    assert len(set(numbers)) == 5000
    assert all(value.startswith("EX-") and len(value) <= 64 for value in numbers)


def test_parse_and_combined_export_can_overlap_but_two_imports_are_bounded(monkeypatch):
    parsing, release = Event(), Event()

    def compute(folder, operation, args):
        if operation == "parse":
            parsing.set()
            assert release.wait(8)
        return operation

    monkeypatch.setattr(carton_file_jobs, "_compute", compute)
    with ThreadPoolExecutor(max_workers=2) as pool:
        ongoing = pool.submit(carton_file_jobs.run_file_job, "parse")
        try:
            assert parsing.wait(4)
            assert pool.submit(carton_file_jobs.run_file_job, "combined_export").result(4) == "combined_export"
            with pytest.raises(HTTPException) as blocked:
                carton_file_jobs.run_file_job("order_import_read")
            assert blocked.value.status_code == 429
        finally:
            release.set()
        assert ongoing.result(4) == "parse"
