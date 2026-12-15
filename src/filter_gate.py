from typing import Set
from .models import GateDecision, JobPosting


def evaluate_gate(
    job: JobPosting,
    existing_ids: Set[str],
    preferences: dict,
    exemption_cfg: dict,
) -> GateDecision:
    if job.job_id in existing_ids:
        return GateDecision(action="SKIP_DUPLICATE", reason="Already recorded in applications.csv")

    company_norm = job.company.strip().lower()
    for item in exemption_cfg.get("exempt_companies", []):
        names = [item["name"]] + item.get("aliases", [])
        if any(company_norm == n.strip().lower() for n in names):
            return GateDecision(
                action="HOLD_EXEMPT",
                reason=f"Target hold list: {item.get('reason', 'Deep apply later')}",
            )

    title_lower = job.title.lower()
    for bad_kw in preferences.get("excluded_title_keywords", []):
        if bad_kw.lower() in title_lower:
            return GateDecision(action="FILTER_OUT", reason=f"Excluded title keyword: {bad_kw}")

    min_sal = preferences.get("min_base_salary", 0)
    if job.base_salary_max is not None and job.base_salary_max < min_sal:
        return GateDecision(
            action="FILTER_OUT",
            reason=f"Max salary ${job.base_salary_max:,} below threshold ${min_sal:,}",
        )

    pref_locs = [loc.lower() for loc in preferences.get("preferred_locations", [])]
    if pref_locs and not any(loc in job.location.lower() for loc in pref_locs):
        return GateDecision(
            action="FILTER_OUT",
            reason=f"Location '{job.location}' not in preferred locations",
        )

    return GateDecision(action="PROCEED", reason="Passed deterministic gate checks")
