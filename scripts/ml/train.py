from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn
from lightgbm import LGBMClassifier
from sklearn.compose import ColumnTransformer
from sklearn.base import clone
from sklearn.dummy import DummyClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.ensemble import RandomForestClassifier

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ml.dataset import (
    LABEL_POLICY,
    TrainingExample,
    UncertainProbeRecord,
    load_training_examples,
)
from scripts.ml.evaluation import class_balance, evaluate_predictions
from scripts.ml.features import CATEGORICAL_FEATURES, FEATURE_GROUPS, FEATURE_NAMES


SEED = 42
MODEL_VERSION = "0.1.0"
CLASS_NAMES = ["benign_or_likely_benign", "pathogenic_or_likely_pathogenic"]


def _matrix(examples: list[TrainingExample], features: tuple[str, ...] = FEATURE_NAMES) -> np.ndarray:
    return np.asarray(
        [[example.features.get(name) for name in features] for example in examples],
        dtype=object,
    )


def _preprocessor(
    feature_names: tuple[str, ...],
    selected_features: tuple[str, ...] = FEATURE_NAMES,
) -> ColumnTransformer:
    categorical = [
        index
        for index, name in enumerate(feature_names)
        if name in selected_features and name in CATEGORICAL_FEATURES
    ]
    numeric = [
        index
        for index, name in enumerate(feature_names)
        if name in selected_features and name not in CATEGORICAL_FEATURES
    ]
    transformers: list[tuple[str, Pipeline, list[int]]] = []
    if categorical:
        transformers.append(
            (
                "categorical",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="constant", fill_value="__missing__")),
                        ("encoder", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                    ]
                ),
                categorical,
            )
        )
    if numeric:
        transformers.append(
            (
                "numeric",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
                        ("scaler", StandardScaler()),
                    ]
                ),
                numeric,
            )
        )
    return ColumnTransformer(transformers, remainder="drop", verbose_feature_names_out=False)


def _pipeline(
    classifier: Any,
    selected_features: tuple[str, ...] = FEATURE_NAMES,
) -> Pipeline:
    return Pipeline(
        [
            ("preprocessor", _preprocessor(FEATURE_NAMES, selected_features)),
            ("classifier", classifier),
        ]
    )


def _gene_splits(
    examples: list[TrainingExample],
    labels: np.ndarray,
    *,
    seed: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[tuple[np.ndarray, np.ndarray]], dict[str, Any]]:
    groups = np.asarray([example.gene for example in examples], dtype=str)
    if len(np.unique(groups)) < 12:
        raise ValueError(
            "At least 12 distinct panel genes are required for the held-out, calibration, "
            "and grouped-CV partitions; no random-split fallback is permitted."
        )
    outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed)
    outer_splits = list(outer.split(np.zeros(len(labels)), labels, groups))
    train_and_calibration, test = outer_splits[0]
    if len(np.unique(labels[test])) != 2:
        raise ValueError("The fixed gene-held-out test fold lacks a class; no model was selected.")

    remaining_groups = groups[train_and_calibration]
    remaining_labels = labels[train_and_calibration]
    calibration_splitter = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed + 1)
    remaining_folds = list(
        calibration_splitter.split(
            np.zeros(len(remaining_labels)),
            remaining_labels,
            remaining_groups,
        )
    )
    calibration_relative, train_relative = remaining_folds[0]
    train = train_and_calibration[train_relative]
    calibration = train_and_calibration[calibration_relative]
    if len(np.unique(labels[calibration])) != 2 or len(np.unique(labels[train])) != 2:
        raise ValueError("Training or calibration genes lack a class; no model was selected.")
    if len(np.unique(groups[train])) < 4:
        raise ValueError("At least four training genes are required for grouped CV.")

    cv_splitter = StratifiedGroupKFold(n_splits=4, shuffle=True, random_state=seed + 2)
    cv_splits = list(cv_splitter.split(np.zeros(len(train)), labels[train], groups[train]))
    if any(len(np.unique(labels[valid])) != 2 for _, valid in cv_splits):
        raise ValueError("A grouped CV validation fold lacks a class; no model was selected.")
    partition_info = {
        "seed": seed,
        "test_target_fraction": 0.20,
        "calibration_target_fraction_of_total": 0.16,
        "split_method": "StratifiedGroupKFold grouped by gene",
        "training": {
            "rows": len(train),
            "genes": sorted(set(groups[train])),
            "class_balance": class_balance(labels[train]),
        },
        "calibration": {
            "rows": len(calibration),
            "genes": sorted(set(groups[calibration])),
            "class_balance": class_balance(labels[calibration]),
        },
        "test": {
            "rows": len(test),
            "genes": sorted(set(groups[test])),
            "class_balance": class_balance(labels[test]),
        },
        "cv_folds": 4,
    }
    return train, calibration, test, cv_splits, partition_info


def _logit(probabilities: np.ndarray) -> np.ndarray:
    clipped = np.clip(probabilities, 1e-6, 1 - 1e-6)
    return np.log(clipped / (1 - clipped)).reshape(-1, 1)


def _calibrate(
    pipeline: Pipeline,
    calibration_matrix: np.ndarray,
    calibration_labels: np.ndarray,
    seed: int,
) -> LogisticRegression:
    raw_probabilities = pipeline.predict_proba(calibration_matrix)[:, 1]
    calibrator = LogisticRegression(random_state=seed)
    calibrator.fit(_logit(raw_probabilities), calibration_labels)
    return calibrator


def _calibrated_probability(pipeline: Pipeline, calibrator: LogisticRegression, matrix: np.ndarray) -> np.ndarray:
    raw_probabilities = pipeline.predict_proba(matrix)[:, 1]
    return calibrator.predict_proba(_logit(raw_probabilities))[:, 1]


def _candidate_models(seed: int) -> dict[str, tuple[Pipeline, dict[str, list[Any]]]]:
    return {
        "allele_frequency_only": (
            _pipeline(
                LogisticRegression(class_weight="balanced", max_iter=2000, random_state=seed),
                ("gnomad_af",),
            ),
            {"classifier__C": [0.1, 1.0, 10.0]},
        ),
        "logistic_regression": (
            _pipeline(
                LogisticRegression(class_weight="balanced", max_iter=2000, random_state=seed)
            ),
            {"classifier__C": [0.1, 1.0, 10.0]},
        ),
        "random_forest": (
            _pipeline(
                RandomForestClassifier(
                    class_weight="balanced",
                    random_state=seed,
                    n_jobs=1,
                )
            ),
            {
                "classifier__n_estimators": [100, 250],
                "classifier__max_depth": [None, 8],
                "classifier__min_samples_leaf": [1, 3],
            },
        ),
        "lightgbm": (
            _pipeline(
                LGBMClassifier(
                    class_weight="balanced",
                    random_state=seed,
                    verbosity=-1,
                    n_jobs=1,
                )
            ),
            {
                "classifier__n_estimators": [100, 250],
                "classifier__num_leaves": [15, 31],
                "classifier__learning_rate": [0.03, 0.1],
            },
        ),
    }


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def train_pipeline(
    examples: list[TrainingExample],
    *,
    data_manifest: str | Path,
    output_dir: str | Path,
    filter_counts: dict[str, int] | None = None,
    uncertain_probe_records: list[UncertainProbeRecord] | None = None,
    seed: int = SEED,
    bootstrap_replicates: int = 500,
) -> dict[str, Any]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    uncertain_probe = uncertain_probe_records or []
    _write_json(
        output / "uncertain_probe.json",
        {
            "description": (
                "ClinVar VUS/conflicting/discordant records excluded from model fitting "
                "and held-out evaluation."
            ),
            "record_count": len(uncertain_probe),
            "records": [asdict(record) for record in uncertain_probe],
        },
    )
    labels = np.asarray([example.label for example in examples], dtype=int)
    if set(np.unique(labels)) != {0, 1}:
        raise ValueError("Training requires both approved binary classes.")
    training, calibration, test, cv_splits, partitions = _gene_splits(
        examples,
        labels,
        seed=seed,
    )
    full_matrix = _matrix(examples)
    model_specs = _candidate_models(seed)
    evaluated: dict[str, Any] = {}
    fitted: dict[str, tuple[Pipeline, LogisticRegression, float]] = {}
    majority = DummyClassifier(strategy="most_frequent")
    majority.fit(full_matrix[training], labels[training])
    majority_probabilities = majority.predict_proba(full_matrix[test])[:, 1]
    evaluated["majority_class"] = {
        "mean_grouped_cv_roc_auc": None,
        "best_parameters": {},
        "calibrated": False,
        "test_metrics": evaluate_predictions(
            labels[test],
            majority_probabilities,
            [examples[index].gene for index in test],
            consequences=[examples[index].features["consequence"] for index in test],
            bootstrap_replicates=bootstrap_replicates,
            seed=seed,
        ),
    }
    for name, (pipeline, parameter_grid) in model_specs.items():
        search = GridSearchCV(
            pipeline,
            parameter_grid,
            scoring="roc_auc",
            cv=cv_splits,
            n_jobs=1,
            error_score="raise",
            refit=True,
        )
        train_groups = np.asarray([examples[index].gene for index in training])
        search.fit(full_matrix[training], labels[training], groups=train_groups)
        tuned = search.best_estimator_
        calibrator = _calibrate(tuned, full_matrix[calibration], labels[calibration], seed)
        probabilities = _calibrated_probability(tuned, calibrator, full_matrix[test])
        test_genes = [examples[index].gene for index in test]
        metrics = evaluate_predictions(
            labels[test],
            probabilities,
            test_genes,
            consequences=[examples[index].features["consequence"] for index in test],
            bootstrap_replicates=bootstrap_replicates,
            seed=seed,
        )
        evaluated[name] = {
            "mean_grouped_cv_roc_auc": float(search.best_score_),
            "best_parameters": search.best_params_,
            "calibrated": True,
            "test_metrics": metrics,
        }
        fitted[name] = (tuned, calibrator, float(search.best_score_))

    selected_name = max(fitted, key=lambda model_name: fitted[model_name][2])
    selected_pipeline, selected_calibrator, _ = fitted[selected_name]
    selected_features = (
        ("gnomad_af",)
        if selected_name == "allele_frequency_only"
        else FEATURE_NAMES
    )
    ablation: dict[str, Any] = {
        "all_features_logistic_regression": evaluated["logistic_regression"]["test_metrics"]
    }
    logistic_pipeline = fitted["logistic_regression"][0]
    logistic_classifier = logistic_pipeline.named_steps["classifier"]
    for group_name, removed_features in FEATURE_GROUPS.items():
        remaining_features = tuple(
            feature
            for feature in FEATURE_NAMES
            if feature not in removed_features
        )
        if not remaining_features:
            continue
        ablation_pipeline = _pipeline(clone(logistic_classifier), remaining_features)
        ablation_pipeline.fit(full_matrix[training], labels[training])
        ablation_calibrator = _calibrate(
            ablation_pipeline,
            full_matrix[calibration],
            labels[calibration],
            seed,
        )
        ablation_probabilities = _calibrated_probability(
            ablation_pipeline,
            ablation_calibrator,
            full_matrix[test],
        )
        ablation[group_name] = evaluate_predictions(
            labels[test],
            ablation_probabilities,
            [examples[index].gene for index in test],
            consequences=[examples[index].features["consequence"] for index in test],
            bootstrap_replicates=bootstrap_replicates,
            seed=seed,
        )
    transformed_train = selected_pipeline.named_steps["preprocessor"].transform(full_matrix[training])
    shap_background = np.asarray(transformed_train, dtype=float)
    shap_feature_names = selected_pipeline.named_steps["preprocessor"].get_feature_names_out().tolist()

    manifest_path = Path(data_manifest)
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Data manifest not found: {manifest_path}")
    manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    artifact = {
        "pipeline": selected_pipeline,
        "calibrator": selected_calibrator,
        "shap_background": shap_background,
        "shap_feature_names": shap_feature_names,
        "feature_names": list(FEATURE_NAMES),
        "selected_features": list(selected_features),
    }
    joblib.dump(artifact, output / "model.joblib")
    report = {
        "model_version": MODEL_VERSION,
        "reference_build": "GRCh38",
        "vep_release": 116,
        "selected_model": selected_name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_manifest_sha256": manifest_hash,
        "library_versions": {
            "scikit_learn": sklearn.__version__,
            "numpy": np.__version__,
            "lightgbm": __import__("lightgbm").__version__,
            "shap": __import__("shap").__version__,
        },
        "label_policy": LABEL_POLICY,
        "filter_counts": filter_counts or {},
        "uncertain_probe_record_count": len(uncertain_probe_records or []),
        "partitions": partitions,
        "model_comparison": evaluated,
        "ablation_by_removed_feature_group": ablation,
        "seed": seed,
        "features": list(FEATURE_NAMES),
        "feature_groups": {key: list(value) for key, value in FEATURE_GROUPS.items()},
        "limitations": [
            "Scores are research prototype outputs and not for clinical use.",
            "The ClinVar-derived target labels can encode curation and ascertainment bias.",
            "The model is eligible only for variants absent from the pinned full ClinVar snapshot.",
        ],
    }
    _write_json(output / "model.manifest.json", report)
    _write_json(output / "evaluation.json", report)
    with (output / "experiments.csv").open("w", encoding="utf-8", newline="") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(["model", "mean_grouped_cv_roc_auc", "test_roc_auc", "test_pr_auc"])
        for name, result in evaluated.items():
            metrics = result["test_metrics"]
            writer.writerow(
                [
                    name,
                    result["mean_grouped_cv_roc_auc"],
                    metrics["roc_auc"],
                    metrics["pr_auc"],
                ]
            )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Train the GRCh38 ClinVar-derived research model.")
    parser.add_argument("--clinvar-vep-vcf", required=True)
    parser.add_argument("--ml-lookup-db", required=True)
    parser.add_argument("--reference-fasta", required=True)
    parser.add_argument("--data-manifest", required=True)
    parser.add_argument("--gene-panel")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--bootstrap-replicates", type=int, default=500)
    arguments = parser.parse_args()
    try:
        examples, counts, uncertain_probe = load_training_examples(
            arguments.clinvar_vep_vcf,
            arguments.ml_lookup_db,
            arguments.reference_fasta,
            gene_panel_path=arguments.gene_panel,
        )
        report = train_pipeline(
            examples,
            data_manifest=arguments.data_manifest,
            output_dir=arguments.output_dir,
            filter_counts=counts,
            uncertain_probe_records=uncertain_probe,
            seed=arguments.seed,
            bootstrap_replicates=arguments.bootstrap_replicates,
        )
    except (OSError, ValueError, RuntimeError) as error:
        print(f"ML training failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
