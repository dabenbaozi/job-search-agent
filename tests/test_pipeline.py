import tempfile
import unittest
from pathlib import Path
from docx import Document

from src.filter_gate import evaluate_gate
from src.jd_matcher import analyze_jd_fit
from src.ledger import ApplicationLedger
from src.models import JobPosting
from src.resume_builder import _verify_factuality_guardrail, build_tailored_resume, export_resume_docx


class TestJobPipeline(unittest.TestCase):
    def setUp(self):
        self.prefs = {
            "min_base_salary": 180000,
            "preferred_locations": ["Remote", "Seattle", "Bellevue", "Hybrid"],
            "excluded_title_keywords": ["Intern"],
            "min_match_score": 65,
        }
        self.exempt_cfg = {
            "exempt_companies": [
                {"name": "Stripe", "aliases": ["Stripe, Inc."], "reason": "Deep apply"},
            ]
        }
        self.profile = {
            "candidate": {
                "name": "Li Guo",
                "location": "Bellevue / Seattle, WA",
                "email": "lig098abc@gmail.com",
                "linkedin": "https://www.linkedin.com/in/li-guo-b677114a/",
                "github": "https://github.com/dabenbaozi",
                "work_authorization": "U.S. Lawful Permanent Resident (Green Card)",
            },
            "summaries": {
                "AI_AGENT_INFRA": "Agent infra summary.",
                "DISTRIBUTED_SYSTEMS": "Distributed systems summary.",
            },
            "skills": {
                "ai_and_agents": ["Python", "Tool-Calling"],
                "distributed_and_data": ["C# / .NET", "Azure Data Factory (ADF)"],
            },
            "experiences": [
                {
                    "id": "msft",
                    "company": "Microsoft",
                    "role": "Software Engineer II",
                    "period": "2022 - 2026",
                    "location": "Bellevue, WA",
                    "tags": ["AI_AGENT_INFRA", "DISTRIBUTED_SYSTEMS"],
                    "bullets": [{"id": "b1", "text": "Built access governance and ADF workflows."}],
                }
            ],
            "projects": [
                {
                    "name": "ACL-Aware Enterprise Agent",
                    "tags": ["AI_AGENT_INFRA"],
                    "bullets": [{"text": "Implemented ACL pre-filtering and CI evaluation."}],
                }
            ],
            "education": [
                {"school": "Northeastern University", "degree": "M.S. in Information Systems", "location": "Boston, MA", "period": "2016 - 2019"}
            ],
            "allowed_metrics": ["2016", "2019", "2022", "2026"],
        }

    def test_exempt_company_held(self):
        job = JobPosting(
            job_id="j_stripe",
            company="stripe, inc.",
            title="Software Engineer, Infrastructure",
            location="Seattle, WA (Hybrid)",
            base_salary_min=200000,
            base_salary_max=240000,
            url="https://example.com/stripe",
            jd_text="Distributed systems and payments reliability.",
        )
        decision = evaluate_gate(job, set(), self.prefs, self.exempt_cfg)
        self.assertEqual(decision.action, "HOLD_EXEMPT")

    def test_ledger_idempotent_upsert(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "applications.csv"
            ledger = ApplicationLedger(csv_path)
            ledger.upsert({"job_id": "j1", "company": "Acme", "title": "SWE", "status": "RESUME_READY"})
            ledger.upsert({"job_id": "j1", "company": "Acme", "title": "SWE", "status": "APPLIED"})
            ledger.save()

            reloaded = ApplicationLedger(csv_path)
            self.assertEqual(len(reloaded.rows), 1)
            self.assertEqual(reloaded.rows["j1"]["status"], "APPLIED")

    def test_factuality_guardrail_and_docx_links(self):
        ok, _ = _verify_factuality_guardrail(["Built systems from 2022 to 2026."], self.profile)
        self.assertTrue(ok)
        bad, _ = _verify_factuality_guardrail(["Cut latency by 99.9%."], self.profile)
        self.assertFalse(bad)

        job = JobPosting(
            job_id="j_ai",
            company="AgentCo",
            title="Senior AI Agent Engineer",
            location="Remote",
            base_salary_min=200000,
            base_salary_max=230000,
            url="https://example.com/ai",
            jd_text="Python agent tool-calling guardrails and evaluation.",
        )
        match = analyze_jd_fit(job, self.profile)
        resume = build_tailored_resume(job, match, self.profile)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_docx = Path(tmpdir) / "test_resume.docx"
            export_resume_docx(resume, self.profile, out_docx)
            doc = Document(str(out_docx))
            full_text = "\n".join(p.text for p in doc.paragraphs)
            self.assertIn("https://www.linkedin.com/in/li-guo-b677114a/", full_text)
            self.assertIn("https://github.com/dabenbaozi", full_text)
            self.assertIn("PROJECTS", full_text)
            self.assertIn("EDUCATION", full_text)


if __name__ == "__main__":
    unittest.main()