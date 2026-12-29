"""Train the stock-out risk model and save it with its release version."""

import os
from pathlib import Path
import tarfile

import joblib
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from dataset import split_items


def main():
    data_path = Path(os.environ.get("PROJECT_DATA_PATH", "data/stock_items.csv"))
    model_dir = Path(os.environ.get("PROJECT_MODEL_DIR", "artifacts"))
    version = os.environ.get("PROJECT_MODEL_VERSION", "local")
    x_train, _, y_train, _ = split_items(data_path)

    if os.environ.get("PROJECT_WEAK_MODEL") == "true":
        # weak model for the local gate test, always says low
        model = DummyClassifier(strategy="constant", constant="low")
    else:
        # balanced because there are fewer high-risk items
        model = make_pipeline(
            StandardScaler(),
            LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42),
        )
    model.fit(x_train, y_train)

    model_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_dir / "stockout_model.joblib")
    (model_dir / "model-version.txt").write_text(f"{version}\n", encoding="utf-8")
    archive_path = os.environ.get("PROJECT_MODEL_ARCHIVE")
    if archive_path:
        # a processing job does not pack the model by itself
        Path(archive_path).parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive_path, "w:gz") as archive:
            for name in ("stockout_model.joblib", "model-version.txt"):
                archive.add(model_dir / name, arcname=name)
    print(f"Trained on {len(x_train)} items. Saved release {version} to {model_dir}")


if __name__ == "__main__":
    main()
