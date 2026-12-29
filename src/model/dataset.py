"""Load the data and split it. The seed is fixed so train and evaluate use the same split."""

import csv

from sklearn.model_selection import train_test_split

from features import FIELDS, build_features, clean_item


def split_items(path):
    with path.open(newline="", encoding="utf-8") as data:
        rows = list(csv.DictReader(data))
    features = [build_features(clean_item({name: float(row[name]) for name in FIELDS})) for row in rows]
    labels = [row["risk"] for row in rows]
    return train_test_split(features, labels, test_size=0.25, random_state=42, stratify=labels)
