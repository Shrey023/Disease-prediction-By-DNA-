from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts.annotation_store import GENE_PANEL_PATH


@pytest.mark.skipif(
    os.name == "nt",
    reason="Windows filesystems are commonly case-insensitive; Ubuntu CI checks exact case.",
)
def test_static_gene_panel_and_docker_copy_preserve_exact_case() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    expected_panel = repository_root / "Data" / "gene_panel.txt"
    lowercase_panel = repository_root / "data" / "gene_panel.txt"
    dockerfile = (repository_root / "api" / "Dockerfile").read_text(encoding="utf-8")

    assert GENE_PANEL_PATH == expected_panel
    assert expected_panel.is_file()
    assert not lowercase_panel.exists()
    assert "COPY Data/gene_panel.txt ./Data/gene_panel.txt" in dockerfile
