from pathlib import Path
from typing import Callable

from pyfaidx import Fasta

from scripts.vcf_parser import canonical_chromosome


class ReferenceDataError(RuntimeError):
    pass


class ReferenceAlleleMismatch(ValueError):
    pass


class ReferenceGenome:
    def __init__(self, path: str | Path):
        reference_path = Path(path)
        if not reference_path.is_file():
            raise ReferenceDataError(f"Reference FASTA not found: {reference_path}")

        try:
            self._fasta = Fasta(
                str(reference_path),
                as_raw=True,
                sequence_always_upper=True,
                rebuild=False,
            )
        except (OSError, ValueError) as error:
            raise ReferenceDataError(f"Could not open reference FASTA: {error}") from error

        self._contigs: dict[str, str] = {}
        for contig in self._fasta.keys():
            canonical = canonical_chromosome(contig)
            if canonical in self._contigs:
                self._fasta.close()
                raise ReferenceDataError(
                    f"Reference FASTA has ambiguous contigs for chromosome {canonical}"
                )
            self._contigs[canonical] = contig

    def fetch(self, chromosome: str, start: int, end: int) -> str:
        canonical = canonical_chromosome(chromosome)
        contig = self._contigs.get(canonical)
        if contig is None:
            raise ReferenceDataError(f"Reference FASTA has no contig for chromosome {canonical}")
        if start < 0 or end < start:
            raise ValueError("Reference coordinates must be non-negative and ordered")

        sequence = str(self._fasta[contig][start:end]).upper()
        if len(sequence) != end - start:
            raise ReferenceDataError(f"Reference interval is out of range on chromosome {canonical}")
        return sequence

    def close(self) -> None:
        self._fasta.close()


def normalize_variant(
    chromosome: str,
    position: int,
    ref: str,
    alt: str,
    fetch_reference: Callable[[str, int, int], str],
) -> tuple[int, str, str]:
    """Return a minimally represented, left-aligned small variant (VCF 1-based position)."""
    ref = ref.upper()
    alt = alt.upper()
    if position < 1 or not ref or not alt:
        raise ValueError("Variant position, REF, and ALT must be non-empty and valid")

    reference_allele = fetch_reference(chromosome, position - 1, position - 1 + len(ref))
    if reference_allele != ref:
        raise ReferenceAlleleMismatch(
            f"Reference allele mismatch at {chromosome}:{position}: expected {reference_allele}, found {ref}"
        )

    sequence_alleles = set("ACGTN")
    if any(base not in sequence_alleles for base in ref + alt):
        return position, ref, alt

    position, ref, alt = _trim_common_bases(position, ref, alt)
    while len(ref) != len(alt) and position > 1:
        previous_base = fetch_reference(chromosome, position - 2, position - 1)
        shifted_allele = ref if len(ref) > len(alt) else alt
        if shifted_allele[-1] != previous_base:
            break
        ref = previous_base + ref[:-1]
        alt = previous_base + alt[:-1]
        position -= 1
        position, ref, alt = _trim_common_bases(position, ref, alt)

    return position, ref, alt


def _trim_common_bases(position: int, ref: str, alt: str) -> tuple[int, str, str]:
    while len(ref) > 1 and len(alt) > 1 and ref[-1] == alt[-1]:
        ref = ref[:-1]
        alt = alt[:-1]
    while len(ref) > 1 and len(alt) > 1 and ref[0] == alt[0]:
        ref = ref[1:]
        alt = alt[1:]
        position += 1
    return position, ref, alt
