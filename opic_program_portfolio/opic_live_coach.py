import os
import random
from datetime import datetime

import streamlit as st
from google.genai import types
from streamlit_mic_recorder import mic_recorder

import prompts
from ai_engine import generate_with_fallback
from db_sq import load_chunk_bank, load_flow_outlines, load_user_scripts
from helpers import get_tts_audio


SURVEY_ITEMS = [
    "parks",
    "sports",
    "games",
    "TV",
    "reading",
    "domestic travel",
    "overseas travel",
    "staying at home",
    "movies",
    "walking",
    "jogging",
]

UNEXPECTED_TOPICS = [
    "recycling",
    "bank",
    "geography",
    "internet and technology",
    "public transportation",
    "housing",
    "holidays",
]


def init_state():
    defaults = {
        "q_num": 1,
        "questions": [],
        "records": [],
        "selected_survey": random.sample(SURVEY_ITEMS, 3),
        "selected_unexpected": random.sample(UNEXPECTED_TOPICS, 2),
        "backup_filename": f"opic_live_coach_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md",
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def get_question_info(q_num):
    if q_num == 1:
        return "Self-Introduction", "Self-Intro", False
    if q_num in [2, 3, 4]:
        return ["Description", "Habit", "Past Experience"][q_num - 2], st.session_state.selected_survey[0], False
    if q_num in [5, 6, 7]:
        return ["Description", "Habit", "Past Experience"][q_num - 5], st.session_state.selected_survey[1], False
    if q_num in [8, 9, 10]:
        return ["Description", "Past Experience", "Unexpected Incident"][q_num - 8], st.session_state.selected_unexpected[0], True
    if q_num in [11, 12, 13]:
        return ["Role-play: Ask", "Role-play: Resolve", "Role-play: Similar Experience"][q_num - 11], st.session_state.selected_survey[2], False
    if q_num in [14, 15]:
        return ["Comparison", "Current Issue"][q_num - 14], st.session_state.selected_unexpected[1], True
    return "General", "General", False


def preload_questions():
    sys_inst, prompt = prompts.get_preload_prompt(
        st.session_state.selected_survey,
        st.session_state.selected_unexpected,
    )
    response = generate_with_fallback(
        contents=prompt,
        system_instruction=sys_inst,
        use_rag=True,
        config={"temperature": 0.35, "max_output_tokens": 2200},
    )
    questions = [item.strip() for item in response.text.split("|||") if len(item.strip()) > 10]
    if len(questions) < 15:
        raise ValueError(f"Expected 15 questions, got {len(questions)}.")
    st.session_state.questions = questions[:15]
    st.session_state.q_num = 1
    st.session_state.records = []


def current_question():
    if not st.session_state.questions:
        return ""
    return st.session_state.questions[st.session_state.q_num - 1]


def normalize(text):
    return str(text or "").lower().replace("_", " ").replace("-", " ")


def find_matching_flow(outlines, topic, question_type):
    topic_norm = normalize(topic)
    type_norm = normalize(question_type)
    for outline in outlines.values():
        if not isinstance(outline, dict):
            continue
        if normalize(outline.get("topic")) == topic_norm and normalize(outline.get("question_type")) == type_norm:
            return outline
    for outline in outlines.values():
        if isinstance(outline, dict) and topic_norm in normalize(outline.get("topic")):
            return outline
    return {}


def format_flow_context(outline):
    if not outline:
        return ""
    parts = []
    for label in ["WHAT", "FEELING", "WHY", "BODY1", "BODY2", "CONCLUSION", "마무리"]:
        value = outline.get(label)
        if value:
            parts.append(f"{label}: {value}")
    return "\n".join(parts)


def format_storyline_context(scripts, topic):
    script = scripts.get(topic) or {}
    if not script:
        return ""
    labels = ["mp_what", "mp_feeling", "mp_why", "body1", "body2", "conclusion", "keywords"]
    return "\n".join(f"{label}: {script.get(label, '')}" for label in labels if script.get(label))


def format_chunk_context(chunk_bank, topic, question_type, limit=12):
    scored = []
    topic_norm = normalize(topic)
    type_norm = normalize(question_type)
    for chunk in chunk_bank:
        haystack = " ".join(
            [
                str(chunk.get("role", "")),
                str(chunk.get("natural_meaning", "")),
                str(chunk.get("literal_meaning", "")),
                " ".join(chunk.get("compatible_question_types", []) or []),
                " ".join(chunk.get("practice_cues", []) or []),
            ]
        )
        score = 0
        if type_norm and type_norm in normalize(haystack):
            score += 2
        if topic_norm and topic_norm in normalize(haystack):
            score += 1
        scored.append((score, chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    selected = [chunk for _, chunk in scored[:limit]]
    lines = []
    for item in selected:
        chunk = item.get("chunk", "")
        meaning = item.get("literal_meaning") or item.get("natural_meaning", "")
        example = item.get("example", "")
        if chunk:
            lines.append(f"- {chunk}: {meaning} / example: {example}")
    return "\n".join(lines)


def get_rescue(question, topic, question_type, partial_answer, stuck_note):
    outlines = load_flow_outlines()
    scripts = load_user_scripts()
    chunk_bank = load_chunk_bank()
    outline = find_matching_flow(outlines, topic, question_type)
    sys_inst, prompt = prompts.get_live_rescue_prompt(
        question=question,
        topic=topic,
        question_type=question_type,
        partial_answer=partial_answer,
        stuck_note=stuck_note,
        flow_context=format_flow_context(outline),
        chunk_context=format_chunk_context(chunk_bank, topic, question_type),
        storyline_context=format_storyline_context(scripts, topic),
    )
    return generate_with_fallback(
        contents=prompt,
        system_instruction=sys_inst,
        config={"temperature": 0.25, "max_output_tokens": 700},
    ).text.strip()


def transcribe_audio(audio_bytes):
    audio_part = types.Part.from_bytes(data=audio_bytes, mime_type="audio/mp3")
    response = generate_with_fallback(
        contents=[prompts.STT_PROMPT, audio_part],
        force_fallback=True,
        config={"temperature": 0.1},
    )
    return response.text.strip()


def save_record(question, topic, question_type, answer):
    st.session_state.records.append(
        {
            "q_num": st.session_state.q_num,
            "topic": topic,
            "question_type": question_type,
            "q": question,
            "a": answer,
        }
    )
    with open(st.session_state.backup_filename, "a", encoding="utf-8") as file:
        file.write(f"### Q{st.session_state.q_num}. [{topic} / {question_type}]\n")
        file.write(f"**Question:** {question}\n\n")
        file.write(f"**Answer:** {answer.replace(chr(10), ' ')}\n\n---\n\n")


def move_next():
    if st.session_state.q_num < 15:
        st.session_state.q_num += 1
        st.session_state.pop("live_coach_partial", None)
        st.session_state.pop("live_coach_stuck_note", None)
        st.session_state.pop("live_coach_rescue", None)
        st.rerun()
    st.session_state.finished = True
    st.rerun()


st.set_page_config(page_title="OPIc Live Coach", page_icon="🎙️", layout="centered")
init_state()

st.title("OPIc Live Coach")
st.caption("모의고사 형식으로 진행하되, 답변 중 막히는 순간 기존 flow/chunk/storyline 자료로 짧은 구조 힌트를 제공합니다.")

with st.sidebar:
    st.subheader("Session")
    st.write(f"Survey: {', '.join(st.session_state.selected_survey)}")
    st.write(f"Unexpected: {', '.join(st.session_state.selected_unexpected)}")
    if st.button("새 모의고사 시작", use_container_width=True):
        st.session_state.selected_survey = random.sample(SURVEY_ITEMS, 3)
        st.session_state.selected_unexpected = random.sample(UNEXPECTED_TOPICS, 2)
        st.session_state.backup_filename = f"opic_live_coach_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        with st.spinner("15개 질문을 준비하고 있습니다..."):
            preload_questions()
        st.session_state.finished = False
        st.rerun()

if not st.session_state.questions:
    st.info("시작 버튼을 누르면 OPIc 15문항을 한 번에 준비합니다.")
    if st.button("모의고사 시작", use_container_width=True):
        with st.spinner("15개 질문을 준비하고 있습니다..."):
            preload_questions()
        st.rerun()
    st.stop()

if st.session_state.get("finished"):
    st.success("모의고사가 끝났습니다.")
    st.write(f"답변 기록: `{st.session_state.backup_filename}`")
    with st.expander("전체 답변 보기"):
        for rec in st.session_state.records:
            st.markdown(f"**Q{rec['q_num']}. {rec['topic']} / {rec['question_type']}**")
            st.write(rec["q"])
            st.info(rec["a"])
    st.stop()

q_num = st.session_state.q_num
question_type, topic, _ = get_question_info(q_num)
question = current_question()

st.progress(q_num / 15)
st.subheader(f"Question {q_num} / 15")
st.caption(f"Type: {question_type} | Topic: {topic}")

audio_key = f"question_audio_{q_num}"
if audio_key not in st.session_state:
    st.session_state[audio_key] = get_tts_audio(question, "en-US-AriaNeural")

st.audio(st.session_state[audio_key], format="audio/mp3", autoplay=True)
with st.expander("질문 텍스트 보기"):
    st.write(question)

st.divider()
st.subheader("막혔을 때")
st.caption("실시간 스트리밍 감지는 아니고, 답변 중 멈춘 지점이나 한국어로 말하고 싶은 내용을 넣으면 바로 이어 말할 짧은 힌트를 줍니다.")

partial_answer = st.text_area(
    "지금까지 말한 내용",
    key="live_coach_partial",
    height=90,
    placeholder="예: I usually go to the park near my apartment, and...",
)
stuck_note = st.text_area(
    "막힌 지점 또는 한국어 의도",
    key="live_coach_stuck_note",
    height=80,
    placeholder="예: 강아지랑 산책하면서 스트레스가 풀린다는 말을 하고 싶음",
)

if st.button("막힘 힌트 받기", use_container_width=True):
    with st.spinner("저장된 flow와 chunk를 바탕으로 짧은 힌트를 만들고 있습니다..."):
        st.session_state.live_coach_rescue = get_rescue(question, topic, question_type, partial_answer, stuck_note)

if st.session_state.get("live_coach_rescue"):
    st.success(st.session_state.live_coach_rescue)

st.divider()
st.subheader("답변 제출")
voice_tab, text_tab = st.tabs(["음성 답변", "텍스트 답변"])

with voice_tab:
    audio = mic_recorder(
        start_prompt="녹음 시작",
        stop_prompt="녹음 중... 다시 누르면 완료",
        key=f"live_answer_mic_{q_num}",
    )
    if audio:
        st.audio(audio["bytes"])
        if st.button("음성으로 제출", key=f"submit_audio_{q_num}", use_container_width=True):
            with st.spinner("음성을 텍스트로 변환하고 저장하고 있습니다..."):
                answer = transcribe_audio(audio["bytes"])
                save_record(question, topic, question_type, answer)
            move_next()

with text_tab:
    answer_text = st.text_area("최종 답변", key=f"live_answer_text_{q_num}", height=140)
    if st.button("텍스트로 제출", key=f"submit_text_{q_num}", use_container_width=True):
        if not answer_text.strip():
            st.warning("답변을 먼저 입력하세요.")
        else:
            save_record(question, topic, question_type, answer_text.strip())
            move_next()

if st.button("이 질문 건너뛰기", use_container_width=True):
    save_record(question, topic, question_type, "skip")
    move_next()
