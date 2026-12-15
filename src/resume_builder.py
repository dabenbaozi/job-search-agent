import json
import os
import re
from pathlib import Path
from docx import Document
from docx.shared import Pt
from openai import OpenAI
from .models import JobPosting, MatchAnalysis, TailoredResume


def _verify_factuality_guardrail(draft_texts: list[str], profile: dict) -> tuple[bool, str]:
    """防幻觉护栏：检查生成文本中是否出现未在 profile_bank 中登记的数字/年份指标。"""
    allowed_tokens = set(str(m) for m in profile.get("allowed_metrics", []))
    combined = " ".join(draft_texts)
    found_numbers = set(re.findall(r"\b\d+(?:\.\d+)?%?\b", combined))
    unauthorized = sorted(found_numbers - allowed_tokens)
    if unauthorized:
        return False, f"Blocked ungrounded numeric claims not in profile_bank: {unauthorized}"
    return True, "All numeric facts verified against profile_bank.yaml"


def _tailor_bullets_with_llm(job: JobPosting, bullets: list[str], allowed_metrics: list[str]) -> list[str]:
    if os.getenv("USE_MOCK_LLM") == "1":
        return bullets

    client = OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
    )
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")
    prompt = (
        "Lightly align the phrasing of these resume bullets to match keywords in the target JD. "
        "STRICT RULE: Do NOT invent any new experience, tool, company, or number. "
        f"Allowed numbers only: {allowed_metrics}. Return JSON: {{\"bullets\": [...]}}."
    )
    resp = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps({"jd": job.jd_text, "bullets": bullets})},
        ],
        temperature=0.1,
    )
    parsed = json.loads(resp.choices[0].message.content)
    return parsed.get("bullets", bullets)


def _rank_bullets_for_jd(job: JobPosting, bullets: list[str]) -> list[str]:
    """按 JD 关键词重叠度对 Bullet 做轻量排序，保持原相对顺序作平手决胜。"""
    jd_tokens = {w.lower() for w in re.findall(r"[a-zA-Z0-9_-]{3,}", job.jd_text)}
    scored = []
    for idx, b in enumerate(bullets):
        b_tokens = {w.lower() for w in re.findall(r"[a-zA-Z0-9_-]{3,}", b)}
        overlap = len(jd_tokens & b_tokens)
        scored.append((-overlap, idx, b))
    scored.sort()
    return [item[2] for item in scored]


def build_tailored_resume(job: JobPosting, match: MatchAnalysis, profile: dict) -> TailoredResume:
    archetype = match.role_archetype
    summary = profile["summaries"].get(archetype) or next(iter(profile["summaries"].values()))

    skills_cfg = profile.get("skills", {})
    if archetype == "AI_AGENT_INFRA":
        ordered_groups = ["ai_and_agents", "governance_security_and_ops", "distributed_and_data"]
    else:
        ordered_groups = ["distributed_and_data", "governance_security_and_ops", "ai_and_agents"]

    skills_section = []
    for grp in ordered_groups:
        if grp in skills_cfg:
            label = grp.replace("_", " ").title()
            skills_section.append(f"{label}: {', '.join(skills_cfg[grp])}")

    selected_experiences = []
    all_generated_texts = [summary]

    for exp in profile.get("experiences", []):
        if exp["id"] in match.matched_experience_ids or not match.matched_experience_ids:
            raw_bullets = _rank_bullets_for_jd(job, [b["text"] for b in exp.get("bullets", [])])
            tailored_bullets = _tailor_bullets_with_llm(
                job, raw_bullets, profile.get("allowed_metrics", [])
            )
            all_generated_texts.extend(tailored_bullets)
            selected_experiences.append(
                {
                    "company": exp["company"],
                    "role": exp["role"],
                    "period": exp["period"],
                    "location": exp["location"],
                    "bullets": tailored_bullets,
                }
            )

    selected_projects = []
    for proj in profile.get("projects", []):
        proj_tags = proj.get("tags", [])
        if archetype == "AI_AGENT_INFRA" or archetype in proj_tags:
            p_bullets = [b["text"] for b in proj.get("bullets", [])]
            all_generated_texts.extend(p_bullets)
            selected_projects.append(
                {
                    "name": proj["name"],
                    "bullets": p_bullets,
                }
            )

    education = profile.get("education", [])

    passed, notes = _verify_factuality_guardrail(all_generated_texts, profile)
    if not passed:
        selected_experiences = []
        selected_projects = []
        for exp in profile.get("experiences", []):
            if exp["id"] in match.matched_experience_ids or not match.matched_experience_ids:
                selected_experiences.append(
                    {
                        "company": exp["company"],
                        "role": exp["role"],
                        "period": exp["period"],
                        "location": exp["location"],
                        "bullets": [b["text"] for b in exp.get("bullets", [])],
                    }
                )
        for proj in profile.get("projects", []):
            if archetype == "AI_AGENT_INFRA" or archetype in proj.get("tags", []):
                selected_projects.append(
                    {
                        "name": proj["name"],
                        "bullets": [b["text"] for b in proj.get("bullets", [])],
                    }
                )
        passed = True
        notes = f"{notes} -> Auto-reverted to verified baseline bullets."

    return TailoredResume(
        target_company=job.company,
        target_role=job.title,
        role_archetype=archetype,
        summary=summary.strip(),
        skills_section=skills_section,
        selected_experiences=selected_experiences,
        selected_projects=selected_projects,
        education=education,
        guardrail_passed=passed,
        guardrail_notes=notes,
    )


def _format_linkedin_url(linkedin_val: str | None) -> str | None:
    if not linkedin_val:
        return None
    s = linkedin_val.strip()
    if s.startswith("http://") or s.startswith("https://"):
        return s
    return f"https://www.{s}" if not s.startswith("www.") else f"https://{s}"


def export_resume_docx(resume: TailoredResume, profile: dict, output_path: Path) -> Path:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    cand = profile["candidate"]
    p_name = doc.add_paragraph()
    r_name = p_name.add_run(cand["name"])
    r_name.bold = True
    r_name.font.size = Pt(16)

    contact_tokens = []
    if cand.get("location"):
        contact_tokens.append(str(cand["location"]))
    if cand.get("email"):
        contact_tokens.append(str(cand["email"]))
    linkedin_url = _format_linkedin_url(cand.get("linkedin"))
    if linkedin_url:
        contact_tokens.append(f"LinkedIn: {linkedin_url}")
    if cand.get("github"):
        contact_tokens.append(f"GitHub: {cand['github']}")
    if cand.get("work_authorization"):
        contact_tokens.append(str(cand["work_authorization"]))

    p_contact = doc.add_paragraph()
    if contact_tokens:
        p_contact.add_run(" | ".join(contact_tokens))

    doc.add_heading("SUMMARY", level=2)
    doc.add_paragraph(resume.summary)

    doc.add_heading("TECHNICAL SKILLS", level=2)
    for line in resume.skills_section:
        doc.add_paragraph(line, style="List Bullet")

    doc.add_heading("EXPERIENCE", level=2)
    for exp in resume.selected_experiences:
        p_hdr = doc.add_paragraph()
        r_role = p_hdr.add_run(f"{exp['role']} — {exp['company']}")
        r_role.bold = True
        p_hdr.add_run(f"  ({exp['period']} | {exp['location']})")
        for b in exp["bullets"]:
            doc.add_paragraph(b, style="List Bullet")

    if resume.selected_projects:
        doc.add_heading("PROJECTS", level=2)
        for proj in resume.selected_projects:
            p_proj = doc.add_paragraph()
            r_proj = p_proj.add_run(proj["name"])
            r_proj.bold = True
            for b in proj["bullets"]:
                doc.add_paragraph(b, style="List Bullet")

    if resume.education:
        doc.add_heading("EDUCATION", level=2)
        for edu in resume.education:
            p_edu = doc.add_paragraph()
            r_sch = p_edu.add_run(f"{edu['degree']} — {edu['school']}")
            r_sch.bold = True
            meta = " | ".join(x for x in [edu.get("location"), edu.get("period")] if x)
            if meta:
                p_edu.add_run(f"  ({meta})")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path