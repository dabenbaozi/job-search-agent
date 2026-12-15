import json
import os
from openai import OpenAI
from .models import JobPosting, MatchAnalysis


def _mock_match(job: JobPosting, profile: dict) -> MatchAnalysis:
    jd_lower = (job.title + " " + job.jd_text).lower()
    ai_keywords = ["agent", "llm", "guardrail", "orchestration", "eval", "ai"]
    is_ai = sum(1 for k in ai_keywords if k in jd_lower) >= 2
    archetype = "AI_AGENT_INFRA" if is_ai else "DISTRIBUTED_SYSTEMS"

    all_skills = []
    for grp in profile.get("skills", {}).values():
        all_skills.extend(grp)

    matched_skills = [s for s in all_skills if any(tok in jd_lower for tok in s.lower().split())]
    score = min(96, 68 + len(matched_skills) * 4)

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

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set (or set USE_MOCK_LLM=1).")

    client = OpenAI(
        api_key=api_key,
        base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
    )
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")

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
    resp = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        temperature=0.1,
    )
    data = json.loads(resp.choices[0].message.content)
    return MatchAnalysis(**data)
