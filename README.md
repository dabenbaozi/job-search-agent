# Job Search Agent — JD Matching & Grounded Resume Tailoring

An agentic workflow for technical job search that filters incoming job postings, holds target companies for deep-apply, scores job descriptions against a verified experience bank, generates tailored `.docx` resumes with numeric factuality guardrails, and maintains an idempotent CSV application ledger.

## Quick Start

1. Activate virtual environment:
   `.\.venv\Scripts\Activate.ps1`
2. Sync new `.txt` / `.docx` files from `inputs/` into `config/profile_bank.yaml`:
   `python -m src.agent --sync-profile --preview`
   `python -m src.agent --sync-profile`
3. Run pipeline in local mock mode:
   `$env:USE_MOCK_LLM = "1"`
   `python -m src.agent`
4. Run unit tests:
   `python -m unittest discover -s tests -v`