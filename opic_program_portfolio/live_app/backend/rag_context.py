from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any


DEFAULT_RAG_JSONL = Path(__file__).resolve().parent / "rag_output" / "opic_rag_chunks.jsonl"
STOPWORDS = {"the", "and", "for", "with", "that", "this", "about", "you", "your"}


def _normalize(value: str | None) -> str:
    return str(value or "").strip().lower()


def _tokens(value: str | None) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-zA-Z0-9가-힣]{2,}", _normalize(value))
        if token not in STOPWORDS
    }


@lru_cache(maxsize=4)
def load_structured_rag_chunks(path: str = str(DEFAULT_RAG_JSONL)) -> tuple[dict[str, Any], ...]:
    jsonl_path = Path(path)
    if not jsonl_path.exists():
        return tuple()
    rows: list[dict[str, Any]] = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        if len(text) < 40 and not row.get("topic") and not row.get("question_type"):
            continue
        rows.append(row)
    return tuple(rows)


def _field_match_score(row_value: str, target_value: str, exact_points: int, partial_points: int = 2) -> int:
    row_value = _normalize(row_value)
    target_value = _normalize(target_value)
    if not row_value or not target_value:
        return 0
    if row_value == target_value:
        return exact_points
    if row_value in target_value or target_value in row_value:
        return partial_points
    return 0


def score_chunk(
    row: dict[str, Any],
    query: str = "",
    role: str = "",
    topic: str = "",
    question_type: str = "",
    level_hint: str = "",
) -> int:
    quality_score = int(row.get("quality_score") or 0)
    score = quality_score // 10
    score += _field_match_score(str(row.get("role") or ""), role, 12, 4)
    score += _field_match_score(str(row.get("topic") or ""), topic, 10, 3)
    score += _field_match_score(str(row.get("question_type") or ""), question_type, 8, 3)
    score += _field_match_score(str(row.get("level_hint") or ""), level_hint, 6, 2)

    query_tokens = _tokens(query)
    if query_tokens:
        row_text = " ".join(
            str(row.get(key) or "")
            for key in ["text", "source_file", "role", "topic", "question_type", "level_hint"]
        )
        score += len(query_tokens & _tokens(row_text)) * 3

    flags = set(row.get("quality_flags") or [])
    if "control_chars" in flags:
        score -= 3
    if "very_short" in flags:
        score -= 2
    return score


def search_structured_rag(
    query: str = "",
    *,
    role: str = "",
    topic: str = "",
    question_type: str = "",
    level_hint: str = "",
    limit: int = 5,
    path: str = str(DEFAULT_RAG_JSONL),
) -> list[dict[str, Any]]:
    rows = load_structured_rag_chunks(path)
    scored: list[tuple[int, dict[str, Any]]] = []
    for row in rows:
        score = score_chunk(
            row,
            query=query,
            role=role,
            topic=topic,
            question_type=question_type,
            level_hint=level_hint,
        )
        if score <= 0:
            continue
        scored.append((score, dict(row)))
    scored.sort(key=lambda item: (item[0], int(item[1].get("quality_score") or 0)), reverse=True)
    results = []
    for score, row in scored[: max(1, limit)]:
        row["search_score"] = score
        results.append(row)
    return results


def format_rag_context(rows: list[dict[str, Any]], max_text_chars: int = 420) -> str:
    lines: list[str] = []
    for index, row in enumerate(rows, start=1):
        text = " ".join(str(row.get("text") or "").split())
        if len(text) > max_text_chars:
            text = text[: max_text_chars - 3].rstrip() + "..."
        meta = " | ".join(
            part
            for part in [
                str(row.get("role") or ""),
                str(row.get("topic") or ""),
                str(row.get("question_type") or ""),
                str(row.get("level_hint") or ""),
                f"p.{row.get('page')}" if row.get("page") else "",
            ]
            if part
        )
        lines.append(f"[{index}] {meta}\n{text}")
    return "\n\n".join(lines)
