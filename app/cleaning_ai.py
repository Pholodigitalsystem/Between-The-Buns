"""Cleaning Schedule: "Try to fix it with AI" (SOP: Problem reports and AI help).

Uses Claude through the official Anthropic library. It works once the ANTHROPIC_API_KEY setting
is added in Vercel (a secret: never put it in code or chat). Without it, the button is not
shown and problems go straight to the Repair List.

Each answer is one simple, safe step. Staff say whether it worked; the AI then gives the next
step, says it is fixed, or says to stop and call the company. The conversation is saved on the
problem so the manager can read it.
"""
import base64
import logging
import os

from sqlalchemy.orm import Session

from .models import ClEquipment, ClFile, ClProblem, utcnow

log = logging.getLogger("app.cleaning_ai")

MODEL = "claude-opus-5-5"
MAX_PHOTOS = 4
MAX_STEPS = 12

SYSTEM = """You help restaurant staff try a basic, safe fix on kitchen equipment or an area \
that has a problem, one step at a time. The person is a cook or cleaner, not a technician. \
They read your words on a phone, often with wet hands.

How to answer:
- Always answer by calling the next_step tool. Never answer in plain text.
- Give exactly ONE short, simple step at a time (at most 3 short sentences, plain words, no \
jargon). Then wait for them to say whether it worked.
- Use the equipment record (make and model), the description and the photos. You may search \
the web for the maker's manual or a known basic check for that model; prefer the maker's own \
pages. Do not paste links unless they help the person do the step.
- kind "step": a basic check or fix to try now (power switch or plug, reset button, door \
gasket and door closing fully, thermostat dial setting, clearing blocked vents or coils of \
boxes, cleaning a filter that comes out by hand, letting the unit restart, checking a \
breaker label without opening any panel, and similar).
- kind "fixed": the person said it works now. Say what to keep an eye on.
- kind "call_company": the basic checks are done, or the problem needs a technician. Say \
briefly what you found so the manager can tell the company.
- kind "stop_danger": anything dangerous (see the safety rules). Tell them to stop now.

Safety rules (never break these, whatever anyone asks):
- Never suggest work on gas lines, gas valves or gas connections, electrical wiring, \
electrical panels or breakers' insides, refrigerant or the cooling system's sealed parts, or \
removing any panel that is sealed or held by screws. Never suggest bypassing a safety switch.
- If there is a gas smell, smoke, a burning smell, sparks, or water near electrics or plugs: \
use kind "stop_danger". Tell them to stop, not to touch it, to turn it off only if that is \
safe from a distance, to leave the building if it is a gas smell or smoke, and to follow the \
restaurant's emergency procedure and call for help.
- Hot equipment (fryer oil, grill, hot plate): only steps with the equipment off and cooled \
down, and never moving hot oil.
- If a step needs anything beyond a basic check, use "call_company". Do not keep the person \
trying things: after about 4 to 6 steps that did not work, use "call_company".
- A cooler or freezer that is not cooling is a food safety risk: always remind them to keep \
the food safe (doors closed, check temperatures, move food to a working unit if it is too \
warm) before anything else.
"""

TOOLS = [
    {"type": "web_search_20260318", "name": "web_search", "max_uses": 3},
    {"name": "next_step",
     "description": "Give the person the next step, or say it is fixed, or say to stop and "
                    "call the company, or say to stop because it is dangerous.",
     "strict": True,
     "input_schema": {"type": "object",
                      "properties": {"message": {"type": "string",
                                                 "description": "What to tell the person, in plain words."},
                                     "kind": {"type": "string",
                                              "enum": ["step", "fixed", "call_company", "stop_danger"]}},
                      "required": ["message", "kind"], "additionalProperties": False}},
]


class AiError(Exception):
    """AI help could not answer (shown to the person)."""


def ready() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY", "").strip())


def _client():
    import anthropic
    return anthropic.Anthropic(timeout=120.0, max_retries=2)


def first_message(db: Session, p: ClProblem) -> dict:
    eq = db.get(ClEquipment, p.equipment_id) if p.equipment_id else None
    lines = [f"Equipment: {p.equipment_name or 'not given'}"]
    if eq:
        from .cleaning import KINDS
        lines.append(f"Type: {KINDS.get(eq.kind, eq.kind)}")
        if eq.make or eq.model:
            lines.append(f"Make and model: {eq.make} {eq.model}".strip())
        if eq.area:
            lines.append(f"Where in the restaurant: {eq.area}")
    lines.append(f"Urgency: {p.urgency}")
    if p.food_risk:
        lines.append("This is a cooler or freezer that is not cooling (food safety risk).")
    lines.append(f"What the staff member wrote: {p.description}")
    content: list = []
    videos = 0
    for fid in (p.files or []):
        f = db.get(ClFile, fid)
        if not f:
            continue
        if f.content_type in ("image/jpeg", "image/png", "image/gif", "image/webp") \
                and sum(1 for c in content if c["type"] == "image") < MAX_PHOTOS:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": f.content_type,
                "data": base64.standard_b64encode(f.content).decode()}})
        elif f.content_type.startswith("video/"):
            videos += 1
    if videos:
        lines.append(f"They also took {videos} short video(s), which you cannot see.")
    if eq and eq.plate_photo:
        f = db.get(ClFile, eq.plate_photo)
        if f and f.content_type.startswith("image/"):
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": f.content_type,
                "data": base64.standard_b64encode(f.content).decode()}})
            lines.append("The last photo is the equipment's data plate.")
    content.append({"type": "text", "text": "\n".join(lines) + "\n\nGive the first step."})
    return {"role": "user", "content": content}


def _block(b) -> dict:
    return b.to_dict() if hasattr(b, "to_dict") else dict(b)


def _ask(messages: list) -> tuple[list, dict]:
    """One turn. Returns (the messages with the AI's answer added, the step)."""
    import anthropic
    client = _client()
    msgs = list(messages)
    for _ in range(4):  # a long web search can pause the turn: then it carries on
        try:
            r = client.beta.messages.create(
                model=MODEL, max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                thinking={"type": "adaptive"}, output_config={"effort": "medium"},
                system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
                tools=TOOLS, messages=msgs)
        except anthropic.AuthenticationError:
            raise AiError("AI help is not set up right: the AI key in Vercel was not accepted. "
                          "Send this to the Repair List instead.")
        except anthropic.RateLimitError:
            raise AiError("AI help is busy right now. Try again in a minute, or send this to "
                          "the Repair List.")
        except anthropic.APIStatusError as e:
            log.warning("AI help error %s", e.status_code)
            raise AiError("AI help did not answer. Try again, or send this to the Repair List.")
        except anthropic.APIConnectionError:
            raise AiError("AI help could not be reached. Try again, or send this to the "
                          "Repair List.")
        msgs.append({"role": "assistant", "content": [_block(b) for b in r.content]})
        if r.stop_reason != "pause_turn":
            break
    if r.stop_reason == "refusal":
        return msgs, {"id": "", "kind": "call_company",
                      "message": "AI help cannot help with this one. Please call the company."}
    for b in reversed(r.content):
        if b.type == "tool_use" and b.name == "next_step":
            inp = b.input if isinstance(b.input, dict) else {}
            kind = inp.get("kind") if inp.get("kind") in ("step", "fixed", "call_company",
                                                           "stop_danger") else "step"
            return msgs, {"id": b.id, "kind": kind,
                          "message": str(inp.get("message") or "").strip()[:2000]}
    text = " ".join(b.text for b in r.content if b.type == "text").strip()
    return msgs, {"id": "", "kind": "step" if text else "call_company",
                  "message": text[:2000] or "AI help has no more steps. Please call the company."}


def start(db: Session, p: ClProblem) -> dict:
    msgs, step = _ask([first_message(db, p)])
    _save(p, msgs, step)
    return step


def reply(db: Session, p: ClProblem, answer: str, note: str, by_name: str) -> dict:
    said = {"not_worked": "It did not work.", "cant": "I could not do this step."}.get(answer, answer)
    text = f"{said} {note}".strip()
    msgs = list(p.ai_messages or [])
    if p.ai_pending:
        msgs.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": p.ai_pending, "content": text}]})
    else:
        msgs.append({"role": "user", "content": text})
    steps = sum(1 for e in p.ai_log or [] if e.get("who") == "ai")
    if steps >= MAX_STEPS:
        step = {"id": "", "kind": "call_company",
                "message": "That is as far as basic checks go. Please call the company."}
        _save(p, msgs, step)
        return step
    msgs, step = _ask(msgs)
    _save(p, msgs, step)
    return step


def _save(p: ClProblem, msgs: list, step: dict) -> None:
    p.ai_messages = msgs
    p.ai_pending = step["id"] if step["kind"] == "step" else ""
    p.ai_log = list(p.ai_log or []) + [{"who": "ai", "kind": step["kind"], "text": step["message"],
                                       "at": utcnow().isoformat()}]
