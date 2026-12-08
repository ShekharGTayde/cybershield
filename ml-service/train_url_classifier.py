import argparse
import csv
import json
import os
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import joblib
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report
from sklearn.model_selection import StratifiedGroupKFold

from app.url_features import (
    URL_FEATURE_NAMES,
    classify_url,
    extract_url_features,
    extract_url_hostname,
    has_strong_url_indicators,
)


ALLOWED_LABELS = {"PHISHING", "LEGITIMATE"}


def read_dataset(path: Path) -> tuple[list[list[int]], list[str], list[str], list[bool]]:
    features: list[list[int]] = []
    labels: list[str] = []
    groups: list[str] = []
    strong_signals: list[bool] = []

    with path.open(newline="", encoding="utf-8-sig") as dataset_file:
        reader = csv.DictReader(dataset_file)
        if not reader.fieldnames:
            raise ValueError("Dataset CSV must contain url,label columns")
        columns = {name.strip().lower(): name for name in reader.fieldnames}
        if "url" not in columns or "label" not in columns:
            raise ValueError("Dataset CSV must contain url,label columns")

        for row_number, row in enumerate(reader, start=2):
            url = (row.get(columns["url"]) or "").strip()
            label = (row.get(columns["label"]) or "").strip().upper()
            if label not in ALLOWED_LABELS:
                raise ValueError(f"Row {row_number} has unsupported label {label!r}")
            try:
                extracted = extract_url_features(url)
                hostname = extract_url_hostname(url)
            except ValueError as error:
                raise ValueError(f"Row {row_number} has an invalid URL: {error}") from error
            features.append([extracted[name] for name in URL_FEATURE_NAMES])
            labels.append(label)
            groups.append(hostname)
            strong_signals.append(has_strong_url_indicators(extracted))

    label_counts = Counter(labels)
    if len(features) < 10 or set(label_counts) != ALLOWED_LABELS:
        raise ValueError("Dataset needs at least 10 URLs and examples from both labels")
    if min(label_counts.values()) < 2:
        raise ValueError("Each label needs at least two examples")

    return features, labels, groups, strong_signals


def build_classifier() -> RandomForestClassifier:
    return RandomForestClassifier(
        n_estimators=100,
        max_depth=10,
        max_features="sqrt",
        min_samples_leaf=40,
        n_jobs=-1,
        random_state=42,
    )


def train(data_path: Path, output_path: Path) -> dict[str, object]:
    features, labels, groups, strong_signals = read_dataset(data_path)
    split = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
    train_indices, test_indices = next(split.split(features, labels, groups))
    train_features = [features[index] for index in train_indices]
    test_features = [features[index] for index in test_indices]
    train_labels = [labels[index] for index in train_indices]
    test_labels = [labels[index] for index in test_indices]
    test_strong_signals = [strong_signals[index] for index in test_indices]

    evaluation_model = build_classifier()
    evaluation_model.fit(train_features, train_labels)
    probabilities = evaluation_model.predict_proba(test_features)
    phishing_index = list(evaluation_model.classes_).index("PHISHING")
    confidence_threshold = float(os.environ.get("URL_MODEL_CONFIDENCE_THRESHOLD", "0.6"))
    predictions = [
        classify_url(probability[phishing_index], has_signal, confidence_threshold)
        for probability, has_signal in zip(probabilities, test_strong_signals)
    ]
    metrics = classification_report(
        test_labels,
        predictions,
        labels=["PHISHING", "LEGITIMATE", "UNKNOWN"],
        output_dict=True,
        zero_division=0,
    )

    final_model = build_classifier()
    final_model.fit(features, labels)
    model_version = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    artifact = {
        "model": final_model,
        "model_version": model_version,
        "feature_names": URL_FEATURE_NAMES,
        "training_examples": len(features),
        "label_counts": dict(sorted(Counter(labels).items())),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=output_path.parent,
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        delete=False,
    ) as temporary_file:
        temporary_path = Path(temporary_file.name)
    try:
        joblib.dump(artifact, temporary_path)
        os.replace(temporary_path, output_path)
    finally:
        temporary_path.unlink(missing_ok=True)

    return {
        "model_version": model_version,
        "training_examples": len(features),
        "label_counts": dict(sorted(Counter(labels).items())),
        "holdout_metrics": metrics,
        "classification_coverage": round(
            sum(label != "UNKNOWN" for label in predictions) / len(predictions),
            4,
        ),
        "artifact": str(output_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the CyberShield URL Random Forest classifier")
    parser.add_argument("--data", type=Path, required=True, help="CSV with url,label columns")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "models" / "url_classifier.joblib",
    )
    args = parser.parse_args()
    print(json.dumps(train(args.data, args.output), indent=2))


if __name__ == "__main__":
    main()
