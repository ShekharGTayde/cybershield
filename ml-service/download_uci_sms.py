import argparse
import csv
import io
import urllib.request
import zipfile
from pathlib import Path


DATASET_URL = "https://archive.ics.uci.edu/static/public/228/sms+spam+collection.zip"


def download_dataset(output_path: Path) -> int:
    request = urllib.request.Request(
        DATASET_URL,
        headers={"User-Agent": "CyberShield-ML-training/1.0"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        archive_bytes = response.read()

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        dataset_name = next(
            (name for name in archive.namelist() if Path(name).name == "SMSSpamCollection"),
            None,
        )
        if dataset_name is None:
            raise ValueError("UCI archive does not contain SMSSpamCollection")
        dataset_text = archive.read(dataset_name).decode("utf-8")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=["text", "label"])
        writer.writeheader()
        count = 0
        for row_number, row in enumerate(csv.reader(io.StringIO(dataset_text), delimiter="\t"), start=1):
            if len(row) != 2:
                raise ValueError(f"Unexpected UCI dataset row format at row {row_number}")
            source_label, text = row
            if source_label not in {"ham", "spam"} or not text.strip():
                raise ValueError(f"Unexpected UCI dataset content at row {row_number}")
            writer.writerow(
                {
                    "text": text.strip(),
                    "label": "OTHER" if source_label == "ham" else "SPAM",
                }
            )
            count += 1

    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Download and normalize UCI SMS Spam Collection")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "data" / "uci_sms_spam.csv",
    )
    args = parser.parse_args()
    count = download_dataset(args.output)
    print(f"Wrote {count} labeled SMS messages to {args.output}")


if __name__ == "__main__":
    main()
