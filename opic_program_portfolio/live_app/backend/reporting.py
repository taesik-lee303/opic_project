from __future__ import annotations

from collections import Counter

from ai_engine import generate_with_fallback

from .opic_session import OpicSession


def build_rule_based_report(session: OpicSession) -> dict:
    reason_counts = Counter(event.reason for event in session.rescue_events)
    topic_counts = Counter(event.topic for event in session.rescue_events)
    type_counts = Counter(event.question_type for event in session.rescue_events)
    filler_counts = Counter(event.filler for event in session.filler_events)
    practice_parts = Counter(event.practice_part for event in session.practice_feedbacks if event.practice_part)
    unsatisfied_parts = Counter(
        event.practice_part
        for event in session.practice_feedbacks
        if event.practice_part and not event.satisfied
    )

    weak_topics = [topic for topic, _ in topic_counts.most_common(5)]
    weak_types = [question_type for question_type, _ in type_counts.most_common(5)]
    weak_parts = [part for part, _ in unsatisfied_parts.most_common(5)]

    recommendations = []
    if reason_counts.get("no_response_3s", 0) or reason_counts.get("no_response_5s", 0):
        recommendations.append("guided_practice: WHAT/FEELING/WHY에서 BODY로 넘어가는 연결 문장 훈련")
    if reason_counts.get("manual_help", 0) >= 2:
        recommendations.append("chunk_trainer: 자주 요청한 유형의 연결 표현 반복")
    if filler_counts:
        recommendations.append("filler_review: 필러가 답변 흐름을 막는지 점검")
    if weak_parts:
        recommendations.append(f"guided_practice: {', '.join(weak_parts[:2])} 파트부터 다시 말하기")
    if weak_types:
        recommendations.append(f"flow_trainer: {', '.join(weak_types[:2])} 유형 흐름 복습")
    if weak_topics:
        recommendations.append(f"story_builder: {', '.join(weak_topics[:2])} 개인 경험 소재 강화")

    return {
        "summary": {
            "mode": session.mode,
            "answered_questions": len(session.records),
            "practice_feedback_count": len(session.practice_feedbacks),
            "rescue_count": len(session.rescue_events),
            "reason_counts": dict(reason_counts),
            "weak_topics": weak_topics,
            "weak_question_types": weak_types,
            "weak_practice_parts": weak_parts,
            "practice_part_counts": dict(practice_parts),
            "filler_counts": dict(filler_counts),
        },
        "diagnosis": infer_diagnosis(reason_counts, unsatisfied_parts),
        "recommendations": recommendations or ["sentence_builder: 짧은 문장 5개로 다음 세션을 시작"],
    }


def infer_diagnosis(reason_counts: Counter, unsatisfied_parts: Counter | None = None) -> list[str]:
    diagnosis = []
    unsatisfied_parts = unsatisfied_parts or Counter()
    if reason_counts.get("no_response_3s", 0) or reason_counts.get("no_response_5s", 0):
        diagnosis.append("답변 시작 후 다음 생각으로 넘어가는 속도가 느린 편입니다.")
    if reason_counts.get("manual_help", 0):
        diagnosis.append("질문 유형별로 바로 꺼낼 수 있는 표현 chunk가 더 필요합니다.")
    if unsatisfied_parts:
        parts = ", ".join(part for part, _ in unsatisfied_parts.most_common(3))
        diagnosis.append(f"{parts} 파트에서 답변 조건을 자주 놓쳤습니다.")
    return diagnosis or ["이번 세션에서는 뚜렷한 약점 패턴이 많이 관찰되지 않았습니다."]


def build_ai_report(session: OpicSession) -> dict:
    base_report = build_rule_based_report(session)
    if not session.rescue_events and not session.practice_feedbacks:
        return base_report

    event_lines = []
    for event in session.rescue_events:
        event_lines.append(
            f"RESCUE Q{event.q_num} [{event.topic} / {event.question_type}] reason={event.reason}\n"
            f"Question: {event.question}\n"
            f"Transcript before stuck: {event.transcript_before}\n"
            f"Hint given: {event.hint_text}\n"
        )
    for feedback in session.practice_feedbacks[-10:]:
        event_lines.append(
            f"PRACTICE Q{feedback.q_num} [{feedback.topic} / {feedback.practice_part}] "
            f"satisfied={feedback.satisfied} reason={feedback.reason} quality={feedback.quality_score}\n"
            f"Answer: {feedback.answer}\n"
            f"Feedback: {feedback.feedback}\n"
            f"Improvement: {feedback.improvement}\n"
        )

    prompt = f"""You are an OPIc learning analyst for a Korean learner.

Analyze the session and recommend the next training. Be concise and practical.
Use the learner's actual stuck points, unsatisfied practice parts, and answer quality.

Return Korean text only in this exact format:
[막힘 원인]
- ...

[약점 태그]
- ...

[다음 훈련]
- ...

[다음 모의고사 전 목표]
- ...

Observed events:
{chr(10).join(event_lines)}
"""
    try:
        response = generate_with_fallback(
            contents=prompt,
            config={"temperature": 0.2, "max_output_tokens": 900},
            use_rag=True,
        )
        base_report["ai_analysis"] = response.text.strip()
    except Exception as exc:
        base_report["ai_analysis_error"] = str(exc)
    return base_report
