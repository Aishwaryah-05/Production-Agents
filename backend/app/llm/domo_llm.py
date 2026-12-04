"""Domo AI Text Generation as a LangChain LLM (see setup guide section 6.4 / Appendix A)."""
from typing import Any, List, Optional

import httpx
from langchain_core.language_models.llms import LLM

from ..core.config import settings

ACTION_SCHEMA = {
    "type": "json",
    "schema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "tool name or 'final'"},
            "input": {"type": "object", "description": "tool arguments", "properties": {}},
            "answer": {"type": "string", "description": "final answer"},
        },
        "required": ["action"],
    },
}


class DomoTextLLM(LLM):
    temperature: float = settings.llm_temperature
    max_tokens: int = settings.llm_max_tokens
    system: Optional[str] = None
    session_id: Optional[str] = None
    json_actions: bool = False

    @property
    def _llm_type(self) -> str:
        return "domo-text-generation"

    def _call(self, prompt: str, stop: Optional[List[str]] = None, run_manager=None, **kwargs: Any) -> str:
        if not settings.llm_enabled:
            raise RuntimeError("Domo LLM is not configured (set DOMO_SUBDOMAIN and DOMO_TOKEN in backend/.env)")
        url = f"https://{settings.domo_subdomain}.domo.com/api/ai/v1/text/generation"
        payload: dict = {"input": prompt, "temperature": self.temperature, "maxTokens": self.max_tokens}
        if settings.domo_model:
            payload["model"] = settings.domo_model
        if self.system:
            payload["system"] = self.system
        if self.session_id:
            payload["sessionId"] = self.session_id
        if self.json_actions and settings.domo_use_response_format:
            payload["responseFormat"] = ACTION_SCHEMA
        r = httpx.post(url, json=payload, timeout=120,
                       headers={"X-DOMO-Developer-Token": settings.domo_token, "Content-Type": "application/json"})
        r.raise_for_status()
        out = r.json().get("output", "")
        for s in stop or []:
            out = out.split(s)[0]
        return out


def ping() -> dict:
    """Quick connectivity test used by the Settings page."""
    if not settings.llm_enabled:
        return {"ok": False, "mode": "offline", "detail": "DOMO_SUBDOMAIN / DOMO_TOKEN not set - agents answer in offline mode."}
    try:
        out = DomoTextLLM(max_tokens=20).invoke("Reply with the single word OK.")
        return {"ok": True, "mode": "domo", "model": settings.domo_model or "default", "detail": out[:80]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "mode": "domo", "detail": str(e)[:300]}
