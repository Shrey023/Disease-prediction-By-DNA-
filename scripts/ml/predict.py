from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import joblib
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ml.features import FEATURE_NAMES


def not_scored(reason: str) -> dict[str, Any]:
    return {"status": "not_scored", "reason": reason}


class ResearchModel:
    def __init__(self, model_dir: str | Path):
        artifact_dir = Path(model_dir)
        model_path = artifact_dir / "model.joblib"
        manifest_path = artifact_dir / "model.manifest.json"
        if not model_path.is_file() or not manifest_path.is_file():
            raise FileNotFoundError("The trained model artifact or manifest is not installed.")
        self.artifact = joblib.load(model_path)
        self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.pipeline = self.artifact["pipeline"]
        classifier = self.pipeline.named_steps["classifier"]
        import shap

        if classifier.__class__.__name__ == "LogisticRegression":
            self.explainer = shap.LinearExplainer(
                classifier,
                self.artifact["shap_background"],
            )
        else:
            self.explainer = shap.TreeExplainer(
                classifier,
                data=self.artifact["shap_background"],
            )

    def score(self, features: dict[str, Any]) -> dict[str, Any]:
        selected_features = self.artifact["feature_names"]
        row = np.asarray([[features.get(name) for name in selected_features]], dtype=object)
        raw_probability = float(self.pipeline.predict_proba(row)[0, 1])
        clipped_probability = np.clip(raw_probability, 1e-6, 1 - 1e-6)
        logit = np.log(clipped_probability / (1 - clipped_probability))
        calibrated_probability = float(
            self.artifact["calibrator"].predict_proba(np.asarray([[logit]]))[0, 1]
        )
        transformed = self.pipeline.named_steps["preprocessor"].transform(row)
        values = self.explainer.shap_values(transformed)
        if isinstance(values, list):
            values = values[1] if len(values) > 1 else values[0]
        contribution_values = np.asarray(values)
        if contribution_values.ndim == 3:
            contribution_values = contribution_values[0, :, 1]
        elif contribution_values.ndim == 2:
            contribution_values = contribution_values[0]
        names = self.artifact["shap_feature_names"]
        if len(names) != len(contribution_values):
            raise ValueError("SHAP output does not match the saved feature names.")

        contributions = [
            {
                "feature_name": name,
                "contribution": float(value),
                "direction": (
                    "toward_pathogenic_class"
                    if value > 0
                    else "toward_benign_class"
                    if value < 0
                    else "neutral"
                ),
            }
            for name, value in zip(names, contribution_values)
        ]
        contributions.sort(key=lambda item: abs(item["contribution"]), reverse=True)
        return {
            "status": "scored",
            "model_version": self.manifest["model_version"],
            "data_manifest_sha256": self.manifest["data_manifest_sha256"],
            "pathogenic_probability": calibrated_probability,
            "feature_contributions": contributions[:8],
            "explanation": (
                "Research prototype score only. SHAP contributions describe model behavior, "
                "not causation or clinical significance."
            ),
        }


def score_features(model_dir: str | Path, features: dict[str, Any]) -> dict[str, Any]:
    artifact_dir = Path(model_dir)
    model_path = artifact_dir / "model.joblib"
    manifest_path = artifact_dir / "model.manifest.json"
    if not model_path.is_file() or not manifest_path.is_file():
        return not_scored("A trained research model is not installed for this build.")
    return ResearchModel(artifact_dir).score(features)


def main() -> int:
    parser = argparse.ArgumentParser(description="Score one prepared feature record.")
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--features-json", required=True)
    arguments = parser.parse_args()
    try:
        features = json.loads(arguments.features_json)
        missing = set(FEATURE_NAMES) - set(features)
        if missing:
            raise ValueError(f"Missing features: {', '.join(sorted(missing))}")
        result = score_features(arguments.model_dir, features)
    except (OSError, ValueError, KeyError) as error:
        print(f"ML prediction failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
