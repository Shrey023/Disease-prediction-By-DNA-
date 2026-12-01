from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Print the saved grouped evaluation report.")
    parser.add_argument("--report", required=True, help="Path to evaluation.json from a training run.")
    arguments = parser.parse_args()
    try:
        report_path = Path(arguments.report)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if not isinstance(report, dict) or "model_comparison" not in report:
            raise ValueError("Evaluation report is missing model_comparison.")
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"Could not read evaluation report: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
