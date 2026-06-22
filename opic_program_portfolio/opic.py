import io
import time
import concurrent.futures
import streamlit.components.v1 as components
import streamlit as st
from streamlit_mic_recorder import mic_recorder
from google.genai import types
import random
import os
from datetime import datetime
import json
import re
import uuid
import prompts
from ai_engine import generate_with_fallback
from db_sq import load_failed_questions, save_failed_questions, load_user_profile, save_user_profile, load_user_scripts, save_user_scripts, load_user_level, save_user_level, load_flow_outlines, save_flow_outlines, load_chunk_bank, save_chunk_bank, load_learning_db, save_learning_db, save_mastered_sentence, sync_to_drive, get_legacy_reports, save_legacy_report, load_vocabulary, save_vocabulary
from helpers import get_tts_audio, save_session_state, clear_session_state, get_question_info

st.set_page_config(page_title="OPIc AI Tutor", page_icon="🎓")

# 서베이 및 주제 설정
SURVEY_ITEMS = ["공원 가기", "스포츠 관람", "게임 하기", "티비 시청", "독서", "운동을 전혀 하지 않음", "국내여행", "해외여행", "집에서 보내는 휴가", "영화보기", "걷기", "조깅"]
UNEXPECTED_TOPICS = ["재활용 (Recycling)", "은행 (Bank)", "지형 및 지리", "인터넷 및 기술", "대중교통", "주거 환경", "명절 및 기념일"]
FLOW_QUESTION_TYPES = ["Description", "Habit", "Past Experience", "Unexpected Incident", "Role-play: Ask", "Role-play: Resolve", "Role-play: Similar Experience", "Comparison", "Current Issue"]
FLOW_MEMORY_PARTS = ["WHAT", "FEELING", "WHY", "BODY1", "BODY2"]
FLOW_MEMORY_LEVELS = {
    1: {"name": "청크 이해·배열·복원", "mode": "chunk_mcq"},
    2: {"name": "키워드 힌트", "mode": "part_keywords"},
    3: {"name": "한국어 흐름", "mode": "part_korean"},
    4: {"name": "무힌트 파트", "mode": "part_label"},
    5: {"name": "녹음 후 비교", "mode": "recording"},
}
HANGUL_RE = re.compile(r"[가-힣]")
TRAIN_QUIZ_CACHE_SIZE = 5
QUIZ_CACHE_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=1)
FLOW_STOPWORDS = {
    "about", "actually", "after", "again", "also", "always", "because", "before", "being", "could",
    "every", "feel", "from", "have", "having", "into", "just", "like", "really", "some", "that",
    "then", "there", "thing", "this", "usually", "very", "when", "where", "which", "while", "with",
    "would", "it", "i", "my", "me", "to", "the", "a", "an", "and", "or", "but", "so", "of", "in",
    "on", "for", "is", "are", "was", "were", "be", "do", "go", "get", "can"
}

def _extract_tagged_field(text, tag, next_tags=None):
    next_tags = next_tags or []
    if next_tags:
        next_pattern = "|".join([re.escape(f"[{next_tag}]") for next_tag in next_tags])
        pattern = rf"{re.escape(f'[{tag}]')}\s*(.*?)(?={next_pattern}|$)"
    else:
        pattern = rf"{re.escape(f'[{tag}]')}\s*(.*)"
    match = re.search(pattern, text, re.DOTALL)
    return match.group(1).strip() if match else None

def parse_training_quiz_response(raw_text):
    clean_res = raw_text.replace('**', '')
    clean_res = re.sub(r'\[\d+\]', '', clean_res)

    intro_text = _extract_tagged_field(clean_res, "도입부", ["한국어"])
    ko_text = _extract_tagged_field(clean_res, "한국어", ["영어정답"])
    en_full_text = _extract_tagged_field(clean_res, "영어정답", ["빈칸대상"])
    target_text = _extract_tagged_field(clean_res, "빈칸대상")

    missing = [
        label for label, value in [
            ("도입부", intro_text),
            ("한국어", ko_text),
            ("영어정답", en_full_text),
            ("빈칸대상", target_text),
        ] if not value
    ]
    if missing:
        raise ValueError(f"AI 응답에 필수 항목이 없습니다: {', '.join(missing)}")

    if not HANGUL_RE.search(intro_text) or not HANGUL_RE.search(ko_text):
        raise ValueError("[도입부]와 [한국어] 항목은 반드시 한글을 포함해야 합니다. 영어로 출력된 응답은 저장하지 않습니다.")

    if not re.search(r"[A-Za-z]", en_full_text):
        raise ValueError("[영어정답] 항목에 영어 문장이 없습니다.")

    target_text = target_text.strip().strip(".,!?'\"")
    target_words = target_text.split()
    if len(target_words) not in (2, 3):
        raise ValueError(f"빈칸 대상은 정확히 2~3단어여야 합니다: '{target_text}'")

    return intro_text, ko_text, en_full_text.strip(), target_text

def parse_training_quiz_batch_response(raw_text):
    clean_res = raw_text.replace('**', '')
    clean_res = re.sub(r'\[\d+\]', '', clean_res)
    blocks = re.findall(r'\[QUIZ\](.*?)\[/QUIZ\]', clean_res, re.DOTALL | re.IGNORECASE)
    if not blocks:
        blocks = [clean_res]

    parsed = []
    for block in blocks:
        topic = _extract_tagged_field(block, "주제", ["도입부"])
        try:
            intro, ko, en_full, target = parse_training_quiz_response(block)
            parsed.append({
                "topic": topic.strip() if topic else None,
                "intro": intro,
                "ko": ko,
                "en_full": en_full,
                "target": target,
            })
        except ValueError as e:
            print(f"[Quiz Cache] 배치 응답 일부 파싱 실패: {e}")
    return parsed

def parse_flow_outline_response(raw_text):
    clean_res = raw_text.replace('**', '')
    fields = {}
    tags = ["전략", "WHAT", "FEELING", "WHY", "BODY1", "BODY2", "마무리", "WHAT_KO", "FEELING_KO", "WHY_KO", "BODY1_KO", "BODY2_KO", "한국어흐름"]
    for idx, tag in enumerate(tags):
        next_tags = tags[idx + 1:]
        fields[tag] = _extract_tagged_field(clean_res, tag, next_tags) or ""

    required = ["전략", "WHAT", "FEELING", "WHY", "BODY1", "BODY2"]
    missing = [tag for tag in required if not fields[tag]]
    if missing:
        raise ValueError(f"AI 응답에 필수 항목이 없습니다: {', '.join(missing)}")

    english_parts = [fields[tag] for tag in ["WHAT", "FEELING", "WHY", "BODY1", "BODY2", "마무리"] if fields[tag]]
    if not re.search(r"[A-Za-z]", " ".join(english_parts)):
        raise ValueError("영어 흐름 문장이 생성되지 않았습니다.")

    fields["part_korean_hints"] = {
        "WHAT": fields.get("WHAT_KO", ""),
        "FEELING": fields.get("FEELING_KO", ""),
        "WHY": fields.get("WHY_KO", ""),
        "BODY1": fields.get("BODY1_KO", ""),
        "BODY2": fields.get("BODY2_KO", ""),
    }
    return fields

def get_flow_outline_key(topic, question_type):
    return f"{topic}__{question_type}".replace("/", "_")

def render_flow_section(title, text):
    if text:
        st.markdown(f"**{title}**")
        st.write(text)

def get_flow_english_text(outline):
    return " ".join([
        outline.get("WHAT", ""),
        outline.get("FEELING", ""),
        outline.get("WHY", ""),
        outline.get("BODY1", ""),
        outline.get("BODY2", ""),
        outline.get("마무리", "")
    ]).strip()

def get_flow_fragments(outline):
    return [(label, outline.get(label, "")) for label in ["WHAT", "FEELING", "WHY", "BODY1", "BODY2", "마무리"] if outline.get(label, "")]

def extract_flow_keywords(text, limit=5):
    words = re.findall(r"[A-Za-z][A-Za-z'-]{2,}", text.lower())
    keywords = []
    for word in words:
        clean_word = word.strip("'")
        if clean_word in FLOW_STOPWORDS or clean_word in keywords:
            continue
        keywords.append(clean_word)
        if len(keywords) >= limit:
            break
    return keywords

def generate_flow_outline(topic, question_type, script_data):
    user_script_text = format_storyline_for_prompt(script_data)
    sys_inst, prompt = prompts.get_flow_outline_prompt(topic, question_type, user_script_text)
    res = generate_with_fallback(
        contents=prompt,
        config={'temperature': 0.35, 'max_output_tokens': 900},
        system_instruction=sys_inst
    ).text.strip()
    parsed_outline = parse_flow_outline_response(res)
    parsed_outline.update({
        "topic": topic,
        "question_type": question_type,
        "raw": res,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    return parsed_outline

def render_flow_part_answer_form(outline_key, selected_flow_topic, selected_flow_type, current_outline, fragments, cue_mode):
    st.markdown("##### 내 답안 작성")
    st.caption("각 파트의 힌트 바로 아래에 영어 답안을 적어보세요. 원문과 달라도 흐름과 의미가 살아 있으면 통과로 평가합니다.")

    user_parts = {}
    for label, text in fragments:
        st.markdown(f"**{label}**")
        if cue_mode == "full":
            st.write(text)
        elif cue_mode == "keywords":
            keywords = extract_flow_keywords(text)
            st.caption(f"키워드: {', '.join(keywords) if keywords else '(키워드 없음)'}")
        elif cue_mode == "hidden":
            if st.checkbox(f"{label} 원문 보기", key=f"reveal_{outline_key}_{label}"):
                st.write(text)

        user_parts[label] = st.text_area(
            f"{label} 답안",
            key=f"flow_part_answer_{outline_key}_{label}",
            height=75,
            placeholder=f"{label}에 해당하는 영어 문장을 직접 적어보세요.",
            label_visibility="collapsed"
        )

    if not st.button("합격도 평가하기", key=f"flow_part_eval_{outline_key}", use_container_width=True):
        return

    if not any(answer.strip() for answer in user_parts.values()):
        st.warning("답안을 하나 이상 입력해 주세요.")
        return

    target_text = "\n".join([f"[{label}] {current_outline.get(label, '')}" for label, _ in fragments])
    user_text = "\n".join([f"[{label}] {answer.strip()}" for label, answer in user_parts.items()])

    with st.spinner("파트별 답안을 평가하고 있습니다..."):
        try:
            sys_inst, prompt = prompts.get_flow_part_eval_prompt(
                selected_flow_topic,
                selected_flow_type,
                target_text,
                user_text
            )
            feedback = generate_with_fallback(
                contents=prompt,
                config={'temperature': 0.2, 'max_output_tokens': 800},
                system_instruction=sys_inst
            ).text

            if re.search(r"판정:\s*PASS", feedback, re.IGNORECASE):
                st.success(feedback)
            elif re.search(r"판정:\s*PARTIAL", feedback, re.IGNORECASE):
                st.warning(feedback)
            else:
                st.error(feedback)
        except Exception as e:
            st.error(f"합격도 평가에 실패했습니다: {e}")

def clear_flow_answer_inputs():
    for key in list(st.session_state.keys()):
        if key.startswith("flow_part_answer_") or key.startswith("flow_part_eval_"):
            del st.session_state[key]

def get_memory_quiz_bank(outlines):
    bank = []
    for key, outline in outlines.items():
        if not isinstance(outline, dict):
            continue
        topic = outline.get("topic")
        q_type = outline.get("question_type")
        if not topic or not q_type:
            continue
        for part in FLOW_MEMORY_PARTS:
            if outline.get(part):
                bank.append({
                    "id": f"{key}__{part}",
                    "outline_key": key,
                    "topic": topic,
                    "question_type": q_type,
                    "part": part,
                    "outline": outline,
                })
    return bank

def get_memory_recording_bank(outlines):
    bank = []
    for key, outline in outlines.items():
        if isinstance(outline, dict) and outline.get("topic") and outline.get("question_type") and get_flow_english_text(outline):
            bank.append({
                "id": key,
                "outline_key": key,
                "topic": outline.get("topic"),
                "question_type": outline.get("question_type"),
                "outline": outline,
            })
    return bank

def parse_flow_chunk_mcq_response(raw_text):
    clean_res = raw_text.replace('**', '')
    quizzes = []

    json_text = clean_res.strip()
    fence_match = re.search(r'```(?:json)?\s*(.*?)```', json_text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        json_text = fence_match.group(1).strip()
    object_match = re.search(r'\{.*\}', json_text, re.DOTALL)
    if object_match:
        try:
            data = json.loads(object_match.group(0))
            raw_quizzes = data.get("quizzes", [])
            for item in raw_quizzes:
                options = item.get("options", {})
                answer = str(item.get("answer", "")).strip().upper()[:1]
                quiz = {
                    "question": str(item.get("question", "")).strip(),
                    "options": {
                        "A": str(options.get("A", "")).strip(),
                        "B": str(options.get("B", "")).strip(),
                        "C": str(options.get("C", "")).strip(),
                        "D": str(options.get("D", "")).strip(),
                    },
                    "answer": answer,
                    "explanation": str(item.get("explanation", "")).strip(),
                }
                if quiz["question"] and all(quiz["options"].values()) and answer in quiz["options"] and quiz["explanation"]:
                    quizzes.append(quiz)
            if len(quizzes) == 3:
                return quizzes
        except Exception as e:
            print(f"[Chunk MCQ JSON Parse Failed] {e}")
            quizzes = []

    q_starts = list(re.finditer(r'(?im)^\s*(?:#{1,6}\s*)?\[?Q(\d+)\]?\s*[\).:：-]?\s*', clean_res))
    if q_starts:
        blocks = []
        for idx, start in enumerate(q_starts):
            end = q_starts[idx + 1].start() if idx + 1 < len(q_starts) else len(clean_res)
            blocks.append(clean_res[start.start():end])
    else:
        blocks = re.findall(r'\[Q\d+\](.*?)\[/Q\d+\]', clean_res, re.DOTALL | re.IGNORECASE)

    def clean_field(value):
        value = re.sub(r'\[/Q\d+\]\s*$', '', value.strip(), flags=re.IGNORECASE)
        return value.strip()

    def extract_tag_or_line(block, tag_names, next_labels=None):
        tag_pattern = "|".join([re.escape(tag) for tag in tag_names])
        if next_labels:
            next_pattern = "|".join([re.escape(label) for label in next_labels])
            pattern = rf'(?is)(?:\[(?:{tag_pattern})\]|(?:{tag_pattern})\s*[:：])\s*(.*?)(?=^\s*\[?(?:{next_pattern})\]?\s*[\).:：-])'
        else:
            pattern = rf'(?is)(?:\[(?:{tag_pattern})\]|(?:{tag_pattern})\s*[:：])\s*(.*)'
        match = re.search(pattern, block, re.MULTILINE)
        return clean_field(match.group(1)) if match else ""

    def extract_option(block, label, next_label=None):
        if next_label:
            pattern = rf'(?ims)^\s*\[?{label}\]?\s*[\).:：-]\s*(.*?)(?=^\s*\[?{next_label}\]?\s*[\).:：-])'
        else:
            pattern = rf'(?ims)^\s*\[?{label}\]?\s*[\).:：-]\s*(.*?)(?=^\s*(?:\[?Answer\]?|정답|답)\s*[\]:：-]|^\s*\[?Explanation\]?|^\s*해설|\Z)'
        match = re.search(pattern, block)
        return clean_field(match.group(1)) if match else ""

    def extract_question(block):
        tagged = extract_tag_or_line(block, ["Question", "질문"], ["A"])
        if tagged:
            return tagged
        block_without_header = re.sub(r'(?im)^\s*(?:#{1,6}\s*)?\[?Q\d+\]?\s*[\).:：-]?\s*', '', block, count=1).strip()
        match = re.search(r'(?is)(.*?)(?=^\s*\[?A\]?\s*[\).:：-])', block_without_header, re.MULTILINE)
        return clean_field(match.group(1)) if match else ""

    def extract_answer(block):
        patterns = [
            r'(?im)^\s*\[?Answer\]?\s*[\]:：-]\s*([ABCD])\b',
            r'(?im)^\s*정답\s*[\]:：은는-]*\s*([ABCD])\b',
            r'(?im)정답\s*은\s*([ABCD])\b',
        ]
        for pattern in patterns:
            match = re.search(pattern, block)
            if match:
                return match.group(1).upper()
        return ""

    def extract_explanation(block):
        explanation = extract_tag_or_line(block, ["Explanation", "해설"])
        if explanation:
            return explanation
        match = re.search(r'(?is)^\s*(?:해설|Explanation)\s*[:：-]\s*(.*)', block, re.MULTILINE)
        return clean_field(match.group(1)) if match else ""

    for block in blocks:
        question = extract_question(block)
        options = {
            "A": extract_option(block, "A", "B"),
            "B": extract_option(block, "B", "C"),
            "C": extract_option(block, "C", "D"),
            "D": extract_option(block, "D"),
        }
        answer = extract_answer(block)
        explanation = extract_explanation(block)
        if question and all(options.values()) and answer in options and explanation:
            quizzes.append({
                "question": question,
                "options": options,
                "answer": answer,
                "explanation": explanation,
            })
    if len(quizzes) != 3:
        print(f"[Chunk MCQ Parse Failed] parsed={len(quizzes)} raw_response=\n{raw_text}\n")
        raise ValueError(f"청킹 객관식 퀴즈 3문항을 파싱하지 못했습니다. 파싱된 문항 수: {len(quizzes)}")
    return quizzes

def get_flow_chunk_quiz(problem):
    if "flow_chunk_quiz_cache" not in st.session_state:
        st.session_state.flow_chunk_quiz_cache = {}
    cache = st.session_state.flow_chunk_quiz_cache
    cache_key = f"json_v2::{problem['id']}"
    if cache_key in cache:
        return cache[cache_key]

    sys_inst, prompt = prompts.get_flow_chunk_mcq_prompt(
        problem["topic"],
        problem["question_type"],
        get_flow_english_text(problem["outline"])
    )
    res = generate_with_fallback(
        contents=prompt,
        config={'temperature': 0.35, 'max_output_tokens': 1400},
        system_instruction=sys_inst
    ).text.strip()
    try:
        quizzes = parse_flow_chunk_mcq_response(res)
    except Exception:
        print(f"[Chunk MCQ Raw Response]\n{res}\n")
        raise
    cache[cache_key] = quizzes
    return quizzes

def parse_flow_chunk_drill_response(raw_text):
    json_text = raw_text.replace('**', '').strip()
    fence_match = re.search(r'```(?:json)?\s*(.*?)```', json_text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        json_text = fence_match.group(1).strip()
    object_match = re.search(r'\{.*\}', json_text, re.DOTALL)
    if not object_match:
        print(f"[Chunk Drill Parse Failed] raw_response=\n{raw_text}\n")
        raise ValueError("청크 드릴 JSON을 찾지 못했습니다.")

    data = json.loads(object_match.group(0))
    quiz = data.get("meaning_quiz", {})
    options = quiz.get("options", {})
    chunks = [str(chunk).strip() for chunk in data.get("chunks", []) if str(chunk).strip()]
    answer = str(quiz.get("answer", "")).strip().upper()[:1]
    drill = {
        "sentence": str(data.get("sentence", "")).strip(),
        "korean_meaning": str(data.get("korean_meaning", "")).strip(),
        "chunks": chunks,
        "focus_chunk": str(data.get("focus_chunk", "")).strip(),
        "focus_chunk_literal_hint": str(data.get("focus_chunk_literal_hint", "")).strip(),
        "blank_chunk": str(data.get("blank_chunk", "")).strip(),
        "partial_blank_answer": str(data.get("partial_blank_answer", "")).strip(),
        "meaning_quiz": {
            "question": str(quiz.get("question", "")).strip(),
            "options": {
                "A": str(options.get("A", "")).strip(),
                "B": str(options.get("B", "")).strip(),
                "C": str(options.get("C", "")).strip(),
                "D": str(options.get("D", "")).strip(),
            },
            "answer": answer,
            "explanation": str(quiz.get("explanation", "")).strip(),
        }
    }
    if not drill["sentence"] or len(chunks) < 4 or len(chunks) > 7:
        raise ValueError("청크 드릴 문장 또는 청크 개수가 올바르지 않습니다.")
    if drill["blank_chunk"] not in chunks:
        drill["blank_chunk"] = drill["focus_chunk"] if drill["focus_chunk"] in chunks else chunks[min(1, len(chunks) - 1)]
    if not drill["partial_blank_answer"] or drill["partial_blank_answer"] not in drill["focus_chunk"]:
        focus_words = drill["focus_chunk"].split()
        drill["partial_blank_answer"] = focus_words[-1] if focus_words else drill["focus_chunk"]
    if not drill["focus_chunk_literal_hint"]:
        drill["focus_chunk_literal_hint"] = drill["korean_meaning"]
    if not drill["meaning_quiz"]["question"] or not all(drill["meaning_quiz"]["options"].values()) or answer not in drill["meaning_quiz"]["options"]:
        raise ValueError("청크 의미 객관식 문항이 올바르지 않습니다.")

    original_answer_text = drill["meaning_quiz"]["options"][answer]
    option_values = list(drill["meaning_quiz"]["options"].values())
    random.shuffle(option_values)
    labels = ["A", "B", "C", "D"]
    shuffled_options = dict(zip(labels, option_values))
    drill["meaning_quiz"]["options"] = shuffled_options
    drill["meaning_quiz"]["answer"] = next(label for label, value in shuffled_options.items() if value == original_answer_text)
    return drill

def get_flow_chunk_drill(problem):
    if "flow_chunk_drill_cache" not in st.session_state:
        st.session_state.flow_chunk_drill_cache = {}
    cache = st.session_state.flow_chunk_drill_cache
    cache_key = f"drill_v5::{problem['outline_key']}"
    if cache_key in cache:
        return cache[cache_key]

    sys_inst, prompt = prompts.get_flow_chunk_drill_prompt(
        problem["topic"],
        problem["question_type"],
        get_flow_english_text(problem["outline"])
    )
    res = generate_with_fallback(
        contents=prompt,
        config={'temperature': 0.25, 'max_output_tokens': 1200},
        system_instruction=sys_inst
    ).text.strip()
    try:
        drill = parse_flow_chunk_drill_response(res)
    except Exception:
        print(f"[Chunk Drill Raw Response]\n{res}\n")
        raise
    cache[cache_key] = drill
    return drill

def get_flow_memory_progress():
    if "flow_memory_progress" not in st.session_state:
        st.session_state.flow_memory_progress = {"level": 1, "solved": {}}
    progress = st.session_state.flow_memory_progress
    progress.setdefault("level", 1)
    progress.setdefault("solved", {})
    progress.setdefault("chunk_subjective_pending", [])
    progress.setdefault("chunk_mcq_passed", [])
    progress.setdefault("chunk_mcq_streak", 0)
    progress.setdefault("chunk_pipeline_stage", {})
    progress.setdefault("chunk_blank_due", {})
    return progress

def get_flow_memory_level():
    progress = get_flow_memory_progress()
    level = int(progress.get("level", 1))
    return min(max(level, 1), max(FLOW_MEMORY_LEVELS))

def get_flow_memory_solved_set(level):
    progress = get_flow_memory_progress()
    key = str(level)
    progress["solved"].setdefault(key, [])
    return set(progress["solved"][key])

def mark_flow_memory_solved(level, problem_id):
    progress = get_flow_memory_progress()
    key = str(level)
    solved = set(progress["solved"].get(key, []))
    solved.add(problem_id)
    progress["solved"][key] = sorted(solved)

def enqueue_chunk_blank_review(outline_id):
    progress = get_flow_memory_progress()
    solved = get_flow_memory_solved_set(1)
    if outline_id not in solved:
        set_chunk_pipeline_stage(outline_id, "partial_blank")
        due = dict(progress.get("chunk_blank_due", {}))
        due[outline_id] = random.randint(2, 4)
        progress["chunk_blank_due"] = due

def schedule_chunk_stage(outline_id, stage, min_due=2, max_due=4):
    set_chunk_pipeline_stage(outline_id, stage)
    progress = get_flow_memory_progress()
    due = dict(progress.get("chunk_blank_due", {}))
    due[outline_id] = random.randint(min_due, max_due)
    progress["chunk_blank_due"] = due

def mark_chunk_mcq_passed(outline_id):
    progress = get_flow_memory_progress()
    passed = set(progress.get("chunk_mcq_passed", []))
    passed.add(outline_id)
    progress["chunk_mcq_passed"] = sorted(passed)
    progress["chunk_mcq_streak"] = int(progress.get("chunk_mcq_streak", 0)) + 1
    due = dict(progress.get("chunk_blank_due", {}))
    for key in list(due.keys()):
        if key != outline_id:
            due[key] = max(0, int(due.get(key, 0)) - 1)
    progress["chunk_blank_due"] = due

def dequeue_chunk_subjective(outline_id):
    progress = get_flow_memory_progress()
    pending = [item for item in progress.get("chunk_subjective_pending", []) if item != outline_id]
    progress["chunk_subjective_pending"] = pending
    progress["chunk_mcq_streak"] = 0
    due = dict(progress.get("chunk_blank_due", {}))
    due.pop(outline_id, None)
    progress["chunk_blank_due"] = due

def set_chunk_pipeline_stage(outline_id, stage):
    progress = get_flow_memory_progress()
    stages = dict(progress.get("chunk_pipeline_stage", {}))
    if stage:
        stages[outline_id] = stage
    else:
        stages.pop(outline_id, None)
    progress["chunk_pipeline_stage"] = stages

def choose_chunk_mixed_problem(outlines):
    bank = get_memory_recording_bank(outlines)
    solved = get_flow_memory_solved_set(1)
    progress = get_flow_memory_progress()
    stages = {k: v for k, v in progress.get("chunk_pipeline_stage", {}).items() if k not in solved and v in ["partial_blank", "blank"]}
    pending_ids = list(stages.keys())
    due = dict(progress.get("chunk_blank_due", {}))

    current = st.session_state.get("flow_memory_current_problem")
    if current and current.get("level") == 1:
        if current.get("kind") not in ["meaning", "partial_blank", "blank"]:
            st.session_state.pop("flow_memory_current_problem", None)
            current = None
    if current and current.get("level") == 1:
        for item in bank:
            if current.get("outline_id") == item["id"] and item["id"] not in solved:
                problem = dict(item)
                problem["kind"] = current.get("kind", "meaning")
                problem["id"] = current["id"]
                return problem, len(bank), len(solved)

    new_candidates = [item for item in bank if item["id"] not in solved and item["id"] not in stages]
    due_pending_ids = [outline_id for outline_id in pending_ids if int(due.get(outline_id, 0)) <= 0]
    should_continue_pipeline = bool(due_pending_ids) or (pending_ids and not new_candidates)

    if should_continue_pipeline:
        outline_id = random.choice(due_pending_ids or pending_ids)
        base = next((item for item in bank if item["id"] == outline_id), None)
        if base:
            stage = "blank"
            problem = dict(base)
            problem["kind"] = stage
            problem["id"] = f"{outline_id}__{stage}"
            st.session_state.flow_memory_current_problem = {
                "level": 1,
                "id": problem["id"],
                "outline_id": outline_id,
                "kind": stage,
            }
            return problem, len(bank), len(solved)

    if new_candidates:
        base = random.choice(new_candidates)
        problem = dict(base)
        problem["kind"] = "meaning"
        problem["id"] = f"{base['id']}__meaning"
        st.session_state.flow_memory_current_problem = {
            "level": 1,
            "id": problem["id"],
            "outline_id": base["id"],
            "kind": "meaning",
        }
        return problem, len(bank), len(solved)

    return None, len(bank), len(solved)

def maybe_level_up_flow_memory(level, total_count):
    solved_count = len(get_flow_memory_solved_set(level))
    if total_count > 0 and solved_count >= total_count and level < max(FLOW_MEMORY_LEVELS):
        progress = get_flow_memory_progress()
        progress["level"] = level + 1
        st.session_state.pop("flow_memory_current_problem", None)
        st.success(f"레벨 {level}의 모든 문제를 풀었습니다. 레벨 {level + 1}로 올라갑니다.")
        st.rerun()

def choose_flow_memory_problem(level, outlines):
    level_info = FLOW_MEMORY_LEVELS[level]
    if level_info["mode"] == "chunk_mcq":
        return choose_chunk_mixed_problem(outlines)
    bank = get_memory_recording_bank(outlines) if level_info["mode"] in ["recording", "chunk_mcq"] else get_memory_quiz_bank(outlines)
    solved = get_flow_memory_solved_set(level)
    remaining = [item for item in bank if item["id"] not in solved]
    if not remaining:
        return None, len(bank), len(solved)

    current = st.session_state.get("flow_memory_current_problem")
    if current and current.get("level") == level and current.get("id") in {item["id"] for item in remaining}:
        for item in remaining:
            if item["id"] == current["id"]:
                return item, len(bank), len(solved)

    problem = random.choice(remaining)
    st.session_state.flow_memory_current_problem = {"level": level, "id": problem["id"]}
    return problem, len(bank), len(solved)

def is_pass_feedback(feedback):
    return bool(re.search(r"판정:\s*PASS", feedback, re.IGNORECASE))

def get_part_korean_hint(outline, part):
    hints = outline.get("part_korean_hints", {})
    if isinstance(hints, dict) and hints.get(part):
        return hints[part]
    return ""

def parse_flow_part_korean_hints(raw_text):
    clean_res = raw_text.replace('**', '')
    return {
        "WHAT": _extract_tagged_field(clean_res, "WHAT_KO", ["FEELING_KO"]) or "",
        "FEELING": _extract_tagged_field(clean_res, "FEELING_KO", ["WHY_KO"]) or "",
        "WHY": _extract_tagged_field(clean_res, "WHY_KO", ["BODY1_KO"]) or "",
        "BODY1": _extract_tagged_field(clean_res, "BODY1_KO", ["BODY2_KO"]) or "",
        "BODY2": _extract_tagged_field(clean_res, "BODY2_KO") or "",
    }

def outline_needs_part_korean_hints(outline):
    hints = outline.get("part_korean_hints", {})
    if not isinstance(hints, dict):
        return True
    return any(outline.get(part) and not hints.get(part) for part in FLOW_MEMORY_PARTS)

def fill_flow_part_korean_hints(outline):
    sys_inst, prompt = prompts.get_flow_part_korean_hints_prompt(
        outline.get("topic", ""),
        outline.get("question_type", ""),
        outline
    )
    res = generate_with_fallback(
        contents=prompt,
        config={'temperature': 0.1, 'max_output_tokens': 400},
        system_instruction=sys_inst
    ).text.strip()
    hints = parse_flow_part_korean_hints(res)
    outline["part_korean_hints"] = hints
    outline["WHAT_KO"] = hints.get("WHAT", "")
    outline["FEELING_KO"] = hints.get("FEELING", "")
    outline["WHY_KO"] = hints.get("WHY", "")
    outline["BODY1_KO"] = hints.get("BODY1", "")
    outline["BODY2_KO"] = hints.get("BODY2", "")
    outline["hint_updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return outline

def parse_chunk_bank_response(raw_text):
    json_text = raw_text.replace('**', '').strip()
    fence_match = re.search(r'```(?:json)?\s*(.*?)```', json_text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        json_text = fence_match.group(1).strip()
    object_match = re.search(r'\{.*\}', json_text, re.DOTALL)
    if not object_match:
        print(f"[Chunk Bank Parse Failed] raw_response=\n{raw_text}\n")
        raise ValueError("청크 은행 JSON을 찾지 못했습니다.")

    json_body = object_match.group(0)
    try:
        data = json.loads(json_body)
        raw_chunks = data.get("chunks", [])
    except json.JSONDecodeError as e:
        print(f"[Chunk Bank JSON Parse Failed] {e}\nraw_response=\n{raw_text}\n")
        raw_chunks = extract_chunk_objects_from_broken_json(json_body)
    if not isinstance(raw_chunks, list):
        raise ValueError("청크 목록 형식이 올바르지 않습니다.")

    chunks = []
    seen = set()
    for item in raw_chunks:
        if not isinstance(item, dict):
            continue
        chunk_text = str(item.get("chunk", "")).strip()
        if not chunk_text or not re.search(r"[A-Za-z]", chunk_text):
            continue
        key = re.sub(r"\s+", " ", chunk_text.lower())
        if key in seen:
            continue
        seen.add(key)
        chunks.append({
            "id": str(uuid.uuid4()),
            "chunk": chunk_text,
            "literal_meaning": str(item.get("literal_meaning", "")).strip(),
            "natural_meaning": str(item.get("natural_meaning", "")).strip(),
            "role": str(item.get("role", "")).strip() or "transition",
            "pattern": str(item.get("pattern", "")).strip() or chunk_text,
            "example": str(item.get("example", "")).strip(),
            "source_sentence": str(item.get("source_sentence", "")).strip(),
            "compatible_parts": item.get("compatible_parts", []) if isinstance(item.get("compatible_parts", []), list) else [],
            "compatible_question_types": item.get("compatible_question_types", []) if isinstance(item.get("compatible_question_types", []), list) else [],
            "practice_cues": item.get("practice_cues", []) if isinstance(item.get("practice_cues", []), list) else [],
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })

    if len(chunks) < 8:
        print(f"[Chunk Bank Too Small] parsed={len(chunks)} raw_response=\n{raw_text}\n")
        raise ValueError(f"핵심 청크를 충분히 추출하지 못했습니다. 파싱된 청크 수: {len(chunks)}")
    return chunks

def extract_chunk_objects_from_broken_json(json_body):
    chunks_match = re.search(r'"chunks"\s*:\s*\[', json_body)
    if not chunks_match:
        return []

    objects = []
    depth = 0
    obj_start = None
    in_string = False
    escape = False

    for idx in range(chunks_match.end(), len(json_body)):
        char = json_body[idx]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                obj_start = idx
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and obj_start is not None:
                obj_text = json_body[obj_start:idx + 1]
                try:
                    objects.append(json.loads(obj_text))
                except json.JSONDecodeError as e:
                    print(f"[Chunk Object Parse Skipped] {e}: {obj_text[:300]}")
                obj_start = None
        elif char == "]" and depth == 0:
            break

    return objects

def format_flow_records_for_chunk_bank(outlines, limit=120):
    records = []
    for key, outline in outlines.items():
        if not isinstance(outline, dict):
            continue
        topic = outline.get("topic", "")
        q_type = outline.get("question_type", "")
        english_text = get_flow_english_text(outline)
        if not topic or not q_type or not english_text:
            continue
        records.append(
            f"[{topic} | {q_type}]\n"
            f"WHAT: {outline.get('WHAT', '')}\n"
            f"FEELING: {outline.get('FEELING', '')}\n"
            f"WHY: {outline.get('WHY', '')}\n"
            f"BODY1: {outline.get('BODY1', '')}\n"
            f"BODY2: {outline.get('BODY2', '')}\n"
            f"CONCLUSION: {outline.get('留덈Т由?', '')}"
        )
        if len(records) >= limit:
            break
    return "\n\n".join(records)

def is_chunk_eval_pass(feedback):
    return bool(re.search(r"판정:\s*(PASS|PARTIAL)", feedback, re.IGNORECASE))

def normalize_chunk_answer(text):
    return re.sub(r"[^a-z0-9']+", "", text.lower())

def get_chunk_sentence_for_practice(chunk_item, fallback_sentence=""):
    chunk = chunk_item.get("chunk", "")
    candidates = [
        chunk_item.get("source_sentence", ""),
        chunk_item.get("example", ""),
        fallback_sentence,
    ]
    for sentence in candidates:
        if sentence and chunk and normalize_chunk_answer(chunk) in normalize_chunk_answer(sentence):
            return sentence
    return chunk_item.get("example", "") or fallback_sentence or chunk

def blank_chunk_in_sentence(sentence, chunk):
    if not sentence or not chunk:
        return sentence
    pattern = re.compile(re.escape(chunk), re.IGNORECASE)
    blanked, count = pattern.subn("____", sentence, count=1)
    if count:
        return blanked
    return f"____ {sentence}" if sentence else "____"

def get_chunk_training_stats():
    if "chunk_training_stats" not in st.session_state:
        st.session_state.chunk_training_stats = {
            "recognition": {"pass": 0, "try": 0},
            "script_blank": {"pass": 0, "try": 0},
            "cue_recall": {"pass": 0, "try": 0},
            "transform": {"pass": 0, "try": 0},
            "application": {"pass": 0, "try": 0},
        }
    return st.session_state.chunk_training_stats

def mark_chunk_training_result(mode, passed):
    stats = get_chunk_training_stats()
    stats.setdefault(mode, {"pass": 0, "try": 0})
    stats[mode]["try"] += 1
    if passed:
        stats[mode]["pass"] += 1

def choose_chunk_training_problem(chunk_bank, outlines, scripts):
    if not chunk_bank:
        return None

    current = st.session_state.get("chunk_train_current")
    chunk_ids = {chunk.get("id") for chunk in chunk_bank}
    if current and current.get("chunk_id") in chunk_ids:
        return current

    chunk = random.choice(chunk_bank)
    outline_candidates = [
        outline for outline in outlines.values()
        if isinstance(outline, dict) and outline.get("topic") and outline.get("question_type")
    ]
    preferred_types = set(chunk.get("compatible_question_types", []))
    if preferred_types:
        preferred = [outline for outline in outline_candidates if outline.get("question_type") in preferred_types]
        if preferred:
            outline_candidates = preferred

    if outline_candidates:
        outline = random.choice(outline_candidates)
        topic = outline.get("topic", "")
        question_type = outline.get("question_type", "")
        source_example = get_flow_english_text(outline)
    else:
        valid_topics = [topic for topic, data in scripts.items() if isinstance(data, dict) and (data.get("mp_what") or data.get("body1"))]
        topic = random.choice(valid_topics) if valid_topics else ""
        question_type = random.choice(FLOW_QUESTION_TYPES)
        source_example = chunk.get("example", "")

    practice_cues = chunk.get("practice_cues", [])
    cue = random.choice(practice_cues) if practice_cues else f"{topic} 주제에서 '{chunk.get('chunk', '')}' 청크를 써서 1-2문장으로 답해보세요."
    current = {
        "chunk_id": chunk.get("id"),
        "topic": topic,
        "question_type": question_type,
        "cue": cue,
        "source_example": source_example,
    }
    st.session_state.chunk_train_current = current
    return current

def render_chunk_bank_trainer(outlines, scripts):
    st.divider()
    st.subheader("핵심 청크 자동화 훈련")
    st.caption("저장된 주제×유형 흐름 전체를 AI가 분석해서, 여러 답변에 재사용 가능한 청크를 따로 모아 훈련합니다.")

    chunk_bank = load_chunk_bank()
    st.write(f"저장된 핵심 청크: **{len(chunk_bank)}개**")

    gen_col, next_col = st.columns(2)
    with gen_col:
        regenerate = st.button("전체 스크립트에서 핵심 청크 추출/갱신", use_container_width=True)
    with next_col:
        if st.button("다른 랜덤 청크로 연습", use_container_width=True, disabled=not bool(chunk_bank)):
            st.session_state.pop("chunk_train_current", None)
            st.session_state.pop("chunk_train_feedback", None)
            st.rerun()

    if regenerate:
        flow_records_text = format_flow_records_for_chunk_bank(outlines)
        if not flow_records_text:
            st.warning("먼저 주제×유형 흐름 암기 훈련에서 조합 스크립트를 생성해야 합니다.")
        else:
            with st.spinner("전체 흐름에서 반복해서 쓸 핵심 청크를 추출하고 있습니다..."):
                try:
                    sys_inst, prompt = prompts.get_chunk_bank_generation_prompt(flow_records_text)
                    res = generate_with_fallback(
                        contents=prompt,
                        config={'temperature': 0.2, 'max_output_tokens': 4500},
                        system_instruction=sys_inst
                    ).text.strip()
                    chunk_bank = parse_chunk_bank_response(res)
                    save_chunk_bank(chunk_bank)
                    st.session_state.pop("chunk_train_current", None)
                    st.session_state.pop("chunk_train_feedback", None)
                    st.success(f"핵심 청크 {len(chunk_bank)}개를 저장했습니다.")
                    st.rerun()
                except Exception as e:
                    st.error(f"핵심 청크 추출에 실패했습니다: {e}")

    if not chunk_bank:
        st.info("아직 청크 은행이 없습니다. 위 버튼으로 저장된 흐름 스크립트 전체에서 핵심 청크를 먼저 추출하세요.")
        return

    with st.expander("저장된 핵심 청크 목록 보기"):
        for idx, item in enumerate(chunk_bank, start=1):
            st.markdown(f"**{idx}. {item.get('chunk', '')}**")
            st.caption(f"{item.get('literal_meaning', '')} | {item.get('natural_meaning', '')}")

    problem = choose_chunk_training_problem(chunk_bank, outlines, scripts)
    chunk_item = next((item for item in chunk_bank if item.get("id") == problem.get("chunk_id")), chunk_bank[0])
    user_script = format_storyline_for_prompt(scripts.get(problem.get("topic"), {})) if problem.get("topic") in scripts else ""

    st.markdown("### 오늘의 청크")
    st.info(chunk_item.get("chunk", ""))
    info_col1, info_col2 = st.columns(2)
    with info_col1:
        st.markdown("**직역**")
        st.write(chunk_item.get("literal_meaning", ""))
        st.markdown("**패턴**")
        st.code(chunk_item.get("pattern", chunk_item.get("chunk", "")), language="text")
    with info_col2:
        st.markdown("**뉘앙스**")
        st.write(chunk_item.get("natural_meaning", ""))
        st.markdown("**예시**")
        st.write(chunk_item.get("example", ""))

    st.markdown("### 적용 연습")
    st.write(f"**주제:** {problem.get('topic') or '랜덤'}  \n**유형:** {problem.get('question_type')}")
    st.warning(problem.get("cue", "이 청크를 써서 1-2문장으로 답해보세요."))
    if problem.get("source_example"):
        with st.expander("내 스크립트 맥락 보기"):
            st.write(problem.get("source_example"))

    answer = st.text_area(
        "내 답변",
        key=f"chunk_train_answer_{chunk_item.get('id')}_{problem.get('topic')}_{problem.get('question_type')}",
        height=120,
        placeholder="청크를 그대로 또는 자연스럽게 변형해서 1-2문장으로 말하듯이 적어보세요."
    )

    if st.button("청크 사용 평가하기", use_container_width=True):
        if not answer.strip():
            st.warning("답변을 먼저 입력하세요.")
            return
        with st.spinner("청크를 자연스럽게 썼는지 평가하고 있습니다..."):
            try:
                sys_inst, prompt = prompts.get_chunk_application_eval_prompt(
                    chunk_item,
                    problem.get("topic", ""),
                    problem.get("question_type", ""),
                    user_script,
                    answer.strip()
                )
                feedback = generate_with_fallback(
                    contents=prompt,
                    config={'temperature': 0.2, 'max_output_tokens': 700},
                    system_instruction=sys_inst
                ).text
                st.session_state.chunk_train_feedback = feedback
                if is_chunk_eval_pass(feedback):
                    st.success(feedback)
                else:
                    st.warning(feedback)
            except Exception as e:
                st.error(f"청크 평가에 실패했습니다: {e}")

    if st.session_state.get("chunk_train_feedback"):
        st.markdown("### 최근 평가")
        st.write(st.session_state.chunk_train_feedback)

def render_chunk_bank_trainer_v2(outlines, scripts):
    st.divider()
    st.subheader("핵심 청크 자동화 훈련")
    st.caption("전체 조합 스크립트에서 역할별 핵심 청크를 뽑고, 인식 -> 빈칸 -> cue 즉답 -> 변형 -> 적용 순서로 체화합니다.")

    chunk_bank = load_chunk_bank()
    st.write(f"저장된 핵심 청크: **{len(chunk_bank)}개**")

    gen_col, next_col = st.columns(2)
    with gen_col:
        regenerate = st.button("전체 스크립트에서 핵심 청크 추출/갱신", use_container_width=True)
    with next_col:
        if st.button("다른 랜덤 청크로 연습", use_container_width=True, disabled=not bool(chunk_bank)):
            st.session_state.pop("chunk_train_current", None)
            st.session_state.pop("chunk_train_feedback", None)
            st.rerun()

    if regenerate:
        flow_records_text = format_flow_records_for_chunk_bank(outlines)
        if not flow_records_text:
            st.warning("먼저 주제×유형 흐름 암기 훈련에서 조합 스크립트를 생성해야 합니다.")
        else:
            with st.spinner("전체 흐름에서 역할별 핵심 청크를 추출하고 있습니다..."):
                try:
                    sys_inst, prompt = prompts.get_chunk_bank_generation_prompt(flow_records_text)
                    res = generate_with_fallback(
                        contents=prompt,
                        config={'temperature': 0.15, 'max_output_tokens': 7000},
                        system_instruction=sys_inst
                    ).text.strip()
                    chunk_bank = parse_chunk_bank_response(res)
                    save_chunk_bank(chunk_bank)
                    st.session_state.pop("chunk_train_current", None)
                    st.session_state.pop("chunk_train_feedback", None)
                    st.success(f"핵심 청크 {len(chunk_bank)}개를 저장했습니다.")
                    st.rerun()
                except Exception as e:
                    st.error(f"핵심 청크 추출에 실패했습니다: {e}")

    if not chunk_bank:
        st.info("아직 청크 은행이 없습니다. 위 버튼으로 저장된 흐름 스크립트 전체에서 핵심 청크를 먼저 추출하세요.")
        return

    with st.expander("저장된 핵심 청크 목록 보기"):
        role_groups = {}
        for item in chunk_bank:
            role_groups.setdefault(item.get("role", "기타"), []).append(item)
        for role, items in role_groups.items():
            st.markdown(f"**{role} ({len(items)}개)**")
            for item in items:
                st.caption(f"- {item.get('chunk', '')}: {item.get('literal_meaning', '')}")

    problem = choose_chunk_training_problem(chunk_bank, outlines, scripts)
    chunk_item = next((item for item in chunk_bank if item.get("id") == problem.get("chunk_id")), chunk_bank[0])
    user_script = format_storyline_for_prompt(scripts.get(problem.get("topic"), {})) if problem.get("topic") in scripts else ""
    sentence = get_chunk_sentence_for_practice(chunk_item, problem.get("source_example", ""))

    st.markdown("### 오늘의 청크")
    st.info(chunk_item.get("chunk", ""))
    info_col1, info_col2 = st.columns(2)
    with info_col1:
        st.markdown("**직역**")
        st.write(chunk_item.get("literal_meaning", ""))
        st.markdown("**패턴**")
        st.code(chunk_item.get("pattern", chunk_item.get("chunk", "")), language="text")
    with info_col2:
        st.markdown("**뉘앙스**")
        st.write(chunk_item.get("natural_meaning", ""))
        st.markdown("**예시**")
        st.write(chunk_item.get("example", ""))

    stats = get_chunk_training_stats()
    done = sum(item.get("pass", 0) for item in stats.values())
    tried = sum(item.get("try", 0) for item in stats.values())
    st.caption(f"이번 세션 청크 훈련: {done}/{tried} PASS")

    modes = {
        "recognition": "1단계: 청크 의미 인식",
        "script_blank": "2단계: 내 스크립트 문장 속 청크 빈칸",
        "cue_recall": "3단계: 한국어 cue -> 영어 청크 즉답",
        "transform": "4단계: 주제 바꿔 청크 변형",
        "application": "5단계: 짧은 답변에 청크 적용",
    }
    mode = st.radio("훈련 단계", list(modes.keys()), format_func=lambda key: modes[key])

    st.markdown("### 훈련 문제")
    st.write(f"**주제:** {problem.get('topic') or '랜덤'}  \n**유형:** {problem.get('question_type')}")

    if mode == "recognition":
        st.write("아래 청크가 문장에서 맡는 역할을 고르세요.")
        st.info(chunk_item.get("chunk", ""))
        options = ["이유/근거 연결", "감정 표현", "경험 전개", "비교/변화", "마무리/정리"]
        selected = st.radio("역할 선택", options, key=f"chunk_recognition_{chunk_item.get('id')}")
        if st.button("의미 인식 확인", use_container_width=True):
            role_text = f"{chunk_item.get('role', '')} {chunk_item.get('natural_meaning', '')}"
            selected_hint = {
                "이유/근거 연결": "reason why because",
                "감정 표현": "feeling emotion",
                "경험 전개": "experience habit past unexpected body",
                "비교/변화": "comparison change",
                "마무리/정리": "closing overall",
            }[selected]
            passed = any(word in role_text.lower() for word in selected_hint.split())
            mark_chunk_training_result(mode, passed)
            if passed:
                st.success(f"맞습니다. {chunk_item.get('natural_meaning', '')}")
            else:
                st.warning(f"조금 다릅니다. 이 청크의 핵심 역할은 `{chunk_item.get('role', '')}` 쪽입니다. {chunk_item.get('natural_meaning', '')}")

    elif mode == "script_blank":
        st.write("내 스크립트에서 이 청크만 뚫었습니다. 청크 전체를 적어보세요.")
        st.info(blank_chunk_in_sentence(sentence, chunk_item.get("chunk", "")))
        st.caption(f"직역 힌트: {chunk_item.get('literal_meaning', '')}")
        answer = st.text_input("빈칸 청크", key=f"chunk_script_blank_{chunk_item.get('id')}")
        if st.button("빈칸 확인", use_container_width=True):
            passed = normalize_chunk_answer(answer) == normalize_chunk_answer(chunk_item.get("chunk", ""))
            mark_chunk_training_result(mode, passed)
            if passed:
                st.success("정확합니다. 이제 같은 청크를 다른 주제에도 붙이는 연습으로 넘어가면 됩니다.")
            else:
                st.warning(f"정답: `{chunk_item.get('chunk', '')}`\n\n이 문장에서는 `{chunk_item.get('literal_meaning', '')}` 흐름을 만들어주는 블록입니다.")

    elif mode == "cue_recall":
        cue_options = chunk_item.get("practice_cues", []) or [chunk_item.get("literal_meaning", ""), chunk_item.get("natural_meaning", "")]
        cue = cue_options[0] if cue_options else chunk_item.get("literal_meaning", "")
        st.write("한국어 cue만 보고 영어 청크를 바로 적어보세요.")
        st.warning(cue)
        answer = st.text_input("영어 청크", key=f"chunk_cue_recall_{chunk_item.get('id')}")
        if st.button("즉답 확인", use_container_width=True):
            passed = normalize_chunk_answer(answer) == normalize_chunk_answer(chunk_item.get("chunk", ""))
            mark_chunk_training_result(mode, passed)
            if passed:
                st.success("좋습니다. 이 정도면 입에서 바로 나올 준비가 된 청크입니다.")
            else:
                st.warning(f"정답: `{chunk_item.get('chunk', '')}`\n\n처음에는 정확한 형태로 붙이고, 익숙해지면 자연스럽게 변형하세요.")

    elif mode in ["transform", "application"]:
        if mode == "transform":
            st.write("같은 청크를 다른 주제에 끼워 넣어 1문장으로 변형하세요.")
            st.warning(f"{problem.get('topic')} 주제에서 `{chunk_item.get('chunk', '')}`를 써서 한 문장 만들기")
            height = 90
        else:
            st.write("실전 답변처럼 1-2문장으로 짧게 말해보세요.")
            st.warning(problem.get("cue", "이 청크를 써서 1-2문장으로 답해보세요."))
            height = 120

        if problem.get("source_example"):
            with st.expander("내 스크립트 맥락 보기"):
                st.write(problem.get("source_example"))

        answer = st.text_area(
            "내 답변",
            key=f"chunk_train_answer_{mode}_{chunk_item.get('id')}_{problem.get('topic')}_{problem.get('question_type')}",
            height=height,
            placeholder="청크를 그대로 또는 자연스럽게 변형해서 말하듯이 적어보세요."
        )

        if st.button("청크 사용 평가하기", use_container_width=True):
            if not answer.strip():
                st.warning("답변을 먼저 입력하세요.")
                return
            with st.spinner("청크를 자연스럽게 썼는지 평가하고 있습니다..."):
                try:
                    sys_inst, prompt = prompts.get_chunk_application_eval_prompt(
                        chunk_item,
                        problem.get("topic", ""),
                        problem.get("question_type", ""),
                        user_script,
                        answer.strip()
                    )
                    feedback = generate_with_fallback(
                        contents=prompt,
                        config={'temperature': 0.2, 'max_output_tokens': 700},
                        system_instruction=sys_inst
                    ).text
                    passed = is_chunk_eval_pass(feedback)
                    mark_chunk_training_result(mode, passed)
                    st.session_state.chunk_train_feedback = feedback
                    if passed:
                        st.success(feedback)
                    else:
                        st.warning(feedback)
                except Exception as e:
                    st.error(f"청크 평가에 실패했습니다: {e}")

    if st.session_state.get("chunk_train_feedback"):
        st.markdown("### 최근 평가")
        st.write(st.session_state.chunk_train_feedback)

def render_flow_memory_quiz_mode(outlines):
    st.divider()
    st.subheader("🎲 레벨형 암기 퀴즈")

    if not outlines:
        st.info("먼저 흐름 조합을 생성해야 퀴즈를 시작할 수 있습니다.")
        return

    level = get_flow_memory_level()
    level_info = FLOW_MEMORY_LEVELS[level]
    problem, total_count, solved_count = choose_flow_memory_problem(level, outlines)

    if total_count == 0:
        st.info("퀴즈로 낼 수 있는 흐름 자료가 없습니다.")
        return

    st.caption(f"현재 레벨: {level} · {level_info['name']} | 진행도: {solved_count}/{total_count}")
    st.progress(min(solved_count / total_count, 1.0))

    col_next, col_reset = st.columns(2)
    with col_next:
        if st.button("다른 랜덤 문제", key="flow_memory_next", use_container_width=True):
            st.session_state.pop("flow_memory_current_problem", None)
            st.rerun()
    with col_reset:
        if st.button("현재 레벨 진행도 초기화", key="flow_memory_reset", use_container_width=True):
            progress = get_flow_memory_progress()
            progress["solved"][str(level)] = []
            if level == 1:
                progress["chunk_subjective_pending"] = []
                progress["chunk_mcq_passed"] = []
                progress["chunk_mcq_streak"] = 0
                progress["chunk_pipeline_stage"] = {}
                progress["chunk_blank_due"] = {}
            st.session_state.pop("flow_memory_current_problem", None)
            st.rerun()

    if not problem:
        maybe_level_up_flow_memory(level, total_count)
        st.success("현재 레벨의 모든 문제가 완료되었습니다.")
        return

    outline = problem["outline"]
    st.markdown(f"**주제:** {problem['topic']}  \n**유형:** {problem['question_type']}")

    if level_info["mode"] == "chunk_mcq" and problem.get("kind") in ["meaning", "partial_blank", "blank"]:
        try:
            with st.spinner("청크 드릴을 준비하고 있습니다..."):
                drill = get_flow_chunk_drill(problem)
        except Exception as e:
            st.error(f"청크 드릴 생성에 실패했습니다: {e}")
            return

        if problem.get("kind") == "meaning":
            st.caption("핵심 영어 문장을 보고 중요한 청크의 뉘앙스를 먼저 이해합니다.")
            st.markdown("##### Target Sentence")
            st.info(drill["sentence"])
            if drill.get("korean_meaning"):
                with st.expander("한국어 의미 보기"):
                    st.write(drill["korean_meaning"])
            quiz = drill["meaning_quiz"]
            st.markdown(f"### 1단계: 청크 의미 이해")
            st.write(f"초점 청크: **{drill['focus_chunk']}**")
            selected = st.radio(
                quiz["question"],
                ["A", "B", "C", "D"],
                format_func=lambda opt: f"{opt}. {quiz['options'][opt]}",
                key=f"chunk_meaning_{problem['id']}"
            )
            if st.button("의미 문제 채점하기", key=f"chunk_meaning_grade_{problem['id']}", use_container_width=True):
                if selected == quiz["answer"]:
                    mark_chunk_mcq_passed(problem["outline_key"])
                    enqueue_chunk_blank_review(problem["outline_key"])
                    st.session_state.pop("flow_memory_current_problem", None)
                    st.success(f"정답입니다.\n\n{quiz['explanation']}\n\n이 문장은 잠시 뒤 빈칸 복원 문제로 다시 나옵니다.")
                else:
                    st.error(f"오답입니다. 정답: {quiz['answer']}\n\n{quiz['explanation']}")
            return

        if problem.get("kind") == "partial_blank":
            focus_chunk = drill["focus_chunk"]
            partial_answer = drill.get("partial_blank_answer", "")
            partial_blanked_chunk = focus_chunk.replace(partial_answer, "____", 1) if partial_answer else focus_chunk
            partial_sentence = " ".join([partial_blanked_chunk if chunk == focus_chunk else chunk for chunk in drill["chunks"]])
            st.markdown("### 2단계: 청크 부분 빈칸 복원")
            st.caption("긴 청크를 통째로 외우기 전에, 초점 청크 안의 핵심 단어부터 복원합니다.")
            st.caption(f"직역 힌트: {drill.get('focus_chunk_literal_hint', '')}")
            st.write(partial_sentence)
            answer = st.text_input("부분 빈칸 입력", key=f"chunk_partial_blank_answer_{problem['id']}")
            if st.button("부분 빈칸 확인하기", key=f"chunk_partial_blank_check_{problem['id']}", use_container_width=True):
                normalize = lambda text: re.sub(r"[^a-z0-9']+", "", text.lower())
                if answer.strip() and normalize(answer) == normalize(partial_answer):
                    schedule_chunk_stage(problem["outline_key"], "blank", 2, 4)
                    st.session_state.pop("flow_memory_current_problem", None)
                    st.success("정확합니다. 잠시 뒤 전체 초점 청크 복원 문제로 다시 나옵니다.")
                else:
                    schedule_chunk_stage(problem["outline_key"], "partial_blank", 2, 4)
                    st.session_state.pop("flow_memory_current_problem", None)
                    reason = "무응답이라 아직 회상했다고 보기 어렵습니다." if not answer.strip() else "초점 청크 안의 핵심 단어가 정확히 떠오르지 않았습니다."
                    st.warning(f"{reason}\n\n정답: `{partial_answer}`\n\n이 문항은 나중에 다시 출제됩니다.")
            return

        if problem.get("kind") == "blank":
            blank_chunk = drill.get("focus_chunk") if drill.get("focus_chunk") in drill["chunks"] else drill["chunks"][min(1, len(drill["chunks"]) - 1)]
            blank_idx = drill["chunks"].index(blank_chunk)
            blanked_sentence = " ".join(["____" if idx == blank_idx else chunk for idx, chunk in enumerate(drill["chunks"])])
            st.markdown("### 2단계: 초점 청크 빈칸 복원")
            st.caption("1단계에서 봤던 초점 청크를 문장 흐름 안에서 직접 복원하세요.")
            st.caption(f"직역 힌트: {drill.get('focus_chunk_literal_hint', '')}")
            if drill.get("korean_meaning"):
                with st.expander("의미 힌트 보기"):
                    st.write(drill["korean_meaning"])
            st.write(blanked_sentence)
            answer = st.text_input("빈칸 청크 입력", key=f"chunk_blank_answer_{problem['id']}")
            if st.button("빈칸 확인하기", key=f"chunk_blank_check_{problem['id']}", use_container_width=True):
                normalize = lambda text: re.sub(r"[^a-z0-9']+", "", text.lower())
                if answer.strip() and normalize(answer) == normalize(blank_chunk):
                    mark_flow_memory_solved(level, problem["outline_key"])
                    set_chunk_pipeline_stage(problem["outline_key"], None)
                    dequeue_chunk_subjective(problem["outline_key"])
                    st.session_state.pop("flow_memory_current_problem", None)
                    st.success("정확합니다. 이 조합의 레벨 1 복습이 완료되었습니다.")
                    maybe_level_up_flow_memory(level, total_count)
                else:
                    schedule_chunk_stage(problem["outline_key"], "blank", 2, 4)
                    st.session_state.pop("flow_memory_current_problem", None)
                    reason = "무응답이라 아직 회상했다고 보기 어렵습니다." if not answer.strip() else "문장 흐름에 필요한 초점 청크가 정확히 복원되지 않았습니다."
                    st.warning(f"{reason}\n\n정답: `{blank_chunk}`\n\n이 문항은 나중에 다시 출제됩니다.")
            return

    if level_info["mode"] == "chunk_mcq":
        st.session_state.pop("flow_memory_current_problem", None)
        st.warning("이전 버전의 퀴즈 상태가 남아 있어 새 문제로 초기화합니다. 다시 시도해 주세요.")
        st.rerun()

    if level_info["mode"] == "recording":
        if outline.get("한국어흐름"):
            st.info(outline.get("한국어흐름"))
        st.write("한국어 흐름만 보고 전체 답변을 자연스럽게 말하세요.")
        recall_audio = mic_recorder(
            start_prompt="⏺️ 레벨 퀴즈 녹음 시작",
            stop_prompt="⏹️ 녹음 중... 완료하려면 다시 클릭",
            key=f"level_memory_mic_{problem['id']}"
        )
        if recall_audio:
            st.audio(recall_audio['bytes'])
            if st.button("녹음 답변 평가하기", key=f"level_memory_record_eval_{problem['id']}", use_container_width=True):
                with st.spinner("녹음 답변을 평가하고 있습니다..."):
                    try:
                        audio_part = types.Part.from_bytes(data=recall_audio['bytes'], mime_type='audio/mp3')
                        stt_res = generate_with_fallback(contents=[prompts.STT_PROMPT, audio_part], force_fallback=True, config={'temperature': 0.1})
                        user_speech = stt_res.text.strip()
                        st.info(f"인식된 답변: {user_speech}")
                        sys_inst, prompt = prompts.get_flow_recall_feedback_prompt(
                            problem["topic"],
                            problem["question_type"],
                            get_flow_english_text(outline),
                            user_speech
                        )
                        feedback = generate_with_fallback(
                            contents=prompt,
                            config={'temperature': 0.25, 'max_output_tokens': 700},
                            system_instruction=sys_inst
                        ).text
                        if is_pass_feedback(feedback):
                            mark_flow_memory_solved(level, problem["id"])
                            st.success(feedback)
                            maybe_level_up_flow_memory(level, total_count)
                        else:
                            st.warning(feedback)
                    except Exception as e:
                        st.error(f"녹음 답변 평가에 실패했습니다: {e}")
        return

    part = problem["part"]
    st.markdown(f"### 문제: `{part}` 파트를 영어로 말하듯 작성하세요.")
    part_hint = get_part_korean_hint(outline, part)
    if part_hint:
        st.info(part_hint)
    elif level_info["mode"] in ["part_keywords", "part_korean"]:
        st.caption("이전에 생성된 자료라 파트별 한국어 힌트가 없습니다. 현재 조합을 다시 생성하면 파트별 힌트가 저장됩니다.")

    if level_info["mode"] == "part_keywords":
        keywords = extract_flow_keywords(outline.get(part, ""))
        st.caption(f"키워드 힌트: {', '.join(keywords) if keywords else '(키워드 없음)'}")
    elif level_info["mode"] == "part_label":
        st.caption("힌트 없이 파트 이름과 한국어 흐름만 보고 답하세요.")

    answer = st.text_area(
        "내 답안",
        key=f"flow_memory_answer_{problem['id']}",
        height=100,
        placeholder=f"{part}에 해당하는 영어 문장을 적어보세요."
    )

    if st.button("답안 평가하기", key=f"flow_memory_eval_{problem['id']}", use_container_width=True):
        if not answer.strip():
            st.warning("답안을 먼저 입력해 주세요.")
            return

        with st.spinner("답안을 평가하고 있습니다..."):
            try:
                sys_inst, prompt = prompts.get_flow_memory_part_eval_prompt(
                    problem["topic"],
                    problem["question_type"],
                    part,
                    outline.get(part, ""),
                    part_hint or outline.get("한국어흐름", ""),
                    answer.strip(),
                    f"Level {level} - {level_info['name']}"
                )
                feedback = generate_with_fallback(
                    contents=prompt,
                    config={'temperature': 0.2, 'max_output_tokens': 600},
                    system_instruction=sys_inst
                ).text
                if is_pass_feedback(feedback):
                    mark_flow_memory_solved(level, problem["id"])
                    st.success(feedback)
                    maybe_level_up_flow_memory(level, total_count)
                else:
                    st.warning(feedback)
            except Exception as e:
                st.error(f"답안 평가에 실패했습니다: {e}")

def build_training_quiz(intro_text, ko_text, en_full_text, target_text, source, topic, current_level):
    target_words = target_text.split()
    blanks = " ".join(["".join(["_" if char.isalpha() else char for char in word]) for word in target_words])
    hints = " ".join([word[0] + "".join(["_" if char.isalpha() else char for char in word[1:]]) if len(word) > 1 else word[0] for word in target_words])

    pattern = re.compile(re.escape(target_text), re.IGNORECASE)
    en_blanked, count = pattern.subn(blanks, en_full_text, count=1)
    if count == 0:
        raise ValueError(f"AI가 추출한 빈칸 대상('{target_text}')이 정답 문장('{en_full_text}')에 없습니다.")

    return {
        "id": str(uuid.uuid4()),
        "intro": intro_text,
        "ko": ko_text,
        "en": en_blanked.strip(),
        "hint": hints,
        "correct_sentence": en_full_text,
        "blank_answer": target_text,
        "status": "active",
        "review_counter": 0,
        "source": source,
        "topic": topic,
        "level": current_level
    }

def format_storyline_for_prompt(script_data):
    user_script_text = f"- WHAT: {script_data.get('mp_what')}\n- FEELING: {script_data.get('mp_feeling')}\n- WHY: {script_data.get('mp_why')}\n- BODY1: {script_data.get('body1')}\n- BODY2: {script_data.get('body2')}\n- CONCLUSION: {script_data.get('conclusion')}\n- KEYWORDS: {script_data.get('keywords')}"

    if script_data.get("ai_followups"):
        user_script_text += "\n<ADDITIONAL_DETAILS_FROM_AI_QUESTIONS>\n"
        for item in script_data["ai_followups"]:
            user_script_text += f"- Q: {item.get('question', '')}\n  A: {item.get('answer', '')}\n"
        user_script_text += "</ADDITIONAL_DETAILS_FROM_AI_QUESTIONS>\n"

    return user_script_text

def get_train_cache_key(source, current_level):
    return f"{source}_{current_level}"

def get_cached_training_quizzes(source, current_level):
    if 'train_quiz_cache' not in st.session_state:
        st.session_state.train_quiz_cache = {}
    return st.session_state.train_quiz_cache.setdefault(get_train_cache_key(source, current_level), [])

def generate_training_quizzes(source, current_level, avoid_instruction, selected_topics, quiz_guidelines_text, force_fallback=False, **kwargs):
    if source == "storyline":
        user_scripts = kwargs["user_scripts"]
        topic_storylines = [(topic, format_storyline_for_prompt(user_scripts[topic])) for topic in selected_topics]
        sys_inst, prompt = prompts.get_storyline_quiz_batch_prompt(
            topic_storylines,
            avoid_instruction,
            current_level,
            quiz_guidelines_text
        )
        use_rag = False
    else:
        sys_inst, prompt = prompts.get_weakness_quiz_batch_prompt(
            kwargs["weakness_info"],
            kwargs["summary_info"],
            selected_topics,
            avoid_instruction,
            current_level,
            quiz_guidelines_text
        )
        use_rag = True

    res = generate_with_fallback(
        contents=prompt,
        force_fallback=force_fallback,
        config={'temperature': 0.3, 'max_output_tokens': 2800},
        system_instruction=sys_inst,
        use_rag=use_rag
    ).text.strip()

    quizzes = []
    parsed_items = parse_training_quiz_batch_response(res)
    for idx, item in enumerate(parsed_items):
        topic = item.get("topic") or (selected_topics[idx] if idx < len(selected_topics) else selected_topics[0])
        try:
            quizzes.append(build_training_quiz(
                item["intro"],
                item["ko"],
                item["en_full"],
                item["target"],
                source,
                topic,
                current_level
            ))
        except ValueError as e:
            print(f"[Quiz Cache] 퀴즈 생성 실패: {e}")
    return quizzes

def select_cache_refill_topics(source, needed, existing_topics, **kwargs):
    cache = get_cached_training_quizzes(source, kwargs["current_level"])
    used_topics = set(existing_topics) | {q.get("topic") for q in cache if q.get("topic")}

    if source == "storyline":
        user_scripts = kwargs["user_scripts"]
        candidate_topics = [topic for topic, data in user_scripts.items() if data.get('mp_what') or data.get('body1')]
    else:
        candidate_topics = kwargs["topic_pool"]

    fresh_topics = [topic for topic in candidate_topics if topic not in used_topics]
    if len(fresh_topics) < needed:
        fresh_topics = candidate_topics[:]
    random.shuffle(fresh_topics)
    return fresh_topics[:needed]

def fill_training_quiz_cache(source, current_level, avoid_instruction, existing_topics, target_size=TRAIN_QUIZ_CACHE_SIZE, **kwargs):
    cache = get_cached_training_quizzes(source, current_level)
    needed = target_size - len(cache)
    if needed <= 0:
        return

    selected_topics = select_cache_refill_topics(source, needed, existing_topics, current_level=current_level, **kwargs)
    if not selected_topics:
        return

    quizzes = generate_training_quizzes(
        source,
        current_level,
        avoid_instruction,
        selected_topics,
        st.session_state.quiz_guidelines_text,
        force_fallback=st.session_state.get("force_fallback", False),
        **kwargs
    )
    for quiz in quizzes:
        cache.append(quiz)
        if len(cache) >= target_size:
            break

def collect_training_quiz_cache_refill(source, current_level):
    pending = st.session_state.get("train_quiz_cache_future")
    if not pending or pending.get("key") != get_train_cache_key(source, current_level):
        return

    future = pending["future"]
    if not future.done():
        return

    try:
        cache = get_cached_training_quizzes(source, current_level)
        for quiz in future.result():
            if len(cache) >= TRAIN_QUIZ_CACHE_SIZE:
                break
            cache.append(quiz)
    except Exception as e:
        print(f"[Quiz Cache] 백그라운드 보충 실패: {e}")
    finally:
        del st.session_state.train_quiz_cache_future

def start_training_quiz_cache_refill(source, current_level, avoid_instruction, existing_topics, **kwargs):
    cache = get_cached_training_quizzes(source, current_level)
    needed = TRAIN_QUIZ_CACHE_SIZE - len(cache)
    if needed <= 0:
        return

    pending = st.session_state.get("train_quiz_cache_future")
    if pending and pending.get("key") == get_train_cache_key(source, current_level) and not pending["future"].done():
        return

    selected_topics = select_cache_refill_topics(source, needed, existing_topics, current_level=current_level, **kwargs)
    if not selected_topics:
        return

    future = QUIZ_CACHE_EXECUTOR.submit(
        generate_training_quizzes,
        source,
        current_level,
        avoid_instruction,
        selected_topics,
        st.session_state.quiz_guidelines_text,
        st.session_state.get("force_fallback", False),
        **kwargs
    )
    st.session_state.train_quiz_cache_future = {
        "key": get_train_cache_key(source, current_level),
        "future": future
    }

# --- 자동 로그인 (세션 유지) 로직 ---
AUTH_FILE = "auth_state.json"
SESSION_TIMEOUT = 1800  # 30분 (초 단위)

# 1. 세션 상태 초기화
if 'logged_in' not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.step = "LOGIN" # LOGIN, HOME, TEST, REPORT
    st.session_state.q_num = 1
    st.session_state.records = []
    st.session_state.selected_survey = random.sample(SURVEY_ITEMS, 3)
    st.session_state.selected_unexpected = random.sample(UNEXPECTED_TOPICS, 2)
    st.session_state.current_question = ""
    st.session_state.backup_filename = f"opic_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    st.session_state.current_train_quiz = None
    st.session_state.train_hint_used = False
    st.session_state.train_feedback = ""
    st.session_state.selected_history_content = ""
    if 'train_correct_sentence' in st.session_state: del st.session_state.train_correct_sentence
    if 'train_blank_answer' in st.session_state: del st.session_state.train_blank_answer
    if 'pronunciation_feedback' in st.session_state: del st.session_state.pronunciation_feedback
    if 'last_user_train_ans' in st.session_state: del st.session_state.last_user_train_ans
    if 'train_followup_history' in st.session_state: del st.session_state.train_followup_history
    if 'show_ai_followups' not in st.session_state: st.session_state.show_ai_followups = False
    if 'ai_generated_questions' not in st.session_state: st.session_state.ai_generated_questions = {}

    # 저장된 인증 정보 확인 (새로고침 시 자동 로그인)
    if os.path.exists(AUTH_FILE):
        try:
            with open(AUTH_FILE, "r", encoding="utf-8") as f:
                auth_data = json.load(f)
            if time.time() - auth_data.get("last_active", 0) < SESSION_TIMEOUT:
                st.session_state.logged_in = True
                st.session_state.step = "HOME"
        except:
            pass

# 코드 업데이트(핫리로딩) 시 기존 세션에 누락된 변수가 있으면 안전하게 생성
if 'current_train_quiz' not in st.session_state:
    st.session_state.current_train_quiz = None
if 'train_hint_used' not in st.session_state:
    st.session_state.train_hint_used = False
if 'train_feedback' not in st.session_state:
    st.session_state.train_feedback = ""
    if 'show_ai_followups' not in st.session_state:
        st.session_state.show_ai_followups = False
    if 'ai_generated_questions' not in st.session_state:
        st.session_state.ai_generated_questions = {}

# 2. 로그인 화면 및 API 클라이언트 설정
if not st.session_state.logged_in:
    st.title("🎓 OPIc AI 튜터 - 로그인")
    password = st.text_input("비밀번호", type="password")

    if st.button("시작하기", use_container_width=True):
        if password == "YOUR_PASSWORD_HERE":
            st.session_state.logged_in = True
            st.session_state.step = "HOME"
            # 로그인 성공 시 인증 정보 저장
            try:
                with open(AUTH_FILE, "w", encoding="utf-8") as f:
                    json.dump({"last_active": time.time()}, f)
            except:
                pass
            st.rerun()
        else:
            st.error("비밀번호가 틀렸습니다.")
    st.stop()

# 앱이 실행(상호작용)될 때마다 로그인 상태면 활동 시간 갱신
if st.session_state.logged_in:
    try:
        with open(AUTH_FILE, "w", encoding="utf-8") as f:
            json.dump({"last_active": time.time()}, f)
    except:
        pass

# --- 로그인 성공 후 실행되는 코드 ---

# 요약된 OPIc 교재 가이드라인 불러오기 (토큰 비용 대폭 절감)
if 'opic_summary_text' not in st.session_state:
    st.session_state.opic_summary_text = ""
    if os.path.exists("opic_summary.md"):
        with open("opic_summary.md", "r", encoding="utf-8") as f:
            st.session_state.opic_summary_text = f.read()

# 요약된 OPIc 퀴즈 출제 가이드라인 불러오기
if 'quiz_guidelines_text' not in st.session_state:
    st.session_state.quiz_guidelines_text = ""
    if os.path.exists("quiz_guidelines.md"):
        with open("quiz_guidelines.md", "r", encoding="utf-8") as f:
            st.session_state.quiz_guidelines_text = f.read()

# 사이드바 메뉴 (로그인 상태일 때만 표시)
if st.session_state.logged_in:
    with st.sidebar:
        st.subheader("⚙️ 컨트롤 패널")
        if st.button("🏠 홈으로 돌아가기 (일시정지)", use_container_width=True):
            st.session_state.step = "HOME"
            st.rerun()
            
        if st.button("🚪 로그아웃", use_container_width=True):
            if os.path.exists(AUTH_FILE):
                os.remove(AUTH_FILE)
            st.session_state.logged_in = False
            st.rerun()
            
        st.divider()
        st.subheader("📚 내 학습 기록")
        report_list = get_legacy_reports(10)
        if not report_list:
            st.caption("저장된 모의고사 리포트가 없습니다.")
        else:
            for r_data in report_list:
                f_name = r_data.get('filename', 'Unknown')
                display_name = f_name.replace("opic_report_", "").replace(".md", "")
                if len(display_name) == 13: # YYYYMMDD_HHMM 포맷을 읽기 쉽게 변경
                    display_name = f"{display_name[:4]}/{display_name[4:6]}/{display_name[6:8]} {display_name[9:11]}:{display_name[11:]}"
                
                if st.button(f"📄 {display_name}", key=f"hist_{f_name}"):
                    st.session_state.selected_history_content = r_data.get('content', '')
                    st.session_state.step = "VIEW_HISTORY"
                    st.rerun()
                    
        st.divider()
        st.subheader("📖 내 단어장 (Vocabulary)")
        
        if 'vocab_list' not in st.session_state:
            st.session_state.vocab_list = load_vocabulary()
            
        with st.form("vocab_form", clear_on_submit=True):
            new_word = st.text_input("새 단어 입력 (한/영 자동 번역)", placeholder="모르는 단어 입력...")
            submitted_vocab = st.form_submit_button("단어 추가", use_container_width=True)
            
            if submitted_vocab and new_word:
                with st.spinner("번역 중..."):
                    try:
                        sys_inst, prompt = prompts.get_vocabulary_translation_prompt(new_word)
                        res = generate_with_fallback(contents=prompt, system_instruction=sys_inst)
                        
                        vocab_item = {
                            "word": new_word,
                            "translation": res.text.strip(),
                            "added_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        }
                        st.session_state.vocab_list.insert(0, vocab_item)
                        save_vocabulary(st.session_state.vocab_list)
                        st.success("단어가 추가되었습니다!")
                    except Exception as e:
                        st.error(f"번역 실패: {e}")
                        
        if st.session_state.vocab_list:
            with st.expander(f"저장된 단어 ({len(st.session_state.vocab_list)}개)"):
                for i, v in enumerate(st.session_state.vocab_list):
                    st.markdown(f"**{v['word']}**\n\n{v['translation']}")
                    if st.button("❌ 삭제", key=f"del_vocab_{i}_{v.get('added_at', i)}", use_container_width=True):
                        st.session_state.vocab_list.pop(i)
                        save_vocabulary(st.session_state.vocab_list)
                        st.rerun()
                    st.divider()

    # --- 전역 챗봇 위젯 주입 (모든 화면에서 우측 하단 플로팅) ---
    widget_code = """
    <script>
        if (!window.parent.document.getElementById('df-messenger-widget')) {
            const wrapper = window.parent.document.createElement('div');
            wrapper.id = 'df-messenger-widget';
            
            const cssLink = window.parent.document.createElement('link');
            cssLink.rel = 'stylesheet';
            cssLink.href = 'https://www.gstatic.com/dialogflow-console/fast/df-messenger/prod/v1/themes/df-messenger-default.css';
            window.parent.document.head.appendChild(cssLink);
            
            const styleBlock = window.parent.document.createElement('style');
            styleBlock.innerHTML = `
              df-messenger {
                z-index: 999999;
                position: fixed;
                --df-messenger-font-color: #000;
                --df-messenger-font-family: Google Sans;
                --df-messenger-chat-background: #f3f6fc;
                --df-messenger-message-user-background: #d3e3fd;
                --df-messenger-message-bot-background: #fff;
                bottom: 16px;
                right: 16px;
              }
            `;
            window.parent.document.head.appendChild(styleBlock);
            
            wrapper.innerHTML = `
                <df-messenger
                  project-id="gen-lang-client-0634775384"
                  agent-id="fb7b3dd9-8c89-4f43-ab84-69bb59b0e95c"
                  language-code="ko"
                  max-query-length="-1">
                  <df-messenger-chat-bubble chat-title="Eva 튜터"></df-messenger-chat-bubble>
                </df-messenger>
            `;
            window.parent.document.body.appendChild(wrapper);
            
            const dfScript = window.parent.document.createElement('script');
            dfScript.src = 'https://www.gstatic.com/dialogflow-console/fast/df-messenger/prod/v1/df-messenger.js';
            window.parent.document.body.appendChild(dfScript);
        }
    </script>
    """
    # 자바스크립트 정상 실행을 위해 components.html 사용 (iframe 숨김 처리 후 부모 DOM에 강제 주입)
    components.html(widget_code, height=0, width=0)

GRADE_ORDER = ["NL", "NM", "NH", "IL", "IM1", "IM2", "IM3", "IH", "AL"]

def extract_grade_from_text(text):
    if not text:
        return None
    matches = re.findall(r"\b(NL|NM|NH|IL|IM1|IM2|IM3|IH|AL)\b", text.upper())
    if not matches:
        return None
    return max(matches, key=lambda grade: GRADE_ORDER.index(grade))

def grade_at_least(grade, target):
    if grade not in GRADE_ORDER or target not in GRADE_ORDER:
        return False
    return GRADE_ORDER.index(grade) >= GRADE_ORDER.index(target)

def get_latest_mock_grade():
    if st.session_state.get("overall_feedback"):
        grade = extract_grade_from_text(st.session_state.overall_feedback)
        if grade:
            return grade
    reports = get_legacy_reports(5)
    for report in reports:
        grade = extract_grade_from_text(report.get("content", ""))
        if grade:
            return grade
    return None

def get_learning_snapshot():
    scripts = load_user_scripts()
    outlines = load_flow_outlines()
    chunk_bank = load_chunk_bank()
    learning_db = load_learning_db()
    mastered = [q for q in learning_db.get("quizzes", []) if q.get("status") == "mastered"]
    flow_progress = st.session_state.get("flow_memory_progress", {})
    solved_total = sum(len(v) for v in flow_progress.get("solved", {}).values() if isinstance(v, list))
    chunk_stats = get_chunk_training_stats()
    chunk_pass = sum(item.get("pass", 0) for item in chunk_stats.values())
    valid_scripts = [topic for topic, data in scripts.items() if isinstance(data, dict) and (data.get("mp_what") or data.get("body1"))]
    latest_grade = get_latest_mock_grade()
    readiness_score = 0
    readiness_score += min(len(valid_scripts), 12) * 4
    readiness_score += min(len(outlines), 60) // 2
    readiness_score += min(len(chunk_bank), 60) // 3
    readiness_score += min(len(mastered), 20)
    readiness_score += min(solved_total, 30) // 2
    readiness_score += min(chunk_pass, 25) // 2
    readiness_score = min(readiness_score, 100)
    return {
        "scripts": len(valid_scripts),
        "outlines": len(outlines),
        "chunks": len(chunk_bank),
        "mastered": len(mastered),
        "flow_solved": solved_total,
        "chunk_pass": chunk_pass,
        "latest_grade": latest_grade,
        "readiness_score": readiness_score,
    }

def start_mock_test():
    clear_session_state()
    st.session_state.q_num = 1
    st.session_state.records = []
    st.session_state.current_question = ""
    st.session_state.selected_survey = random.sample(SURVEY_ITEMS, 3)
    st.session_state.selected_unexpected = random.sample(UNEXPECTED_TOPICS, 2)
    st.session_state.backup_filename = f"opic_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    for key in ["feedbacks", "overall_feedback", "train_correct_sentence", "train_blank_answer", "pronunciation_feedback", "last_user_train_ans", "train_followup_history"]:
        st.session_state.pop(key, None)
    with st.spinner("15개의 모의고사 질문을 준비하고 있습니다..."):
        sys_inst, preload_prompt = prompts.get_preload_prompt(st.session_state.selected_survey, st.session_state.selected_unexpected)
        try:
            res = generate_with_fallback(contents=preload_prompt, system_instruction=sys_inst, use_rag=True)
            q_list = [q.strip() for q in res.text.split('|||') if len(q.strip()) > 10]
            if len(q_list) >= 15:
                st.session_state.mock_questions_db = q_list
        except Exception:
            pass
    st.session_state.step = "TEST"
    generate_question()
    save_session_state()

def render_learning_path_panel():
    snapshot = get_learning_snapshot()
    st.subheader("오늘의 학습 판단")
    col_a, col_b, col_c, col_d = st.columns(4)
    col_a.metric("스토리라인", f"{snapshot['scripts']}개")
    col_b.metric("흐름 조합", f"{snapshot['outlines']}개")
    col_c.metric("핵심 청크", f"{snapshot['chunks']}개")
    col_d.metric("준비도", f"{snapshot['readiness_score']}%")

    latest_grade = snapshot["latest_grade"]
    if latest_grade and grade_at_least(latest_grade, "IM2"):
        st.success(f"최근 모의고사 예상 등급이 {latest_grade}입니다. 이제 같은 방식 반복보다 다음 등급을 막는 약점을 좁히는 단계가 좋습니다.")
        rec_cols = st.columns(3)
        with rec_cols[0]:
            if st.button("취약점 집중 훈련으로 이동", key="path_weakness", use_container_width=True):
                st.session_state.step = "WEAKNESS_TRAIN"
                st.rerun()
        with rec_cols[1]:
            if st.button("청크 자동화 강화", key="path_chunk_after_mock", use_container_width=True):
                st.session_state.step = "CHUNK_TRAINER"
                st.rerun()
        with rec_cols[2]:
            if st.button("다시 모의고사", key="path_mock_again", use_container_width=True):
                start_mock_test()
                st.rerun()
    elif snapshot["readiness_score"] >= 65 and snapshot["chunks"] >= 40:
        st.info("IM2 이상 가능성을 확인할 만큼 재료가 쌓였습니다. 지금은 모의고사로 실제 성과를 확인하는 게 가장 효율적입니다.")
        if st.button("추천: 모의고사 시작", key="path_start_mock", use_container_width=True):
            start_mock_test()
            st.rerun()
    elif snapshot["outlines"] < 30:
        st.warning("아직 주제×유형 흐름이 부족합니다. 먼저 자주 나올 조합의 말하기 흐름을 더 만들어두는 편이 좋습니다.")
        if st.button("추천: 주제×유형 흐름 만들기", key="path_flow", use_container_width=True):
            st.session_state.step = "FLOW_TRAINER"
            st.rerun()
    elif snapshot["chunks"] < 40:
        st.warning("흐름은 쌓였지만 자동으로 튀어나올 청크가 부족합니다. 핵심 청크를 더 뽑고 단계형 훈련을 하세요.")
        if st.button("추천: 핵심 청크 자동화 훈련", key="path_chunk", use_container_width=True):
            st.session_state.step = "CHUNK_TRAINER"
            st.rerun()
    else:
        st.info("지금은 흐름 암기 퀴즈와 청크 훈련을 조금 더 돌린 뒤 모의고사로 넘어가는 흐름이 좋습니다.")
        cols = st.columns(2)
        with cols[0]:
            if st.button("흐름 암기 퀴즈", key="path_memory", use_container_width=True):
                st.session_state.step = "FLOW_MEMORY_QUIZ"
                st.rerun()
        with cols[1]:
            if st.button("청크 훈련", key="path_chunk_train", use_container_width=True):
                st.session_state.step = "CHUNK_TRAINER"
                st.rerun()

def generate_question(force_fallback=False):
    q_num = st.session_state.q_num
    q_type, topic, is_unexpected = get_question_info(q_num)
    context = f"돌발 주제 '{topic}'" if is_unexpected else f"선택 주제 '{topic}'"
    
    # 이전에 IH 미만을 받았던 문제면 API 호출 없이 재사용
    fqb = load_failed_questions()
    key = f"{topic}_{q_type}"
    if key in fqb:
        st.session_state.current_question = fqb[key]
        st.toast("♻️ 이전 모의고사에서 취약했던 문제를 다시 출제합니다! (API 비용 절약)")
        return

    sys_inst, prompt = prompts.get_single_question_prompt(q_num, q_type, context)
    try:
        response = generate_with_fallback(contents=prompt, force_fallback=force_fallback, system_instruction=sys_inst, use_rag=True)
        st.session_state.current_question = response.text.strip()
    except Exception as e:
        st.session_state.current_question = "ERROR"

# --- 화면 구성 ---
# 메인 홈 화면
if st.session_state.step == "HOME":
    render_learning_path_panel()
    st.title("🎓 OPIc AI 튜터 (GCP Web)")
    st.write(f"**선택된 서베이:** {', '.join(st.session_state.selected_survey)}")
    st.write(f"**돌발 주제:** {', '.join(st.session_state.selected_unexpected)}")
    st.divider()
    st.subheader("📝 나만의 스토리라인 빌더")
    if st.button("스토리 뼈대 기획하기 (미니게임)", help="내 경험을 바탕으로 OPIc 만능 스크립트 뼈대를 만듭니다.", use_container_width=True):
        st.session_state.step = "STORY_BUILDER"
        st.rerun()

    if st.button("🧭 주제×유형 흐름 암기 훈련", help="주제와 문제유형별로 WHAT-FEELING-WHY/BODY 흐름을 4~7문장으로 연습합니다.", use_container_width=True):
        st.session_state.step = "FLOW_TRAINER"
        st.rerun()

    st.divider()
    st.subheader("💪 실전 대비 맞춤 훈련")
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        if st.button("🎯 통합 취약점 훈련", help="AI가 내 취약점을 분석하여 일반적인 문제를 출제합니다.", use_container_width=True):
            st.session_state.step = "WEAKNESS_TRAIN"
            st.rerun()
    with col2:
        if st.button("📖 스토리라인 맞춤 훈련", help="내가 작성한 스토리라인 뼈대를 완벽하게 체화합니다.", use_container_width=True):
            st.session_state.step = "STORYLINE_TRAIN"
            st.rerun()
    with col3:
        if st.button("🎲 흐름 암기 퀴즈", help="저장된 주제×유형 흐름을 랜덤 레벨형 퀴즈로 연습합니다.", use_container_width=True):
            st.session_state.step = "FLOW_MEMORY_QUIZ"
            st.rerun()
    with col4:
        if st.button("핵심 청크 자동화 훈련", help="저장된 흐름 스크립트 전체에서 핵심 청크를 뽑아 내 주제에 맞게 반복 적용합니다.", use_container_width=True):
            st.session_state.step = "CHUNK_TRAINER"
            st.rerun()
            
    st.divider()
    st.subheader("🎯 실전 모의고사")
    if os.path.exists("opic_state.json"):
        st.info("💡 이전 진행 기록이 있습니다. 이어서 하시겠습니까?")
        col_resume, col_new = st.columns(2)
        with col_resume:
            if st.button("▶️ 이어서 하기", use_container_width=True):
                try:
                    with open("opic_state.json", "r", encoding="utf-8") as f:
                        state = json.load(f)
                    st.session_state.q_num = state["q_num"]
                    st.session_state.records = state["records"]
                    st.session_state.selected_survey = state["selected_survey"]
                    st.session_state.selected_unexpected = state["selected_unexpected"]
                    st.session_state.backup_filename = state["backup_filename"]
                    st.session_state.mock_questions_db = state.get("mock_questions_db", [])
                    st.session_state.step = "TEST"
                    st.session_state.current_question = ""
                    st.rerun()
                except Exception as e:
                    st.error(f"기록을 불러오는데 실패했습니다: {e}")
        with col_new:
            if st.button("새로 시작하기", use_container_width=True):
                clear_session_state()
                st.session_state.q_num = 1
                st.session_state.records = []
                st.session_state.current_question = ""
                st.session_state.selected_survey = random.sample(SURVEY_ITEMS, 3)
                st.session_state.selected_unexpected = random.sample(UNEXPECTED_TOPICS, 2)
                st.session_state.backup_filename = f"opic_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
                if 'feedbacks' in st.session_state:
                    del st.session_state.feedbacks
                if 'overall_feedback' in st.session_state:
                    del st.session_state.overall_feedback
                if 'train_correct_sentence' in st.session_state: del st.session_state.train_correct_sentence
                if 'train_blank_answer' in st.session_state: del st.session_state.train_blank_answer
                if 'pronunciation_feedback' in st.session_state: del st.session_state.pronunciation_feedback
                if 'last_user_train_ans' in st.session_state: del st.session_state.last_user_train_ans
                if 'train_followup_history' in st.session_state: del st.session_state.train_followup_history
                    
                with st.spinner("⏳ 15개의 문제를 한 번에 준비하고 있습니다... (약 5~10초)"):
                    sys_inst, preload_prompt = prompts.get_preload_prompt(st.session_state.selected_survey, st.session_state.selected_unexpected)
                    try:
                        res = generate_with_fallback(contents=preload_prompt, system_instruction=sys_inst, use_rag=True)
                        q_list = [q.strip() for q in res.text.split('|||') if len(q.strip()) > 10]
                        if len(q_list) >= 15:
                            st.session_state.mock_questions_db = q_list
                    except:
                        pass
                        
                st.session_state.step = "TEST"
                generate_question()
                save_session_state() # 15문제 뽑자마자 하드디스크에 영구 저장!
                st.rerun()
    else:
        if st.button("모의고사 시작하기", use_container_width=True):
            with st.spinner("⏳ 15개의 문제를 한 번에 준비하고 있습니다... (약 5~10초)"):
                sys_inst, preload_prompt = prompts.get_preload_prompt(st.session_state.selected_survey, st.session_state.selected_unexpected)
                try:
                    res = generate_with_fallback(contents=preload_prompt, system_instruction=sys_inst, use_rag=True)
                    q_list = [q.strip() for q in res.text.split('|||') if len(q.strip()) > 10]
                    if len(q_list) >= 15:
                        st.session_state.mock_questions_db = q_list
                except:
                    pass
            st.session_state.step = "TEST"
            generate_question()
            save_session_state() # 15문제 뽑자마자 하드디스크에 영구 저장!
            st.rerun()

# 맞춤형 훈련 화면 (취약점 훈련 & 스토리라인 훈련 통합 제어)
elif st.session_state.step in ["WEAKNESS_TRAIN", "STORYLINE_TRAIN"]:
    is_storyline = (st.session_state.step == "STORYLINE_TRAIN")
    
    user_level_data = load_user_level()
    current_level = user_level_data.get("current_level", "IM2")
    # 기존 유저의 경우 최고 레벨 기록이 없다면 현재 레벨을 최고 레벨로 간주
    max_level = user_level_data.get("max_level", current_level)
    
    if is_storyline:
        st.title("📖 스토리라인 맞춤 훈련")
        st.info(f"내가 작성한 스토리를 완벽한 영어로 구사할 수 있도록 훈련합니다. **(현재 난이도: {current_level})**\n\n*연속으로 5번 정답을 맞히면 레벨이 상승합니다!*")
    else:
        st.title("🎯 통합 취약점 집중 훈련")
        st.info(f"AI가 내 취약점을 분석하여 맞춤형 퀴즈를 출제합니다. **(현재 난이도: {current_level})**\n\n*연속으로 5번 정답을 맞히면 레벨이 상승합니다!*")

    # 난이도 선택 로직 (최고 달성 레벨까지만 선택 가능)
    levels_order = ["IM2", "IM3", "IH", "AL"]
    max_idx = levels_order.index(max_level) if max_level in levels_order else 0
    available_levels = levels_order[:max_idx + 1]

    selected_level = st.selectbox(
        "🔽 훈련 난이도 변경 (최고 달성 레벨까지 선택 가능)",
        options=available_levels,
        index=available_levels.index(current_level) if current_level in available_levels else 0,
        help="이전에 도달했던 최고 레벨 이하의 난이도를 자유롭게 선택할 수 있습니다."
    )

    if selected_level != current_level:
        user_level_data["current_level"] = selected_level
        user_level_data["max_level"] = max_level
        user_level_data["success_count"] = 0
        save_user_level(user_level_data)
        st.rerun()

    if st.session_state.current_train_quiz == "ERROR":
        st.error("⚠️ 퀴즈 출제 형식 오류 또는 서버 혼잡이 발생했습니다.")
        if st.session_state.get('quiz_error_msg'):
            st.code(st.session_state.quiz_error_msg, language="text")
        if st.button("🔄 다시 출제하기", use_container_width=True):
            st.session_state.current_train_quiz = None
            st.session_state.force_fallback = True
            st.rerun()
        st.stop()

    if not st.session_state.current_train_quiz:
        with st.spinner("AI 튜터가 맞춤형 훈련 문제 캐시를 준비 중입니다..."):
            db = load_learning_db()
            source_filter = "storyline" if is_storyline else "weakness"
            due_quizzes = [q for q in db["quizzes"] if q["status"] == "active" and q["review_counter"] <= 0 and q.get("source", "weakness") == source_filter]
            
            if due_quizzes:
                st.session_state.current_train_quiz = due_quizzes[0]
                st.session_state.train_hint_used = False
                st.toast("♻️ 에빙하우스 망각 곡선에 따라 복습 문제가 재출제되었습니다!")
                st.rerun()
            else:
                collect_training_quiz_cache_refill(source_filter, current_level)
                recent_sentences = [q.get("correct_sentence", q["en"]) for q in db["quizzes"] if q.get("source", "weakness") == source_filter][-5:]
                recent_blanks = [q.get("blank_answer", "") for q in db["quizzes"] if q.get("source", "weakness") == source_filter][-10:]
                recent_topics = [q.get("topic") for q in db["quizzes"] if q.get("source", "weakness") == source_filter and q.get("topic")][-10:]
                recent_blanks = list(set([b for b in recent_blanks if b])) # 중복 및 빈값 제거
                
                avoid_instruction = ""
                if recent_sentences or recent_blanks:
                    avoid_instruction = "\n[최근 출제 내역 (아래 문장과 빈칸 정답은 절대 중복 출제 금지!)]\n"
                    if recent_sentences:
                        avoid_instruction += "- 최근 문장: " + " / ".join(recent_sentences) + "\n"
                    if recent_blanks:
                        avoid_instruction += "- 최근 빈칸 정답: " + " / ".join(recent_blanks) + "\n"

                try:
                    if is_storyline:
                        user_scripts = load_user_scripts()
                        valid_topics = [k for k, v in user_scripts.items() if v.get('mp_what') or v.get('body1')]
                        if not valid_topics:
                            st.warning("작성된 스토리라인이 없습니다. 먼저 [나만의 스토리라인 빌더]에서 스토리를 작성해 주세요!")
                            st.stop()

                        cache = get_cached_training_quizzes("storyline", current_level)
                        if not cache:
                            fill_training_quiz_cache(
                                "storyline",
                                current_level,
                                avoid_instruction,
                                recent_topics,
                                target_size=TRAIN_QUIZ_CACHE_SIZE,
                                user_scripts=user_scripts
                            )
                            cache = get_cached_training_quizzes("storyline", current_level)
                    else: # 취약점 훈련
                        profile = load_user_profile()
                        weakness_info = f"\n[응시자 현재 수준 및 취약점]\n{profile.get('weaknesses', '아직 기록된 취약점이 없습니다.')}"
                        summary_info = f"\n[OPIc 고득점 가이드라인]\n{st.session_state.get('opic_summary_text', '')}"

                        topic_pool = user_level_data.get("topic_pool", [])
                        if not topic_pool:
                            topic_pool = SURVEY_ITEMS + UNEXPECTED_TOPICS
                            random.shuffle(topic_pool)

                        cache = get_cached_training_quizzes("weakness", current_level)
                        if not cache:
                            fill_training_quiz_cache(
                                "weakness",
                                current_level,
                                avoid_instruction,
                                recent_topics,
                                target_size=TRAIN_QUIZ_CACHE_SIZE,
                                weakness_info=weakness_info,
                                summary_info=summary_info,
                                topic_pool=topic_pool
                            )
                            cache = get_cached_training_quizzes("weakness", current_level)

                    if not cache:
                        raise ValueError("퀴즈 캐시를 채우지 못했습니다.")

                    st.session_state.current_train_quiz = cache.pop(0)
                    if is_storyline:
                        start_training_quiz_cache_refill(
                            "storyline",
                            current_level,
                            avoid_instruction,
                            recent_topics + [st.session_state.current_train_quiz.get("topic")],
                            user_scripts=user_scripts
                        )
                    else:
                        start_training_quiz_cache_refill(
                            "weakness",
                            current_level,
                            avoid_instruction,
                            recent_topics + [st.session_state.current_train_quiz.get("topic")],
                            weakness_info=weakness_info,
                            summary_info=summary_info,
                            topic_pool=topic_pool
                        )
                    st.session_state.train_hint_used = False
                    st.session_state.force_fallback = False
                    st.session_state.train_followup_history = []
                    if 'last_user_train_ans' in st.session_state: del st.session_state.last_user_train_ans
                    if 'quiz_error_msg' in st.session_state: del st.session_state.quiz_error_msg
                    st.toast(f"📦 캐시된 문제를 불러왔습니다. 남은 캐시: {len(cache)}개")
                    st.rerun()
                except Exception as e:
                    error_msg = f"[오류 발생] {e}"
                    print(f"\n[Error] {error_msg}\n")
                    st.session_state.quiz_error_msg = error_msg
                    st.session_state.current_train_quiz = "ERROR"
                    st.session_state.force_fallback = False
                    st.rerun()

    quiz = st.session_state.current_train_quiz
    st.success(f"**👨‍🏫 AI 튜터:**\n\n{quiz['intro']}")
    st.markdown(f"🇰🇷 **한국어:** {quiz['ko']}")
    st.markdown(f"🇺🇸 **영어:** {quiz['en']}")
    
    if not st.session_state.train_hint_used:
        if st.button("💡 힌트 보기 (클릭 시 나중에 복습 문제로 다시 출제됩니다)", use_container_width=True):
            st.session_state.train_hint_used = True
            st.rerun()
    else:
        st.info(f"**💡 힌트:** {quiz['hint']}")
        
    st.write(" **답변 방식을 선택하세요:**")
    
    train_tab1, train_tab2 = st.tabs(["🎤 음성으로 전체 문장 읽기 (발음 평가)", "⌨️ 텍스트로 빈칸 정답만 입력"])
    
    user_train_ans = ""
    is_audio = False
    submit_btn = False
    
    with train_tab1:
        st.info("💡 빈칸을 채운 **전체 문장**을 소리 내어 읽어주세요! STT가 인식한 결과를 바탕으로 발음 피드백을 드립니다.")
        train_audio = mic_recorder(start_prompt="⏺️ 녹음 시작 (클릭)", stop_prompt="⏹️ 녹음 중... (완료하려면 다시 클릭)", key="train_mic")
        if train_audio:
            st.audio(train_audio['bytes'])
            if st.button("이 음성으로 제출", key="btn_train_audio"):
                with st.spinner("음성을 텍스트로 변환 중입니다..."):
                    try:
                        audio_part = types.Part.from_bytes(data=train_audio['bytes'], mime_type='audio/mp3')
                        # STT 전용 모델(2.5-lite) 및 창의성 억제(온도 0.1) 적용
                        res = generate_with_fallback(contents=[prompts.STT_PROMPT, audio_part], force_fallback=True, config={'temperature': 0.1})
                        user_train_ans = res.text.strip()
                        is_audio = True
                        submit_btn = True
                        st.success(f"🗣️ 인식된 문장: {user_train_ans}")
                    except Exception as e:
                        st.error(f"음성 인식 오류: {e}")
                        
    with train_tab2:
        text_input = st.text_input("빈칸에 들어갈 정답 입력", key="train_text")
        if st.button("텍스트 제출", key="btn_train_text", use_container_width=True):
            user_train_ans = text_input
            submit_btn = True

    if submit_btn:
        if user_train_ans:
            st.session_state.last_user_train_ans = user_train_ans
            with st.spinner("튜터가 답변을 분석하고 있습니다..."):
                audio_eval = "- Audio Submission Detected: Provide pronunciation and fluency feedback based on the STT transcription. Point out misrecognized words and correct common Korean pronunciation mistakes." if is_audio else ""
                # 이미 확정된 정답을 평가 프롬프트에 같이 넘겨주어 AI의 딴소리 원천 차단 (과거 퀴즈 호환성을 위해 .get() 사용)
                sys_inst, eval_prompt = prompts.get_weakness_eval_prompt(quiz['ko'], quiz['en'], user_train_ans, audio_eval, quiz.get('correct_sentence', ''), quiz.get('blank_answer', ''))
                try:
                    response_text = generate_with_fallback(contents=eval_prompt, config={'temperature': 0.2}, system_instruction=sys_inst).text

                    # AI 응답에서 피드백, 정답 문장, 빈칸 정답을 분리하여 저장
                    main_feedback = response_text
                    correct_sentence = ""
                    blank_answer = ""

                    if "Correct_Sentence:" in response_text:
                        parts = response_text.split("Correct_Sentence:")
                        main_feedback = parts[0].strip()
                        
                        if "Blank_Answer:" in parts[1]:
                            sub_parts = parts[1].split("Blank_Answer:")
                            correct_sentence = sub_parts[0].strip()
                            blank_answer = sub_parts[1].strip()
                        else:
                            correct_sentence = parts[1].strip()

                    st.session_state.train_feedback = main_feedback
                    st.session_state.train_correct_sentence = correct_sentence
                    st.session_state.train_blank_answer = blank_answer
                    if 'pronunciation_feedback' in st.session_state:
                        del st.session_state.pronunciation_feedback
                        
                    # --- 망각 곡선(Spaced Repetition) DB 업데이트 로직 ---
                    is_correct = bool(re.search(r'Result:\s*[^a-zA-Z]*Correct', response_text, re.IGNORECASE))
                    db = load_learning_db()
                    quiz_id = quiz["id"]
                    
                    for q in db["quizzes"]:
                        if q["status"] == "active" and q["id"] != quiz_id:
                            q["review_counter"] -= 1
                            
                    existing_quiz = next((q for q in db["quizzes"] if q["id"] == quiz_id), None)
                    if not existing_quiz:
                        db["quizzes"].append(quiz)
                        existing_quiz = db["quizzes"][-1]
                        
                    if is_correct:
                        if not st.session_state.train_hint_used:
                            existing_quiz["status"] = "mastered"
                            st.toast("🎉 완벽합니다! 이 표현은 마스터 처리되어 다시 출제되지 않습니다.")
                            
                            # --- 스토리라인 마스터 문장 저장 로직 추가 ---
                            if existing_quiz.get("source") == "storyline":
                                q_topic = existing_quiz.get("topic", "Unknown")
                                q_level = existing_quiz.get("level", current_level)
                                save_mastered_sentence(q_topic, q_level, existing_quiz.get("ko"), existing_quiz.get("correct_sentence"))
                            
                            # 레벨업 시스템 로직
                            levels = ["IM2", "IM3", "IH", "AL"]
                            success_count = user_level_data.get("success_count", 0) + 1
                            if success_count >= 5:
                                idx = levels.index(current_level)
                                if idx < len(levels) - 1:
                                    new_level = levels[idx + 1]
                                    user_level_data["current_level"] = new_level
                                    user_level_data["success_count"] = 0
                                    st.toast(f"🎉 훌륭합니다! 훈련 난이도가 {new_level} 레벨로 상승했습니다!", icon="🚀")
                                    st.balloons()
                                else:
                                    user_level_data["success_count"] = success_count
                            else:
                                user_level_data["success_count"] = success_count
                            save_user_level(user_level_data)
                        else:
                            existing_quiz["review_counter"] = random.randint(10, 20)
                            st.toast("✅ 정답입니다! 힌트를 사용했으므로 나중에 복습 문제로 다시 출제됩니다.")
                    else:
                        existing_quiz["review_counter"] = random.randint(3, 7)
                        st.toast("💡 아쉽습니다! 빠른 시일 내에 다시 복습할 수 있도록 망각 곡선에 등록되었습니다.")
                        
                        # 오답 시 레벨 연속 정답 카운트 초기화
                        user_level_data["success_count"] = 0
                        save_user_level(user_level_data)
                        
                    save_learning_db(db)

                except Exception as e:
                    st.error(f"⚠️ 피드백 생성에 실패했습니다. [제출 및 피드백 받기] 버튼을 다시 한 번 눌러주세요.")
        else:
            st.warning("답변을 먼저 입력해주세요.")

    if st.session_state.train_feedback:
        st.divider()
        st.subheader("👨‍🏫 AI 튜터 피드백")
        st.markdown(st.session_state.train_feedback)

        # --- 추가 질문(Follow-up Q&A) 챗봇 위젯 ---
        st.divider()
        st.subheader("🙋‍♂️ 튜터에게 추가 질문하기")
        st.info("정답이나 피드백에 대해 궁금한 점이 있다면 자유롭게 물어보세요! (예: 'actually relaxing'이라고 하면 틀리나요?)")
        
        if 'train_followup_history' not in st.session_state:
            st.session_state.train_followup_history = []
            
        for chat in st.session_state.train_followup_history:
            with st.chat_message(chat["role"]):
                st.markdown(chat["content"])

        with st.form("followup_form", clear_on_submit=True):
            cols = st.columns([5, 1])
            with cols[0]:
                followup_q = st.text_input("질문", label_visibility="collapsed", placeholder="다른 표현을 써도 되는지 질문해보세요!")
            with cols[1]:
                followup_submit = st.form_submit_button("질문하기", use_container_width=True)
                
            if followup_submit and followup_q:
                st.session_state.train_followup_history.append({"role": "user", "content": followup_q})
                st.rerun()
                
        if st.session_state.train_followup_history and st.session_state.train_followup_history[-1]["role"] == "user":
            with st.chat_message("assistant"):
                with st.spinner("AI 튜터가 답변을 고민 중입니다..."):
                    try:
                        user_q = st.session_state.train_followup_history[-1]["content"]
                        sys_inst, followup_prompt = prompts.get_train_followup_prompt(
                            quiz['ko'], quiz['en'], st.session_state.get('train_correct_sentence', ''), 
                            st.session_state.get('train_blank_answer', ''), st.session_state.get('last_user_train_ans', ''), 
                            st.session_state.train_feedback, user_q
                        )
                        res = generate_with_fallback(contents=followup_prompt, system_instruction=sys_inst)
                        st.session_state.train_followup_history.append({"role": "assistant", "content": res.text})
                        st.rerun()
                    except Exception as e:
                        st.error(f"답변 생성 오류: {e}")

        # --- 정답 음성 듣기 섹션 ---
        if st.session_state.get("train_correct_sentence"):
            st.divider()
            st.subheader("🎧 정답 음성 듣기")
            
            with st.spinner("전체 문장 음성 생성 중..."):
                st.write("▶️ **전체 정답 문장 듣기**")
                # AriaNeural: 매우 또렷하고 지적인 미국 여성 원어민 발음
                st.audio(get_tts_audio(st.session_state.train_correct_sentence, "en-US-AriaNeural"), format="audio/mp3")

            if st.session_state.get("train_blank_answer"):
                with st.spinner("빈칸 부분 음성 생성 중..."):
                    st.write("▶️ **빈칸 정답만 듣기**")
                    st.audio(get_tts_audio(st.session_state.train_blank_answer, "en-US-AriaNeural"), format="audio/mp3")

        # --- 발음 개선 훈련 섹션 ---
        st.divider()
        st.subheader("🗣️ 발음 개선 훈련 (무한 반복 가능)")
        st.write("정답 문장을 직접 소리내어 읽고, 발음 피드백을 받아보세요!")
        if st.session_state.get("train_correct_sentence"):
            st.info(f"**🎯 낭독할 문장:** {st.session_state.train_correct_sentence}")
        practice_audio = mic_recorder(start_prompt="⏺️ 발음 연습 녹음 시작", stop_prompt="⏹️ 녹음 중...", key="practice_mic")

        if practice_audio:
            st.audio(practice_audio['bytes'])
            if st.button("내 발음 확인하기", use_container_width=True):
                with st.spinner("AI가 발음을 분석하고 있습니다..."):
                    try:
                        audio_part = types.Part.from_bytes(data=practice_audio['bytes'], mime_type='audio/mp3')
                        # 초고속 STT 모델 적용 (Fallback 포함)
                        res = generate_with_fallback(contents=[prompts.STT_PROMPT, audio_part], force_fallback=True, config={'temperature': 0.1})
                        user_pronunciation = res.text.strip()
                        st.info(f"인식된 발음: {user_pronunciation}")

                        sys_inst, pronunciation_prompt = prompts.get_pronunciation_prompt(st.session_state.train_correct_sentence, user_pronunciation)
                        pronunciation_feedback = generate_with_fallback(contents=pronunciation_prompt, config={'temperature': 0.3, 'max_output_tokens': 300}, system_instruction=sys_inst).text
                        st.session_state.pronunciation_feedback = pronunciation_feedback
                    except Exception as e:
                        st.error(f"발음 분석 중 오류 발생: {e}")

        if st.session_state.get("pronunciation_feedback"):
            st.markdown("**🔍 발음 분석 결과:**")
            st.success(st.session_state.pronunciation_feedback)

        st.divider()
        if st.button("🔄 새로운 맞춤형 문제로 계속 훈련하기", use_container_width=True):
            st.session_state.current_train_quiz = None
            st.session_state.train_feedback = ""
            st.session_state.train_hint_used = False
            if 'train_correct_sentence' in st.session_state: del st.session_state.train_correct_sentence
            if 'train_blank_answer' in st.session_state: del st.session_state.train_blank_answer
            if 'pronunciation_feedback' in st.session_state: del st.session_state.pronunciation_feedback
            if 'last_user_train_ans' in st.session_state: del st.session_state.last_user_train_ans
            if 'train_followup_history' in st.session_state: del st.session_state.train_followup_history
            st.rerun()

# --- 레벨형 흐름 암기 퀴즈 화면 ---
elif st.session_state.step == "CHUNK_TRAINER":
    st.title("핵심 청크 자동화 훈련")
    st.info("주제×유형 흐름 암기 훈련에서 만든 전체 스크립트를 바탕으로, 자주 써먹을 수 있는 영어 청크를 따로 뽑아 말하기 반응 속도를 훈련합니다.")

    if st.button("뒤로 가기", use_container_width=True):
        st.session_state.step = "HOME"
        st.rerun()

    outlines = load_flow_outlines()
    scripts = load_user_scripts()
    if not outlines:
        st.warning("먼저 [주제×유형 흐름 암기 훈련]에서 조합 스크립트를 생성해야 합니다.")
        st.stop()

    render_chunk_bank_trainer_v2(outlines, scripts)

elif st.session_state.step == "FLOW_MEMORY_QUIZ":
    st.title("🎲 흐름 암기 퀴즈")
    st.info("저장된 주제×유형 흐름을 랜덤으로 출제합니다. 현재 레벨의 모든 문제를 PASS해야 다음 레벨로 올라갑니다.")

    if st.button("⬅️ 홈으로 돌아가기", use_container_width=True):
        st.session_state.step = "HOME"
        st.rerun()

    outlines = load_flow_outlines()
    if not outlines:
        st.warning("아직 생성된 주제×유형 흐름 자료가 없습니다. 먼저 [주제×유형 흐름 암기 훈련]에서 흐름을 생성해 주세요.")
        st.stop()

    render_flow_memory_quiz_mode(outlines)

# --- 주제×유형 흐름 암기 훈련 화면 ---
elif st.session_state.step == "FLOW_TRAINER":
    st.title("🧭 주제×유형 흐름 암기 훈련")
    st.info("완성 스크립트를 통째로 외우기보다, 질문 유형에 맞춰 꺼내 쓸 수 있는 4~7문장 말하기 흐름을 연습합니다.")

    if st.button("⬅️ 홈으로 돌아가기", use_container_width=True):
        st.session_state.step = "HOME"
        st.rerun()

    scripts = load_user_scripts()
    outlines = load_flow_outlines()
    valid_topics = [topic for topic in SURVEY_ITEMS if scripts.get(topic, {}).get("mp_what") or scripts.get(topic, {}).get("body1")]

    if not valid_topics:
        st.warning("먼저 [나만의 스토리라인 빌더]에서 최소 1개 이상의 주제 스토리라인을 작성해 주세요.")
        st.stop()

    col_topic, col_type = st.columns(2)
    with col_topic:
        selected_flow_topic = st.selectbox("주제 선택", valid_topics, key="flow_topic_select")
    with col_type:
        selected_flow_type = st.selectbox("문제유형 선택", FLOW_QUESTION_TYPES, key="flow_type_select")

    outline_key = get_flow_outline_key(selected_flow_topic, selected_flow_type)
    current_outline = outlines.get(outline_key)

    st.caption(f"저장된 조합: {len(outlines)} / {len(valid_topics) * len(FLOW_QUESTION_TYPES)}")
    missing_hint_keys = [key for key, outline in outlines.items() if isinstance(outline, dict) and outline_needs_part_korean_hints(outline)]
    if missing_hint_keys:
        st.caption(f"파트별 한국어 힌트 미생성: {len(missing_hint_keys)}개")

    gen_col, refresh_col = st.columns(2)
    with gen_col:
        generate_clicked = st.button("이 조합 흐름 생성하기", use_container_width=True, disabled=bool(current_outline))
    with refresh_col:
        regenerate_clicked = st.button("현재 조합 다시 생성하기", use_container_width=True)

    bulk_topic_col, bulk_all_col = st.columns(2)
    with bulk_topic_col:
        generate_topic_all_clicked = st.button("선택 주제 전체 유형 생성", use_container_width=True)
    with bulk_all_col:
        generate_all_missing_clicked = st.button("미생성 전체 조합 생성", use_container_width=True)

    hint_col1, hint_col2 = st.columns(2)
    with hint_col1:
        fill_current_hints_clicked = st.button("현재 조합 한국어 힌트 생성", use_container_width=True, disabled=not bool(current_outline))
    with hint_col2:
        fill_all_hints_clicked = st.button("누락 한국어 힌트 전체 생성", use_container_width=True, disabled=not bool(missing_hint_keys))

    if generate_clicked or regenerate_clicked:
        with st.spinner("AI가 자연스러운 말하기 흐름을 만들고 있습니다..."):
            try:
                outlines[outline_key] = generate_flow_outline(selected_flow_topic, selected_flow_type, scripts[selected_flow_topic])
                save_flow_outlines(outlines)
                st.success("흐름 암기 자료를 저장했습니다.")
                st.rerun()
            except Exception as e:
                st.error(f"흐름 생성에 실패했습니다: {e}")

    if generate_topic_all_clicked or generate_all_missing_clicked:
        target_pairs = []
        target_topics = valid_topics if generate_all_missing_clicked else [selected_flow_topic]
        for topic in target_topics:
            for q_type in FLOW_QUESTION_TYPES:
                key = get_flow_outline_key(topic, q_type)
                if key not in outlines:
                    target_pairs.append((topic, q_type, key))

        if not target_pairs:
            st.info("이미 모든 대상 조합이 생성되어 있습니다.")
        else:
            progress = st.progress(0)
            status = st.empty()
            failures = []
            for idx, (topic, q_type, key) in enumerate(target_pairs, start=1):
                status.write(f"생성 중: {idx}/{len(target_pairs)} · {topic} · {q_type}")
                try:
                    outlines[key] = generate_flow_outline(topic, q_type, scripts[topic])
                    save_flow_outlines(outlines)
                except Exception as e:
                    failures.append(f"{topic} / {q_type}: {e}")
                progress.progress(idx / len(target_pairs))

            if failures:
                st.warning(f"{len(failures)}개 조합 생성에 실패했습니다.")
                with st.expander("실패 목록"):
                    st.write("\n".join(failures))
            else:
                st.success(f"{len(target_pairs)}개 조합을 모두 생성했습니다.")

    if fill_current_hints_clicked:
        with st.spinner("현재 조합의 파트별 한국어 힌트를 생성하고 있습니다..."):
            try:
                outlines[outline_key] = fill_flow_part_korean_hints(outlines[outline_key])
                save_flow_outlines(outlines)
                st.success("현재 조합의 한국어 힌트를 저장했습니다.")
                st.rerun()
            except Exception as e:
                st.error(f"한국어 힌트 생성에 실패했습니다: {e}")

    if fill_all_hints_clicked:
        progress = st.progress(0)
        status = st.empty()
        failures = []
        for idx, key in enumerate(missing_hint_keys, start=1):
            outline = outlines.get(key, {})
            status.write(f"힌트 생성 중: {idx}/{len(missing_hint_keys)} · {outline.get('topic', '-')} · {outline.get('question_type', '-')}")
            try:
                outlines[key] = fill_flow_part_korean_hints(outline)
                save_flow_outlines(outlines)
            except Exception as e:
                failures.append(f"{outline.get('topic', '-')} / {outline.get('question_type', '-')}: {e}")
            progress.progress(idx / len(missing_hint_keys))

        if failures:
            st.warning(f"{len(failures)}개 힌트 생성에 실패했습니다.")
            with st.expander("실패 목록"):
                st.write("\n".join(failures))
        else:
            st.success(f"{len(missing_hint_keys)}개 조합의 한국어 힌트를 모두 생성했습니다.")

    current_outline = outlines.get(outline_key)
    if current_outline:
        st.divider()
        st.subheader(f"{selected_flow_topic} · {selected_flow_type}")
        st.caption(f"마지막 업데이트: {current_outline.get('updated_at', '-')}")

        english_flow = " ".join([
            current_outline.get("WHAT", ""),
            current_outline.get("FEELING", ""),
            current_outline.get("WHY", ""),
            current_outline.get("BODY1", ""),
            current_outline.get("BODY2", ""),
            current_outline.get("마무리", "")
        ]).strip()

        render_flow_section("전략", current_outline.get("전략", ""))
        render_flow_section("한국어 흐름", current_outline.get("한국어흐름", ""))

        with st.expander("저장된 전체 영어 흐름 보기"):
            render_flow_section("WHAT", current_outline.get("WHAT", ""))
            render_flow_section("FEELING", current_outline.get("FEELING", ""))
            render_flow_section("WHY", current_outline.get("WHY", ""))
            render_flow_section("BODY1", current_outline.get("BODY1", ""))
            render_flow_section("BODY2", current_outline.get("BODY2", ""))
            render_flow_section("마무리", current_outline.get("마무리", ""))

        if english_flow:
            with st.expander("🎧 전체 흐름 듣기"):
                st.audio(get_tts_audio(english_flow, "en-US-AriaNeural"), format="audio/mp3")

        st.divider()
        st.subheader("🧠 암기 모드")
        memory_mode = st.radio(
            "연습 방식",
            ["전체 보기", "키워드만 보기", "영어 숨기기", "순서 맞추기", "녹음 후 비교"],
            horizontal=True,
            key=f"memory_mode_{outline_key}"
        )

        fragments = get_flow_fragments(current_outline)
        practice_context = f"{outline_key}__{memory_mode}"
        if st.session_state.get("flow_practice_context") != practice_context:
            clear_flow_answer_inputs()
            st.session_state.flow_practice_context = practice_context

        if memory_mode == "전체 보기":
            st.write("먼저 흐름과 리듬을 익히세요. 문장을 그대로 외우기보다 각 문장의 역할을 같이 기억하는 것이 좋습니다.")
            render_flow_part_answer_form(outline_key, selected_flow_topic, selected_flow_type, current_outline, fragments, "full")

        elif memory_mode == "키워드만 보기":
            st.write("아래 키워드만 보고 WHAT → FEELING → WHY → BODY1 → BODY2 순서로 직접 말해보세요.")
            if current_outline.get("한국어흐름"):
                st.info(current_outline.get("한국어흐름"))
            render_flow_part_answer_form(outline_key, selected_flow_topic, selected_flow_type, current_outline, fragments, "keywords")

        elif memory_mode == "영어 숨기기":
            st.write("한국어 흐름과 구조만 보고 먼저 말한 뒤, 필요한 부분만 열어서 확인하세요.")
            if current_outline.get("한국어흐름"):
                st.info(current_outline.get("한국어흐름"))
            render_flow_part_answer_form(outline_key, selected_flow_topic, selected_flow_type, current_outline, fragments, "hidden")

        elif memory_mode == "순서 맞추기":
            order_key = f"flow_order_{outline_key}"
            if order_key not in st.session_state or st.button("문장 순서 다시 섞기", key=f"shuffle_{outline_key}"):
                shuffled = fragments[:]
                random.shuffle(shuffled)
                st.session_state[order_key] = shuffled

            shuffled = st.session_state[order_key]
            st.write("섞인 문장을 보고 원래 흐름 순서의 번호를 입력하세요. 예: `3, 1, 2, 5, 4`")
            for idx, (label, text) in enumerate(shuffled, start=1):
                st.write(f"{idx}. {text}")

            order_answer = st.text_input("원래 순서 번호", key=f"order_answer_{outline_key}")
            if st.button("순서 확인", key=f"check_order_{outline_key}"):
                try:
                    selected_indices = [int(x.strip()) - 1 for x in order_answer.split(",") if x.strip()]
                    selected_labels = [shuffled[i][0] for i in selected_indices]
                    expected_labels = [label for label, _ in fragments]
                    if selected_labels == expected_labels:
                        st.success("정확합니다. 흐름 순서가 잘 잡혀 있습니다.")
                    else:
                        st.warning(f"다시 확인해 보세요. 정답 순서: {' → '.join(expected_labels)}")
                except Exception:
                    st.error("번호를 쉼표로 구분해서 입력해 주세요. 예: 3, 1, 2, 5, 4")

        elif memory_mode == "녹음 후 비교":
            st.write("한국어 흐름이나 키워드만 보고 자연스럽게 말한 뒤, 목표 흐름과 비교합니다.")
            if current_outline.get("한국어흐름"):
                st.info(current_outline.get("한국어흐름"))
            with st.expander("키워드 보기"):
                for label, text in fragments:
                    keywords = extract_flow_keywords(text)
                    st.markdown(f"**{label}**: {', '.join(keywords) if keywords else '(키워드 없음)'}")

            recall_audio = mic_recorder(
                start_prompt="⏺️ 암기 말하기 녹음 시작",
                stop_prompt="⏹️ 녹음 중... 완료하려면 다시 클릭",
                key=f"flow_recall_mic_{outline_key}"
            )
            if recall_audio:
                st.audio(recall_audio['bytes'])
                if st.button("내 말하기 흐름 비교하기", key=f"flow_recall_check_{outline_key}", use_container_width=True):
                    with st.spinner("녹음 내용을 분석하고 흐름을 비교하고 있습니다..."):
                        try:
                            audio_part = types.Part.from_bytes(data=recall_audio['bytes'], mime_type='audio/mp3')
                            stt_res = generate_with_fallback(contents=[prompts.STT_PROMPT, audio_part], force_fallback=True, config={'temperature': 0.1})
                            user_speech = stt_res.text.strip()
                            st.info(f"인식된 답변: {user_speech}")

                            sys_inst, prompt = prompts.get_flow_recall_feedback_prompt(
                                selected_flow_topic,
                                selected_flow_type,
                                get_flow_english_text(current_outline),
                                user_speech
                            )
                            feedback = generate_with_fallback(
                                contents=prompt,
                                config={'temperature': 0.25, 'max_output_tokens': 600},
                                system_instruction=sys_inst
                            ).text
                            st.success(feedback)
                        except Exception as e:
                            st.error(f"말하기 비교에 실패했습니다: {e}")

        st.divider()
        st.subheader("✍️ AI로 흐름 수정하기")
        st.caption("한글로 원하는 방향을 적으면 현재 흐름을 바탕으로 전체 또는 일부 문장을 자연스럽게 다시 다듬습니다.")
        with st.form("flow_revision_form", clear_on_submit=True):
            revision_request = st.text_area(
                "수정 요청",
                placeholder="예: BODY2를 너무 극적인 사건 말고, 친구와 같이 갔던 소소한 경험 느낌으로 바꿔줘. 문장은 더 짧고 말하기 쉽게 해줘.",
                height=110
            )
            revise_submitted = st.form_submit_button("AI로 수정해서 저장", use_container_width=True)

        if revise_submitted:
            if not revision_request.strip():
                st.warning("수정 요청을 먼저 입력해 주세요.")
            else:
                with st.spinner("요청에 맞춰 흐름을 수정하고 있습니다..."):
                    try:
                        user_script_text = format_storyline_for_prompt(scripts[selected_flow_topic])
                        sys_inst, prompt = prompts.get_flow_outline_revision_prompt(
                            selected_flow_topic,
                            selected_flow_type,
                            user_script_text,
                            current_outline,
                            revision_request.strip()
                        )
                        res = generate_with_fallback(
                            contents=prompt,
                            config={'temperature': 0.3, 'max_output_tokens': 900},
                            system_instruction=sys_inst
                        ).text.strip()
                        revised_outline = parse_flow_outline_response(res)
                        revised_outline.update({
                            "topic": selected_flow_topic,
                            "question_type": selected_flow_type,
                            "raw": res,
                            "last_revision_request": revision_request.strip(),
                            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        })
                        outlines[outline_key] = revised_outline
                        save_flow_outlines(outlines)
                        st.success("수정된 흐름을 저장했습니다.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"흐름 수정에 실패했습니다: {e}")

        if current_outline.get("last_revision_request"):
            with st.expander("마지막 수정 요청"):
                st.write(current_outline.get("last_revision_request"))

        with st.expander("원본 응답 확인"):
            st.code(current_outline.get("raw", ""), language="text")
    else:
        st.info("아직 이 조합의 흐름 자료가 없습니다. [이 조합 흐름 생성하기]를 눌러 생성하세요.")

    st.divider()
    with st.expander("전체 조합 현황"):
        for topic in valid_topics:
            done_count = sum(1 for q_type in FLOW_QUESTION_TYPES if get_flow_outline_key(topic, q_type) in outlines)
            st.write(f"{topic}: {done_count}/{len(FLOW_QUESTION_TYPES)}")

# --- 스토리라인 빌더 화면 ---
elif st.session_state.step == "STORY_BUILDER":
    st.title("📝 나만의 스토리라인 빌더")
    st.info("선택한 서베이 주제에 대해 나만의 만능 스크립트 뼈대를 만들어 보세요. 작성된 스토리는 맞춤형 퀴즈 출제에 100% 반영됩니다.")

    if st.button("⬅️ 홈으로 돌아가기", use_container_width=True):
        st.session_state.step = "HOME"
        st.rerun()
    
    st.divider()
    scripts = load_user_scripts()
    
    topic = st.selectbox("어떤 주제의 스토리라인을 기획할까요?", SURVEY_ITEMS + UNEXPECTED_TOPICS, key="story_topic_select")
    current_script = scripts.get(topic, {})
    
    with st.form("storyline_form"):
        st.subheader(f"[{topic}] 에피소드 뼈대 작성")
        
        st.markdown("##### 1. MP (Main Point)")
        mp_what = st.text_input("📍 WHAT: 주로 무엇을 하나요?", value=current_script.get("mp_what", ""), placeholder="예: 주말마다 집 근처 호수공원에 산책을 간다.")
        mp_feeling = st.text_input("💖 FEELING: 핵심 감정은 어떤가요?", value=current_script.get("mp_feeling", ""), placeholder="예: 매우 평화롭고 상쾌하다.")
        mp_why = st.text_input("🤔 WHY: 왜 그렇게 느끼나요?", value=current_script.get("mp_why", ""), placeholder="예: 복잡한 도심 속에서 자연을 느낄 수 있어서.")
        
        st.markdown("##### 2. Body (세부 내용)")
        body1 = st.text_area("🏃‍♂️ BODY 1 (세부 묘사/습관): 거기서 구체적으로 어떤 행동을 하나요?", value=current_script.get("body1", ""), placeholder="예: 강아지와 함께 걷고, 좋아하는 팟캐스트를 듣는다.")
        body2 = st.text_area("😲 BODY 2 (과거 에피소드): 기억에 남는 특별하거나 당황했던 사건이 있나요?", value=current_script.get("body2", ""), placeholder="예: 갑자기 소나기가 쏟아져서 비를 흠뻑 맞고 뛰었던 기억이 있다.")
        
        st.markdown("##### 3. Conclusion & Keywords")
        conclusion = st.text_input("🎬 CONCLUSION: 마무리 멘트", value=current_script.get("conclusion", ""), placeholder="예: 그래서 나는 이곳을 나의 최애 장소로 꼽는다.")
        keywords = st.text_input("🔑 Keywords: 꼭 써먹고 싶은 나만의 고급 영어 단어나 표현 (콤마로 구분)", value=current_script.get("keywords", ""), placeholder="예: breathtaking, relieve stress, completely soaked")
        
        submitted = st.form_submit_button("💾 스토리라인 저장 및 적용하기", use_container_width=True)
        if submitted:
            scripts[topic] = {"mp_what": mp_what, "mp_feeling": mp_feeling, "mp_why": mp_why, "body1": body1, "body2": body2, "conclusion": conclusion, "keywords": keywords}
            save_user_scripts(scripts)
            st.success(f"✅ '{topic}' 주제의 스토리라인이 파이어베이스에 저장되었습니다! 이제 취약점 훈련에서 이 스토리와 키워드를 뼈대로 문제가 출제됩니다.")

# 시험 진행 화면
elif st.session_state.step == "TEST":
    q_num = st.session_state.q_num
    q_type, topic, _ = get_question_info(q_num)
    
    st.progress(q_num / 15)
    st.subheader(f"Question {q_num} / 15")
    st.caption(f"유형: {q_type} | 주제: {topic}")
    
    if st.session_state.current_question == "ERROR":
        st.error("⚠️ 서버 혼잡으로 인해 질문을 불러오지 못했습니다.")
        if st.button("🔄 안정적인 모델로 질문 다시 생성 (Reload)", use_container_width=True):
            st.session_state.current_question = ""
            generate_question(force_fallback=True)
            st.rerun()
        st.stop()
        
    if not st.session_state.current_question:
        with st.spinner("⏳ 질문을 생성하고 있습니다... 잠시만 기다려주세요."):
            generate_question()
            if st.session_state.current_question == "ERROR":
                st.rerun()

    if st.session_state.current_question and st.session_state.current_question != "ERROR":
        st.write("🔊 Eva가 질문을 읽고 있습니다...")
        
        # 음성 중복 생성 방지 및 탭 이동/글자 입력 시 무한 반복 재생 방지
        if 'audio_q_num' not in st.session_state or st.session_state.audio_q_num != q_num:
            st.session_state.audio_bytes = get_tts_audio(st.session_state.current_question, "en-US-AriaNeural")
            st.session_state.audio_q_num = q_num
            st.session_state.autoplay = True
        else:
            st.session_state.autoplay = False # 이미 재생한 문제면 새로고침 시 자동재생 끄기
            
        st.audio(st.session_state.audio_bytes, format="audio/mp3", autoplay=st.session_state.autoplay)
        with st.expander("👀 질문 텍스트 보기 (힌트)"):
            st.write(st.session_state.current_question)
    
    # 답변 구역
    st.divider()
    ans_tab1, ans_tab2 = st.tabs(["🎤 음성 답변", "⌨️ 텍스트 입력"])
    
    with ans_tab1:
        st.info("💡 **안내:** 버튼을 한 번 누르면 녹음이 시작되고, **다시 한 번 누르면 녹음이 완료**됩니다.")
        audio = mic_recorder(start_prompt="⏺️ 녹음 시작 (클릭)", stop_prompt="⏹️ 녹음 중... (완료하려면 다시 클릭)", key=f"mic_{q_num}")
        if audio:
            st.audio(audio['bytes'])
            if st.button("이 음성으로 제출", key=f"btn_audio_{q_num}"):
                transcribed_text = ""
                with st.spinner("음성을 텍스트로 변환 중입니다..."):
                    try:
                        audio_part = types.Part.from_bytes(data=audio['bytes'], mime_type='audio/mp3')
                        # 모의고사 답변용 초고속 STT 모델 적용 (Fallback 포함)
                        response = generate_with_fallback(contents=[prompts.STT_PROMPT, audio_part], force_fallback=True, config={'temperature': 0.1})
                        transcribed_text = response.text.strip()
                    except Exception as e:
                        st.error(f"STT 변환 중 오류 발생: {e}")
                        transcribed_text = "[음성 인식 실패]"

                st.session_state.records.append({
                    "q_num": q_num, "topic": topic, 
                    "q": st.session_state.current_question, 
                    "a": transcribed_text
                })
                
                # 한 문제 단위로 서버에 즉시 백업 및 구글 드라이브 동기화
                with open(st.session_state.backup_filename, "a", encoding="utf-8") as f:
                    f.write(f"### Q{q_num}. [{topic}]\n**Eva's Question:**\n> {st.session_state.current_question.replace(chr(10), ' ')}\n\n")
                    f.write(f"**Your Answer:**\n> {transcribed_text.replace(chr(10), ' ')}\n\n---\n\n")
                
                sync_to_drive(st.session_state.backup_filename)

                if q_num < 15:
                    st.session_state.q_num += 1
                    st.session_state.current_question = ""
                    save_session_state()
                    st.rerun()
                else:
                    save_session_state()
                    st.session_state.step = "REPORT"
                    st.rerun()

    with ans_tab2:
        user_text = st.text_area("답변을 입력하거나 키보드 마이크를 쓰세요.", height=150, key=f"text_{q_num}")
        if st.button("답변 제출", key=f"btn_text_{q_num}", use_container_width=True):
            if user_text:
                st.session_state.records.append({
                    "q_num": q_num, "topic": topic, 
                    "q": st.session_state.current_question, "a": user_text
                })
                
                # 한 문제 단위로 서버에 즉시 백업 저장 (Drive 업로드용)
                with open(st.session_state.backup_filename, "a", encoding="utf-8") as f:
                    f.write(f"### Q{q_num}. [{topic}]\n**Eva's Question:**\n> {st.session_state.current_question.replace(chr(10), ' ')}\n\n")
                    f.write(f"**Your Answer:**\n> {user_text.replace(chr(10), ' ')}\n\n---\n\n")

                sync_to_drive(st.session_state.backup_filename)

                if q_num < 15:
                    st.session_state.q_num += 1
                    st.session_state.current_question = ""
                    save_session_state()
                    st.rerun()
                else:
                    save_session_state()
                    st.session_state.step = "REPORT"
                    st.rerun()
            else:
                st.warning("답변을 입력해주세요.")

    st.divider()
    col_skip, col_stop = st.columns(2)
    with col_skip:
        if st.button("⏭️ 할 말 없음! 스킵 (Skip)", use_container_width=True):
            st.session_state.records.append({
                "q_num": q_num, "topic": topic, 
                "q": st.session_state.current_question, "a": "skip"
            })
            
            # 스킵 기록도 서버 및 드라이브에 동기화
            with open(st.session_state.backup_filename, "a", encoding="utf-8") as f:
                f.write(f"### Q{q_num}. [{topic}]\n**Eva's Question:**\n> {st.session_state.current_question.replace(chr(10), ' ')}\n\n")
                f.write(f"**Your Answer:**\n> skip\n\n---\n\n")
            sync_to_drive(st.session_state.backup_filename)

            if q_num < 15:
                st.session_state.q_num += 1
                st.session_state.current_question = ""
                save_session_state()
                st.rerun()
            else:
                save_session_state()
                st.session_state.step = "REPORT"
                st.rerun()
                
    with col_stop:
        if st.button("🛑 조기 채점 (중도 포기)", use_container_width=True):
            if not st.session_state.records:
                st.warning("아직 제출한 답변이 없습니다.")
            else:
                save_session_state()
                st.session_state.step = "REPORT"
                st.rerun()

# 결과 리포트 화면
elif st.session_state.step == "REPORT":
    st.title("📝 최종 채점 리포트")
    st.info("AI 평가관이 각 문항별로 채점을 진행합니다. 잠시만 기다려주세요.")

    if 'feedbacks' not in st.session_state:
        st.session_state.feedbacks = {}

    fqb = load_failed_questions()
    fqb_updated = False

    # 각 문항별로 피드백 생성 (이미 생성된 것은 건너뜀)
    for rec in st.session_state.records:
        q_num = rec['q_num']
        if q_num not in st.session_state.feedbacks:
            with st.spinner(f"Q{q_num}. '{rec['topic']}' 문항 채점 중..."):
                sys_inst, eval_prompt = prompts.get_mock_eval_prompt(rec['q_num'], rec['topic'], rec['q'], rec['a'])
                try:
                    # 채점 시 창의성 배제 및 속도 향상, RAG로 교재 검색 활성화
                    feedback_response = generate_with_fallback(contents=eval_prompt, config={'temperature': 0.2}, use_rag=True, system_instruction=sys_inst)
                    st.session_state.feedbacks[q_num] = feedback_response.text

                    # 오답 노트 업데이트 (IH 미만 또는 스킵 시 저장)
                    q_type, topic, _ = get_question_info(q_num)
                    key = f"{topic}_{q_type}"
                    
                    is_low_grade = False
                    if rec['a'].strip().lower() == 'skip':
                        is_low_grade = True
                    else:
                        low_grades = ["NL", "NM", "NH", "IL", "IM1", "IM2", "IM3"]
                        if any(lg in feedback_response.text for lg in low_grades):
                            is_low_grade = True
                            
                    if is_low_grade:
                        fqb[key] = rec['q']
                        fqb_updated = True
                    elif key in fqb:
                        del fqb[key]
                        fqb_updated = True
                except Exception as e:
                    st.session_state.feedbacks[q_num] = f"채점 중 오류가 발생했습니다: {e}"

    if fqb_updated:
        save_failed_questions(fqb)

    # --- 전체 답변을 종합하여 스킵을 감안한 '최종 종합 평가' 생성 ---
    if 'overall_feedback' not in st.session_state:
        with st.spinner("📊 전체 답변을 종합하여 최종 등급을 산출하고 있습니다..."):
            all_qna = ""
            skip_count = 0
            for rec in st.session_state.records:
                all_qna += f"[Q{rec['q_num']}] {rec['q']}\n[A{rec['q_num']}] {rec['a']}\n\n"
                if rec['a'].strip().lower() == 'skip':
                    skip_count += 1
            
            sys_inst, overall_prompt = prompts.get_overall_report_prompt(all_qna, skip_count, st.session_state.opic_summary_text)
            try:
                # 종합 평가는 다소 길어질 수 있으나 온도를 낮춰 일관성 및 속도 확보, RAG 활성화
                overall_response = generate_with_fallback(contents=overall_prompt, config={'temperature': 0.3}, use_rag=True, system_instruction=sys_inst)
                st.session_state.overall_feedback = overall_response.text
                
                # 다음 훈련을 위한 '사용자 취약점 프로필' 추출 및 저장
                sys_inst_profile, profile_prompt = prompts.get_profile_extraction_prompt(overall_response.text)
                try:
                    profile_response = generate_with_fallback(contents=profile_prompt, system_instruction=sys_inst_profile)
                    save_user_profile(profile_response.text.strip())
                except:
                    pass

                # --- Firebase에 전체 리포트 자동 저장 ---
                try:
                    report_content = f"# OPIc Mock Test Report\n\n{st.session_state.overall_feedback}\n\n---\n\n"
                    for rec in st.session_state.records:
                        report_content += f"### Q{rec['q_num']}. [{rec['topic']}]\n**Eva:** {rec['q']}\n\n**Your Answer:**\n{rec['a']}\n\n**Feedback:**\n{st.session_state.feedbacks.get(rec['q_num'], '')}\n\n---\n"
                    
                    report_filename = f"opic_report_{datetime.now().strftime('%Y%m%d_%H%M')}.md"
                    save_legacy_report(report_filename, report_content)
                    st.toast("✅ 모의고사 리포트가 Firebase에 자동 저장되었습니다!")
                except Exception as e:
                    st.toast(f"🔥 리포트 자동 저장 오류: {e}")
                        
            except Exception as e:
                st.session_state.overall_feedback = f"종합 평가 생성 중 오류가 발생했습니다: {e}"

    st.subheader("🏆 종합 평가 및 최종 예상 등급")
    st.markdown(st.session_state.overall_feedback)
    st.divider()

    st.subheader("📋 문항별 상세 분석")
    for rec in st.session_state.records:
        with st.expander(f"Q{rec['q_num']}. {rec['topic']} - 결과 보기"):
            formatted_q = rec['q'].replace('\n', '\n> ')
            formatted_a = rec['a'].replace('\n', '\n> ')
            st.markdown(f"**Eva's Question:**\n> {formatted_q}")
            st.markdown(f"**Your Answer:**\n> {formatted_a}")
            st.divider()
            st.markdown("**AI Tutor's Feedback:**")
            st.markdown(st.session_state.feedbacks.get(rec['q_num'], "피드백을 생성하는 중입니다..."))

    if st.button("처음으로 돌아가기", use_container_width=True):
        st.session_state.step = "HOME"
        st.session_state.q_num = 1
        st.session_state.records = []
        st.session_state.current_question = ""
        st.session_state.selected_survey = random.sample(SURVEY_ITEMS, 3)
        st.session_state.selected_unexpected = random.sample(UNEXPECTED_TOPICS, 2)
        st.session_state.backup_filename = f"opic_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        if 'feedbacks' in st.session_state:
            del st.session_state.feedbacks
        if 'overall_feedback' in st.session_state:
            del st.session_state.overall_feedback
        if 'train_correct_sentence' in st.session_state: del st.session_state.train_correct_sentence
        if 'train_blank_answer' in st.session_state: del st.session_state.train_blank_answer
        if 'pronunciation_feedback' in st.session_state: del st.session_state.pronunciation_feedback
        if 'last_user_train_ans' in st.session_state: del st.session_state.last_user_train_ans
        if 'train_followup_history' in st.session_state: del st.session_state.train_followup_history
        clear_session_state()
        st.rerun()

# --- 이전 리포트 조회 화면 ---
elif st.session_state.step == "VIEW_HISTORY":
    st.title("📚 이전 모의고사 기록")
    st.info("과거에 진행했던 모의고사 채점 리포트입니다.")
    
    if st.button("⬅️ 홈으로 돌아가기", use_container_width=True):
        st.session_state.step = "HOME"
        st.rerun()
        
    st.divider()
    st.markdown(st.session_state.get('selected_history_content', '내용이 없습니다.'))
