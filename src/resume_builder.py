import json
import os
import re
import subprocess
import sys
from pathlib import Path
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from openai import OpenAI
from .models import JobPosting, MatchAnalysis, TailoredResume

DEFAULT_EXPERIENCE_BULLETS = 3
DEFAULT_PROJECT_BULLETS = 2
DEFAULT_PROJECTS = 2
DEFAULT_EDUCATION = 2
MIN_TARGET_CHARS = 1550
MAX_BULLET_CHARS = 220

DEFAULT_FONT_NAME = "Calibri"
COLOR_PRIMARY = RGBColor(0x1F, 0x4E, 0x79)
COLOR_BODY = RGBColor(0x22, 0x22, 0x22)
COLOR_MUTED = RGBColor(0x55, 0x55, 0x55)
BORDER_HEX = "1F4E79"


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
        "Keep the total resume fitting on ONE single page. "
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


def _rank_bullets_for_jd(job: JobPosting, bullets: list[str], max_items: int) -> list[str]:
    """按 JD 关键词重叠度挑选 Top-N Bullet，并限制单条长度。"""
    jd_tokens = {w.lower() for w in re.findall(r"[a-zA-Z0-9_-]{3,}", job.jd_text)}
    scored = []
    for idx, b in enumerate(bullets):
        b_tokens = {w.lower() for w in re.findall(r"[a-zA-Z0-9_-]{3,}", b)}
        overlap = len(jd_tokens & b_tokens)
        scored.append((-overlap, idx, b))
    scored.sort()

    picked = []
    for _, _, b in scored[:max_items]:
        trimmed = b.strip()
        if len(trimmed) > MAX_BULLET_CHARS:
            trimmed = trimmed[: MAX_BULLET_CHARS - 3].rsplit(" ", 1)[0].rstrip(",;.") + "..."
        picked.append(trimmed)
    return picked


def _estimate_resume_chars(summary: str, skills: list[str], exps: list[dict], projs: list[dict], edus: list[dict]) -> int:
    total = len(summary) + sum(len(s) for s in skills)
    for e in exps:
        total += len(e.get("company", "")) + len(e.get("role", "")) + len(e.get("period", ""))
        total += sum(len(b) for b in e.get("bullets", []))
    for p in projs:
        total += len(p.get("name", "")) + sum(len(b) for b in p.get("bullets", []))
    for ed in edus:
        total += len(ed.get("school", "")) + len(ed.get("degree", ""))
    return total


def _skill_group_label(grp: str) -> str:
    mapping = {
        "ai_and_agents": "AI & Agentic Systems",
        "distributed_and_data": "Cloud, Data & Infra",
        "governance_security_and_ops": "Governance, Security & Ops",
    }
    return mapping.get(grp, grp.replace("_", " ").title())


def build_tailored_resume(
    job: JobPosting,
    match: MatchAnalysis,
    profile: dict,
    exp_bullets_limit: int = DEFAULT_EXPERIENCE_BULLETS,
    proj_bullets_limit: int = DEFAULT_PROJECT_BULLETS,
    projects_limit: int = DEFAULT_PROJECTS,
) -> TailoredResume:
    archetype = match.role_archetype
    summary = (profile["summaries"].get(archetype) or next(iter(profile["summaries"].values()))).strip()

    skills_cfg = profile.get("skills", {})
    if archetype == "AI_AGENT_INFRA":
        ordered_groups = ["ai_and_agents", "governance_security_and_ops", "distributed_and_data"]
    else:
        ordered_groups = ["distributed_and_data", "governance_security_and_ops", "ai_and_agents"]

    skills_section = []
    for grp in ordered_groups:
        if grp in skills_cfg:
            skills_section.append(f"{_skill_group_label(grp)}: {', '.join(skills_cfg[grp])}")

    cur_exp_bullets = exp_bullets_limit
    cur_proj_bullets = proj_bullets_limit
    cur_projects = projects_limit

    def _assemble():
        exps_out = []
        texts_out = [summary]
        for exp in profile.get("experiences", []):
            if exp["id"] in match.matched_experience_ids or not match.matched_experience_ids:
                ranked = _rank_bullets_for_jd(job, [b["text"] for b in exp.get("bullets", [])], cur_exp_bullets)
                tailored = _tailor_bullets_with_llm(job, ranked, profile.get("allowed_metrics", []))
                texts_out.extend(tailored)
                exps_out.append(
                    {
                        "company": exp["company"],
                        "role": exp["role"],
                        "period": exp["period"],
                        "location": exp["location"],
                        "bullets": tailored,
                    }
                )

        projs_out = []
        for proj in profile.get("projects", []):
            proj_tags = proj.get("tags", [])
            if archetype == "AI_AGENT_INFRA" or archetype in proj_tags:
                p_bullets = _rank_bullets_for_jd(job, [b["text"] for b in proj.get("bullets", [])], cur_proj_bullets)
                texts_out.extend(p_bullets)
                projs_out.append({"name": proj["name"], "bullets": p_bullets})
                if len(projs_out) >= cur_projects:
                    break

        edus_out = profile.get("education", [])[:DEFAULT_EDUCATION]
        return exps_out, projs_out, edus_out, texts_out

    selected_experiences, selected_projects, education, all_generated_texts = _assemble()

    # 若内容偏少（不满 1 页），自动放宽 Bullet 上限从经历/项目库补充真实条目
    while _estimate_resume_chars(summary, skills_section, selected_experiences, selected_projects, education) < MIN_TARGET_CHARS:
        grew = False
        max_avail_exp = max((len(e.get("bullets", [])) for e in profile.get("experiences", [])), default=0)
        max_avail_proj = max((len(p.get("bullets", [])) for p in profile.get("projects", [])), default=0)
        if cur_exp_bullets < max_avail_exp:
            cur_exp_bullets += 1
            grew = True
        elif cur_proj_bullets < max_avail_proj:
            cur_proj_bullets += 1
            grew = True
        elif cur_projects < len(profile.get("projects", [])):
            cur_projects += 1
            grew = True
        if not grew:
            break
        selected_experiences, selected_projects, education, all_generated_texts = _assemble()

    passed, notes = _verify_factuality_guardrail(all_generated_texts, profile)
    if not passed:
        cur_exp_bullets = DEFAULT_EXPERIENCE_BULLETS
        cur_proj_bullets = DEFAULT_PROJECT_BULLETS
        cur_projects = DEFAULT_PROJECTS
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
                        "bullets": _rank_bullets_for_jd(job, [b["text"] for b in exp.get("bullets", [])], cur_exp_bullets),
                    }
                )
        for proj in profile.get("projects", []):
            if archetype == "AI_AGENT_INFRA" or archetype in proj.get("tags", []):
                selected_projects.append(
                    {
                        "name": proj["name"],
                        "bullets": _rank_bullets_for_jd(job, [b["text"] for b in proj.get("bullets", [])], cur_proj_bullets),
                    }
                )
                if len(selected_projects) >= cur_projects:
                    break
        passed = True
        notes = f"{notes} -> Auto-reverted to verified baseline bullets."

    return TailoredResume(
        target_company=job.company,
        target_role=job.title,
        role_archetype=archetype,
        summary=summary,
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


def _add_bottom_border(paragraph, color_hex: str) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color_hex)
    pBdr.append(bottom)
    pPr.append(pBdr)


def _add_run_styled(
    paragraph,
    text: str,
    size_pt: float,
    color: RGBColor,
    bold: bool = False,
    italic: bool = False,
    font_name: str = DEFAULT_FONT_NAME,
):
    run = paragraph.add_run(text)
    run.bold = bold
    run.italic = italic
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.font.color.rgb = color
    return run


def _try_get_word_page_count(docx_path: Path) -> int | None:
    """若本机安装了 Microsoft Word（Windows COM），尝试获取实际渲染页数。"""
    if sys.platform != "win32":
        return None
    ps_cmd = (
        "$word = New-Object -ComObject Word.Application; "
        "$word.Visible = $false; "
        "$doc = $word.Documents.Open('" + str(docx_path.resolve()).replace("'", "''") + "', $true, $true); "
        "$doc.Repaginate(); "
        "$pages = $doc.ComputeStatistics(2); "
        "$doc.Close($false); "
        "$word.Quit(); "
        "Write-Output $pages"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=20,
        )
        out = (proc.stdout or "").strip().splitlines()
        if out and out[-1].strip().isdigit():
            return int(out[-1].strip())
    except Exception:
        return None
    return None


def _write_docx_once(
    resume: TailoredResume,
    profile: dict,
    output_path: Path,
    exp_bullets_cap: int,
    proj_bullets_cap: int,
    projects_cap: int,
) -> None:
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.45)
        section.bottom_margin = Inches(0.45)
        section.left_margin = Inches(0.55)
        section.right_margin = Inches(0.55)

    for style_name in ("Normal", "List Bullet"):
        if style_name in doc.styles:
            st = doc.styles[style_name]
            st.font.name = DEFAULT_FONT_NAME
            st.font.size = Pt(9.5)
            st.font.color.rgb = COLOR_BODY
            st.paragraph_format.space_before = Pt(0)
            st.paragraph_format.space_after = Pt(1.5)
            st.paragraph_format.line_spacing = 1.05

    cand = profile["candidate"]
    p_name = doc.add_paragraph()
    p_name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_name.paragraph_format.space_after = Pt(1.5)
    _add_run_styled(p_name, str(cand["name"]).upper(), size_pt=15.0, color=COLOR_PRIMARY, bold=True)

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
    p_contact.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_contact.paragraph_format.space_after = Pt(4)
    if contact_tokens:
        _add_run_styled(p_contact, " | ".join(contact_tokens), size_pt=8.5, color=COLOR_MUTED)

    def _add_sec_heading(title: str) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(2)
        _add_run_styled(p, title, size_pt=10.5, color=COLOR_PRIMARY, bold=True)
        _add_bottom_border(p, BORDER_HEX)

    _add_sec_heading("SUMMARY")
    p_sum = doc.add_paragraph()
    p_sum.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_sum.paragraph_format.space_after = Pt(2)
    _add_run_styled(p_sum, resume.summary, size_pt=9.5, color=COLOR_BODY)

    _add_sec_heading("TECHNICAL SKILLS")
    for line in resume.skills_section:
        p = doc.add_paragraph(style="List Bullet")
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.space_after = Pt(1)
        if ":" in line:
            prefix, rest = line.split(":", 1)
            _add_run_styled(p, prefix + ":", size_pt=9.5, color=COLOR_PRIMARY, bold=True)
            _add_run_styled(p, rest, size_pt=9.5, color=COLOR_BODY)
        else:
            _add_run_styled(p, line, size_pt=9.5, color=COLOR_BODY)

    _add_sec_heading("EXPERIENCE")
    for exp in resume.selected_experiences:
        p_hdr = doc.add_paragraph()
        p_hdr.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_hdr.paragraph_format.space_before = Pt(2)
        p_hdr.paragraph_format.space_after = Pt(1)
        _add_run_styled(p_hdr, f"{exp['company']} — {exp['role']}", size_pt=9.5, color=COLOR_BODY, bold=True)
        _add_run_styled(p_hdr, f" | {exp['location']} ({exp['period']})", size_pt=9.0, color=COLOR_MUTED, italic=True)
        for b in exp["bullets"][:exp_bullets_cap]:
            p_b = doc.add_paragraph(style="List Bullet")
            p_b.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_b.paragraph_format.space_after = Pt(1)
            _add_run_styled(p_b, b, size_pt=9.5, color=COLOR_BODY)

    if resume.selected_projects and projects_cap > 0:
        _add_sec_heading("SELECTED AI & SYSTEMS PROJECTS")
        for proj in resume.selected_projects[:projects_cap]:
            p_proj = doc.add_paragraph()
            p_proj.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_proj.paragraph_format.space_after = Pt(1)
            _add_run_styled(p_proj, proj["name"], size_pt=9.5, color=COLOR_BODY, bold=True)
            for b in proj["bullets"][:proj_bullets_cap]:
                p_b = doc.add_paragraph(style="List Bullet")
                p_b.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p_b.paragraph_format.space_after = Pt(1)
                _add_run_styled(p_b, b, size_pt=9.5, color=COLOR_BODY)

    if resume.education:
        _add_sec_heading("EDUCATION")
        for edu in resume.education[:DEFAULT_EDUCATION]:
            p_edu = doc.add_paragraph()
            p_edu.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_edu.paragraph_format.space_after = Pt(1)
            _add_run_styled(p_edu, f"{edu['degree']} — {edu['school']}", size_pt=9.5, color=COLOR_BODY, bold=True)
            meta = " | ".join(x for x in [edu.get("location"), edu.get("period")] if x)
            if meta:
                _add_run_styled(p_edu, f" ({meta})", size_pt=9.0, color=COLOR_MUTED)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))


def export_resume_docx(resume: TailoredResume, profile: dict, output_path: Path) -> Path:
    exp_cap = DEFAULT_EXPERIENCE_BULLETS
    proj_cap = DEFAULT_PROJECT_BULLETS
    projs_cap = DEFAULT_PROJECTS

    for _ in range(6):
        _write_docx_once(resume, profile, output_path, exp_cap, proj_cap, projs_cap)
        pages = _try_get_word_page_count(output_path)
        if pages is None or pages <= 1:
            break
        # 超过 1 页时逐步收紧条目，直到 1 页或达到最小条目下限
        if projs_cap > 0:
            projs_cap -= 1
        elif proj_cap > 1:
            proj_cap -= 1
        elif exp_cap > 1:
            exp_cap -= 1
        else:
            break

    return output_path