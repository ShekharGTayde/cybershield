import argparse
import csv
import json
import math
import os
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline


ALLOWED_LABELS = {
    "PHISHING",
    "FINANCIAL_FRAUD",
    "MALWARE",
    "IDENTITY_THEFT",
    "SPAM",
    "SOCIAL_ENGINEERING",
    "ESPIONAGE",
    "OPSEC_RISK",
    "MALICIOUS_URL",
    "FAKE_EMAIL",
    "FAKE_CALL",
    "OTHER",
    "LEGITIMATE",
}


def read_dataset(path: Path) -> tuple[list[str], list[str]]:
    texts: list[str] = []
    labels: list[str] = []

    with path.open(newline="", encoding="utf-8-sig") as dataset_file:
        reader = csv.DictReader(dataset_file)
        if not reader.fieldnames or not {"text", "label"}.issubset(reader.fieldnames):
            raise ValueError("Dataset CSV must contain 'text' and 'label' columns")

        for row_number, row in enumerate(reader, start=2):
            text = (row.get("text") or "").strip()
            label = (row.get("label") or "").strip().upper()
            if not text:
                raise ValueError(f"Row {row_number} has empty text")
            if label not in ALLOWED_LABELS:
                raise ValueError(
                    f"Row {row_number} has unsupported label {label!r}; "
                    f"expected one of {', '.join(sorted(ALLOWED_LABELS))}"
                )
            texts.append(text)
            labels.append(label)

    if len(texts) < 10:
        raise ValueError("At least 10 labeled examples are required")

    counts = Counter(labels)
    underrepresented = {label: count for label, count in counts.items() if count < 2}
    if underrepresented:
        raise ValueError(f"Each label needs at least 2 examples: {underrepresented}")

    return texts, labels


def build_pipeline() -> Pipeline:
    return Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    ngram_range=(1, 2),
                    min_df=1,
                    max_features=100000,
                    strip_accents="unicode",
                    sublinear_tf=True,
                ),
            ),
            (
                "classifier",
                LogisticRegression(
                    max_iter=1000,
                    class_weight="balanced",
                    random_state=42,
                    solver="saga",
                ),
            ),
        ]
    )


def train(data_path: Path, output_path: Path) -> dict[str, object]:
    texts, labels = read_dataset(data_path)
    class_count = len(set(labels))
    test_count = max(math.ceil(len(texts) * 0.2), class_count)
    if test_count >= len(texts) - class_count + 1:
        raise ValueError("Dataset is too small for a stratified train/test split")

    train_texts, test_texts, train_labels, test_labels = train_test_split(
        texts,
        labels,
        test_size=test_count,
        random_state=42,
        stratify=labels,
    )
    evaluation_model = build_pipeline()
    evaluation_model.fit(train_texts, train_labels)
    metrics = classification_report(
        test_labels,
        evaluation_model.predict(test_texts),
        output_dict=True,
        zero_division=0,
    )

    final_model = build_pipeline()
    final_model.fit(texts, labels)
    model_version = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    artifact = {
        "pipeline": final_model,
        "model_version": model_version,
        "labels": sorted(set(labels)),
        "training_examples": len(texts),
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
        "training_examples": len(texts),
        "label_counts": dict(sorted(Counter(labels).items())),
        "holdout_metrics": metrics,
        "artifact": str(output_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the CyberShield incident text classifier")
    parser.add_argument("--data", type=Path, required=True, help="Labeled CSV with text,label columns")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "models" / "incident_classifier.joblib",
    )
    args = parser.parse_args()
    print(json.dumps(train(args.data, args.output), indent=2))


if __name__ == "__main__":
    main()
