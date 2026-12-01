from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Callable


class VEPConfigurationError(RuntimeError):
    pass


def annotate_vcf(
    input_vcf: str | Path,
    output_vcf: str | Path,
    build: str,
    *,
    cancellation_check: Callable[[], None] | None = None,
) -> Path:
    command_json = os.environ.get("VEP_COMMAND_JSON", "").strip()
    if not command_json:
        raise VEPConfigurationError("Local VEP is not configured.")
    try:
        command = json.loads(command_json)
    except json.JSONDecodeError as error:
        raise VEPConfigurationError("VEP_COMMAND_JSON must be a JSON array of executable arguments.") from error
    if (
        not isinstance(command, list)
        or not command
        or any(not isinstance(argument, str) or not argument for argument in command)
    ):
        raise VEPConfigurationError("VEP_COMMAND_JSON must be a non-empty array of strings.")

    input_path = Path(input_vcf).resolve()
    output_path = Path(output_vcf).resolve()
    arguments = [
        *command,
        "--offline",
        "--cache",
        "--assembly",
        build,
        "--vcf",
        "--input_file",
        str(input_path),
        "--output_file",
        str(output_path),
        "--force_overwrite",
        "--symbol",
        "--canonical",
        "--protein",
    ]
    try:
        process = subprocess.Popen(
            arguments,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except OSError as error:
        raise VEPConfigurationError("The configured local VEP process could not be completed.") from error
    deadline = time.monotonic() + 240
    try:
        while True:
            if cancellation_check is not None:
                cancellation_check()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise VEPConfigurationError("The configured local VEP process timed out.")
            try:
                process.wait(timeout=min(0.25, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
    except BaseException:
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
        process.wait()
        raise
    if process.returncode != 0:
        raise VEPConfigurationError(
            f"The configured local VEP process exited with code {process.returncode}."
        )
    if not output_path.is_file():
        raise VEPConfigurationError("Local VEP completed without creating its output VCF.")
    with output_path.open("rt", encoding="utf-8", newline="") as output_file:
        metadata = []
        for line in output_file:
            if line.startswith("#CHROM"):
                break
            if line.startswith("##"):
                metadata.append(line.rstrip("\r\n"))
    if not any(
        re.search(r"ensembl-vep/116(?:[.\s\"]|$)", line, re.IGNORECASE)
        for line in metadata
    ):
        raise VEPConfigurationError(
            "The local VEP output is not marked as Ensembl VEP release 116."
        )
    return output_path
