"""
ReAct-style agent loop on top of Domo Text Generation (setup guide section 6.6),
plus an offline mode so every agent still answers when no LLM token is configured.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import PromptTemplate

from ..core.config import settings
from ..llm.domo_llm import DomoTextLLM

PROMPT = PromptTemplate.from_template("""{persona}

TOOLS:
{tools}

Reply with ONE JSON object only, no prose, no markdown fences:
To call a tool: {{"action": "<tool name>", "input": {{...args}}}}
To finish: {{"action": "final", "answer": "<answer for the user, markdown allowed>"}}

Rules:
- Prefer the domain tools; they already handle any data source through the mapping layer.
- Use get_schema + run_sql only for questions the domain tools cannot answer.
- Never invent numbers. Quote figures from tool results. Be concise and action-oriented.
- Max {max_steps} tool calls.

CONVERSATION SO FAR:
{history}

USER QUESTION: {question}

SCRATCHPAD (previous tool calls and results):
{scratchpad}

Your JSON reply:""")


def _extract_json(s: str) -> dict:
    s = re.sub(r"^```(json)?|```$", "", s.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", s, re.S)
    if not m:
        return {"action": "final", "answer": s.strip()}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"action": "final", "answer": s.strip()}


class Agent:
    def __init__(self, key: str, name: str, persona: str, tools: list,
                 offline: Callable[[str], tuple[str, list]], suggestions: list[str]):
        self.key, self.name, self.persona, self.tools = key, name, persona, tools
        self.tool_map = {t.name: t for t in tools}
        self.offline = offline
        self.suggestions = suggestions
        self.tool_doc = "\n".join(f"- {t.name}: {t.description} | args: {json.dumps(t.args)}" for t in tools)

    def run(self, question: str, history: list[dict], session_id: str | None = None) -> tuple[str, list, str]:
        if not settings.llm_enabled:
            ans, steps = self.offline(question)
            return ans, steps, "offline"
        chain = PROMPT | DomoTextLLM(json_actions=True) | StrOutputParser()
        hist = "\n".join(f"{m['role']}: {m['content'][:600]}" for m in history[-10:]) or "(none)"
        scratch, steps = "", []
        max_steps = settings.agent_max_steps
        for _ in range(max_steps + 1):
            raw = chain.invoke({"persona": self.persona, "tools": self.tool_doc, "history": hist, "question": question,
                                "scratchpad": scratch or "(empty)", "max_steps": max_steps})
            act = _extract_json(raw)
            if act.get("action") == "final":
                return act.get("answer", ""), steps, "domo"
            tool = self.tool_map.get(act.get("action"))
            if not tool:
                scratch += f"\nERROR: unknown tool {act.get('action')}. Valid: {', '.join(self.tool_map)}"
                continue
            args = act.get("input", {}) or {}
            try:
                obs = tool.invoke(args)
            except Exception as e:  # noqa: BLE001
                obs = f"ERROR: {e}"
            steps.append({"tool": tool.name, "input": args, "output": str(obs)[:2000]})
            scratch += f"\nCALL {tool.name}({json.dumps(args)})\nRESULT: {str(obs)[:3500]}"
        return "I couldn't finish within the step limit. Try narrowing the question.", steps, "domo"

    def narrate(self, title: str, data: dict, fallback: list[str]) -> tuple[str, str]:
        """One-shot executive summary of a computed result (used by the 'AI insight' buttons)."""
        if not settings.llm_enabled:
            return "\n".join(f"- {x}" for x in fallback), "offline"
        prompt = (f"{self.persona}\n\nWrite a crisp executive briefing (max 8 bullet points, then 3 recommended actions) "
                  f"for: {title}. Use only these numbers:\n{json.dumps(data, default=str)[:7000]}")
        try:
            return DomoTextLLM(max_tokens=900).invoke(prompt), "domo"
        except Exception as e:  # noqa: BLE001
            return "\n".join(f"- {x}" for x in fallback) + f"\n\n_(LLM unavailable: {str(e)[:120]})_", "offline"
