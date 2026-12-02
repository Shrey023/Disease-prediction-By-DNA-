from __future__ import annotations

import asyncio
import gzip
import io
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest
from starlette.datastructures import UploadFile

from api.jobs import JobManager, JsonLogFormatter, logger as job_logger
from api.main import REQUEST_BODY_LIMIT, create_app
from api.upload_validation import UploadValidationError, prepare_upload, store_upload
from scripts.analysis_contract import validate_analysis_response, validate_job_response
from scripts.vcf_parser import VCFParseError, VCFReader


VALID_VCF = (
    "##fileformat=VCFv4.2\n"
    "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
    "1\t2\t.\tA\tG\t.\tPASS\t.\n"
)


def _analyzer(
    input_path,
    build,
    _annotation_path,
    _reference_path,
    *,
    progress_callback,
    cancellation_check=None,
):
    del _annotation_path, _reference_path
    with input_path.open("rt", encoding="utf-8") as source:
        variants = []
        try:
            reader = VCFReader(source, selected_build=build)
            for variant in reader:
                if cancellation_check is not None:
                    cancellation_check()
                processed = len(variants)
                progress_callback("parsing", processed)
                progress_callback("normalizing", processed)
                progress_callback("annotating", processed)
                progress_callback("scoring", processed)
                variants.append(
                    {
                        "variant_id": f"{variant.chromosome}:{variant.position}:{variant.ref}>{variant.alt}",
                        "chromosome": variant.chromosome,
                        "position": variant.position,
                        "ref": variant.ref,
                        "alt": variant.alt,
                        "filters": list(variant.filters),
                        "genotypes": [],
                        "match_status": "not_in_local_annotation_set",
                        "evidence": None,
                        "ml_assessment": None,
                    }
                )
        except VCFParseError as error:
            return {"error_code": "MALFORMED_VCF", "message": str(error)}
    progress_callback("completed", len(variants))
    return {
        "analysis_mode": "annotation_database",
        "reference_build": build,
        "annotation_dataset": {
            "kind": "configured_annotations",
            "source_name": "Configured local annotation database",
            "database_version": None,
            "sample_notice": None,
        },
        "warnings": [],
        "variants": variants,
        "total_variants_analyzed": len(variants),
        "analysis_summary": f"Processed {len(variants)} fixture variant(s).",
    }


def _job_headers(access_token: str) -> dict[str, str]:
    return {"X-Job-Token": access_token}


def _wait_for_terminal_status(
    client: TestClient,
    job_id: str,
    access_token: str,
) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(f"/jobs/{job_id}", headers=_job_headers(access_token))
        assert response.status_code == 200
        status = validate_job_response(response.json(), "status")
        if status["state"] in {"completed", "failed"}:
            return status
        time.sleep(0.01)
    raise AssertionError("The analysis job did not reach a terminal state.")


def _progress_sink(stage: str, processed: int) -> None:
    assert stage
    assert processed >= 0


def _submit(client: TestClient, content: bytes, filename: str = "sample.vcf"):
    return client.post(
        "/jobs",
        files={"file": (filename, content, "application/octet-stream")},
        data={
            "reference_build": "GRCh38",
            "annotation_dataset": "configured_annotations",
        },
    )


def test_job_contract_lifecycle_and_delete(tmp_path: Path) -> None:
    manager = JobManager(analyzer=_analyzer, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        assert validate_job_response(client.get("/health").json(), "health") == {"status": "ok"}

        response = _submit(client, VALID_VCF.encode("utf-8"))
        assert response.status_code == 202
        accepted = validate_job_response(response.json(), "accepted")
        assert len(accepted["access_token"]) == 43
        denied = client.get(f"/jobs/{accepted['job_id']}")
        assert denied.status_code == 401
        wrong_token = client.get(
            f"/jobs/{accepted['job_id']}",
            headers=_job_headers("wrong-token"),
        )
        assert wrong_token.status_code == 401
        denied_result = client.get(f"/jobs/{accepted['job_id']}/result")
        assert denied_result.status_code == 401
        status = _wait_for_terminal_status(
            client,
            accepted["job_id"],
            accepted["access_token"],
        )
        assert status["state"] == "completed"
        assert status["stage"] == "completed"
        assert status["processed_variants"] == 1

        result_response = client.get(
            f"/jobs/{accepted['job_id']}/result",
            headers=_job_headers(accepted["access_token"]),
        )
        assert result_response.status_code == 200
        result = validate_analysis_response(result_response.json())
        assert result["total_variants_analyzed"] == 1

        job_directory = manager._jobs[accepted["job_id"]].directory
        assert not job_directory.exists()
        denied_delete = client.delete(
            f"/jobs/{accepted['job_id']}",
            headers=_job_headers("wrong-token"),
        )
        assert denied_delete.status_code == 401
        missing_token_delete = client.delete(f"/jobs/{accepted['job_id']}")
        assert missing_token_delete.status_code == 401
        client.delete(
            f"/jobs/{accepted['job_id']}",
            headers=_job_headers(accepted["access_token"]),
        )
        missing = client.get(
            f"/jobs/{accepted['job_id']}",
            headers=_job_headers(accepted["access_token"]),
        )
        assert missing.status_code == 401
        assert missing.json()["error_code"] == "INVALID_REQUEST"


def test_synthetic_sample_job_returns_fake_source_banner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.build_synthetic_sample_database import build_synthetic_sample_database

    sample_dir = Path(__file__).resolve().parents[1] / "Data" / "synthetic-sample"
    database_path = tmp_path / "synthetic.parquet"
    build_synthetic_sample_database(output_path=database_path)
    monkeypatch.setenv("SAMPLE_ANNOTATION_DB", str(database_path))
    monkeypatch.setenv("SAMPLE_REFERENCE_FASTA", str(sample_dir / "reference.fa"))
    manager = JobManager(temp_root=tmp_path)
    sample_vcf = (
        Path(__file__).resolve().parents[1]
        / "public"
        / "demo"
        / "sample-synthetic.vcf"
    )
    with TestClient(create_app(manager)) as client:
        response = client.post(
            "/jobs",
            files={
                "file": (
                    "sample-synthetic.vcf",
                    sample_vcf.read_bytes(),
                    "text/vcf",
                )
            },
            data={
                "reference_build": "GRCh38",
                "annotation_dataset": "synthetic_sample",
            },
        )
        assert response.status_code == 202
        accepted = validate_job_response(response.json(), "accepted")
        status = _wait_for_terminal_status(client, accepted["job_id"], accepted["access_token"])
        assert status["state"] == "completed"
        result_response = client.get(
            f"/jobs/{accepted['job_id']}/result",
            headers=_job_headers(accepted["access_token"]),
        )
        assert result_response.status_code == 200
        result = validate_analysis_response(result_response.json())
        assert result["annotation_dataset"]["kind"] == "synthetic_sample"
        assert result["annotation_dataset"]["sample_notice"] == "SAMPLE DATA, NOT REAL ANNOTATIONS"
        assert result["variants"][0]["evidence"]["records"][0]["record_id"] == "SYNTH-0001"


def test_evaluation_endpoint_only_serves_an_existing_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_directory = tmp_path / "model"
    model_directory.mkdir()
    monkeypatch.setenv("ML_MODEL_GRCh38", str(model_directory))
    manager = JobManager(analyzer=_analyzer, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        missing = client.get("/evaluation")
        assert missing.status_code == 404
        assert missing.json()["status"] == "not_available"

        report = {
            "model_version": "fixture",
            "selected_model": "fixture",
            "model_comparison": {"fixture": {"test_metrics": {"roc_auc": 0.5}}},
        }
        (model_directory / "evaluation.json").write_text(
            json.dumps(report),
            encoding="utf-8",
        )
        response = client.get("/evaluation")
        assert response.status_code == 200
        assert response.json() == report


def test_job_ttl_cleanup_removes_completed_job(tmp_path: Path) -> None:
    manager = JobManager(analyzer=_analyzer, ttl_seconds=0.15, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        accepted = _submit(client, VALID_VCF.encode("utf-8")).json()
        status = _wait_for_terminal_status(
            client,
            accepted["job_id"],
            accepted["access_token"],
        )
        assert status["state"] == "completed"
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            with manager._lock:
                if accepted["job_id"] not in manager._jobs:
                    break
            time.sleep(0.02)
        else:
            raise AssertionError("The TTL cleanup thread did not expire the completed job.")
        response = client.get(
            f"/jobs/{accepted['job_id']}",
            headers=_job_headers(accepted["access_token"]),
        )
        assert response.status_code == 401
        assert response.json()["error_code"] == "INVALID_REQUEST"


def test_status_exposes_backend_progress_while_a_job_is_running(tmp_path: Path) -> None:
    stage_entered = threading.Event()
    release_job = threading.Event()

    def blocked_analyzer(
        input_path,
        build,
        annotation_path,
        reference_path,
        *,
        progress_callback,
        cancellation_check=None,
    ):
        progress_callback("normalizing", 1)
        stage_entered.set()
        if not release_job.wait(timeout=3):
            raise TimeoutError("Test did not release the blocked analyzer.")
        if cancellation_check is not None:
            cancellation_check()
        return _analyzer(
            input_path,
            build,
            annotation_path,
            reference_path,
            progress_callback=progress_callback,
            cancellation_check=cancellation_check,
        )

    manager = JobManager(analyzer=blocked_analyzer, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        try:
            accepted = _submit(client, VALID_VCF.encode("utf-8")).json()
            assert stage_entered.wait(timeout=2)
            status = validate_job_response(
                client.get(
                    f"/jobs/{accepted['job_id']}",
                    headers=_job_headers(accepted["access_token"]),
                ).json(),
                "status",
            )
            assert status["state"] == "running"
            assert status["stage"] == "normalizing"
            assert status["processed_variants"] == 1
        finally:
            release_job.set()
        assert _wait_for_terminal_status(
            client,
            accepted["job_id"],
            accepted["access_token"],
        )["state"] == "completed"


def test_delete_cancels_running_job_and_removes_its_upload(tmp_path: Path) -> None:
    stage_entered = threading.Event()
    release_job = threading.Event()

    def blocked_analyzer(
        input_path,
        _build,
        _annotation_path,
        _reference_path,
        *,
        progress_callback,
        cancellation_check,
    ):
        del _build, _annotation_path, _reference_path
        progress_callback("normalizing", 0)
        stage_entered.set()
        if not release_job.wait(timeout=3):
            raise TimeoutError("Test did not release the blocked analyzer.")
        cancellation_check()
        assert input_path.exists()
        raise AssertionError("A cancelled job should not continue analysis.")

    manager = JobManager(analyzer=blocked_analyzer, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        try:
            accepted = _submit(client, VALID_VCF.encode("utf-8")).json()
            assert stage_entered.wait(timeout=2)
            job_directory = manager._jobs[accepted["job_id"]].directory
            response = client.delete(
                f"/jobs/{accepted['job_id']}",
                headers=_job_headers(accepted["access_token"]),
            )
            assert response.status_code == 204
        finally:
            release_job.set()

        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and job_directory.exists():
            time.sleep(0.01)
        assert not job_directory.exists()
        assert client.get(
            f"/jobs/{accepted['job_id']}",
            headers=_job_headers(accepted["access_token"]),
        ).status_code == 401


def test_submission_rate_and_active_job_limits_are_enforced(tmp_path: Path) -> None:
    stage_entered = threading.Event()
    release_job = threading.Event()

    def blocked_analyzer(
        input_path,
        build,
        annotation_path,
        reference_path,
        *,
        progress_callback,
        cancellation_check=None,
    ):
        stage_entered.set()
        if not release_job.wait(timeout=3):
            raise TimeoutError("Test did not release the blocked analyzer.")
        return _analyzer(
            input_path,
            build,
            annotation_path,
            reference_path,
            progress_callback=progress_callback,
            cancellation_check=cancellation_check,
        )

    manager = JobManager(
        analyzer=blocked_analyzer,
        max_active_jobs=1,
        submissions_per_minute=5,
        temp_root=tmp_path,
    )
    with TestClient(create_app(manager)) as client:
        try:
            accepted = _submit(client, VALID_VCF.encode("utf-8")).json()
            assert stage_entered.wait(timeout=2)
            rate_limited = _submit(client, VALID_VCF.encode("utf-8"))
            assert rate_limited.status_code == 429
            assert rate_limited.json()["error_code"] == "RATE_LIMITED"
        finally:
            release_job.set()
        assert _wait_for_terminal_status(
            client,
            accepted["job_id"],
            accepted["access_token"],
        )["state"] == "completed"


def test_submission_rate_limit_applies_after_completed_jobs(tmp_path: Path) -> None:
    manager = JobManager(
        analyzer=_analyzer,
        max_active_jobs=4,
        submissions_per_minute=1,
        temp_root=tmp_path,
    )
    with TestClient(create_app(manager)) as client:
        accepted = _submit(client, VALID_VCF.encode("utf-8")).json()
        assert _wait_for_terminal_status(
            client,
            accepted["job_id"],
            accepted["access_token"],
        )["state"] == "completed"
        limited = _submit(client, VALID_VCF.encode("utf-8"))
        assert limited.status_code == 429
        assert limited.json()["error_code"] == "RATE_LIMITED"


def test_shutdown_removes_job_temp_directory(tmp_path: Path) -> None:
    stage_entered = threading.Event()
    release_job = threading.Event()

    def blocked_analyzer(
        input_path,
        _build,
        _annotation_path,
        _reference_path,
        *,
        progress_callback,
        cancellation_check,
    ):
        del _build, _annotation_path, _reference_path
        progress_callback("normalizing", 1)
        stage_entered.set()
        if not release_job.wait(timeout=3):
            raise TimeoutError("Test did not release the blocked analyzer.")
        cancellation_check()
        return _analyzer(
            input_path,
            "GRCh38",
            None,
            None,
            progress_callback=progress_callback,
            cancellation_check=cancellation_check,
        )

    manager = JobManager(analyzer=blocked_analyzer, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        accepted = _submit(client, VALID_VCF.encode("utf-8")).json()
        assert stage_entered.wait(timeout=2)
        directory = manager._jobs[accepted["job_id"]].directory
        shutdown = threading.Thread(target=manager.shutdown)
        shutdown.start()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            with manager._lock:
                if manager._closed:
                    break
            time.sleep(0.01)
        release_job.set()
        shutdown.join(timeout=3)
        assert not shutdown.is_alive()
        assert not directory.exists()


def test_concurrent_uploads_use_isolated_job_directories(tmp_path: Path) -> None:
    barrier = threading.Barrier(2)
    observed_directories: list[Path] = []
    observed_lock = threading.Lock()

    def concurrent_analyzer(
        input_path,
        build,
        annotation_path,
        reference_path,
        *,
        progress_callback,
        cancellation_check=None,
    ):
        with observed_lock:
            observed_directories.append(input_path.parent)
        barrier.wait(timeout=3)
        return _analyzer(
            input_path,
            build,
            annotation_path,
            reference_path,
            progress_callback=progress_callback,
            cancellation_check=cancellation_check,
        )

    manager = JobManager(
        analyzer=concurrent_analyzer,
        worker_count=2,
        temp_root=tmp_path,
    )
    content_by_position = {
        11: VALID_VCF.replace("\t2\t", "\t11\t").encode("utf-8"),
        22: VALID_VCF.replace("\t2\t", "\t22\t").encode("utf-8"),
    }
    with TestClient(create_app(manager)) as client:
        with ThreadPoolExecutor(max_workers=2) as callers:
            responses = list(
                callers.map(
                    lambda content: _submit(client, content),
                    content_by_position.values(),
                )
            )
        accepted = [validate_job_response(response.json(), "accepted") for response in responses]
        statuses = [
            _wait_for_terminal_status(client, job["job_id"], job["access_token"])
            for job in accepted
        ]
        assert all(status["state"] == "completed" for status in statuses)
        assert len(set(observed_directories)) == 2
        results = [
            client.get(
                f"/jobs/{job['job_id']}/result",
                headers=_job_headers(job["access_token"]),
            ).json()["variants"][0]["position"]
            for job in accepted
        ]
        assert sorted(results) == [11, 22]


def test_upload_error_codes_and_decompression_limit(tmp_path: Path) -> None:
    manager = JobManager(analyzer=_analyzer, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        missing = client.post("/jobs", data={"reference_build": "GRCh38"})
        assert missing.json()["error_code"] == "MISSING_FILE"

        request_too_large = client.post(
            "/jobs",
            content=b"",
            headers={"content-length": str(REQUEST_BODY_LIMIT + 1)},
        )
        assert request_too_large.status_code == 413
        assert request_too_large.json()["error_code"] == "FILE_TOO_LARGE"

        unsupported = _submit(client, b"data", "sample.txt")
        assert unsupported.status_code == 415
        assert unsupported.json()["error_code"] == "UNSUPPORTED_TYPE"

        invalid_build = client.post(
            "/jobs",
            files={"file": ("sample.vcf", VALID_VCF.encode("utf-8"))},
            data={"reference_build": "hg38"},
        )
        assert invalid_build.json()["error_code"] == "INVALID_GENOME_BUILD"

        empty = _submit(client, b"")
        assert empty.json()["error_code"] == "EMPTY_FILE"

    oversized_target = tmp_path / "oversized.vcf"
    upload = UploadFile(file=io.BytesIO(b"four"), filename="oversized.vcf")
    try:
        asyncio.run(store_upload(upload, oversized_target, max_bytes=3))
    except UploadValidationError as error:
        assert error.code == "FILE_TOO_LARGE"
    else:
        raise AssertionError("The upload limit was not enforced.")
    assert not oversized_target.exists()

    compressed_path = tmp_path / "compressed.vcf.gz"
    compressed_path.write_bytes(gzip.compress(VALID_VCF.encode("utf-8")))
    with pytest.raises(UploadValidationError) as error:
        prepare_upload(
            compressed_path,
            compressed_path.name,
            tmp_path,
            _progress_sink,
            max_decompressed_bytes=10,
        )
    assert error.value.code == "FILE_TOO_LARGE"

    ratio_path = tmp_path / "ratio.vcf.gz"
    ratio_path.write_bytes(gzip.compress(b"A" * (2 * 1024 * 1024)))
    with pytest.raises(UploadValidationError) as ratio_error:
        prepare_upload(
            ratio_path,
            ratio_path.name,
            tmp_path,
            _progress_sink,
        )
    assert ratio_error.value.code == "FILE_TOO_LARGE"

    long_line_path = tmp_path / "long-line.vcf"
    long_line_path.write_bytes(
        b"A" * (1024 * 1024 + 1)
    )
    with pytest.raises(UploadValidationError) as line_error:
        prepare_upload(
            long_line_path,
            long_line_path.name,
            tmp_path,
            _progress_sink,
        )
    assert line_error.value.code == "MALFORMED_VCF"


def test_api_does_not_enable_cross_origin_access(tmp_path: Path) -> None:
    manager = JobManager(analyzer=_analyzer, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        response = client.options(
            "/jobs",
            headers={
                "Origin": "https://untrusted.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in response.headers


def test_malformed_vcf_and_analyzer_failure_are_typed(tmp_path: Path) -> None:
    manager = JobManager(analyzer=_analyzer, temp_root=tmp_path)
    with TestClient(create_app(manager)) as client:
        malformed_vcf = _submit(client, b"not a VCF", "sample.vcf")
        malformed_vcf_id = malformed_vcf.json()["job_id"]
        malformed_vcf_status = _wait_for_terminal_status(
            client,
            malformed_vcf_id,
            malformed_vcf.json()["access_token"],
        )
        assert malformed_vcf_status["error_code"] == "MALFORMED_VCF"
        assert (
            client.get(
                f"/jobs/{malformed_vcf_id}/result",
                headers=_job_headers(malformed_vcf.json()["access_token"]),
            ).json()["error_code"]
            == "MALFORMED_VCF"
        )

        malformed = _submit(client, b"not a gzip stream", "sample.vcf.gz")
        assert malformed.status_code == 202
        job_id = malformed.json()["job_id"]
        status = _wait_for_terminal_status(client, job_id, malformed.json()["access_token"])
        assert status["state"] == "failed"
        assert status["error_code"] == "MALFORMED_VCF"
        result = client.get(
            f"/jobs/{job_id}/result",
            headers=_job_headers(malformed.json()["access_token"]),
        )
        assert result.json()["error_code"] == "MALFORMED_VCF"

    def failing_analyzer(
        input_path,
        _build,
        _annotation_path,
        _reference_path,
        *,
        progress_callback,
        cancellation_check,
    ):
        del _build, _annotation_path, _reference_path, cancellation_check
        assert input_path.is_file()
        progress_callback("parsing", 0)
        raise RuntimeError("do not expose this exception: chr17:12345")

    failing_analyzer.__name__ = "failing_analyzer"
    failed_manager = JobManager(analyzer=failing_analyzer, temp_root=tmp_path)
    log_stream = io.StringIO()
    log_handler = logging.StreamHandler(log_stream)
    log_handler.setFormatter(JsonLogFormatter())
    job_logger.addHandler(log_handler)
    try:
        with TestClient(create_app(failed_manager)) as client:
            accepted = _submit(
                client,
                VALID_VCF.encode("utf-8"),
                "patient-private-name.vcf",
            ).json()
            job_directory = failed_manager._jobs[accepted["job_id"]].directory
            status = _wait_for_terminal_status(
                client,
                accepted["job_id"],
                accepted["access_token"],
            )
            assert status["state"] == "failed"
            result = client.get(
                f"/jobs/{accepted['job_id']}/result",
                headers=_job_headers(accepted["access_token"]),
            )
            assert result.json()["error_code"] == "PYTHON_FAILED"
            assert "do not expose this exception" not in result.text
            assert not job_directory.exists()
    finally:
        job_logger.removeHandler(log_handler)

    serialized_logs = log_stream.getvalue()
    assert accepted["job_id"] in serialized_logs
    assert "patient-private-name" not in serialized_logs
    assert "chr17:12345" not in serialized_logs
    assert "do not expose this exception" not in serialized_logs
