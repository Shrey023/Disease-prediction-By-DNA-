# Model Card — GenomeAI research prototype

**Status:** Implementation and synthetic-fixture smoke test only. No real-data model has been trained.  
**Disclaimer:** Research and education prototype, not for clinical use. It does not diagnose disease or provide medical advice.

## Intended use

The planned model is a secondary research triage score for normalized GRCh38 small variants absent from the pinned full ClinVar snapshot, limited to a 54-gene panel. A ClinVar match always takes precedence and is displayed with its source-reported label. The score is not a diagnosis, classification for clinical action, or substitute for expert review.

## Model and training data

- Task: binary label prediction, Pathogenic/Likely pathogenic vs Benign/Likely benign.
- Planned sources: ClinVar GRCh38 snapshot 2026-11-29 for labels and precedence; gnomAD exomes v4.1.1 for global AF; Ensembl VEP/cache release 116 for consequence features.
- Label policy: at least one ClinVar review star; exclude VUS, conflicts/discordance, risk-factor and other non-binary labels, unreviewed records, unsupported variants, and ambiguous panel-gene assignments.
- No real source files have been downloaded, and no records have been counted.

## Features and leakage controls

Variant class from normalized REF/ALT, VEP core consequence/impact, VEP amino-acid change where available, and local gnomAD global AF. ClinVar label/review fields, submitter counts, gene-level label statistics, and gene identity are excluded from model features. Preprocessing is inside the cross-validation pipeline. Splits are grouped by gene; the final held-out genes are used once. Fixed seed: 42 unless a run explicitly records another.

## Evaluation

| Measure | Result |
|---|---|
| Training/filter counts | **Not measured — public source files not downloaded** |
| Split sizes and class balance | **Not measured — no real cohort** |
| ROC-AUC, PR-AUC, F1, MCC | **Not measured — no real-data evaluation** |
| Confusion matrix and per-class metrics | **Not measured** |
| Calibration curve and Brier score | **Not measured** |
| Gene-cluster bootstrap confidence intervals | **Not measured** |
| Ablation and error analysis | **Not measured** |

The automated tiny synthetic-fixture smoke test verifies pipeline mechanics only; its output is not model evidence and is not reported as a performance result.
Per-variant SHAP values explain the underlying classifier before Platt calibration; they should not be read as an additive explanation of the calibrated probability.

## Limitations, risks, and ethics

ClinVar labels are curated assertions and may reflect ascertainment, publication, and representation biases. Training on ClinVar then applying to variants absent from a local ClinVar snapshot creates circularity and distribution-shift risks even when label, review, submitter, and gene-count fields are excluded from predictors. The local snapshot may be incomplete or stale. A probability may be poorly calibrated for a new gene or population. gnomAD AF is a population summary, not an individual risk estimate. VEP consequences depend on transcript/cache version. Repeats such as the HTT expansion and unsupported structural variants are outside the model scope. No clinical use is intended or validated.

## Reproducibility

Each real run will write a model artifact, a JSON manifest with the source-manifest hash and library versions, grouped split membership/class balance, filtering counts, evaluation metrics, and a CSV experiment log under the ignored `data/models/GRCh38` directory. Populate this card only from those saved outputs; do not infer missing values.
