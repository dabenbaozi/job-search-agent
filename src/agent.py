import json
import re
import sys
from pathlib import Path
import yaml

from .filter_gate import evaluate_gate
from .jd_matcher import analyze_jd_fit
from .ledger import ApplicationLedger
from .models import JobPosting
from .profile_sync import run_profile_sync
from .resume_builder import build_tailored_resume, export_resume_docx, _verify_factuality_guardrail

BASE_DIR = Path(__file__).resolve().parent.parent


def _slugify(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()


def load_yaml(rel_path: str) -> dict:
    return yaml.safe_load((BASE_DIR / rel_path).read_text(encoding="utf-8-sig"))


def run_pipeline() -> None:
    preferences = load_yaml("config/preferences.yaml")
    exemption_cfg = load_yaml("config/exemption_list.yaml")
    profile = load_yaml("config/profile_bank.yaml")

    jobs_raw = json.loads((BASE_DIR / "data/sample_jobs.json").read_text(encoding="utf-8-sig"))
    jobs = [JobPosting(**item) for item in jobs_raw]

    ledger = ApplicationLedger(BASE_DIR / "data/applications.csv")
    existing_ids = ledger.existing_job_ids()

    for job in jobs:
        print(f"\n=== Processing [{job.job_id}] {job.company} â€” {job.title} ===")
        gate = evaluate_gate(job, existing_ids, preferences, exemption_cfg)
        print(f"[Gate] {gate.action}: {gate.reason}")

        sal_str = (
            f"${job.base_salary_min:,}-${job.base_salary_max:,}"
            if job.base_salary_min and job.base_salary_max
            else "N/A"
        )

        if gate.action == "SKIP_DUPLICATE":
            continue

        if gate.action == "HOLD_EXEMPT":
            ledger.upsert(
                {
                    "job_id": job.job_id,
                    "company": job.company,
                    "title": job.title,
                    "location": job.location,
                    "salary_range": sal_str,
                    "status": "HELD_FOR_DEEP_APPLY",
                    "notes": gate.reason,
                    "url": job.url,
                }
            )
            continue

        if gate.action == "FILTER_OUT":
            ledger.upsert(
                {
                    "job_id": job.job_id,
                    "company": job.company,
                    "title": job.title,
                    "location": job.location,
                    "salary_range": sal_str,
                    "status": "FILTERED_OUT",
                    "notes": gate.reason,
                    "url": job.url,
                }
            )
            continue

        match = analyze_jd_fit(job, profile)
        print(
            f"[Match] score={match.match_score}, archetype={match.role_archetype}, "
            f"skills={match.must_have_skills}"
        )

        if match.match_score < preferences.get("min_match_score", 65):
            ledger.upsert(
                {
                    "job_id": job.job_id,
                    "company": job.company,
                    "title": job.title,
                    "location": job.location,
                    "salary_range": sal_str,
                    "status": "LOW_MATCH",
                    "match_score": match.match_score,
                    "role_archetype": match.role_archetype,
                    "notes": match.rationale,
                    "url": job.url,
                }
            )
            continue

        resume = build_tailored_resume(job, match, profile)
        filename = f"{job.job_id}_{_slugify(job.company)}_{_slugify(job.title)}.docx"
        out_path = BASE_DIR / "outputs/resumes" / filename
        export_resume_docx(resume, profile, out_path)
        print(f"[Resume] Saved -> {out_path.relative_to(BASE_DIR)} ({resume.guardrail_notes})")

        ledger.upsert(
            {
                "job_id": job.job_id,
                "company": job.company,
                "title": job.title,
                "location": job.location,
                "salary_range": sal_str,
                "status": "RESUME_READY",
                "match_score": match.match_score,
                "role_archetype": match.role_archetype,
                "resume_docx_path": str(out_path.relative_to(BASE_DIR)),
                "notes": match.rationale,
                "url": job.url,
            }
        )

    ledger.save()
    print("\n[Done] Updated data/applications.csv")


def run_self_tests() -> None:
    profile = load_yaml("config/profile_bank.yaml")
    ok, msg = _verify_factuality_guardrail(
        ["Delivered zero regressions across distributed services from 2022 to 2026."], profile
    )
    assert ok, f"Expected valid baseline text to pass: {msg}"
    print(f"[PASS] Factuality guardrail allowed verified facts: {msg}")

    bad_ok, bad_msg = _verify_factuality_guardrail(
        ["Reduced latency by 99.9% and saved $5000000 annually."], profile
    )
    assert not bad_ok, "Expected fabricated metrics to be blocked"
    print(f"[PASS] Factuality guardrail blocked fabricated metrics: {bad_msg}")


if __name__ == "__main__":
    if "--test-guard" in sys.argv:
        run_self_tests()
        sys.exit(0)
    if "--sync-profile" in sys.argv:
        run_profile_sync(
            input_dir=BASE_DIR / "inputs/ResumeMaterials",
            profile_path=BASE_DIR / "config/profile_bank.yaml",
            preview_only="--preview" in sys.argv,
            auto_approve_all="--yes" in sys.argv,
        )
        sys.exit(0)
    run_pipeline()