from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ...agents.registry import AGENTS, get_agent
from ...core.database import Conversation, Message, SessionLocal

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.get("/agents")
def agents():
    return [{"key": a.key, "name": a.name, "suggestions": a.suggestions, "tools": list(a.tool_map)} for a in AGENTS.values()]


@router.get("/conversations")
def list_convs(agent: str | None = None):
    with SessionLocal() as s:
        qy = s.query(Conversation)
        if agent:
            qy = qy.filter(Conversation.agent == agent)
        rows = qy.order_by(Conversation.created_at.desc()).limit(100).all()
        return [{"id": c.id, "title": c.title, "agent": c.agent, "created_at": c.created_at.isoformat()} for c in rows]


@router.get("/conversations/{cid}/messages")
def get_msgs(cid: str):
    with SessionLocal() as s:
        rows = s.query(Message).filter_by(conversation_id=cid).order_by(Message.id).all()
        return [{"role": m.role, "content": m.content, "steps": m.steps} for m in rows]


@router.delete("/conversations/{cid}")
def delete_conv(cid: str):
    with SessionLocal() as s:
        c = s.get(Conversation, cid)
        if c:
            s.delete(c)
            s.commit()
    return {"ok": True}


class ChatIn(BaseModel):
    agent: str = "planning"
    conversation_id: str | None = None
    message: str


@router.post("")
def chat(body: ChatIn):
    try:
        agent = get_agent(body.agent)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    with SessionLocal() as s:
        conv = s.get(Conversation, body.conversation_id) if body.conversation_id else None
        if not conv:
            conv = Conversation(title=body.message[:60], agent=agent.key)
            s.add(conv)
            s.flush()
        history = [{"role": m.role, "content": m.content} for m in conv.messages]
        s.add(Message(conversation_id=conv.id, role="user", content=body.message))
        try:
            answer, steps, mode = agent.run(body.message, history, session_id=conv.id)
        except Exception as e:  # noqa: BLE001
            s.rollback()
            raise HTTPException(502, f"Agent error: {e}") from e
        s.add(Message(conversation_id=conv.id, role="assistant", content=answer, steps=steps))
        s.commit()
        return {"conversation_id": conv.id, "answer": answer, "steps": steps, "mode": mode}
