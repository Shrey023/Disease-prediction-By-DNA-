from __future__ import annotations

import codecs
import gzip
from pathlib import Path
from typing import Callable

from fastapi import UploadFile

from scripts.analysis_contract import AnalysisErrorCode


MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_DECOMPRESSED_UPLOAD_BYTES = 250 * 1024 * 1024
MAX_VCF_LINE_BYTES = 1024 * 1024
MAX_GZIP_EXPANSION_RATIO = 100
GZIP_RATIO_CHECK_BYTES = 1024 * 1024
UPLOAD_CHUNK_BYTES = 64 * 1024


class UploadValidationError(ValueError):
    def __init__(self, code: AnalysisErrorCode, message: str):
        self.code = code
        super().__init__(message)


def validate_filename(filename: str | None) -> str:
    if not filename:
        raise UploadValidationError("UNSUPPORTED_TYPE", "Only .vcf and .vcf.gz files are supported.")
    normalized = filename.lower()
    if normalized.endswith(".vcf.gz"):
        return "gzip"
    if normalized.endswith(".vcf"):
        return "vcf"
    raise UploadValidationError("UNSUPPORTED_TYPE", "Only .vcf and .vcf.gz files are supported.")


async def store_upload(
    upload: UploadFile,
    destination: Path,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> int:
    byte_count = 0
    try:
        with destination.open("xb") as target:
            while chunk := await upload.read(UPLOAD_CHUNK_BYTES):
                byte_count += len(chunk)
                if byte_count > max_bytes:
                    raise UploadValidationError(
                        "FILE_TOO_LARGE",
                        "The uploaded file exceeds the 50 MiB limit.",
                    )
                target.write(chunk)
    except UploadValidationError:
        destination.unlink(missing_ok=True)
        raise
    except OSError as error:
        destination.unlink(missing_ok=True)
        raise UploadValidationError("PYTHON_FAILED", "The uploaded file could not be stored.") from error

    if byte_count == 0:
        destination.unlink(missing_ok=True)
        raise UploadValidationError("EMPTY_FILE", "The uploaded file is empty.")
    return byte_count


class _VcfStreamValidator:
    def __init__(self) -> None:
        self.decoder = codecs.getincrementaldecoder("utf-8")("strict")
        self.has_non_whitespace = False
        self.line_bytes = 0

    def feed(self, chunk: bytes) -> None:
        try:
            decoded = self.decoder.decode(chunk)
        except UnicodeDecodeError as error:
            raise UploadValidationError(
                "MALFORMED_VCF",
                "The VCF must contain valid UTF-8 text.",
            ) from error
        self.has_non_whitespace = self.has_non_whitespace or bool(decoded.strip())
        start = 0
        while True:
            newline = chunk.find(b"\n", start)
            end = len(chunk) if newline == -1 else newline
            self.line_bytes += end - start
            if self.line_bytes > MAX_VCF_LINE_BYTES:
                raise UploadValidationError(
                    "MALFORMED_VCF",
                    "A VCF line exceeds the 1 MiB line-length limit.",
                )
            if newline == -1:
                break
            self.line_bytes = 0
            start = newline + 1

    def finish(self) -> None:
        try:
            self.decoder.decode(b"", final=True)
        except UnicodeDecodeError as error:
            raise UploadValidationError(
                "MALFORMED_VCF",
                "The VCF must contain valid UTF-8 text.",
            ) from error
        if not self.has_non_whitespace:
            raise UploadValidationError("EMPTY_FILE", "The uploaded file is empty.")


def _validate_utf8_and_nonempty(
    path: Path,
    cancellation_check: Callable[[], None] | None = None,
) -> None:
    validator = _VcfStreamValidator()
    try:
        with path.open("rb") as source:
            while chunk := source.read(UPLOAD_CHUNK_BYTES):
                if cancellation_check is not None:
                    cancellation_check()
                validator.feed(chunk)
        validator.finish()
    except UploadValidationError:
        raise
    except OSError as error:
        raise UploadValidationError("PYTHON_FAILED", "The uploaded file could not be read.") from error


def prepare_upload(
    source_path: Path,
    filename: str,
    job_directory: Path,
    progress: Callable[[str, int], None],
    *,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_UPLOAD_BYTES,
    cancellation_check: Callable[[], None] | None = None,
) -> Path:
    file_type = validate_filename(filename)
    progress("validating", 0)
    if source_path.stat().st_size == 0:
        raise UploadValidationError("EMPTY_FILE", "The uploaded file is empty.")

    if file_type == "vcf":
        _validate_utf8_and_nonempty(source_path, cancellation_check)
        return source_path

    with source_path.open("rb") as source:
        if source.read(2) != b"\x1f\x8b":
            raise UploadValidationError(
                "MALFORMED_VCF",
                "The .vcf.gz upload does not have a valid gzip signature.",
            )

    expanded_path = job_directory / "input.vcf"
    expanded_size = 0
    compressed_size = source_path.stat().st_size
    validator = _VcfStreamValidator()
    try:
        with gzip.open(source_path, "rb") as compressed, expanded_path.open("xb") as expanded:
            while chunk := compressed.read(UPLOAD_CHUNK_BYTES):
                if cancellation_check is not None:
                    cancellation_check()
                expanded_size += len(chunk)
                if expanded_size > max_decompressed_bytes:
                    raise UploadValidationError(
                        "FILE_TOO_LARGE",
                        "The decompressed VCF exceeds the 250 MiB limit.",
                    )
                if (
                    expanded_size > GZIP_RATIO_CHECK_BYTES
                    and expanded_size > compressed_size * MAX_GZIP_EXPANSION_RATIO
                ):
                    raise UploadValidationError(
                        "FILE_TOO_LARGE",
                        "The .vcf.gz expansion ratio exceeds the 100:1 safety limit.",
                    )
                validator.feed(chunk)
                expanded.write(chunk)
        validator.finish()
    except UploadValidationError:
        expanded_path.unlink(missing_ok=True)
        raise
    except (gzip.BadGzipFile, EOFError, OSError) as error:
        expanded_path.unlink(missing_ok=True)
        raise UploadValidationError("MALFORMED_VCF", "The .vcf.gz upload is malformed.") from error

    return expanded_path
