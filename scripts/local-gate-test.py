"""Local test of the registration gate with a good model and a weak model.

The limits are read from pipeline-definition.py.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def pipeline_definition():
    placeholders = ["bucket", "s3://bucket/data", "train-image", "serve-image", "role",
                    "group", "test", "ml.t3.large", "ml.t3.medium", "ml.t2.medium"]
    output = subprocess.run([sys.executable, str(ROOT / "scripts/pipeline-definition.py"), *placeholders],
                            check=True, capture_output=True, text=True).stdout
    return json.loads(output)


def evaluate_model(folder, version, weak):
    env = {**os.environ, "PROJECT_DATA_PATH": str(ROOT / "data/stock_items.csv"),
           "PROJECT_MODEL_DIR": str(folder), "PROJECT_MODEL_VERSION": version,
           "PROJECT_WEAK_MODEL": "true" if weak else "false"}
    subprocess.run([sys.executable, str(ROOT / "src/model/train.py")], env=env, check=True, capture_output=True)
    archive = folder / "model.tar.gz"
    with tarfile.open(archive, "w:gz") as output:
        for name in ("stockout_model.joblib", "model-version.txt"):
            output.add(folder / name, arcname=name)
    report = folder / "evaluation.json"
    subprocess.run([sys.executable, str(ROOT / "src/model/evaluate.py"), "--model", str(archive),
                    "--data", env["PROJECT_DATA_PATH"], "--report", str(report)], check=True, capture_output=True)
    return json.loads(report.read_text())


def apply_gate(definition, report):
    limits = {item["Name"]: item["DefaultValue"] for item in definition["Parameters"]}
    gate = next(step for step in definition["Steps"] if step["Type"] == "Condition")["Arguments"]
    checks = []
    for condition in gate["Conditions"]:
        assert condition["Type"] == "GreaterThanOrEqualTo"
        value = report
        for key in condition["LeftValue"]["Std:JsonGet"]["Path"].split("."):
            value = value[key]
        name = condition["LeftValue"]["Std:JsonGet"]["Path"].split(".")[1]
        limit = limits[condition["RightValue"]["Get"].removeprefix("Parameters.")]
        checks.append((name, value, limit, value >= limit))
    passed = all(check[3] for check in checks)
    step = (gate["IfSteps"] if passed else gate["ElseSteps"])[0]
    return checks, step


def run(version, weak):
    with TemporaryDirectory() as folder:
        report = evaluate_model(Path(folder), version, weak)
    checks, step = apply_gate(pipeline_definition(), report)
    return report, checks, step


def main():
    for version, weak in (("good-model", False), ("weak-model", True)):
        report, checks, step = run(version, weak)
        accuracy = report["binary_classification_metrics"]["accuracy"]["value"]
        print(f"\n{version}  (accuracy {accuracy:.2f}, not used by the gate)")
        for name, value, limit, ok in checks:
            print(f"  {name:<20} {value:.2f}  limit {limit:.2f}  {'PASS' if ok else 'FAIL'}")
        print(f"  Next pipeline step: {step['Name']}")
        if step["Type"] == "Fail":
            print(f"  {step['Arguments']['ErrorMessage']} Nothing is registered.")


if __name__ == "__main__":
    main()
