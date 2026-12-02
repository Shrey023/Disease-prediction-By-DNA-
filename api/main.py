from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.jobs import JobAdmissionRejected, JobManager
from api.upload_validation import (
    MAX_UPLOAD_BYTES,
    UploadValidationError,
    store_upload,
    validate_filename,
)
from scripts.analysis_contract import (
    AnalysisErrorCode,
    validate_analysis_response,
    validate_job_response,
)


REQUEST_BODY_LIMIT = MAX_UPLOAD_BYTES + 1024 * 1024


def _status_for_error(error_code: AnalysisErrorCode) -> int:
    if error_code == "FILE_TOO_LARGE":
        return 413
    if error_code == "RATE_LIMITED":
        return 429
    if error_code == "UNSUPPORTED_TYPE":
        return 415
    if error_code == "REFERENCE_ALLELE_MISMATCH":
        return 422
    if error_code in {"ANNOTATION_DATABASE_UNAVAILABLE", "REFERENCE_DATA_MISSING"}:
        return 503
    if error_code == "PYTHON_FAILED":
        return 500
    return 400


def _analysis_error(code: AnalysisErrorCode, message: str, status_code: int | None = None) -> JSONResponse:
    result = validate_analysis_response({"error_code": code, "message": message})
    return JSONResponse(
        result,
        status_code=_status_for_error(code) if status_code is None else status_code,
        headers={"Cache-Control": "no-store"},
    )


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, job_manager: JobManager) -> None:
        self.app = app
        self.job_manager = job_manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") != "/jobs" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        reservation = self.job_manager.reserve_submission()
        if reservation is None:
            body = json.dumps(
                validate_analysis_response(
                    {
                        "error_code": "RATE_LIMITED",
                        "message": "The service has reached its upload rate or active-job limit. Wait before retrying.",
                    }
                )
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"cache-control", b"no-store"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        scope.setdefault("state", {})["job_submission_reservation"] = reservation
        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        try:
            if content_length:
                try:
                    exceeds_limit = int(content_length) > REQUEST_BODY_LIMIT
                except ValueError:
                    exceeds_limit = False
                if exceeds_limit:
                    await self._send_too_large(send)
                    return

            received_bytes = 0

            async def limited_receive() -> Message:
                nonlocal received_bytes
                message = await receive()
                if message["type"] == "http.request":
                    received_bytes += len(message.get("body", b""))
                    if received_bytes > REQUEST_BODY_LIMIT:
                        raise UploadValidationError(
                            "FILE_TOO_LARGE",
                            "The uploaded request exceeds the server limit.",
                        )
                return message

            try:
                await self.app(scope, limited_receive, send)
            except UploadValidationError as error:
                if error.code == "FILE_TOO_LARGE":
                    await self._send_too_large(send)
                    return
                raise
        finally:
            self.job_manager.release_submission(reservation)

    async def _send_too_large(self, send: Send) -> None:
        body = json.dumps(
            validate_analysis_response(
                {
                    "error_code": "FILE_TOO_LARGE",
                    "message": "The uploaded file exceeds the 50 MiB limit.",
                }
            )
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def create_app(job_manager: JobManager | None = None) -> FastAPI:
    manager = job_manager or JobManager()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        manager.shutdown()

    application = FastAPI(
        title="GenomeAI local analysis API",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.job_manager = manager
    application.add_middleware(RequestBodyLimitMiddleware, job_manager=manager)

    def get_manager() -> JobManager:
        return application.state.job_manager

    @application.exception_handler(RequestValidationError)
    async def request_validation_error_handler(request, error) -> JSONResponse:
        del request, error
        return _analysis_error("INVALID_REQUEST", "The request could not be read.")

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(request, error) -> JSONResponse:
        del request, error
        return _analysis_error("INVALID_REQUEST", "The request could not be completed.")

    @application.get("/health")
    async def health() -> dict[str, str]:
        return validate_job_response({"status": "ok"}, "health")

    @application.get("/evaluation")
    async def get_evaluation_report() -> JSONResponse:
        model_directory = Path(
            os.environ.get(
                "ML_MODEL_GRCh38",
                Path(__file__).resolve().parents[1] / "data" / "models" / "GRCh38",
            )
        )
        report_path = model_directory / "evaluation.json"
        if not report_path.is_file():
            return JSONResponse(
                {
                    "status": "not_available",
                    "message": "No saved evaluation run was found for the GRCh38 research model.",
                },
                status_code=404,
            )
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return JSONResponse(
                {
                    "status": "invalid_report",
                    "message": "The saved evaluation report could not be read.",
                },
                status_code=500,
            )
        if not isinstance(report, dict) or not isinstance(report.get("model_comparison"), dict):
            return JSONResponse(
                {
                    "status": "invalid_report",
                    "message": "The saved evaluation report has an unsupported structure.",
                },
                status_code=500,
            )
        return JSONResponse(report)

    @application.post("/jobs", status_code=202)
    async def create_job(
        request: Request,
        file: UploadFile | None = File(default=None),
        reference_build: str | None = Form(default=None),
        annotation_dataset: str = Form(default="configured_annotations"),
        jobs: JobManager = Depends(get_manager),
    ) -> JSONResponse:
        if file is None:
            return _analysis_error("MISSING_FILE", "Choose a VCF file to analyze.")
        if reference_build not in {"GRCh37", "GRCh38"}:
            await file.close()
            return _analysis_error("INVALID_GENOME_BUILD", "Select GRCh37 or GRCh38.")
        if annotation_dataset not in {"configured_annotations", "synthetic_sample"}:
            await file.close()
            return _analysis_error("INVALID_REQUEST", "The requested annotation set is not supported.")
        if annotation_dataset == "synthetic_sample" and reference_build != "GRCh38":
            await file.close()
            return _analysis_error(
                "INVALID_GENOME_BUILD",
                "The synthetic sample uses the GRCh38 API selector; its coordinates are artificial.",
            )

        try:
            file_type = validate_filename(file.filename)
        except UploadValidationError as error:
            await file.close()
            return _analysis_error(error.code, str(error))
        if file.size is not None and file.size > MAX_UPLOAD_BYTES:
            await file.close()
            return _analysis_error("FILE_TOO_LARGE", "The uploaded file exceeds the 50 MiB limit.")

        reservation = request.scope.get("state", {}).get("job_submission_reservation")
        if not isinstance(reservation, str):
            await file.close()
            return _analysis_error("PYTHON_FAILED", "The upload could not be admitted.")

        try:
            directory = jobs.create_directory()
        except OSError:
            await file.close()
            jobs.release_submission(reservation)
            return _analysis_error("PYTHON_FAILED", "The upload could not be stored.")
        upload_path = directory / "upload.bin"
        submitted = False
        try:
            await store_upload(file, upload_path)
            job, access_token = jobs.submit(
                reservation=reservation,
                directory=directory,
                upload_path=upload_path,
                filename="upload.vcf.gz" if file_type == "gzip" else "upload.vcf",
                reference_build=reference_build,
                annotation_dataset=annotation_dataset,
            )
            submitted = True
        except UploadValidationError as error:
            return _analysis_error(error.code, str(error))
        except OSError:
            return _analysis_error("PYTHON_FAILED", "The upload could not be stored.")
        except RuntimeError:
            return _analysis_error("PYTHON_FAILED", "The analysis service is shutting down.")
        except JobAdmissionRejected:
            return _analysis_error("RATE_LIMITED", "The service has reached its active-job limit.")
        finally:
            try:
                await file.close()
            finally:
                if not submitted:
                    jobs.release_submission(reservation)
                    jobs.discard_directory(directory)

        response: dict[str, Any] = validate_job_response(
            {
                "job_id": job.job_id,
                "access_token": access_token,
                "state": "queued",
                "status_url": f"/jobs/{job.job_id}",
                "result_url": f"/jobs/{job.job_id}/result",
            },
            "accepted",
        )
        return JSONResponse(
            response,
            status_code=202,
            headers={"Cache-Control": "no-store"},
        )

    @application.get("/jobs/{job_id}")
    async def get_job_status(
        job_id: str,
        access_token: str | None = Header(default=None, alias="X-Job-Token"),
        jobs: JobManager = Depends(get_manager),
    ) -> JSONResponse:
        if not jobs.authorize(job_id, access_token):
            return _analysis_error("INVALID_REQUEST", "The job was not found or the access token is invalid.", 401)
        status = jobs.status(job_id)
        if status is None:
            return _analysis_error("INVALID_REQUEST", "The job was not found or has expired.")
        return JSONResponse(
            validate_job_response(status, "status"),
            headers={"Cache-Control": "no-store"},
        )

    @application.get("/jobs/{job_id}/result")
    async def get_job_result(
        job_id: str,
        access_token: str | None = Header(default=None, alias="X-Job-Token"),
        jobs: JobManager = Depends(get_manager),
    ) -> JSONResponse:
        if not jobs.authorize(job_id, access_token):
            return _analysis_error("INVALID_REQUEST", "The job was not found or the access token is invalid.", 401)
        job_result = jobs.result(job_id)
        if job_result is None:
            return _analysis_error("INVALID_REQUEST", "The job was not found or has expired.")
        state, result = job_result
        if state in {"queued", "running"} or result is None:
            return _analysis_error("INVALID_REQUEST", "The analysis result is not ready.")
        validated = validate_analysis_response(result)
        if "error_code" in validated:
            return JSONResponse(validated, status_code=_status_for_error(validated["error_code"]))
        return JSONResponse(validated, headers={"Cache-Control": "no-store"})

    @application.delete("/jobs/{job_id}", status_code=204)
    async def delete_job(
        job_id: str,
        access_token: str | None = Header(default=None, alias="X-Job-Token"),
        jobs: JobManager = Depends(get_manager),
    ) -> Response:
        if not jobs.authorize(job_id, access_token):
            return _analysis_error("INVALID_REQUEST", "The job was not found or the access token is invalid.", 401)
        jobs.delete(job_id)
        return Response(status_code=204)

    return application


app = create_app()
