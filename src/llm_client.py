import json
import os
from openai import OpenAI

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None


def _is_google_genai_mode(api_key: str) -> bool:
    provider = (os.getenv("LLM_PROVIDER") or "").strip().lower()
    if provider in {"google_genai", "genai", "gemini"}:
        return True
    if api_key.startswith("AQ.") and not os.getenv("LLM_BASE_URL"):
        return True
    return False


def complete_json_task(system_prompt: str, user_payload: dict, default_model: str = "gemini-2.5-flash") -> dict:
    """统一 JSON 结构化推理入口：优先使用 google-genai（支持 AQ. 密钥），否则走 OpenAI 兼容接口。"""
    api_key = (
        os.getenv("GEMINI_API_KEY")
        or os.getenv("VERTEX_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or ""
    ).strip()
    if not api_key:
        raise RuntimeError("No API key found. Set GEMINI_API_KEY / OPENAI_API_KEY or set USE_MOCK_LLM=1.")

    model = os.getenv("LLM_MODEL") or default_model

    if _is_google_genai_mode(api_key):
        if genai is None or genai_types is None:
            raise RuntimeError("google-genai is not installed. Run: pip install google-genai")
        client = genai.Client(api_key=api_key)
        cfg = genai_types.GenerateContentConfig(
            system_instruction=system_prompt,
            response_mime_type="application/json",
            temperature=0.1,
        )
        resp = client.models.generate_content(
            model=model,
            contents=json.dumps(user_payload, ensure_ascii=False),
            config=cfg,
        )
        raw_text = (resp.text or "").strip()
        if raw_text.startswith("```"):
            raw_text = raw_text.strip("`")
            if raw_text.lower().startswith("json"):
                raw_text = raw_text[4:].strip()
        return json.loads(raw_text)

    client = OpenAI(
        api_key=api_key,
        base_url=os.getenv("LLM_BASE_URL", "[https://api.openai.com/v1](https://api.openai.com/v1)"),
    )
    resp = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        temperature=0.1,
    )
    return json.loads(resp.choices[0].message.content)