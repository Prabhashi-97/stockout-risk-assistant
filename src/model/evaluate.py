"""Score a trained model archive on the held-out items."""

import argparse
import json
from pathlib import Path
import tarfile

import joblib
from sklearn.metrics import accuracy_score, precision_score, recall_score

from dataset import split_items


def archive_member(archive, name):
    for member in archive.getmembers():
        if member.isfile() and member.name.removeprefix("./") == name:
            return archive.extractfile(member)
    raise ValueError(f"Missing {name} in model archive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    with tarfile.open(args.model, "r:gz") as archive:
        with archive_member(archive, "stockout_model.joblib") as model_file:
            model = joblib.load(model_file)
        with archive_member(archive, "model-version.txt") as version_file:
            version = version_file.read().decode().strip()

    _, x_test, _, y_test = split_items(args.data)
    predicted = model.predict(x_test)
    scoring = {"pos_label": "high", "zero_division": 0}
    result = {
        "modelVersion": version,
        "test_count": len(y_test),
        "high_risk_count": y_test.count("high"),
        "binary_classification_metrics": {
            "high_risk_recall": {"value": float(recall_score(y_test, predicted, **scoring))},
            "high_risk_precision": {"value": float(precision_score(y_test, predicted, **scoring))},
            "accuracy": {"value": float(accuracy_score(y_test, predicted))},
        },
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
