from pathlib import Path

import pytest
from hypothesis import given, strategies as st

from scripts.vcf_parser import VCFParseError, canonical_chromosome, parse_vcf


FIXTURES = Path(__file__).parent / "fixtures"


def test_splits_multiallelic_records_and_parses_genotypes_info_and_filters() -> None:
    document = parse_vcf((FIXTURES / "vcf-valid.vcf").read_text(encoding="utf-8"), "GRCh38")

    assert len(document.variants) == 2
    first, second = document.variants
    assert (first.chromosome, first.position, first.ref, first.alt) == ("17", 43000000, "A", "G")
    assert first.info_for_alt("AF") == "0.1"
    assert second.info_for_alt("AF") == "0.2"
    assert first.filters == ("q10",)
    assert first.info["DB"] is True
    assert first.genotypes[0].raw_gt == "1|2"
    assert first.genotypes[0].phased is True
    assert first.genotypes[0].alt_dosage == 1
    assert first.genotypes[1].allele_indices == (None, None)
    assert first.genotypes[1].alt_dosage is None
    assert second.genotypes[0].alt_dosage == 1
    assert document.reference_build_hint == "GRCh38"
    assert document.warnings == ()


def test_empty_variant_body_is_valid() -> None:
    document = parse_vcf((FIXTURES / "vcf-empty-body.vcf").read_text(encoding="utf-8"))

    assert document.variants == ()


def test_malformed_record_reports_its_source_line() -> None:
    with pytest.raises(VCFParseError, match=r"VCF line 3: POS must be a positive integer") as error:
        parse_vcf((FIXTURES / "vcf-malformed.vcf").read_text(encoding="utf-8"))

    assert error.value.line_number == 3
    assert error.value.error_code == "MALFORMED_VCF"


def test_header_build_conflict_is_a_warning_and_selected_build_is_preserved() -> None:
    vcf = (FIXTURES / "vcf-valid.vcf").read_text(encoding="utf-8")

    document = parse_vcf(vcf, selected_build="GRCh37")

    assert document.reference_build_hint == "GRCh38"
    assert any("GRCh38" in warning and "GRCh37 was selected" in warning for warning in document.warnings)


def test_chromosome_aliases_are_canonicalized() -> None:
    assert canonical_chromosome("chr17") == canonical_chromosome("17") == "17"
    assert canonical_chromosome("chrM") == canonical_chromosome("MT") == "MT"
    assert canonical_chromosome("NC_000001.11") == "1"
    assert canonical_chromosome("NC_012920.1") == "MT"


def test_missing_haploid_genotype_and_invalid_alt_index() -> None:
    header = (
        "##fileformat=VCFv4.2\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tSAMPLE\n"
    )
    missing = parse_vcf(header + "1\t1\t.\tA\tG\t.\tPASS\t.\tGT\t.\n")
    assert missing.variants[0].genotypes[0].raw_gt == "."
    assert missing.variants[0].genotypes[0].allele_indices == (None,)

    with pytest.raises(VCFParseError, match="GT allele index exceeds"):
        parse_vcf(header + "1\t1\t.\tA\tG\t.\tPASS\t.\tGT\t2\n")


@given(
    chromosome=st.sampled_from(["1", "chr1", "17", "chr17", "X", "chrX"]),
    position=st.integers(min_value=1, max_value=2_000_000_000),
    alleles=st.sampled_from(
        [("A", "C"), ("A", "G"), ("A", "T"), ("C", "A"), ("C", "G"), ("C", "T"),
         ("G", "A"), ("G", "C"), ("G", "T"), ("T", "A"), ("T", "C"), ("T", "G")]
    ),
)
def test_generated_single_nucleotide_records_round_trip(
    chromosome: str,
    position: int,
    alleles: tuple[str, str],
) -> None:
    ref, alt = alleles
    vcf = (
        "##fileformat=VCFv4.2\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
        f"{chromosome}\t{position}\t.\t{ref}\t{alt}\t.\tPASS\t.\n"
    )

    variant = parse_vcf(vcf).variants[0]

    assert variant.chromosome == canonical_chromosome(chromosome)
    assert (variant.position, variant.ref, variant.alt) == (position, ref, alt)
