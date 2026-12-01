# Phase 3: Machine-learning pipeline

GenomeAI remains a **research and education prototype, not for clinical use**. The research score is a secondary triage experiment, not a diagnosis, medical advice, or a replacement for expert interpretation.

## Scope and precedence

- The first model is GRCh38-only and uses the existing 54-gene panel in `Data/gene_panel.txt`.
- Training labels come from the ClinVar GRCh38 VCF snapshot `2026-11-29`. The model is eligible only when the uploaded allele has no record in that pinned, full-snapshot ClinVar index. A matching record always takes precedence and is displayed with ClinVar's source-reported label; no ML score is attached.
- The full ClinVar index is a local snapshot, not a live query. “Not found” means absent from that selected local release, not absent from every current or historical ClinVar submission.
- The database builder creates `annotations.parquet.ml.sqlite`: an indexed ClinVar presence/evidence table for the entire supplied ClinVar snapshot and a gnomAD-only AF table restricted to the approved gene panel. The existing Parquet panel subset remains the evidence store. Rebuild existing databases after this change; an older Parquet file without the SQLite sidecar is rejected.
- GRCh37 remains available for local annotation, but receives no Phase 3 ML score.

## Data sources and licenses

| Input | Pinned source | License/source statement and handling |
|---|---|---|
| ClinVar labels and precedence | [GRCh38 VCF snapshot 2026-11-29](https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261129.vcf.gz), [official MD5](https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261129.vcf.gz.md5) | NCBI's [Molecular Data Usage policy](https://www.ncbi.nlm.nih.gov/home/about/policies/) says NCBI itself “places no restrictions on the use or distribution” of molecular data, while warning that submitters may claim rights. Preserve this caveat and the source checksum in manifests; do not redistribute source VCFs. |
| Population frequency | gnomAD exomes [v4.1.1 GRCh38 directory](https://storage.googleapis.com/gcp-public-data--gnomad/release/4.1.1/vcf/exomes/) | gnomAD's [policies](https://gnomad.broadinstitute.org/policies) release primary data under CC0 and request attribution/link-back where possible. Use global exome AF only; no restricted annotation tracks. |
| Consequence annotations | Ensembl VEP [release 116 source](https://github.com/Ensembl/ensembl-vep/tree/release/116) with the matching offline [human GRCh38 cache](https://ftp.ensembl.org/pub/release-116/variation/indexed_vep_cache/homo_sapiens_vep_116_GRCh38.tar.gz) | VEP software is Apache-2.0 ([release license](https://raw.githubusercontent.com/Ensembl/ensembl-vep/release/116/LICENSE)). Ensembl's [disclaimer](https://www.ensembl.org/info/about/legal/disclaimer.html) makes project-generated data available without restriction but warns some bundled third-party material has its own constraints. Use the core transcript consequences only; do not enable plugins or third-party scores. Run offline; no uploaded VCF is sent to Ensembl. |
| Classifier/explanations | LightGBM and SHAP | Their software licenses are MIT ([LightGBM](https://raw.githubusercontent.com/microsoft/LightGBM/master/LICENSE), [SHAP](https://raw.githubusercontent.com/shap/shap/master/LICENSE)); retain their notices when redistributing software. |

Conservation/pathogenicity scores such as CADD, REVEL, and SpliceAI are omitted in this phase. Their data-use terms and practical inference availability have not been established for this project. The gnomAD policy explicitly identifies its SpliceAI annotations as CC BY-NC 4.0, so they are not included.

The database builder's manifest records the ClinVar and gnomAD versions, user-supplied download dates, source/license URLs, SHA-256 checksums, panel, and processing steps. The model manifest records the source-manifest hash, VEP release, package versions, feature list, label-filter counts, split information, and metrics. Do not invent a download date; enter the date on which you actually downloaded each file.

## Label policy

Exact eligible binary labels:

- Positive: `Pathogenic`, `Likely_pathogenic`.
- Negative: `Benign`, `Likely_benign`.

Require at least one ClinVar review star (`criteria_provided` with a single submitter; multiple submitters without conflicts; expert-panel review; or practice guideline). Exclude unreviewed/zero-star records, VUS, conflicting or discordant interpretations, risk-factor/drug-response/protective/association/other labels, unsupported structural/repeat alleles, and variants without exactly one approved-panel gene. If duplicate records for a normalized allele disagree, exclude that allele. A VUS/conflicting record for the allele also prevents the binary training row from being used. Store the number of records remaining after every filter in the training report.

ClinVar target labels, review status, submitter counts, and per-gene label frequencies are never model features. The uploaded VCF genotype is not a feature because this is variant-level classification, not an individual's disease prediction.

## Features and inference availability

| Feature | Training source | Available for an uploaded VCF? |
|---|---|---|
| Variant class (SNV/MNV/insertion/deletion) | Normalized REF/ALT | Yes, for sequence-resolved small variants. |
| Consequence and impact | Pinned Ensembl VEP core `CSQ` fields | Yes only when VEP 116 has been run locally with its matching GRCh38 cache. The API can invoke a configured local VEP command; otherwise it returns a “not scored” reason. |
| Amino-acid change | VEP `Amino_acids` field | Only for variants with a supported coding consequence from the same local VEP cache; otherwise missing. |
| Global gnomAD exome AF | gnomAD v4.1.1 local SQLite index | Yes for alleles represented in the panel-scoped local gnomAD index; otherwise missing and imputed inside training folds. |

Gene identity is used only to define group splits and panel eligibility, not as a predictor. ClinVar INFO-derived AF/consequence and all label/review metadata are excluded from predictors. Encoders, imputation, scaling, and feature selection are fitted inside each training fold's sklearn pipeline.

## Training and evaluation

Models compared on identical partitions: majority-class baseline, allele-frequency-only logistic baseline, full logistic regression, random forest, and LightGBM. Class weighting is used; no resampling is applied. Hyperparameter search is GridSearchCV with `StratifiedGroupKFold` grouped by gene. Fixed seed defaults to 42.

The split reserves a gene-held-out test fold (target approximately 20%) and a separate gene-held-out calibration fold (target approximately 16% of all rows; the exact size depends on gene group sizes). Four grouped folds are used for search on the remaining training genes. The test genes are never used for search, calibration, or feature fitting. If a split lacks both classes or has too few genes, training stops; it does not fall back to random splitting. Test class balance and gene counts are written to the report.

The selected model is calibrated by Platt scaling on the calibration genes. Reports include ROC-AUC, PR-AUC, F1, MCC, confusion matrix, per-class precision/recall/F1, calibration curve, Brier score, gene-cluster bootstrap 95% confidence intervals, feature-group ablations, and errors by held-out gene/consequence. The UI shows the calibrated probability without converting it into a diagnosis or deterministic label. Conformal prediction is deferred until the real cohort and number of held-out genes can support it.

The experiment output is JSON and CSV. Artifacts are saved under `data/models/GRCh38` and ignored by Git. No result or metric is included in documentation until a real-data run produces it.
VUS, conflicting, and discordant records excluded from fitting are written separately to `uncertain_probe.json`; they are not part of training, calibration, or held-out test evaluation. The probe file is written before split validation so it is preserved even if training stops because the cohort is too small or imbalanced.

## Windows and WSL2 workflow

1. Download the approved ClinVar, gnomAD, and RefSeq data using the instructions in [genomics-data-layer.md](./genomics-data-layer.md). This project does not download the large genomic files automatically.
2. In WSL2, install the pinned VEP release and matching cache. The cache and tool versions must match:

   ```bash
   cd "$HOME"
   git clone --branch release/116 --single-branch https://github.com/Ensembl/ensembl-vep.git
   cd "$HOME/ensembl-vep"
   perl INSTALL.pl --AUTO acf --SPECIES homo_sapiens --ASSEMBLY GRCh38 --CACHE_VERSION 116
   ```

   The official [VEP cache documentation](https://www.ensembl.org/info/docs/tools/vep/script/vep_cache.html) says cache version 116 should be used with VEP 116. For manual retrieval, use the exact cache archive linked in the table above.
3. From WSL2 at the repository mount, create a VEP-annotated training VCF without network access:

   ```bash
   cd /mnt/c/Documents/college/4th\ year/sem\ 1/edai
   mkdir -p data/derived
   "$HOME/ensembl-vep/vep" \
     --input_file data/raw/clinvar_20261129_GRCh38.vcf.gz \
     --output_file data/derived/clinvar_20261129_GRCh38_vep116.vcf \
     --vcf --offline --cache --assembly GRCh38 \
     --symbol --canonical --protein
   ```

   Verify that the output header identifies VEP release 116. VCFs missing that provenance are rejected by the training loader.
4. In PowerShell, rebuild the local annotation data using the command in [genomics-data-layer.md](./genomics-data-layer.md). This creates both `annotations.parquet` and `annotations.parquet.ml.sqlite`; their manifests contain counts computed from your actual local files.
5. Train and evaluate from the repository root in PowerShell:

   ```powershell
   py -3.10 -m scripts.ml.train `
     --clinvar-vep-vcf data\derived\clinvar_20261129_GRCh38_vep116.vcf `
     --ml-lookup-db data\annotations\GRCh38\annotations.parquet.ml.sqlite `
     --reference-fasta data\references\GRCh38.fa `
     --data-manifest data\annotations\GRCh38\annotations.parquet.manifest.json `
     --output-dir data\models\GRCh38
   py -3.10 -m scripts.ml.evaluate --report data\models\GRCh38\evaluation.json
   ```

6. To allow the web analyzer to invoke local VEP for an uploaded VCF without a VEP 116 annotation, set `VEP_COMMAND_JSON` in `.env.local` to a JSON argv array for the locally installed executable, for example `["wsl.exe","--","perl","/home/<WSL_USER>/ensembl-vep/vep"]` after replacing `<WSL_USER>` with the actual WSL account name. It runs with `--offline --cache`; it must not use a remote REST service. Test this WSL command with a non-sensitive synthetic VCF before processing any personal file. If it is unset or fails, the API reports that no ML score was produced; annotation evidence continues to be returned.

No datasets have been downloaded and no real training run has been completed in this repository. Therefore the database row counts, filter counts, split counts, metrics, and confidence intervals are **not yet measured**.
