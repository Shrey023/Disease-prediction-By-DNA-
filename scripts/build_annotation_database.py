import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.annotation_store import AnnotationBuildError, build_annotation_database
from scripts.variant_normalization import ReferenceDataError
from scripts.vcf_parser import VCFParseError


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build a local ClinVar + gnomAD Parquet subset from user-downloaded VCFs."
    )
    parser.add_argument("--build", required=True, choices=["GRCh37", "GRCh38"])
    parser.add_argument("--clinvar-vcf", required=True)
    parser.add_argument("--gnomad-vcf", required=True, nargs="+")
    parser.add_argument("--reference-fasta", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--clinvar-source-url", required=True)
    parser.add_argument("--gnomad-source-url", required=True)
    parser.add_argument("--clinvar-download-date", required=True)
    parser.add_argument("--gnomad-download-date", required=True)
    parser.add_argument("--reference-download-date", required=True)
    parser.add_argument("--gene-panel")
    arguments = parser.parse_args()

    try:
        manifest = build_annotation_database(
            build=arguments.build,
            clinvar_vcf=arguments.clinvar_vcf,
            gnomad_vcf=arguments.gnomad_vcf,
            reference_fasta=arguments.reference_fasta,
            output_path=arguments.output,
            clinvar_source_url=arguments.clinvar_source_url,
            gnomad_source_url=arguments.gnomad_source_url,
            clinvar_download_date=arguments.clinvar_download_date,
            gnomad_download_date=arguments.gnomad_download_date,
            reference_download_date=arguments.reference_download_date,
            gene_panel_path=arguments.gene_panel,
        )
    except (AnnotationBuildError, ReferenceDataError, ReferenceError, VCFParseError) as error:
        print(f"Annotation database build failed: {error}", file=sys.stderr)
        return 2

    print(json.dumps(manifest, indent=2), file=sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
