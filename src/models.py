from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class JobPosting(BaseModel):
    job_id: str
    company: str
    title: str
    location: str
    base_salary_min: Optional[int] = None
    base_salary_max: Optional[int] = None
    url: str
    jd_text: str


class GateDecision(BaseModel):
    action: Literal["PROCEED", "HOLD_EXEMPT", "FILTER_OUT", "SKIP_DUPLICATE"]
    reason: str


class MatchAnalysis(BaseModel):
    role_archetype: Literal["AI_AGENT_INFRA", "DISTRIBUTED_SYSTEMS"]
    match_score: int = Field(ge=0, le=100)
    must_have_skills: List[str]
    matched_experience_ids: List[str]
    gaps_or_risks: List[str]
    rationale: str


class TailoredResume(BaseModel):
    target_company: str
    target_role: str
    role_archetype: str
    summary: str
    skills_section: List[str]
    selected_experiences: List[dict]
    selected_projects: List[dict] = Field(default_factory=list)
    education: List[dict] = Field(default_factory=list)
    guardrail_passed: bool
    guardrail_notes: str