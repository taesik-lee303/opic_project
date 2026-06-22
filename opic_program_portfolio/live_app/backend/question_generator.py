from __future__ import annotations

import json

from ai_engine import generate_with_fallback

from .opic_session import OpicSession, fallback_questions, get_question_info


def build_question_plan(session: OpicSession) -> list[dict]:
    plan = []
    for q_num in range(1, 16):
        question_type, topic, is_unexpected = get_question_info(session, q_num)
        plan.append(
            {
                "q_num": q_num,
                "question_type": question_type,
                "topic": topic,
                "source": "unexpected" if is_unexpected else "survey",
            }
        )
    return plan


def get_rich_mock_prompt(session: OpicSession):
    plan = build_question_plan(session)
    sys_inst = """You are Eva, an expert OPIc mock-test interviewer.

Create a full 15-question OPIc mock test for an ambitious Korean learner targeting IM3/IH/AL.

The output must be realistic spoken interview questions, not short textbook prompts.
Each question should sound like Eva is speaking to the test taker.
"""

    prompt = f"""<TASK>
Generate exactly 15 English OPIc mock-test questions following the provided plan.
</TASK>

<QUESTION_PLAN_JSON>
{json.dumps(plan, ensure_ascii=False, indent=2)}
</QUESTION_PLAN_JSON>

<STRICT_RULES>
1. Follow the q_num, topic, and question_type exactly.
2. Q1 must be exactly: Tell me about yourself.
3. Q2-Q15 must be richer than a simple one-line prompt.
4. For Q2-Q15, write 2 to 4 natural spoken sentences per question.
5. For Description, ask for specific details and personal examples.
6. For Habit, ask about routine, frequency, where/when, and why.
7. For Past Experience, ask for one specific memorable experience with sequence and feelings.
8. For Unexpected Incident, ask what happened, how the learner handled it, and what changed afterward.
9. For Role-play: Ask, ask the learner to ask 3 to 4 questions in the role-play situation.
10. For Role-play: Resolve, create a realistic problem and ask the learner to explain, apologize/solve, and suggest an alternative.
11. For Role-play: Similar Experience, ask about a similar real-life experience and how it ended.
12. For Comparison, ask about past vs now with clear differences and reasons.
13. For Current Issue, ask for an issue, opinion, reason, and personal connection.
14. Do not include Korean.
15. Do not include numbering, labels, markdown, or explanations.
16. Separate the 15 questions only with the exact delimiter |||.
</STRICT_RULES>

<STYLE_EXAMPLE>
You indicated in the survey that you enjoy going to parks. Tell me about a park you usually visit. Where is it, what does it look like, and what do you normally do there? Please give me as many details as possible.
</STYLE_EXAMPLE>
"""
    return sys_inst, prompt


def parse_questions(raw_text: str) -> list[str]:
    questions = [item.strip() for item in raw_text.split("|||") if len(item.strip()) > 10]
    cleaned = []
    for question in questions:
        question = question.replace("\n", " ").strip()
        while "  " in question:
            question = question.replace("  ", " ")
        cleaned.append(question)
    return cleaned


def enrich_short_questions(session: OpicSession, questions: list[str]) -> list[str]:
    fallback = fallback_questions(session)
    output = []
    for idx in range(15):
        question = questions[idx].strip() if idx < len(questions) else ""
        if idx == 0:
            output.append("Tell me about yourself.")
            continue
        if len(question.split()) < 32:
            output.append(fallback[idx])
        else:
            output.append(question)
    return output


def generate_rich_mock_questions(session: OpicSession) -> list[str]:
    sys_inst, prompt = get_rich_mock_prompt(session)
    response = generate_with_fallback(
        contents=prompt,
        system_instruction=sys_inst,
        use_rag=True,
        config={"temperature": 0.35, "max_output_tokens": 4200},
    )
    questions = parse_questions(response.text)
    if len(questions) < 15:
        return fallback_questions(session)
    return enrich_short_questions(session, questions[:15])
