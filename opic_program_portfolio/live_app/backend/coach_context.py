from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass


PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from db_sq import load_chunk_bank, load_flow_outlines, load_user_scripts  # noqa: E402


FLOW_PARTS = ["WHAT", "FEELING", "WHY", "BODY1", "BODY2", "CONCLUSION", "CLOSING"]

QUESTION_TYPE_ROLES = {
    "Self-Introduction": ["topic framing", "feeling", "reason", "closing", "transition"],
    "Description": ["WHAT/topic framing", "FEELING", "WHY/reason", "transition"],
    "Habit": ["habit/routine", "WHAT/topic framing", "WHY/reason", "transition"],
    "Past Experience": ["past experience", "BODY experience", "transition", "closing"],
    "Unexpected Incident": ["unexpected incident", "BODY experience", "transition", "closing"],
    "Role-play: Ask": ["role-play", "transition"],
    "Role-play: Resolve": ["role-play", "unexpected incident", "transition"],
    "Role-play: Similar Experience": ["role-play", "past experience", "BODY experience"],
    "Comparison": ["comparison/change", "transition", "WHY/reason"],
    "Current Issue": ["current issue", "WHY/reason", "comparison/change", "closing"],
}


@dataclass(frozen=True)
class CoachContext:
    flow: str
    chunks: str
    storyline: str
    debug: dict


def _normalize(value: str | None) -> str:
    return str(value or "").lower().replace("_", " ").replace("-", " ")


def _tokens(value: str | None) -> set[str]:
    stopwords = {"the", "and", "for", "with", "that", "this", "about", "you", "your", "tell"}
    return {token for token in re.findall(r"[a-zA-Z][a-zA-Z']{2,}", _normalize(value)) if token not in stopwords}


def _overlap_score(a: str | None, b: str | None) -> int:
    return len(_tokens(a) & _tokens(b))


def _flow_text(outline: dict) -> str:
    return " ".join(str(outline.get(part, "")) for part in FLOW_PARTS if outline.get(part))


def _format_flow(outline: dict, rank: int, score: int) -> str:
    parts = [f"[Flow Candidate {rank} | score={score}]"]
    parts.append(f"Topic: {outline.get('topic', '')}")
    parts.append(f"Question Type: {outline.get('question_type', '')}")
    for label in FLOW_PARTS:
        value = outline.get(label)
        if value:
            parts.append(f"{label}: {value}")
    return "\n".join(parts)


def _rank_flows(outlines: dict, topic: str, question_type: str, question: str, limit: int = 3) -> list[tuple[int, dict]]:
    topic_norm = _normalize(topic)
    type_norm = _normalize(question_type)
    scored = []
    for outline in outlines.values():
        if not isinstance(outline, dict):
            continue
        score = 0
        outline_topic = _normalize(outline.get("topic"))
        outline_type = _normalize(outline.get("question_type"))
        if outline_topic == topic_norm:
            score += 8
        elif topic_norm and (topic_norm in outline_topic or outline_topic in topic_norm):
            score += 4
        if outline_type == type_norm:
            score += 8
        elif type_norm and (type_norm in outline_type or outline_type in type_norm):
            score += 3
        score += _overlap_score(question, _flow_text(outline))
        score += _overlap_score(topic, _flow_text(outline))
        if _flow_text(outline):
            scored.append((score, outline))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[:limit]


def _format_storyline(script: dict, topic: str, rank: int, score: int) -> str:
    labels = ["mp_what", "mp_feeling", "mp_why", "body1", "body2", "conclusion", "keywords"]
    lines = [f"[Storyline Candidate {rank} | score={score}]", f"Topic: {topic}"]
    lines.extend(f"{label}: {script[label]}" for label in labels if script.get(label))
    return "\n".join(lines)


def _rank_storylines(scripts: dict, topic: str, question: str, limit: int = 2) -> list[tuple[int, str, dict]]:
    topic_norm = _normalize(topic)
    scored = []
    for script_topic, script in scripts.items():
        if not isinstance(script, dict):
            continue
        script_text = " ".join(str(value) for value in script.values())
        score = 0
        if _normalize(script_topic) == topic_norm:
            score += 10
        elif topic_norm and (topic_norm in _normalize(script_topic) or _normalize(script_topic) in topic_norm):
            score += 5
        score += _overlap_score(question, script_text)
        score += _overlap_score(topic, script_text)
        if score > 0 or script.get("mp_what") or script.get("body1"):
            scored.append((score, script_topic, script))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[:limit]


def _role_score(chunk: dict, question_type: str) -> int:
    preferred_roles = QUESTION_TYPE_ROLES.get(question_type, [])
    role_text = _normalize(" ".join([str(chunk.get("role", "")), str(chunk.get("natural_meaning", "")), str(chunk.get("pattern", ""))]))
    return sum(5 for role in preferred_roles if _normalize(role) in role_text)


def _rank_chunks(chunk_bank: list[dict], topic: str, question_type: str, question: str, limit: int = 14) -> list[tuple[int, dict]]:
    scored = []
    for chunk in chunk_bank:
        if not isinstance(chunk, dict):
            continue
        chunk_text = " ".join(
            [
                str(chunk.get("chunk", "")),
                str(chunk.get("role", "")),
                str(chunk.get("pattern", "")),
                str(chunk.get("literal_meaning", "")),
                str(chunk.get("natural_meaning", "")),
                str(chunk.get("example", "")),
                " ".join(chunk.get("compatible_question_types", []) or []),
                " ".join(chunk.get("practice_cues", []) or []),
            ]
        )
        score = _role_score(chunk, question_type)
        score += 3 if _normalize(question_type) in _normalize(chunk_text) else 0
        score += 2 if _normalize(topic) in _normalize(chunk_text) else 0
        score += _overlap_score(question, chunk_text)
        if chunk.get("chunk"):
            scored.append((score, chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[:limit]


def _format_chunk(chunk: dict, rank: int, score: int) -> str:
    value = chunk.get("chunk", "")
    role = chunk.get("role", "")
    meaning = chunk.get("literal_meaning") or chunk.get("natural_meaning", "")
    example = chunk.get("example", "")
    return f"{rank}. {value} | role={role} | score={score} | meaning={meaning} | example={example}"


def load_coach_context(topic: str, question_type: str, question: str = "") -> CoachContext:
    outlines = load_flow_outlines()
    scripts = load_user_scripts()
    chunk_bank = load_chunk_bank()

    ranked_flows = _rank_flows(outlines, topic, question_type, question)
    ranked_storylines = _rank_storylines(scripts, topic, question)
    ranked_chunks = _rank_chunks(chunk_bank, topic, question_type, question)

    flow_text = "\n\n".join(_format_flow(outline, idx, score) for idx, (score, outline) in enumerate(ranked_flows, start=1))
    storyline_text = "\n\n".join(
        _format_storyline(script, script_topic, idx, score)
        for idx, (score, script_topic, script) in enumerate(ranked_storylines, start=1)
    )
    chunk_text = "\n".join(_format_chunk(chunk, idx, score) for idx, (score, chunk) in enumerate(ranked_chunks, start=1))

    return CoachContext(
        flow=flow_text,
        chunks=chunk_text,
        storyline=storyline_text,
        debug={
            "flow_candidates": len(ranked_flows),
            "storyline_candidates": len(ranked_storylines),
            "chunk_candidates": len(ranked_chunks),
            "top_flow_scores": [score for score, _ in ranked_flows],
            "top_chunk_scores": [score for score, _ in ranked_chunks[:5]],
        },
    )
