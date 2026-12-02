from __future__ import annotations

import json
import hashlib
import logging
import os
import secrets
import shutil
import tempfile
import threading
import time
import uuid
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from scripts.analysis_contract import (
    AnalysisErrorCode,
    validate_analysis_response,
)
from scripts.vcf_annotation_analyzer import analyze_vcf

from api.upload_validation import UploadValidationError, prepare_upload


class JobCancelled(Exception):
    pass


class JobAdmissionRejected(Exception):
    pass


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "event": getattr(record, "event", record.getMessage()),
        }
        for field_name in ("job_id", "error_code"):
            field_value = getattr(record, field_name, None)
            if field_value is not None:
                payload[field_name] = field_value
        return json.dumps(payload, separators=(",", ":"), sort_keys=True)


logger = logging.getLogger("genomeai.jobs")
if not logger.handlers:
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(JsonLogFormatter())
    logger.addHandler(stream_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


@dataclass
class AnalysisJob:
    job_id: str
    access_token_hash: str
    reference_build: str
    filename: str
    directory: Path
    upload_path: Path
    annotation_dataset: str
    state: str = "queued"
    stage: str = "validating"
    processed_variants: int = 0
    error_code: AnalysisErrorCode | None = None
    result: dict[str, Any] | None = None
    expires_at: float | None = None
    cancellation: threading.Event = field(default_factory=threading.Event)
    future: Future[None] | None = None


Analyzer = Callable[..., dict[str, Any]]


class JobManager:
    def __init__(
        self,
        *,
        analyzer: Analyzer = analyze_vcf,
        ttl_seconds: float | None = None,
        worker_count: int | None = None,
        max_active_jobs: int = 4,
        submissions_per_minute: int = 5,
        temp_root: str | Path | None = None,
    ) -> None:
        ttl_seconds = (
            float(os.environ.get("GENOMEAI_JOB_TTL_SECONDS", "3600"))
            if ttl_seconds is None
            else ttl_seconds
        )
        worker_count = (
            int(os.environ.get("GENOMEAI_JOB_WORKERS", "2"))
            if worker_count is None
            else worker_count
        )
        if ttl_seconds <= 0:
            raise ValueError("Job TTL must be positive.")
        if worker_count < 1:
            raise ValueError("At least one job worker is required.")
        if max_active_jobs < 1:
            raise ValueError("At least one active job slot is required.")
        if submissions_per_minute < 1:
            raise ValueError("The per-minute submission limit must be positive.")
        self.analyzer = analyzer
        self.ttl_seconds = ttl_seconds
        self.max_active_jobs = max_active_jobs
        self.submissions_per_minute = submissions_per_minute
        configured_temp_root = temp_root or os.environ.get("GENOMEAI_JOB_TEMP_DIR")
        self.temp_root = (
            Path(configured_temp_root)
            if configured_temp_root
            else Path(tempfile.gettempdir())
        )
        self.temp_root.mkdir(parents=True, exist_ok=True)
        self.executor = ThreadPoolExecutor(
            max_workers=worker_count,
            thread_name_prefix="genomeai-analysis",
        )
        self._jobs: dict[str, AnalysisJob] = {}
        self._submission_reservations: set[str] = set()
        self._submission_times: deque[float] = deque()
        self._lock = threading.RLock()
        self._closed = False
        self._stop_reaper = threading.Event()
        self._reaper = threading.Thread(
            target=self._cleanup_loop,
            name="genomeai-job-ttl-cleaner",
            daemon=True,
        )
        self._reaper.start()

    def _cleanup_loop(self) -> None:
        interval = min(30.0, max(0.1, self.ttl_seconds / 10))
        while not self._stop_reaper.wait(interval):
            self.cleanup_expired()

    def create_directory(self) -> Path:
        return Path(tempfile.mkdtemp(prefix="genomeai-job-", dir=self.temp_root))

    def discard_directory(self, directory: Path, *, job_id: str | None = None) -> None:
        try:
            shutil.rmtree(directory)
        except FileNotFoundError:
            return
        except OSError:
            logger.error(
                "temp_cleanup_failed",
                extra={"event": "temp_cleanup_failed", "job_id": job_id},
            )

    def reserve_submission(self) -> str | None:
        now = time.monotonic()
        with self._lock:
            while self._submission_times and self._submission_times[0] <= now - 60:
                self._submission_times.popleft()
            active_jobs = sum(
                job.state in {"queued", "running"} for job in self._jobs.values()
            )
            if (
                len(self._submission_times) >= self.submissions_per_minute
                or active_jobs + len(self._submission_reservations) >= self.max_active_jobs
                or self._closed
            ):
                return None
            reservation = uuid.uuid4().hex
            self._submission_reservations.add(reservation)
            self._submission_times.append(now)
            return reservation

    def release_submission(self, reservation: str) -> None:
        with self._lock:
            self._submission_reservations.discard(reservation)

    def submit(
        self,
        *,
        reservation: str,
        directory: Path,
        upload_path: Path,
        filename: str,
        reference_build: str,
        annotation_dataset: str = "configured_annotations",
    ) -> tuple[AnalysisJob, str]:
        job_id = str(uuid.uuid4())
        access_token = secrets.token_urlsafe(32)
        job = AnalysisJob(
            job_id=job_id,
            access_token_hash=hashlib.sha256(access_token.encode("utf-8")).hexdigest(),
            reference_build=reference_build,
            filename=filename,
            directory=directory,
            upload_path=upload_path,
            annotation_dataset=annotation_dataset,
        )
        with self._lock:
            if reservation not in self._submission_reservations:
                self.discard_directory(directory, job_id=job_id)
                raise JobAdmissionRejected()
            self._submission_reservations.remove(reservation)
            if self._closed:
                self.discard_directory(directory, job_id=job_id)
                raise RuntimeError("The job manager is shutting down.")
            self._jobs[job_id] = job
            try:
                job.future = self.executor.submit(self._run_job, job_id, directory)
            except RuntimeError:
                self._jobs.pop(job_id, None)
                self.discard_directory(directory, job_id=job_id)
                raise
        logger.info("job_submitted", extra={"event": "job_submitted", "job_id": job_id})
        return job, access_token

    def _paths_for_build(
        self,
        build: str,
        annotation_dataset: str = "configured_annotations",
    ) -> tuple[Path, Path | None]:
        root = Path(__file__).resolve().parents[1]
        if annotation_dataset == "synthetic_sample":
            annotation_path = Path(
                os.environ.get(
                    "SAMPLE_ANNOTATION_DB",
                    root / "Data" / "synthetic-sample" / "annotations.parquet",
                )
            )
            reference_path = Path(
                os.environ.get(
                    "SAMPLE_REFERENCE_FASTA",
                    root / "Data" / "synthetic-sample" / "reference.fa",
                )
            )
            return annotation_path, reference_path
        annotation_path = Path(
            os.environ.get(
                f"ANNOTATION_DB_{build}",
                root / "data" / "annotations" / build / "annotations.parquet",
            )
        )
        reference_path = os.environ.get(f"{build}_REFERENCE_FASTA")
        if not reference_path:
            reference_path = os.environ.get(f"{build.upper()}_REFERENCE_FASTA")
        return annotation_path, Path(reference_path) if reference_path else None

    def _report_progress(self, job_id: str, stage: str, processed: int) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.cancellation.is_set():
                raise JobCancelled()
            job.state = "running"
            job.stage = stage
            job.processed_variants = max(job.processed_variants, processed)

    def _check_cancelled(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.cancellation.is_set():
                raise JobCancelled()

    def _finish(
        self,
        job_id: str,
        *,
        result: dict[str, Any],
        state: str,
        stage: str,
        error_code: AnalysisErrorCode | None,
        processed_variants: int | None = None,
    ) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.cancellation.is_set():
                return
            job.result = result
            job.state = state
            job.stage = stage
            job.error_code = error_code
            if processed_variants is not None:
                job.processed_variants = max(job.processed_variants, processed_variants)
            job.expires_at = time.time() + self.ttl_seconds

    def _run_job(self, job_id: str, directory: Path) -> None:
        try:
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None or job.cancellation.is_set():
                    return
                job.state = "running"
                job.stage = "validating"

            prepared_path = prepare_upload(
                job.upload_path,
                job.filename,
                job.directory,
                lambda stage, processed: self._report_progress(job_id, stage, processed),
                cancellation_check=lambda: self._check_cancelled(job_id),
            )
            if job.cancellation.is_set():
                raise JobCancelled()
            annotation_path, reference_path = self._paths_for_build(
                job.reference_build,
                job.annotation_dataset,
            )
            analyzer_options = {
                "progress_callback": lambda stage, processed: self._report_progress(
                    job_id,
                    stage,
                    processed,
                ),
                "cancellation_check": lambda: self._check_cancelled(job_id),
            }
            if job.annotation_dataset == "synthetic_sample":
                analyzer_options["synthetic_sample"] = True
            response = self.analyzer(
                prepared_path,
                job.reference_build,
                annotation_path,
                reference_path,
                **analyzer_options,
            )
            validated = validate_analysis_response(response)
            if "error_code" in validated:
                error_code = validated["error_code"]
                self._finish(
                    job_id,
                    result=validated,
                    state="failed",
                    stage="failed",
                    error_code=error_code,
                )
                logger.info(
                    "job_failed",
                    extra={
                        "event": "job_failed",
                        "job_id": job_id,
                        "error_code": error_code,
                    },
                )
            else:
                self._finish(
                    job_id,
                    result=validated,
                    state="completed",
                    stage="completed",
                    error_code=None,
                    processed_variants=validated["total_variants_analyzed"],
                )
                logger.info("job_completed", extra={"event": "job_completed", "job_id": job_id})
        except UploadValidationError as error:
            result = validate_analysis_response(
                {"error_code": error.code, "message": str(error)}
            )
            self._finish(
                job_id,
                result=result,
                state="failed",
                stage="failed",
                error_code=error.code,
            )
            logger.info(
                "job_failed",
                extra={
                    "event": "job_failed",
                    "job_id": job_id,
                    "error_code": error.code,
                },
            )
        except JobCancelled:
            return
        except Exception:
            result = validate_analysis_response(
                {
                    "error_code": "PYTHON_FAILED",
                    "message": "The annotation analysis could not be completed.",
                }
            )
            self._finish(
                job_id,
                result=result,
                state="failed",
                stage="failed",
                error_code="PYTHON_FAILED",
            )
            logger.error(
                "job_failed",
                extra={
                    "event": "job_failed",
                    "job_id": job_id,
                    "error_code": "PYTHON_FAILED",
                },
            )
        finally:
            self.discard_directory(directory, job_id=job_id)

    def authorize(self, job_id: str, access_token: str | None) -> bool:
        self.cleanup_expired()
        if access_token is None:
            return False
        supplied_hash = hashlib.sha256(access_token.encode("utf-8")).hexdigest()
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            return secrets.compare_digest(job.access_token_hash, supplied_hash)

    def status(self, job_id: str) -> dict[str, Any] | None:
        self.cleanup_expired()
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return {
                "job_id": job.job_id,
                "state": job.state,
                "stage": job.stage,
                "processed_variants": job.processed_variants,
                "error_code": job.error_code,
            }

    def result(self, job_id: str) -> tuple[str, dict[str, Any] | None] | None:
        self.cleanup_expired()
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return job.state, job.result

    def cleanup_expired(self, *, now: float | None = None) -> int:
        current_time = time.time() if now is None else now
        with self._lock:
            expired = [
                job_id
                for job_id, job in self._jobs.items()
                if job.expires_at is not None and job.expires_at <= current_time
            ]
            for job_id in expired:
                self._jobs.pop(job_id, None)
                logger.info("job_expired", extra={"event": "job_expired", "job_id": job_id})
        return len(expired)

    def delete(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.pop(job_id, None)
            if job is None:
                return
            job.cancellation.set()
            future = job.future
        if future is None or future.cancel():
            self.discard_directory(job.directory, job_id=job_id)

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            jobs = list(self._jobs.values())
        self._stop_reaper.set()
        self._reaper.join(timeout=1)
        for job in jobs:
            job.cancellation.set()
        self.executor.shutdown(wait=True, cancel_futures=True)
        for job in jobs:
            self.discard_directory(job.directory, job_id=job.job_id)
