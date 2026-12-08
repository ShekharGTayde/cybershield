import argparse
import csv
import io
import urllib.request
import zipfile
from pathlib import Path


DATASET_URL = "https://archive.ics.uci.edu/static/public/967/phiusiil+phishing+url+dataset.zip"


def download_dataset(output_path: Path) -> int:
    request = urllib.request.Request(
        DATASET_URL,
        headers={"User-Agent": "CyberShield-URL-classifier/1.0"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        archive_bytes = response.read()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        dataset_name = next(
            (name for name in archive.namelist() if Path(name).name.lower().endswith(".csv")),
            None,
        )
        if dataset_name is None:
            raise ValueError("UCI archive does not contain a CSV dataset")

        with archive.open(dataset_name) as input_bytes:
            input_file = io.TextIOWrapper(input_bytes, encoding="utf-8-sig", newline="")
            reader = csv.DictReader(input_file)
            if not reader.fieldnames:
                raise ValueError("UCI URL dataset has no column headers")
            columns = {name.strip().lower(): name for name in reader.fieldnames}
            if "url" not in columns or "label" not in columns:
                raise ValueError("UCI URL dataset must contain URL and label columns")

            count = 0
            with output_path.open("w", newline="", encoding="utf-8") as output_file:
                writer = csv.DictWriter(output_file, fieldnames=["url", "label"])
                writer.writeheader()
                for row_number, row in enumerate(reader, start=2):
                    url = (row.get(columns["url"]) or "").strip()
                    source_label = (row.get(columns["label"]) or "").strip()
                    if not url or source_label not in {"0", "1"}:
                        raise ValueError(f"Unexpected URL or label at row {row_number}")
                    writer.writerow(
                        {
                            "url": url,
                            "label": "PHISHING" if source_label == "0" else "LEGITIMATE",
                        }
                    )
                    count += 1

    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Download and normalize the UCI PhiUSIIL URL dataset")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "data" / "phiusiil_urls.csv",
    )
    args = parser.parse_args()
    count = download_dataset(args.output)
    print(f"Wrote {count} labeled URLs to {args.output}")


if __name__ == "__main__":
    main()
