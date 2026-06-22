from __future__ import annotations

from typing import Any

from .rag_context import format_rag_context, search_structured_rag


MODE_LABELS = {
    "sentence_builder": "Sentence Builder",
    "guided_practice": "Guided Practice",
    "script_reading": "Script Reading",
    "practice_conversation": "Practice Conversation",
    "natural_conversation": "Natural Conversation",
    "mock_test": "Mock Test",
}


def _as_counter(data: dict | None) -> dict[str, int]:
    return {
        str(key): int(value or 0)
        for key, value in (data or {}).items()
        if str(key).strip()
    }


def _top_keys(data: dict | None, limit: int = 3) -> list[str]:
    counter = _as_counter(data)
    return [
        key
        for key, _ in sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:limit]
    ]


def _profile_list(profile: dict, key: str, fallback_counter_key: str = "", limit: int = 3) -> list[str]:
    value = profile.get(key)
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()][:limit]
    if fallback_counter_key:
        return _top_keys(profile.get(fallback_counter_key), limit)
    return []


def _focus_topic(profile: dict) -> str:
    weak_topics = _profile_list(profile, "weak_topics", "weak_topic_counts", 1)
    strong_topics = _profile_list(profile, "strong_topics", "strong_topic_counts", 1)
    if weak_topics:
        return weak_topics[0]
    if strong_topics:
        return strong_topics[0]
    return "movies"


def _focus_axis(profile: dict) -> tuple[str, str]:
    weak_tags = set(_profile_list(profile, "weakness_tags", "weakness_tag_counts", 8))
    memory_parts = _profile_list(profile, "recent_memory_parts", "memory_part_counts", 1)
    question_types = _profile_list(profile, "recent_question_types", "question_type_counts", 1)
    memory_part = memory_parts[0] if memory_parts else "WHAT"
    question_type = question_types[0] if question_types else "Habit"

    if "past_tense" in weak_tags:
        return "BODY1", "Past Experience"
    if "answer_dependency" in weak_tags or "hint_dependency" in weak_tags:
        return "WHY", "Habit"
    if {"word_order", "near_miss", "spelling_precision"} & weak_tags:
        return memory_part, question_type
    return memory_part, question_type


def _readiness(profile: dict) -> dict[str, Any]:
    event_count = int(profile.get("event_count") or 0)
    hint_rate = float(profile.get("hint_dependency_rate") or 0)
    answer_rate = float(profile.get("answer_view_dependency_rate") or 0)
    weak_tags = set(_profile_list(profile, "weakness_tags", "weakness_tag_counts", 8))
    mode_counts = _as_counter(profile.get("mode_counts"))

    if event_count < 8:
        return {
            "stage": "starter",
            "reason": "학습 기록이 아직 적어서 문장 조립과 선택지 기반 말하기로 진입 장벽을 낮추는 단계입니다.",
        }
    if answer_rate >= 0.25 or hint_rate >= 0.25:
        return {
            "stage": "guided",
            "reason": "힌트나 정답 확인 비율이 높아서 자유 발화보다 Guided Practice로 먼저 발화 부담을 낮추는 편이 좋습니다.",
        }
    if {"word_order", "spelling_precision", "near_miss"} & weak_tags:
        return {
            "stage": "builder_focus",
            "reason": "단어 순서나 근접 오답 기록이 있어 Sentence Builder 복습으로 문장 구조를 다시 잡는 단계입니다.",
        }
    if mode_counts.get("guided_practice", 0) >= 3 and mode_counts.get("script_reading", 0) < 2:
        return {
            "stage": "reading_bridge",
            "reason": "Guided 답변을 완성했다면 같은 스크립트를 소리 내어 읽으며 말하기로 넘기는 단계입니다.",
        }
    return {
        "stage": "speaking_ready",
        "reason": "기초 문장 조립 기록이 쌓여 실제 대화형 연습으로 확장할 수 있는 단계입니다.",
    }


def _step(
    mode: str,
    title: str,
    count: int,
    level: str,
    topic: str,
    question_type: str,
    memory_part: str,
    reason: str,
    weakness_tags: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "mode": mode,
        "label": MODE_LABELS.get(mode, mode),
        "title": title,
        "count": count,
        "level": level,
        "topic": topic,
        "question_type": question_type,
        "memory_part": memory_part,
        "reason": reason,
        "weakness_tags": weakness_tags or [],
    }


def _recommended_steps(
    readiness_stage: str,
    estimated_level: str,
    focus_topic: str,
    question_type: str,
    memory_part: str,
    weak_tags: list[str],
) -> list[dict[str, Any]]:
    if readiness_stage == "starter":
        return [
            _step(
                "sentence_builder",
                "문장 조립으로 시작",
                5,
                estimated_level,
                focus_topic,
                question_type,
                memory_part,
                "말하기 전에 정답 문장 구조를 눈에 익히는 단계입니다.",
            ),
            _step(
                "guided_practice",
                "Starter 골라 한 문장 말하기",
                2,
                estimated_level,
                focus_topic,
                question_type,
                memory_part,
                "선택지로 시작하면 발화 부담을 낮추면서 실제 말하기로 연결할 수 있습니다.",
            ),
        ]

    if readiness_stage in {"guided", "builder_focus"}:
        return [
            _step(
                "sentence_builder",
                "약점 문장 집중 복습",
                6,
                estimated_level,
                focus_topic,
                question_type,
                memory_part,
                "틀린 문장, 힌트를 쓴 문장, 정답을 본 문장을 먼저 다시 묶습니다.",
                weak_tags[:4],
            ),
            _step(
                "guided_practice",
                "조립한 문장을 따라 말하기",
                3,
                estimated_level,
                focus_topic,
                question_type,
                memory_part,
                "문장 조립 결과를 짧은 실제 발화로 옮기는 단계입니다.",
                weak_tags[:4],
            ),
        ]

    if readiness_stage == "reading_bridge":
        return [
            _step(
                "script_reading",
                "완성 스크립트 읽기",
                1,
                estimated_level,
                focus_topic,
                question_type,
                memory_part,
                "완성한 답변을 보고 읽으며 발음과 리듬을 먼저 안정화합니다.",
                weak_tags[:4],
            ),
            _step(
                "guided_practice",
                "같은 주제로 다시 짧게 말하기",
                2,
                estimated_level,
                focus_topic,
                question_type,
                memory_part,
                "읽기에서 말하기로 넘어갈 때 같은 주제를 쓰면 부담이 줄어듭니다.",
                weak_tags[:4],
            ),
        ]

    return [
        _step(
            "sentence_builder",
            "짧게 구조 점검",
            3,
            estimated_level,
            focus_topic,
            question_type,
            memory_part,
            "말하기 전에 오늘 쓸 핵심 문장 구조를 빠르게 확인합니다.",
        ),
        _step(
            "natural_conversation",
            "자연 대화로 확장",
            2,
            estimated_level,
            focus_topic,
            question_type,
            memory_part,
            "준비된 문장을 실제 대화 맥락으로 확장합니다.",
        ),
        _step(
            "mock_test",
            "짧은 실전 점검",
            1,
            estimated_level,
            focus_topic,
            question_type,
            memory_part,
            "힌트 없이 현재 답변력을 확인합니다.",
        ),
    ]


def _weekly_route(plan: dict[str, Any]) -> list[dict[str, Any]]:
    focus = plan.get("focus") or {}
    level = str(plan.get("estimated_level") or "IM2")
    topic = str(focus.get("topic") or "movies")
    question_type = str(focus.get("question_type") or "Habit")
    memory_part = str(focus.get("memory_part") or "WHAT")
    return [
        _step("sentence_builder", "1일차: 문장 구조 확보", 10, level, topic, question_type, memory_part, "답변 문장을 먼저 정확히 잡습니다."),
        _step("guided_practice", "2일차: 선택지 말하기", 5, level, topic, question_type, memory_part, "조립한 문장을 소리 내어 말합니다."),
        _step("script_reading", "3일차: 완성 답변 읽기", 2, level, topic, question_type, memory_part, "완성 답변의 발음과 리듬을 안정화합니다."),
        _step("natural_conversation", "4일차: 자연 대화", 3, level, topic, question_type, memory_part, "힌트가 적은 상황에서 대화로 확장합니다."),
        _step("mock_test", "5일차: 실전 점검", 1, level, topic, question_type, memory_part, "힌트 없이 현재 수준을 확인합니다."),
    ]


def build_next_plan(profile: dict, recent_events: list[dict] | None = None, goal: str = "") -> dict:
    profile = profile or {}
    weak_tags = _profile_list(profile, "weakness_tags", "weakness_tag_counts", 6)
    estimated_level = str(profile.get("estimated_level") or "IM2")
    focus_topic = _focus_topic(profile)
    memory_part, question_type = _focus_axis(profile)
    readiness = _readiness(profile)

    query = " ".join(
        part
        for part in [goal, focus_topic, question_type, memory_part, "OPIc answer strategy", *weak_tags[:3]]
        if part
    )
    rag_items = search_structured_rag(
        query,
        topic=focus_topic,
        question_type=question_type,
        level_hint=estimated_level,
        limit=5,
    )

    plan = {
        "estimated_level": estimated_level,
        "readiness": readiness,
        "focus": {
            "topic": focus_topic,
            "question_type": question_type,
            "memory_part": memory_part,
            "weakness_tags": weak_tags,
        },
        "recommended_steps": _recommended_steps(
            readiness["stage"],
            estimated_level,
            focus_topic,
            question_type,
            memory_part,
            weak_tags,
        ),
        "rag_context": format_rag_context(rag_items),
        "rag_items": rag_items[:5],
    }
    plan["weekly_route"] = _weekly_route(plan)
    return plan


def build_coach_home(profile: dict, recent_events: list[dict] | None = None) -> dict:
    profile = profile or {}
    recent_events = recent_events or []
    plan = build_next_plan(profile, recent_events)
    readiness = plan["readiness"]
    first_step = (plan.get("recommended_steps") or [{}])[0]
    focus = plan.get("focus") or {}

    event_count = int(profile.get("event_count") or 0)
    if event_count <= 0:
        headline = "오늘의 첫 문장부터 시작"
        message = "아직 쌓인 기록이 적습니다. Sentence Builder로 짧은 문장 5개를 먼저 풀어 보세요."
    elif readiness["stage"] in {"guided", "builder_focus"}:
        headline = "오늘은 약점 복구 루트"
        message = f"{focus.get('memory_part', 'WHAT')} / {focus.get('question_type', 'Habit')} 축을 먼저 잡고 말하기로 넘깁니다."
    elif readiness["stage"] == "reading_bridge":
        headline = "읽기에서 말하기로 연결"
        message = "완성한 문장을 소리 내어 읽고, 같은 주제로 짧게 다시 말해 보세요."
    else:
        headline = "대화형 연습으로 확장"
        message = "기초 문장 구조가 쌓였습니다. 자연 대화와 짧은 실전 점검으로 넘어가도 됩니다."

    return {
        "headline": headline,
        "message": message,
        "today_plan": plan,
        "primary_action": {
            "mode": first_step.get("mode", "sentence_builder"),
            "label": first_step.get("label", "Sentence Builder"),
            "title": first_step.get("title", "오늘의 추천 학습"),
            "count": first_step.get("count", 5),
        },
        "recent_event_count": len(recent_events),
    }
