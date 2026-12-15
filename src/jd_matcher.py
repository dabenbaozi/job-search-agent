import os
import re
from .llm_client import complete_json_task
from .models import JobPosting, MatchAnalysis


def _mock_match(job: JobPosting, profile: dict) -> MatchAnalysis:
    jd_lower = (job.title + " " + job.jd_text).lower()
    jd_words = set(re.findall(r"[a-z0-9#+.]+", jd_lower))
    ai_keywords = {"agent", "agents", "llm", "guardrail", "guardrails", "orchestration", "eval", "evaluation", "ai"}
    is_ai = len(jd_words & ai_keywords) >= 2
    archetype = "AI_AGENT_INFRA" if is_ai else "DISTRIBUTED_SYSTEMS"

    all_skills = []
    for grp in profile.get("skills", {}).values():
        all_skills.extend(grp)

    matched_skills = []
    for s in all_skills:
        tokens = [t for t in re.findall(r"[a-z0-9#+.]+", s.lower()) if len(t) >= 2 and t not in {"and", "ops", "gen1", "gen2"}]
        if any(tok in jd_words or tok in jd_lower for tok in tokens):
            matched_skills.append(s)

    score = min(96, 66 + len(matched_skills) * 4)

    matched_exp_ids = [
        exp["id"]
        for exp in profile.get("experiences", [])
        if archetype in exp.get("tags", [])
    ]
    return MatchAnalysis(
        role_archetype=archetype,
        match_score=score,
        must_have_skills=matched_skills[:6] or ["Python", "Distributed Systems"],
        matched_experience_ids=matched_exp_ids,
        gaps_or_risks=["Confirm team-specific latency/scale expectations during recruiter screen"],
        rationale=f"Strong alignment on {archetype} with {len(matched_skills)} overlapping skill areas.",
    )


def analyze_jd_fit(job: JobPosting, profile: dict) -> MatchAnalysis:
    if os.getenv("USE_MOCK_LLM") == "1":
        return _mock_match(job, profile)

    system_prompt = (
        "You are a precise technical recruiting evaluator. Compare the job description against "
        "the candidate's grounded profile_bank. Return ONLY valid JSON matching keys: "
        "role_archetype ('AI_AGENT_INFRA' or 'DISTRIBUTED_SYSTEMS'), match_score (0-100 int), "
        "must_have_skills (list of str), matched_experience_ids (list of str from profile), "
        "gaps_or_risks (list of str), rationale (str)."
    )
    user_payload = {
        "job": job.model_dump(),
        "candidate_skills": profile.get("skills", {}),
        "candidate_experiences": [
            {"id": e["id"], "company": e["company"], "role": e["role"], "tags": e.get("tags", [])}
            for e in profile.get("experiences", [])
        ],
    }
    data = complete_json_task(system_prompt, user_payload, default_model="gemini-2.5-flash")
    return MatchAnalysis(**data)