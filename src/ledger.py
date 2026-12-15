import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Set

CSV_HEADERS = [
    "job_id",
    "company",
    "title",
    "location",
    "salary_range",
    "status",
    "match_score",
    "role_archetype",
    "resume_docx_path",
    "notes",
    "url",
    "updated_at",
]


class ApplicationLedger:
    def __init__(self, csv_path: Path):
        self.csv_path = csv_path
        self.rows: Dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self.csv_path.exists():
            return
        with self.csv_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get("job_id"):
                    self.rows[row["job_id"]] = row

    def existing_job_ids(self) -> Set[str]:
        return set(self.rows.keys())

    def upsert(self, record: dict) -> None:
        record["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        full_row = {h: record.get(h, "") for h in CSV_HEADERS}
        self.rows[record["job_id"]] = full_row

    def save(self) -> None:
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        with self.csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
            writer.writeheader()
            for row in self.rows.values():
                writer.writerow(row)
