import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts.ml import vep


def test_annotate_vcf_kills_vep_when_job_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class RunningProcess:
        returncode = None

        def __init__(self) -> None:
            self.killed = False

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired("vep", timeout)
            self.returncode = -9
            return self.returncode

        def kill(self) -> None:
            self.killed = True

    process = RunningProcess()
    monkeypatch.setenv("VEP_COMMAND_JSON", json.dumps(["vep"]))
    monkeypatch.setattr(vep.subprocess, "Popen", Mock(return_value=process))

    class Cancelled(Exception):
        pass

    def cancel() -> None:
        raise Cancelled()

    with pytest.raises(Cancelled):
        vep.annotate_vcf(
            tmp_path / "input.vcf",
            tmp_path / "output.vcf",
            "GRCh38",
            cancellation_check=cancel,
        )

    assert process.killed
    assert process.returncode == -9
