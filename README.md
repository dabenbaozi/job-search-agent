# Job Search Agent — JD Matching & Grounded Resume Tailoring

An agentic workflow for technical job search that filters incoming job postings, holds target companies for deep-apply, scores job descriptions against a verified experience bank, generates single-page tailored `.docx` resumes with numeric factuality guardrails, and maintains an idempotent CSV application ledger.

## Quick Start

1. Activate virtual environment:
   ` .\.venv\Scripts\Activate.ps1` 
2. Sync new `.txt` / `.docx` files from `inputs/` into `config/profile_bank.yaml`:
   ` python -m src.agent --sync-profile --preview` 
   ` python -m src.agent --sync-profile` 
3. Run unit tests and guardrail check: 
   ` python -m src.agent --test-guard` 
   ` python -m unittest discover -s tests -v` 

## Run Modes

### 1. Local Mock Mode (Default / Zero API Cost)
```powershell
$env:USE_MOCK_LLM = "1"
python -m src.agent
```

### 2. Live Mode with `AQ"` Key (`google-genai` SDK)
```powershell
Remove-Item Env:USE_MOCK_LLM -ErrorAction SilentlyContinue
$env:LLN_PROVIDER = "google_genai"
$env:GEMINI_API_KEY = "your-AQ-key"
$env:LLM_MODEL = "gemini-2.5-flash"
python -m src.agent
```
