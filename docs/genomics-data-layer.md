# Genomics data layer

GenomeAI remains a **research and education prototype, not for clinical use**. The local annotation set is a limited educational lookup resource, not a diagnostic dataset.

## Approved snapshots and licenses

Use the approved snapshots below unless a new snapshot is reviewed and approved. Do not commit the downloaded files.

| Source | Reference build/version | Download/source URL | License and source note |
|---|---|---|---|
| ClinVar weekly VCF | Snapshot 2026-11-29, GRCh38 | [GRCh38 VCF](https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261129.vcf.gz) | NCBI's [Molecular Data Usage policy](https://www.ncbi.nlm.nih.gov/home/about/policies/) says: “NCBI itself places no restrictions on the use or distribution of the data contained therein.” NCBI also cautions that some original submitters may claim rights; review the policy before redistribution. Official MD5: `43a6e9215b8ec903904da0649c22439a`. |
| ClinVar weekly VCF | Snapshot 2026-11-29, GRCh37 | [GRCh37 VCF](https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh37/clinvar_20261129.vcf.gz) | Same NCBI policy and submitter-rights caveat. Official MD5: `f6b8c4f71ab0c2b3a1ec9c065c4430b4`. |
| gnomAD exomes | v4.1.1, GRCh38 | [Release VCF directory](https://storage.googleapis.com/gcp-public-data--gnomad/release/4.1.1/vcf/exomes/) | The official [gnomAD policies page](https://gnomad.broadinstitute.org/policies) identifies CC0 for primary exome/genome data and requests attribution. This implementation uses global exome `AF` only. |
| gnomAD exomes | v2.1.1, GRCh37 | [Release VCF directory](https://storage.googleapis.com/gcp-public-data--gnomad/release/2.1.1/vcf/exomes/) | Same CC0 and attribution request. This implementation uses global exome `AF` only. |
| NCBI RefSeq assembly | GRCh38.p14, `GCF_000001405.40` | [NCBI genomic FASTA](https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.40_GRCh38.p14/GCF_000001405.40_GRCh38.p14_genomic.fna.gz) | NCBI molecular-data policy above; retain the submitter-rights caveat. |
| NCBI RefSeq assembly | GRCh37.p13, `GCF_000001405.25` | [NCBI genomic FASTA](https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.25_GRCh37.p13/GCF_000001405.25_GRCh37.p13_genomic.fna.gz) | Same NCBI policy and caveat. |

The project selected a 54-symbol panel derived from the existing demo conditions. Its symbols are in [`Data/gene_panel.txt`](../Data/gene_panel.txt). It is not a curated clinical panel. ClinVar source labels are retained verbatim; conflicting labels are flagged, not resolved. gnomAD frequencies do not classify a variant.

## Download and prepare on Windows with WSL2

The commands below use the approved snapshots. They download large public files; run only for the build you intend to use. `curl` downloads are run by you, not by the build script.

From WSL2, change to the repository directory (quote the path because it contains spaces), then:

```bash
set -euo pipefail
mkdir -p data/raw data/references data/annotations/GRCh38

curl -fL \
  https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261129.vcf.gz \
  -o data/raw/clinvar_20261129_GRCh38.vcf.gz
printf '%s  %s\n' \
  43a6e9215b8ec903904da0649c22439a \
  data/raw/clinvar_20261129_GRCh38.vcf.gz | md5sum -c -

for chromosome in {1..22} X Y; do
  curl -fL \
    "https://storage.googleapis.com/gcp-public-data--gnomad/release/4.1.1/vcf/exomes/gnomad.exomes.v4.1.1.sites.chr${chromosome}.vcf.bgz" \
    -o "data/raw/gnomad.exomes.v4.1.1.sites.chr${chromosome}.vcf.bgz"
done

curl -fL \
  https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.40_GRCh38.p14/GCF_000001405.40_GRCh38.p14_genomic.fna.gz \
  -o data/references/GRCh38.genomic.fna.gz
gzip -dc data/references/GRCh38.genomic.fna.gz > data/references/GRCh38.fa
samtools faidx data/references/GRCh38.fa
```

For GRCh37, use `data/annotations/GRCh37`, replace the ClinVar URL with `vcf_GRCh37`, verify its MD5 (`f6b8c4f71ab0c2b3a1ec9c065c4430b4`), download gnomAD v2.1.1 shard names `gnomad.exomes.r2.1.1.sites.${chromosome}.vcf.bgz` from `https://storage.googleapis.com/gcp-public-data--gnomad/release/2.1.1/vcf/exomes/`, and use the `GCF_000001405.25_GRCh37.p13` RefSeq FASTA linked above. The v2.1.1 shard naming differs from v4.1.1 (`.sites.1` rather than `.sites.chr1`).

The equivalent GRCh37 WSL2 download commands are:

```bash
mkdir -p data/raw data/references data/annotations/GRCh37
curl -fL \
  https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh37/clinvar_20261129.vcf.gz \
  -o data/raw/clinvar_20261129_GRCh37.vcf.gz
printf '%s  %s\n' \
  f6b8c4f71ab0c2b3a1ec9c065c4430b4 \
  data/raw/clinvar_20261129_GRCh37.vcf.gz | md5sum -c -

for chromosome in {1..22} X Y; do
  curl -fL \
    "https://storage.googleapis.com/gcp-public-data--gnomad/release/2.1.1/vcf/exomes/gnomad.exomes.r2.1.1.sites.${chromosome}.vcf.bgz" \
    -o "data/raw/gnomad.exomes.r2.1.1.sites.${chromosome}.vcf.bgz"
done

curl -fL \
  https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.25_GRCh37.p13/GCF_000001405.25_GRCh37.p13_genomic.fna.gz \
  -o data/references/GRCh37.genomic.fna.gz
gzip -dc data/references/GRCh37.genomic.fna.gz > data/references/GRCh37.fa
samtools faidx data/references/GRCh37.fa
```

The builder streams the full ClinVar VCF and each gnomAD chromosome shard, then retains only records whose source gene annotation intersects the 54-symbol panel. It uses `GENEINFO` when available and VEP `CSQ` `SYMBOL`/`Gene` fields otherwise. This avoids inventing gene intervals or transcript coordinates. Do not use a raw `bcftools -r` region filter as a substitute for gene annotation.

## Build the local Parquet database

Install dependencies once from PowerShell:

```powershell
py -3.10 -m pip install -r requirements-dev.txt
```

After the WSL downloads, run the builder from PowerShell in the repository root. Supply the actual download date (`YYYY-MM-DD`); do not use the build date as a substitute.

```powershell
$gnomadFiles = (Get-ChildItem 'data\raw\gnomad.exomes.v4.1.1.sites.*.vcf.bgz').FullName
py -3.10 scripts\build_annotation_database.py `
  --build GRCh38 `
  --clinvar-vcf data\raw\clinvar_20261129_GRCh38.vcf.gz `
  --gnomad-vcf $gnomadFiles `
  --reference-fasta data\references\GRCh38.fa `
  --output data\annotations\GRCh38\annotations.parquet `
  --clinvar-source-url https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261129.vcf.gz `
  --gnomad-source-url https://storage.googleapis.com/gcp-public-data--gnomad/release/4.1.1/vcf/exomes/ `
  --clinvar-download-date YYYY-MM-DD `
  --gnomad-download-date YYYY-MM-DD `
  --reference-download-date YYYY-MM-DD
```

Use the corresponding GRCh37 paths, version strings, source URLs, and output directory for GRCh37. The script creates the `.parquet` database, an adjacent `.parquet.manifest.json`, and an `.parquet.ml.sqlite` sidecar. The manifest records source, version, supplied download date, license/policy URL, local filename, SHA-256 checksum, panel, processing steps, and the actual counts produced by that build. The sidecar keeps an indexed presence/evidence key for every ClinVar input record (so panel-filtered Parquet absence cannot incorrectly override a ClinVar match elsewhere in the snapshot) and panel-scoped gnomAD allele frequencies for the Phase 3 research model. Rebuild the database after updating from a prior Phase 2 version; an older Parquet file without the sidecar is not sufficient for Phase 3 scoring. A test-fixture count is not a real dataset count.

The GRCh37 PowerShell invocation is:

```powershell
$gnomadFiles = (Get-ChildItem 'data\raw\gnomad.exomes.r2.1.1.sites.*.vcf.bgz').FullName
py -3.10 scripts\build_annotation_database.py `
  --build GRCh37 `
  --clinvar-vcf data\raw\clinvar_20261129_GRCh37.vcf.gz `
  --gnomad-vcf $gnomadFiles `
  --reference-fasta data\references\GRCh37.fa `
  --output data\annotations\GRCh37\annotations.parquet `
  --clinvar-source-url https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh37/clinvar_20261129.vcf.gz `
  --gnomad-source-url https://storage.googleapis.com/gcp-public-data--gnomad/release/2.1.1/vcf/exomes/ `
  --clinvar-download-date YYYY-MM-DD `
  --gnomad-download-date YYYY-MM-DD `
  --reference-download-date YYYY-MM-DD
```

Set the reference and database paths in `.env.local` using `.env.example`, then start the web app with `npm run dev`. The selected build is authoritative for normalization. A conflicting `##reference`/`##contig` hint becomes a warning; the pipeline does not silently change the selection. Liftover is not implemented.

Liftover recommendation: defer it. Build-matched source VCFs and an explicit build choice are simpler to audit; coordinate conversion can be ambiguous and would require target-build normalization and provenance for each mapping. Keep mismatches as warnings until a separate reviewed liftover design is approved.

## Known scope and limitations

- The annotation store only contains variants represented by the chosen ClinVar subset; unmatched variants remain **not in the local annotation set**.
- The response exposes source-reported clinical significance and review status without converting them into a new classification.
- gnomAD v4.1.1 is paired with GRCh38, and v2.1.1 with GRCh37. The response exposes global exome AF only; no population-specific frequencies are stored.
- Standard small-variant VCF records do not capture the HTT CAG repeat expansion. APOE variants are risk factors rather than deterministic pathogenic variants.
- No real public dataset has been downloaded or built in this repository. The automated tests use tiny synthetic fixtures only.
