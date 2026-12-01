# Dataset Datasheet — planned ClinVar-derived cohort

**Status:** Planned dataset definition; no public records downloaded or processed.  
**Project disclaimer:** Research and education prototype, not for clinical use.

## Motivation and composition

The planned cohort supports a binary variant-level research experiment on the existing 54-symbol panel. ClinVar GRCh38 snapshot 2026-11-29 supplies target labels. The GRCh38 gnomAD exomes v4.1.1 snapshot supplies global allele frequency. Ensembl VEP/cache 116 supplies transcript consequence and amino-acid annotations. No synthetic examples are mixed into a real-data cohort.

## Collection and license sources

- ClinVar VCF: https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar_20261129.vcf.gz
- NCBI molecular-data policy: https://www.ncbi.nlm.nih.gov/home/about/policies/ . NCBI states it places no restrictions on molecular-data use/distribution, while warning that submitters may assert rights.
- gnomAD release directory: https://storage.googleapis.com/gcp-public-data--gnomad/release/4.1.1/vcf/exomes/
- gnomAD policies: https://gnomad.broadinstitute.org/policies . Primary data are CC0; attribution is requested.
- Ensembl VEP/cache release 116: https://github.com/Ensembl/ensembl-vep/tree/release/116 and https://ftp.ensembl.org/pub/release-116/variation/indexed_vep_cache/homo_sapiens_vep_116_GRCh38.tar.gz
- Ensembl data disclaimer: https://www.ensembl.org/info/about/legal/disclaimer.html . Project-generated data are available without restriction; third-party constraints can apply.

The actual download dates, checksums, source manifest, and subset/build counts are pending the user's local downloads and build. The data builder records them rather than assuming them.

## Labeling and processing

Include only exact binary source labels Pathogenic/Likely pathogenic or Benign/Likely benign with at least one-star review status. Exclude VUS, conflicting or discordant records, risk-factor/drug-response/protective/association/other labels, unreviewed/zero-star records, unsupported non-small alleles, and variants without exactly one panel gene. Normalize and deduplicate by GRCh38 + chromosome + position + REF + ALT; remove alleles with discordant duplicate labels or VUS/conflicting ClinVar records. Record counts after each filtering step.

Feature fields include normalized variant class, VEP consequence/impact, VEP amino-acid change when available, and gnomAD global AF. Target labels and ClinVar curation/review metadata are not predictive features. Gene is used only for group splitting, not as a model feature.

## Splits and privacy

Groups are genes, not individual rows. The planned held-out test fold is approximately 20%, calibration fold approximately 16% of all rows, with four-fold grouped cross-validation on training genes, seed 42. Exact row and class counts will come from the run. The project does not store raw user uploads in the model artifacts and must not log genomic content.

## Known limitations

ClinVar represents submitted and reviewed assertions, not a neutral population sample. Panel scope and evidence density can bias the cohort; gene-held-out results may have low power or one-class splits. gnomAD population frequencies are not individual probabilities. Model utility for ClinVar-unmatched variants is unproven. No dataset size, accuracy, metrics, or citations are claimed until verified from a real run.
