from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np
from sklearn.calibration import calibration_curve
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    classification_report,
    confusion_matrix,
    f1_score,
    matthews_corrcoef,
    roc_auc_score,
)


def class_balance(labels: list[int] | np.ndarray) -> dict[str, int]:
    values, counts = np.unique(np.asarray(labels, dtype=int), return_counts=True)
    result = {"benign_or_likely_benign": 0, "pathogenic_or_likely_pathogenic": 0}
    for value, count in zip(values, counts):
        result[
            "pathogenic_or_likely_pathogenic"
            if value == 1
            else "benign_or_likely_benign"
        ] = int(count)
    return result


def _binary_metrics(labels: np.ndarray, probabilities: np.ndarray) -> dict[str, Any]:
    predictions = (probabilities >= 0.5).astype(int)
    calibration_fraction, mean_probability = calibration_curve(
        labels,
        probabilities,
        n_bins=min(10, max(2, len(labels))),
        strategy="quantile",
    )
    return {
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "pr_auc": float(average_precision_score(labels, probabilities)),
        "f1": float(f1_score(labels, predictions, zero_division=0)),
        "mcc": float(matthews_corrcoef(labels, predictions)),
        "confusion_matrix": confusion_matrix(labels, predictions, labels=[0, 1]).tolist(),
        "per_class": classification_report(
            labels,
            predictions,
            labels=[0, 1],
            target_names=["benign_or_likely_benign", "pathogenic_or_likely_pathogenic"],
            output_dict=True,
            zero_division=0,
        ),
        "brier_score": float(brier_score_loss(labels, probabilities)),
        "calibration_curve": {
            "fraction_of_positives": calibration_fraction.tolist(),
            "mean_predicted_probability": mean_probability.tolist(),
        },
    }


def evaluate_predictions(
    labels: list[int] | np.ndarray,
    probabilities: list[float] | np.ndarray,
    genes: list[str] | np.ndarray,
    *,
    consequences: list[str] | np.ndarray | None = None,
    bootstrap_replicates: int = 500,
    seed: int = 42,
) -> dict[str, Any]:
    y = np.asarray(labels, dtype=int)
    p = np.asarray(probabilities, dtype=float)
    groups = np.asarray(genes, dtype=str)
    if len(y) != len(p) or len(y) != len(groups):
        raise ValueError("Labels, probabilities, and gene groups must have equal lengths.")
    if len(np.unique(y)) != 2:
        raise ValueError("Evaluation requires both classes in the held-out set.")
    if not np.all(np.isfinite(p)) or np.any((p < 0) | (p > 1)):
        raise ValueError("Predicted probabilities must be finite values between 0 and 1.")

    metrics = _binary_metrics(y, p)
    gene_rows: dict[str, list[int]] = defaultdict(list)
    for index, gene in enumerate(groups):
        gene_rows[str(gene)].append(index)
    random = np.random.default_rng(seed)
    gene_names = sorted(gene_rows)
    bootstrap_metrics: dict[str, list[float]] = {
        "roc_auc": [],
        "pr_auc": [],
        "f1": [],
        "mcc": [],
        "brier_score": [],
    }
    for _ in range(bootstrap_replicates):
        sampled_genes = random.choice(gene_names, size=len(gene_names), replace=True)
        indices = np.concatenate([gene_rows[gene] for gene in sampled_genes])
        sampled_y = y[indices]
        if len(np.unique(sampled_y)) != 2:
            continue
        values = _binary_metrics(sampled_y, p[indices])
        for metric in bootstrap_metrics:
            bootstrap_metrics[metric].append(values[metric])
    metrics["bootstrap_95_percent_gene_cluster_ci"] = {
        metric: (
            {
                "lower": float(np.quantile(values, 0.025)),
                "upper": float(np.quantile(values, 0.975)),
                "valid_replicates": len(values),
            }
            if values
            else {"lower": None, "upper": None, "valid_replicates": 0}
        )
        for metric, values in bootstrap_metrics.items()
    }
    metrics["bootstrap_seed"] = seed
    metrics["bootstrap_requested_replicates"] = bootstrap_replicates
    metrics["test_gene_count"] = len(gene_names)
    predicted = (p >= 0.5).astype(int)
    error_output: dict[str, dict[str, dict[str, int | float]]] = {}
    dimensions = {"gene": groups}
    if consequences is not None:
        dimensions["consequence"] = np.asarray(consequences, dtype=str)
    for dimension, values in dimensions.items():
        aggregates: dict[str, list[int]] = defaultdict(list)
        for index, value in enumerate(values):
            aggregates[str(value)].append(index)
        error_output[dimension] = {
            value: {
                "rows": len(indices),
                "errors": int(np.sum(predicted[indices] != y[indices])),
                "error_rate": float(np.mean(predicted[indices] != y[indices])),
            }
            for value, indices in sorted(aggregates.items())
        }
    metrics["error_analysis"] = error_output
    return metrics
