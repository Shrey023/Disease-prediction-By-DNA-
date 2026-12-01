import pytest

from scripts.variant_normalization import ReferenceAlleleMismatch, normalize_variant


def fetch_from(sequence: str):
    def fetch(chromosome: str, start: int, end: int) -> str:
        assert chromosome in {"1", "chr1"}
        return sequence[start:end]

    return fetch


def test_trims_shared_prefix_to_minimal_representation() -> None:
    assert normalize_variant("1", 2, "AC", "AT", fetch_from("AACCG")) == (3, "C", "T")


def test_left_aligns_deletion_through_a_homopolymer_repeat() -> None:
    assert normalize_variant("1", 4, "AA", "A", fetch_from("CAAAAAG")) == (2, "AA", "A")


def test_equivalent_homopolymer_deletions_normalize_to_the_same_key() -> None:
    reference = fetch_from("CAAAAAG")

    first = normalize_variant("1", 2, "AA", "A", reference)
    second = normalize_variant("chr1", 5, "AA", "A", reference)

    assert first == second == (2, "AA", "A")


def test_rejects_reference_allele_mismatch() -> None:
    with pytest.raises(ReferenceAlleleMismatch, match="Reference allele mismatch"):
        normalize_variant("1", 2, "T", "A", fetch_from("AACCG"))
