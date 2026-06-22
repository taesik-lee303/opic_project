from __future__ import annotations

import asyncio
import difflib
import json
import os
import queue
import random
import re
import sys
import threading
import time

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def load_env_file(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as env_file:
        for raw_line in env_file:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ[key] = value


load_env_file(os.path.join(os.path.dirname(__file__), ".env"))
load_env_file(os.path.join(PROJECT_ROOT, ".env"))

DEFAULT_GCP_PROJECT_ID = "gen-lang-client-0634775384"


def _clean_env_value(value: str | None, default: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        return default
    placeholder_markers = ("your-", "YOUR_", "your_")
    if any(marker in cleaned for marker in placeholder_markers):
        return default
    return cleaned


GCP_PROJECT_ID = _clean_env_value(os.environ.get("GOOGLE_STT_PROJECT_ID") or os.environ.get("GCP_PROJECT_ID"), DEFAULT_GCP_PROJECT_ID)
os.environ["GCP_PROJECT_ID"] = GCP_PROJECT_ID
GCP_LOCATION = _clean_env_value(os.environ.get("GCP_LOCATION"), "us-central1")

from ai_engine import generate_with_fallback  # noqa: E402
from .coach_brain import build_coach_home, build_next_plan  # noqa: E402
from .coach_context import CoachContext, load_coach_context  # noqa: E402
from .gemini_live import GeminiLiveBridge  # noqa: E402
from .live_store import DEFAULT_USER_ID, FREE_AVATAR_ID, add_star_points, build_daily_avatar_status, build_weekly_report, build_daily_report, attach_weekly_comparison, grant_avatar_states, load_agent_interactions, load_avatar_inventory, load_latest_live_report, load_live_session, load_recent_learning_events, load_selected_avatar, load_sentence_builder_bank, load_sentence_builder_completed_answers, load_sentence_builder_completed_items, load_sentence_builder_review_items, load_star_wallet, load_today_live_reports, load_user_learning_profile, load_weekly_live_reports, load_weekly_sentence_builder_completed, load_weekly_sentence_builder_review, question_report_summary_text, report_summary_text, save_agent_interaction, save_learning_event, save_live_report, save_live_session, save_selected_avatar, save_sentence_builder_bank, save_sentence_builder_completion, save_sentence_builder_review, save_sentence_builder_user_quality_rating, update_user_level  # noqa: E402
from .opic_session import AnswerRecord, FillerEvent, FLOW_MEMORY_PARTS, FLOW_QUESTION_TYPES, OpicSession, PracticeFeedbackRecord, RescueEvent, SilenceEvent, SURVEY_ITEMS, UNEXPECTED_TOPICS, SENTENCE_BUILDER_LEVELS, create_session, get_question_info, guided_questions, natural_questions, normalize_sentence_builder_answer, practice_questions, reset_practice_topic, sentence_builder_answer, sentence_builder_key, sentence_builder_level_label, set_sentence_builder_items, create_blank_starter  # noqa: E402
from .question_generator import generate_rich_mock_questions  # noqa: E402
from .rag_context import search_structured_rag  # noqa: E402
from .reporting import build_ai_report  # noqa: E402
from .prewarm_worker import prewarm_opic_sb_queue, consume_prewarmed_session  # noqa: E402


app = FastAPI(title="OPIc Live Backend")

@app.on_event("startup")
async def startup_event():
    import asyncio
    asyncio.create_task(prewarm_opic_sb_queue())

STATIC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "web"))
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

SESSIONS: dict[str, OpicSession] = {}
PRACTICE_MODES = {"guided_practice", "practice_conversation", "natural_conversation", "script_reading", "sentence_builder_voice"}
DEFAULT_AVATAR_ID = os.environ.get("OPIC_AVATAR_ID", FREE_AVATAR_ID)
AVAILABLE_AVATAR_IDS = [
    item.strip()
    for item in os.environ.get("OPIC_AVATAR_IDS", DEFAULT_AVATAR_ID).split(",")
    if item.strip()
]
if DEFAULT_AVATAR_ID not in AVAILABLE_AVATAR_IDS:
    AVAILABLE_AVATAR_IDS.insert(0, DEFAULT_AVATAR_ID)
AVATAR_STATES = [
    "idle",
    "speaking",
    "listening",
    "thinking",
    "hint",
    "correct",
    "heart",
    "sad",
    "encouraging",
    "happy",
    "proud",
]
SHOP_AVATAR_STATE_NAMES = AVATAR_STATES + [f"correct_{index:02d}" for index in range(1, 7)]
AVATAR_BASE_PRICE = 1000
AVATAR_UPGRADE_PRICE = 1500
AVATAR_STATE_PRICE = 100
CORRECT_BUNDLE_PRICE = (AVATAR_STATE_PRICE * 6) - 100

SENTENCE_BUILDER_BANK_ID = os.environ.get("SENTENCE_BUILDER_BANK_ID", "rag_v5")


def avatar_display_name(avatar_id: str) -> str:
    return AVATAR_PERSONAS.get(avatar_id, {}).get("name") or avatar_id


def avatar_owned_states(avatar_id: str, user_id: str = DEFAULT_USER_ID) -> set[str]:
    inventory = load_avatar_inventory(user_id)
    item = inventory.get(avatar_id) or {}
    states = set(item.get("owned_states") or [])
    if bool(item.get("owned")) and "idle" not in states:
        states.add("idle")
    if avatar_id == FREE_AVATAR_ID:
        states.add("idle")
    return states


def owned_avatar_ids(user_id: str = DEFAULT_USER_ID) -> list[str]:
    inventory = load_avatar_inventory(user_id)
    owned = [
        avatar_id
        for avatar_id in AVAILABLE_AVATAR_IDS
        if bool((inventory.get(avatar_id) or {}).get("owned")) or avatar_id == FREE_AVATAR_ID
    ]
    return owned or [FREE_AVATAR_ID]


def normalize_avatar_id(avatar_id: str) -> str:
    avatar_id = str(avatar_id or "").strip().lower()
    if avatar_id == "teacher_b":
        return "eva"
    return avatar_id


def normalize_owned_avatar_id(avatar_id: str, user_id: str = DEFAULT_USER_ID) -> str:
    normalized = normalize_avatar_id(avatar_id or load_selected_avatar(user_id))
    return normalized if normalized in owned_avatar_ids(user_id) else FREE_AVATAR_ID


def avatar_payload(avatar_id: str, user_id: str = DEFAULT_USER_ID, owned_only: bool = True) -> dict:
    avatar_id = normalize_avatar_id(avatar_id)
    base_url = os.environ.get("OPIC_AVATAR_BASE_URL", "YOUR_CLOUD_URL").rstrip("/")
    image_ext = os.environ.get("OPIC_AVATAR_IMAGE_EXT", "webp").strip().lstrip(".") or "webp"
    avatar_version = os.environ.get("OPIC_AVATAR_VERSION", "1").strip()
    if base_url:
        states = AVATAR_STATES
        if owned_only:
            owned_states = avatar_owned_states(avatar_id, user_id)
            states = [state for state in AVATAR_STATES if state in owned_states]
            if "idle" not in states:
                states.insert(0, "idle")
        image_urls = {state: f"{base_url}/{avatar_id}/{state}.{image_ext}?v={avatar_version}" for state in states}
    else:
        image_urls = {}
    return {
        "avatar_id": avatar_id,
        "image_urls": image_urls,
    }


def shop_catalog(user_id: str = DEFAULT_USER_ID) -> dict:
    wallet = load_star_wallet(user_id)
    inventory = load_avatar_inventory(user_id)
    avatars = []
    for avatar_id in AVAILABLE_AVATAR_IDS:
        item = inventory.get(avatar_id) or {}
        owned_states = set(item.get("owned_states") or [])
        is_avatar_owned = bool(item.get("owned")) or avatar_id == FREE_AVATAR_ID
        if avatar_id == FREE_AVATAR_ID:
            owned_states.add("idle")
        avatar_price = 0 if avatar_id == FREE_AVATAR_ID else (AVATAR_UPGRADE_PRICE if avatar_id == "teacher_b" else AVATAR_BASE_PRICE)
        avatar_items = []
        if not is_avatar_owned:
            requires = []
            if avatar_id == "teacher_b":
                eva_states = avatar_owned_states("eva", user_id)
                requires = ["Teacher B 보유", "Teacher B state 5개 이상"]
                can_buy = "eva" in owned_avatar_ids(user_id) and len(eva_states) >= 5
            else:
                can_buy = True
            avatar_items.append(
                {
                    "item_id": f"avatar:{avatar_id}",
                    "kind": "avatar",
                    "title": f"{avatar_display_name(avatar_id)} 아바타",
                    "price": avatar_price,
                    "owned": False,
                    "can_buy": can_buy,
                    "requires": requires,
                }
            )
        state_items = []
        for state in SHOP_AVATAR_STATE_NAMES:
            if avatar_id == FREE_AVATAR_ID and state == "idle":
                continue
            state_items.append(
                {
                    "item_id": f"state:{avatar_id}:{state}",
                    "kind": "state",
                    "state": state,
                    "title": f"{state}",
                    "price": AVATAR_STATE_PRICE,
                    "owned": state in owned_states,
                    "can_buy": is_avatar_owned and state not in owned_states,
                    "requires": [] if is_avatar_owned else ["아바타 먼저 구매"],
                }
            )
        if is_avatar_owned:
            correct_states = [f"correct_{index:02d}" for index in range(1, 7)]
            missing_correct = [state for state in correct_states if state not in owned_states]
            if missing_correct:
                state_items.insert(
                    0,
                    {
                        "item_id": f"bundle:{avatar_id}:correct",
                        "kind": "bundle",
                        "state": "correct_bundle",
                        "title": "correct 1~6 묶음",
                        "price": CORRECT_BUNDLE_PRICE,
                        "owned": False,
                        "can_buy": True,
                        "requires": [],
                    },
                )
        avatars.append(
            {
                "avatar_id": avatar_id,
                "name": avatar_display_name(avatar_id),
                "owned": is_avatar_owned,
                "owned_states": sorted(owned_states),
                "avatar_item": avatar_items[0] if avatar_items else None,
                "state_items": state_items,
            }
        )
    selected = normalize_owned_avatar_id(load_selected_avatar(user_id), user_id)
    return {
        "star": int(wallet.get("star") or 0),
        "selected_avatar_id": selected,
        "free_avatar_id": FREE_AVATAR_ID,
        "avatars": avatars,
    }


def purchase_shop_item(item_id: str, user_id: str = DEFAULT_USER_ID) -> dict:
    item_id = str(item_id or "").strip()
    parts = item_id.split(":")
    if len(parts) < 2:
        raise HTTPException(status_code=400, detail="Invalid shop item.")
    kind = parts[0]
    avatar_id = normalize_avatar_id(parts[1])
    inventory = load_avatar_inventory(user_id)
    owned_states = avatar_owned_states(avatar_id, user_id)
    price = 0
    grant_states: list[str] = []
    grant_avatar = False

    if kind == "avatar":
        if bool((inventory.get(avatar_id) or {}).get("owned")) or avatar_id == FREE_AVATAR_ID:
            return shop_catalog(user_id)
        if avatar_id == "teacher_b":
            eva_states = avatar_owned_states("eva", user_id)
            if "eva" not in owned_avatar_ids(user_id) or len(eva_states) < 5:
                raise HTTPException(status_code=400, detail="Teacher B와 Teacher B state 5개 이상이 필요해요.")
            price = AVATAR_UPGRADE_PRICE
        else:
            price = AVATAR_BASE_PRICE
        grant_avatar = True
        grant_states = ["idle"]
    elif kind == "state" and len(parts) >= 3:
        if avatar_id not in owned_avatar_ids(user_id):
            raise HTTPException(status_code=400, detail="먼저 아바타를 구매해야 해요.")
        state = parts[2]
        if state in owned_states:
            return shop_catalog(user_id)
        if state not in SHOP_AVATAR_STATE_NAMES:
            raise HTTPException(status_code=400, detail="Unknown avatar state.")
        price = AVATAR_STATE_PRICE
        grant_avatar = True
        grant_states = [state]
    elif kind == "bundle" and len(parts) >= 3 and parts[2] == "correct":
        if avatar_id not in owned_avatar_ids(user_id):
            raise HTTPException(status_code=400, detail="먼저 아바타를 구매해야 해요.")
        correct_states = [f"correct_{index:02d}" for index in range(1, 7)]
        missing = [state for state in correct_states if state not in owned_states]
        if not missing:
            return shop_catalog(user_id)
        price = CORRECT_BUNDLE_PRICE
        grant_avatar = True
        grant_states = missing
    else:
        raise HTTPException(status_code=400, detail="Unknown shop item.")

    wallet = load_star_wallet(user_id)
    if int(wallet.get("star") or 0) < price:
        raise HTTPException(status_code=400, detail="Star가 부족해요.")
    if price:
        add_star_points(-price, reason="avatar_shop_purchase", source=item_id, user_id=user_id)
    if grant_avatar:
        grant_avatar_states(avatar_id, grant_states, user_id=user_id)
    return shop_catalog(user_id)


AVATAR_VOICE_IDS = {
    "eva": "eva",
    "teacher_b": "eva",
    "teacher_a": "teacher_a",
    "teacher_a2": "teacher_a",
    "teacher_c": "teacher_c",
    "teacher_c0": "teacher_c",
}


def avatar_voice_url(avatar_id: str, cue: str, variant: int | None = None) -> str:
    base_url = os.environ.get("OPIC_AVATAR_BASE_URL", "YOUR_CLOUD_URL").rstrip("/")
    if not base_url:
        return ""
    voice_avatar_id = AVATAR_VOICE_IDS.get(avatar_id, avatar_id)
    if variant:
        return f"{base_url}/voice/{voice_avatar_id}/{voice_avatar_id}_{cue}_{variant:02d}.mp3"
    return f"{base_url}/voice/{voice_avatar_id}/{voice_avatar_id}_{cue}.mp3"


AVATAR_CORRECT_VOICE_VARIANT_COUNTS = {
    "teacher_a": 5,
}


def next_correct_voice_url(session: OpicSession, state: dict) -> str:
    avatar_id = getattr(session, "avatar_id", DEFAULT_AVATAR_ID)
    voice_avatar_id = AVATAR_VOICE_IDS.get(avatar_id, avatar_id)
    default_count = AVATAR_CORRECT_VOICE_VARIANT_COUNTS.get(voice_avatar_id, env_int("OPIC_CORRECT_VOICE_VARIANT_COUNT", 6))
    variant_count = max(1, default_count)
    streak = int(state.get("correct_voice_streak", 0) or 0) + 1
    state["correct_voice_streak"] = streak
    variant = random.randint(1, variant_count)
    return avatar_voice_url(avatar_id, "correct", variant=variant)


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", ""}


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


SENTENCE_BUILDER_BANK_SIZE = max(1, env_int("SENTENCE_BUILDER_GENERATION_BATCH_SIZE", 10))
OPIC_SENTENCE_BUILDER_RAG = env_flag("OPIC_SENTENCE_BUILDER_RAG", True)
OPIC_CORRECT_POPUP_RAG = env_flag("OPIC_CORRECT_POPUP_RAG", True)
OPIC_MANUAL_HINT_RAG = env_flag("OPIC_MANUAL_HINT_RAG", True)
OPIC_WORD_RAG = env_flag("OPIC_WORD_RAG", True)
OPIC_PRACTICE_EVAL_RAG = env_flag("OPIC_PRACTICE_EVAL_RAG", True)
OPIC_AUTO_HINT_RAG = env_flag("OPIC_AUTO_HINT_RAG", False)
OPIC_SENTENCE_BUILDER_REVIEW = env_flag("OPIC_SENTENCE_BUILDER_REVIEW", True)
OPIC_SENTENCE_BUILDER_PREWARM = env_flag("OPIC_SENTENCE_BUILDER_PREWARM", True)
OPIC_SENTENCE_BUILDER_REPLENISH = env_flag("OPIC_SENTENCE_BUILDER_REPLENISH", True)
SENTENCE_BUILDER_QUALITY_ACCEPT_SCORE = max(0, min(18, env_int("SENTENCE_BUILDER_QUALITY_ACCEPT_SCORE", 15)))
SENTENCE_BUILDER_SESSION_NORMAL_COUNT = max(1, env_int("SENTENCE_BUILDER_SESSION_NORMAL_COUNT", 10))
SENTENCE_BUILDER_LEVEL_UP_SCORE = max(1, env_int("SENTENCE_BUILDER_LEVEL_UP_SCORE", SENTENCE_BUILDER_SESSION_NORMAL_COUNT))
SENTENCE_BUILDER_CLEAN_STAR = {1: 15, 2: 18, 3: 21, 4: 25}
SENTENCE_BUILDER_RETRY_STAR = {1: 5, 2: 6, 3: 7, 4: 8}
SENTENCE_BUILDER_HELP_STAR = {1: 3, 2: 4, 3: 5, 4: 6}
SENTENCE_BUILDER_LEVEL_UP_BONUS = {1: 30, 2: 40, 3: 50}
SENTENCE_BUILDER_COMBO_BONUS = {2: 2, 3: 3, 4: 4, 5: 10}
GUIDED_PRACTICE_STAR = {1: 16, 2: 18, 3: 20}
PRACTICE_CONVERSATION_STAR = {1: 20, 2: 23, 3: 25}
NATURAL_CONVERSATION_STAR = {1: 30, 2: 33, 3: 35}
MOCK_TEST_STAR = {1: 40, 2: 45, 3: 50}
SCRIPT_READING_STAR = {1: 10, 2: 12, 3: 15}
SENTENCE_BUILDER_REVIEW_INTERVAL = max(1, env_int("SENTENCE_BUILDER_REVIEW_INTERVAL", 5))
SENTENCE_BUILDER_UPGRADE_FROM_PREVIOUS_COUNT = max(0, env_int("SENTENCE_BUILDER_UPGRADE_FROM_PREVIOUS_COUNT", 2))
SENTENCE_BUILDER_DOWNGRADE_WINDOW = max(3, env_int("SENTENCE_BUILDER_DOWNGRADE_WINDOW", 5))
SENTENCE_BUILDER_DOWNGRADE_WEAK_COUNT = max(2, env_int("SENTENCE_BUILDER_DOWNGRADE_WEAK_COUNT", 3))
SENTENCE_BUILDER_INITIAL_TOPIC_SWEEP = env_flag("SENTENCE_BUILDER_INITIAL_TOPIC_SWEEP", True)
SENTENCE_BUILDER_SURVEY_QUESTION_TYPES = [
    "Description",
    "Habit",
    "Past Experience",
    "Role-play: Ask",
    "Role-play: Resolve",
    "Role-play: Similar Experience",
    "Comparison",
    "Current Issue",
]
SENTENCE_BUILDER_UNEXPECTED_QUESTION_TYPES = [
    "Description",
    "Past Experience",
    "Unexpected Incident",
    "Comparison",
    "Current Issue",
]


def sentence_builder_combo_bonus(streak: int) -> int:
    streak = max(0, int(streak or 0))
    if streak <= 1:
        return 0
    if streak % 20 == 0:
        return 20
    if streak in SENTENCE_BUILDER_COMBO_BONUS:
        return SENTENCE_BUILDER_COMBO_BONUS[streak]
    if streak > 5:
        return 5
    return 0


def sentence_builder_combo_label(streak: int) -> str:
    streak = max(0, int(streak or 0))
    if streak <= 0:
        return ""
    if streak == 1:
        return "Hit!"
    if streak < 5:
        return f"Hit x{streak}"
    if streak == 5:
        return "Good!"
    if streak == 6:
        return "Great!"
    return "Excellent!"


def reset_sentence_builder_combo(state: dict) -> None:
    state["sentence_builder_clean_streak"] = 0


def practice_mode_star_reward(mode: str, quality_score: int) -> int:
    quality = max(1, min(3, int(quality_score or 1)))
    if mode == "guided_practice":
        return GUIDED_PRACTICE_STAR.get(quality, GUIDED_PRACTICE_STAR[1])
    if mode == "practice_conversation":
        return PRACTICE_CONVERSATION_STAR.get(quality, PRACTICE_CONVERSATION_STAR[1])
    if mode == "natural_conversation":
        return NATURAL_CONVERSATION_STAR.get(quality, NATURAL_CONVERSATION_STAR[1])
    if mode == "script_reading":
        return SCRIPT_READING_STAR.get(quality, SCRIPT_READING_STAR[1])
    if mode == "sentence_builder_voice":
        return SENTENCE_BUILDER_CLEAN_STAR.get(quality, SENTENCE_BUILDER_CLEAN_STAR[1])
    return 0


def mock_test_answer_quality(transcript: str) -> int:
    word_count = len(re_split_words(transcript))
    if word_count < 8:
        return 0
    if word_count < 18:
        return 1
    if word_count < 32:
        return 2
    return 3


def question_used_rescue(session: OpicSession, q_num: int) -> bool:
    return any(event.q_num == q_num for event in session.rescue_events)


def mock_test_star_reward(session: OpicSession, transcript: str) -> tuple[int, int, bool]:
    quality = mock_test_answer_quality(transcript)
    if quality <= 0:
        return 0, quality, False
    used_hint = question_used_rescue(session, session.q_num)
    reward = MOCK_TEST_STAR.get(quality, MOCK_TEST_STAR[1])
    if used_hint:
        reward = max(20, reward - 10)
    return reward, quality, used_hint


BUILDER_MOVABLE_WORDS = {
    "actually",
    "really",
    "usually",
    "often",
    "sometimes",
    "just",
    "also",
    "still",
    "maybe",
    "probably",
}


def builder_compact_text(text: str) -> str:
    return "".join(normalize_builder_sentence(text))


def edit_distance_at_most_one(left: str, right: str) -> bool:
    if left == right:
        return True
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        mismatches = sum(1 for a, b in zip(left, right) if a != b)
        return mismatches <= 1
    shorter, longer = (left, right) if len(left) < len(right) else (right, left)
    index_short = 0
    index_long = 0
    skipped = 0
    while index_short < len(shorter) and index_long < len(longer):
        if shorter[index_short] == longer[index_long]:
            index_short += 1
            index_long += 1
            continue
        skipped += 1
        if skipped > 1:
            return False
        index_long += 1
    return True


def movable_word_order_only(selected_tokens: list[str], answer_tokens: list[str]) -> bool:
    if selected_tokens == answer_tokens or sorted(selected_tokens) != sorted(answer_tokens):
        return False
    selected_core = [token for token in selected_tokens if token not in BUILDER_MOVABLE_WORDS]
    answer_core = [token for token in answer_tokens if token not in BUILDER_MOVABLE_WORDS]
    selected_movable = sorted(token for token in selected_tokens if token in BUILDER_MOVABLE_WORDS)
    answer_movable = sorted(token for token in answer_tokens if token in BUILDER_MOVABLE_WORDS)
    return selected_core == answer_core and selected_movable == answer_movable and bool(selected_movable)


def sentence_builder_soft_retry_reason(selected: str, answer: str) -> str:
    selected_tokens = normalize_builder_sentence(selected)
    answer_tokens = normalize_builder_sentence(answer)
    if not selected_tokens or not answer_tokens or selected_tokens == answer_tokens:
        return ""
    if edit_distance_at_most_one(builder_compact_text(selected), builder_compact_text(answer)):
        return "one_character"
    if movable_word_order_only(selected_tokens, answer_tokens):
        return "movable_adverb"
    return ""


def previous_sentence_builder_level_label(level_label: str) -> str:
    try:
        index = SENTENCE_BUILDER_LEVELS.index(level_label)
    except ValueError:
        return ""
    if index <= 0:
        return ""
    return SENTENCE_BUILDER_LEVELS[index - 1]


def sentence_builder_upgrade_prompt(base: dict, target_level_label: str) -> str:
    source_level = str(base.get("level_label") or "").strip()
    korean = str(base.get("question") or "").strip()
    answer = str(base.get("answer") or "").strip()
    topic = str(base.get("topic") or "").strip()
    memory_part = str(base.get("part") or base.get("memory_part") or "WHAT").strip()
    question_type = str(base.get("type") or base.get("question_type") or "Description").strip()
    return f"""Upgrade one completed OPIc Sentence Builder item to the next difficulty.

The learner already solved the source item. Create a new item that keeps the same topic and core meaning direction, but is appropriate for the target level.

Source level: {source_level}
Target level: {target_level_label}
Topic: {topic}
Question type: {question_type}
Memory part: {memory_part}
Source Korean: {korean}
Source English: {answer}

Rules:
- Create answer first as one natural spoken English OPIc sentence.
- Create korean second as a natural Korean translation of that exact answer.
- Do not make korean an interview question or task instruction.
- Keep one Korean sentence and one English sentence.
- Increase difficulty only one step. Do not jump too far.
- Target difficulty:
  IM3 = one sentence, 7-12 English words, simple when/because is allowed.
  IH = one sentence, 10-17 English words, reason or detail is allowed.
  AL = one sentence, 14-24 English words, nuanced but still speakable.
- The upgraded item should feel like a continuation of the source item, not a completely unrelated sentence.

Return ONLY valid JSON:
{{
  "korean": "natural Korean source sentence",
  "answer": "natural English target sentence"
}}
"""


def build_sentence_builder_upgrade_item(base: dict, target_level_label: str) -> dict | None:
    if not base:
        return None
    topic = str(base.get("topic") or "").strip() or (SURVEY_ITEMS[0] if SURVEY_ITEMS else "general")
    part = str(base.get("part") or base.get("memory_part") or "WHAT").strip().upper()
    if part not in FLOW_MEMORY_PARTS:
        part = "WHAT"
    item_type = str(base.get("type") or base.get("question_type") or "Description").strip()
    allowed_types = SENTENCE_BUILDER_UNEXPECTED_QUESTION_TYPES if topic in UNEXPECTED_TOPICS else SENTENCE_BUILDER_SURVEY_QUESTION_TYPES
    if item_type not in allowed_types:
        item_type = "Description"
    source_key = str(base.get("question_key") or base.get("id") or normalize_sentence_builder_answer(str(base.get("answer") or ""))).strip()
    if not source_key:
        return None
    key = sentence_builder_key("upgrade", source_key, target_level_label)
    try:
        response = generate_with_fallback(
            contents=sentence_builder_upgrade_prompt(base, target_level_label),
            config={"temperature": 0.25, "max_output_tokens": 360},
            use_rag=OPIC_SENTENCE_BUILDER_RAG,
        )
        data = parse_json_object(response.text)
        korean = str(data.get("korean") or "").strip()
        answer = str(data.get("answer") or "").strip()
    except Exception as exc:
        print(f"[sentence_builder_upgrade] generation failed key={source_key}: {exc}", flush=True)
        return None
    if not korean or not answer:
        return None
    if not is_sentence_builder_translation_source(korean):
        return None
    if not sentence_builder_fits_level(answer, target_level_label):
        return None
    return {
        "key": key,
        "topic_source": "unexpected" if topic in UNEXPECTED_TOPICS else "survey",
        "topic": topic,
        "level": target_level_label,
        "question_type": item_type,
        "memory_part": part,
        "part": part,
        "type": f"Upgrade · {str(base.get('level_label') or previous_sentence_builder_level_label(target_level_label))}→{target_level_label}",
        "korean": korean,
        "answer": answer,
        "quality": {"source": "previous_level_upgrade"},
    }


def sentence_builder_upgrade_tuples_from_previous_level(
    level_label: str,
    completed: set[str],
    limit: int,
) -> list[tuple[str, str, str, str, str, str]]:
    if limit <= 0:
        return []
    previous_level = previous_sentence_builder_level_label(level_label)
    if not previous_level:
        return []
    completed_rows = load_sentence_builder_completed_items(previous_level, limit=24)
    items: list[dict] = []
    seen_answers: set[str] = set()
    for row in completed_rows:
        item = build_sentence_builder_upgrade_item(row, level_label)
        if not item:
            continue
        normalized = normalize_sentence_builder_answer(item["answer"])
        if item["key"] in completed or normalized in completed or normalized in seen_answers:
            continue
        seen_answers.add(normalized)
        items.append(item)
        if len(items) >= limit:
            break
    if items:
        print(f"[sentence_builder_upgrade] level={level_label} count={len(items)} from={previous_level}", flush=True)
    return sentence_builder_tuples_from_bank(items)


def sentence_builder_clean_level_score(session: OpicSession, level: int) -> int:
    level_feedbacks = [feedback for feedback in session.practice_feedbacks if feedback.level == level]
    score = 0
    for feedback in level_feedbacks:
        if feedback.satisfied and feedback.reason == "correct_word_order":
            score += 1
        else:
            score = 0
    return score


def sentence_builder_should_downgrade(session: OpicSession) -> bool:
    if session.practice_level <= 1:
        return False
    current_level = session.practice_level
    level_feedbacks = [feedback for feedback in session.practice_feedbacks if feedback.level == current_level]
    recent = level_feedbacks[-SENTENCE_BUILDER_DOWNGRADE_WINDOW:]
    if len(recent) < SENTENCE_BUILDER_DOWNGRADE_WEAK_COUNT:
        return False
    weak_reasons = {"answer_viewed", "wrong_word_order", "skipped"}
    weak_count = sum(1 for feedback in recent if feedback.reason in weak_reasons or not feedback.satisfied)
    clean_count = sum(1 for feedback in recent if feedback.satisfied and feedback.reason == "correct_word_order")
    return weak_count >= SENTENCE_BUILDER_DOWNGRADE_WEAK_COUNT and weak_count > clean_count


def downgrade_sentence_builder_level(session: OpicSession) -> str:
    previous_level = session.practice_level
    session.practice_level = max(1, session.practice_level - 1)
    session.level_score = 0
    setattr(session, "sentence_builder_level_up_pending", False)
    print(
        f"[sentence_builder_level] downgrade session={session.id} {sentence_builder_level_label(previous_level)}->{sentence_builder_level_label(session.practice_level)}",
        flush=True,
    )
    result = configure_sentence_builder_session(session, session.practice_level)
    return "level_down" if result == "ready" else result


def sentence_builder_star_reward(level: int, *, help_used: bool, had_wrong_attempt: bool, is_voice_mode: bool = False) -> int:
    level = max(1, min(4, int(level or 1)))
    
    if is_voice_mode:
        if help_used:
            return 10
        if had_wrong_attempt:
            return 15
        return 20

    if help_used:
        return SENTENCE_BUILDER_HELP_STAR.get(level, SENTENCE_BUILDER_HELP_STAR[1])
    if had_wrong_attempt:
        return SENTENCE_BUILDER_RETRY_STAR.get(level, SENTENCE_BUILDER_RETRY_STAR[1])
    return SENTENCE_BUILDER_CLEAN_STAR.get(level, SENTENCE_BUILDER_CLEAN_STAR[1])


def sentence_builder_level_up_star_bonus(previous_level: int) -> int:
    previous_level = max(1, min(4, int(previous_level or 1)))
    return SENTENCE_BUILDER_LEVEL_UP_BONUS.get(previous_level, 0)

def sentence_builder_bank_topics() -> list[str]:
    topics = [topic for topic in SURVEY_ITEMS if topic.strip()]
    return topics or ["daily life"]


def sentence_builder_topic_pool() -> list[dict]:
    survey_targets = [
        {
            "topic_source": "survey",
            "topic": topic,
            "question_type": question_type,
            "memory_part": memory_part,
        }
        for question_type in SENTENCE_BUILDER_SURVEY_QUESTION_TYPES
        for memory_part in FLOW_MEMORY_PARTS
        for topic in SURVEY_ITEMS
        if topic.strip()
    ]
    unexpected_targets = [
        {
            "topic_source": "unexpected",
            "topic": topic,
            "question_type": question_type,
            "memory_part": memory_part,
        }
        for question_type in SENTENCE_BUILDER_UNEXPECTED_QUESTION_TYPES
        for memory_part in FLOW_MEMORY_PARTS
        for topic in UNEXPECTED_TOPICS
        if topic.strip()
    ]

    unexpected_limit = max(1, (len(survey_targets) + 4) // 5)
    if len(unexpected_targets) > unexpected_limit:
        step = len(unexpected_targets) / unexpected_limit
        unexpected_targets = [unexpected_targets[int(index * step)] for index in range(unexpected_limit)]

    mixed = []
    survey_index = 0
    unexpected_index = 0
    # Approximate OPIc distribution: about 2-3 unexpected items per 15 questions.
    while survey_index < len(survey_targets) or unexpected_index < len(unexpected_targets):
        for _ in range(5):
            if survey_index < len(survey_targets):
                mixed.append(survey_targets[survey_index])
                survey_index += 1
        if unexpected_index < len(unexpected_targets):
            mixed.append(unexpected_targets[unexpected_index])
            unexpected_index += 1
    return mixed


def sentence_builder_target_items(level_label: str, topics: list[str]) -> list[dict]:
    targets = []
    for target in sentence_builder_topic_pool():
        topic_source = target["topic_source"]
        topic = target["topic"]
        question_type = target["question_type"]
        memory_part = target["memory_part"]
        targets.append(
            {
                "key": sentence_builder_key(topic_source, topic, level_label, question_type, memory_part),
                "topic_source": topic_source,
                "topic": topic,
                "level": level_label,
                "question_type": question_type,
                "memory_part": memory_part,
                "part": memory_part,
                "type": question_type,
            }
        )
    return targets


def sentence_builder_initial_topic_sweep_targets(level_label: str, bank: list[dict]) -> list[dict]:
    if not SENTENCE_BUILDER_INITIAL_TOPIC_SWEEP:
        return []
    first_question_type = SENTENCE_BUILDER_SURVEY_QUESTION_TYPES[0]
    first_memory_part = FLOW_MEMORY_PARTS[0]
    existing_keys = {str(item.get("key") or "") for item in bank}
    targets = []
    for topic in SURVEY_ITEMS:
        if not topic.strip():
            continue
        target = {
            "key": sentence_builder_key("survey", topic, level_label, first_question_type, first_memory_part),
            "topic_source": "survey",
            "topic": topic,
            "level": level_label,
            "question_type": first_question_type,
            "memory_part": first_memory_part,
            "part": first_memory_part,
            "type": first_question_type,
        }
        if target["key"] not in existing_keys:
            targets.append(target)
    return targets


def sentence_builder_missing_targets(level_label: str, topics: list[str], bank: list[dict]) -> list[dict]:
    existing_keys = {str(item.get("key") or "") for item in bank}
    return [target for target in sentence_builder_target_items(level_label, topics) if target["key"] not in existing_keys]


SENTENCE_BUILDER_TOPIC_KO = {
    "parks": "공원 산책",
    "sports": "스포츠 관람",
    "games": "게임",
    "TV": "TV 시청",
    "reading": "독서",
    "domestic travel": "국내여행",
    "overseas travel": "해외여행",
    "staying at home": "집에서 쉬는 시간",
    "movies": "영화 보기",
    "walking": "걷기",
    "jogging": "조깅",
    "recycling": "재활용",
    "bank": "은행 업무",
    "geography": "지형과 지리",
    "internet and technology": "인터넷과 기술",
    "public transportation": "대중교통",
    "housing": "주거 환경",
    "holidays": "명절과 기념일",
}

SENTENCE_BUILDER_TOPIC_EN_NOUN = {
    "parks": "going to the park",
    "sports": "watching sports",
    "games": "playing games",
    "TV": "watching TV",
    "reading": "reading books",
    "domestic travel": "traveling in Korea",
    "overseas travel": "traveling abroad",
    "staying at home": "relaxing at home",
    "movies": "watching movies",
    "walking": "walking",
    "jogging": "jogging",
    "recycling": "recycling",
    "bank": "banking",
    "geography": "geography",
    "internet and technology": "the internet and technology",
    "public transportation": "public transportation",
    "housing": "housing",
    "holidays": "holidays",
}

SENTENCE_BUILDER_TOPIC_EN_ACTION = {
    "parks": "go to the park",
    "sports": "watch sports",
    "games": "play games",
    "TV": "watch TV",
    "reading": "read books",
    "domestic travel": "travel in Korea",
    "overseas travel": "travel abroad",
    "staying at home": "relax at home",
    "movies": "watch movies",
    "walking": "take a walk",
    "jogging": "go jogging",
    "recycling": "recycle things",
    "bank": "go to the bank",
    "geography": "talk about geography",
    "internet and technology": "use internet technology",
    "public transportation": "use public transportation",
    "housing": "talk about housing",
    "holidays": "celebrate holidays",
}


def sentence_builder_topic_ko(topic: str) -> str:
    return SENTENCE_BUILDER_TOPIC_KO.get(topic, topic)


def sentence_builder_topic_en_noun(topic: str) -> str:
    if topic in SENTENCE_BUILDER_TOPIC_EN_NOUN:
        return SENTENCE_BUILDER_TOPIC_EN_NOUN[topic]
    if "(" in topic and ")" in topic:
        return topic.split("(", 1)[1].split(")", 1)[0].strip() or topic
    return topic


def sentence_builder_topic_en_action(topic: str) -> str:
    return SENTENCE_BUILDER_TOPIC_EN_ACTION.get(topic, f"talk about {sentence_builder_topic_en_noun(topic)}")


def sentence_builder_capitalize(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        return stripped
    return stripped[0].upper() + stripped[1:]


def sentence_builder_answer_word_count(answer: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", answer or ""))


def sentence_builder_sentence_count(answer: str) -> int:
    chunks = [chunk.strip() for chunk in re.split(r"[.!?]+", answer or "") if chunk.strip()]
    return max(1, len(chunks)) if answer.strip() else 0


def sentence_builder_level_limits(level_label: str) -> dict:
    return {
        "IM2": {"max_words": 8, "max_sentences": 1},
        "IM3": {"max_words": 12, "max_sentences": 1},
        "IH": {"max_words": 17, "max_sentences": 1},
        "AL": {"max_words": 24, "max_sentences": 1},
    }.get(level_label, {"max_words": 12, "max_sentences": 1})


def sentence_builder_fits_level(answer: str, level_label: str) -> bool:
    limits = sentence_builder_level_limits(level_label)
    return (
        sentence_builder_answer_word_count(answer) <= limits["max_words"]
        and sentence_builder_sentence_count(answer) <= limits["max_sentences"]
    )


def fallback_sentence_builder_im2_item_for_target(target: dict) -> dict:
    topic = str(target["topic"])
    memory_part = str(target["memory_part"])
    question_type = str(target["question_type"])
    topic_ko = sentence_builder_topic_ko(topic)
    topic_en = sentence_builder_topic_en_noun(topic)
    topic_action = sentence_builder_topic_en_action(topic)

    if "Role-play: Ask" in question_type:
        templates = {
            "WHAT": (f"{topic_ko}에 대해 물어보고 싶어.", "I want to ask about it."),
            "FEELING": ("네 느낌을 물어보고 싶어.", "I want to ask how you feel."),
            "WHY": ("그 이유를 물어보고 싶어.", "I want to ask why."),
            "BODY1": ("언제 하는지 물어보고 싶어.", f"When do you usually {topic_action}?"),
            "BODY2": ("추천도 물어보고 싶어.", "I want to ask for a recommendation."),
        }
    elif "Role-play: Resolve" in question_type:
        templates = {
            "WHAT": (f"{topic_ko}에 문제가 생겼어.", "There is a problem."),
            "FEELING": ("나는 지금 조금 곤란해.", "I am in a difficult situation."),
            "WHY": ("도움이 필요해.", "I need some help."),
            "BODY1": ("먼저 상황을 설명할게.", "First, I will explain the situation."),
            "BODY2": ("다른 방법을 제안해 줘.", "Please suggest another option."),
        }
    elif "Comparison" in question_type:
        templates = {
            "WHAT": (f"예전보다 {topic_ko}을 더 자주 해.", f"I {topic_action} more often now."),
            "FEELING": ("요즘은 더 편하게 느껴져.", "It feels more comfortable now."),
            "WHY": ("내 생활이 조금 달라졌어.", "My lifestyle changed a little."),
            "BODY1": ("예전에는 자주 하지 않았어.", "I did not do it often before."),
            "BODY2": ("지금은 더 자연스러워.", "Now it feels more natural."),
        }
    elif "Past Experience" in question_type:
        templates = {
            "WHAT": (f"{topic_ko}은 좋은 기억이 있어.", f"I remember {topic_en}."),
            "FEELING": ("그때 기분이 좋았어.", "I felt good at that time."),
            "WHY": ("그날은 조금 특별했어.", "That day was a little special."),
            "BODY1": (f"그날은 기억에 남아.", "That day was memorable."),
            "BODY2": ("아직도 그 순간이 기억나.", "I still remember that moment."),
        }
    elif "Unexpected Incident" in question_type:
        templates = {
            "WHAT": ("갑자기 문제가 생겼어.", "Suddenly, there was a problem."),
            "FEELING": ("처음에는 조금 당황했어.", "At first, I felt confused."),
            "WHY": ("해결 방법이 안 떠올랐어.", "I could not find a solution."),
            "BODY1": ("나는 먼저 상황을 확인했어.", "I checked the situation first."),
            "BODY2": ("결국 문제를 해결했어.", "I solved the problem in the end."),
        }
    else:
        templates = {
            "WHAT": (f"나는 보통 {topic_ko}을 해.", f"I usually {topic_action}."),
            "FEELING": (f"{topic_ko}을 하면 편해져.", "It makes me feel relaxed."),
            "WHY": ("스트레스를 풀 수 있어.", "It helps me relieve stress."),
            "BODY1": (f"주말에 {topic_ko}을 했어.", f"I {topic_action} on the weekend."),
            "BODY2": ("그 시간이 정말 좋았어.", "That time was really nice."),
        }

    korean, answer = templates.get(memory_part, templates["WHAT"])
    return {
        **target,
        "part": memory_part,
        "type": question_type,
        "korean": korean,
        "answer": answer,
    }


def fallback_sentence_builder_bank_items(level_label: str, topics: list[str]) -> list[dict]:
    items = []
    for target in sentence_builder_target_items(level_label, topics)[:SENTENCE_BUILDER_BANK_SIZE]:
        items.append(fallback_sentence_builder_item_for_target(level_label, target))
    return items


def fallback_sentence_builder_item_for_target(level_label: str, target: dict) -> dict:
    if level_label == "IM2":
        return fallback_sentence_builder_im2_item_for_target(target)

    topic = str(target["topic"])
    topic_source = str(target.get("topic_source") or "survey")
    memory_part = str(target["memory_part"])
    question_type = str(target["question_type"])
    topic_ko = sentence_builder_topic_ko(topic)
    topic_en = sentence_builder_topic_en_noun(topic)
    topic_action = sentence_builder_topic_en_action(topic)

    if topic_source == "unexpected":
        templates = {
            "WHAT": (
                f"나는 {topic_ko}에 대해 기본적인 상황을 설명할 수 있어.",
                f"I can describe the basic situation about {topic_en}.",
            ),
            "FEELING": (
                f"{topic_ko} 이야기를 들으면 조금 조심스럽게 생각하게 돼.",
                f"When I hear about {topic_en}, I tend to think about it carefully.",
            ),
            "WHY": (
                f"{topic_ko}이 중요한 이유는 많은 사람들의 생활과 연결되어 있기 때문이야.",
                f"{topic_en} is important because it is connected to many people's lives.",
            ),
            "BODY1": (
                f"최근에 {topic_ko}과 관련된 상황을 본 적이 있어.",
                f"Recently, I saw a situation related to {topic_en}.",
            ),
            "BODY2": (
                f"그 일을 보고 나서 {topic_ko}에 대해 조금 더 관심을 갖게 됐어.",
                f"After seeing that, I became more interested in {topic_en}.",
            ),
        }
    elif "Role-play: Ask" in question_type:
        templates = {
            "WHAT": (
                f"{topic_ko}에 대해 몇 가지 질문하고 싶어.",
                f"I would like to ask a few questions about {topic_en}.",
            ),
            "FEELING": (
                f"네가 {topic_ko}을 어떻게 느끼는지 궁금해.",
                f"I am curious about how you feel about {topic_en}.",
            ),
            "WHY": (
                f"왜 {topic_ko}을 좋아하는지 물어보고 싶어.",
                f"Could you tell me why you like {topic_en}?",
            ),
            "BODY1": (
                f"{topic_ko}을 언제 주로 하는지 물어보고 싶어.",
                f"I want to ask when you usually {topic_action}.",
            ),
            "BODY2": (
                f"{topic_ko}을 처음 시작한 계기도 궁금해.",
                f"I am also curious about how you first started {topic_en}.",
            ),
        }
    elif "Comparison" in question_type:
        templates = {
            "WHAT": (
                f"예전과 비교하면 {topic_ko}을 대하는 방식이 달라졌어.",
                f"Compared to the past, the way I approach {topic_en} has changed.",
            ),
            "FEELING": (
                f"요즘은 예전보다 {topic_ko}이 더 편하게 느껴져.",
                f"These days, {topic_en} feels more comfortable than before.",
            ),
            "WHY": (
                f"그 이유는 내 생활 방식이 예전과 달라졌기 때문이야.",
                f"The reason is that my lifestyle has changed compared to the past.",
            ),
            "BODY1": (
                f"예전에는 {topic_ko}을 자주 하지 않았어.",
                f"In the past, I did not {topic_action} very often.",
            ),
            "BODY2": (
                f"하지만 지금은 {topic_ko}이 내 일상에 더 자연스럽게 들어와 있어.",
                f"But now, {topic_en} fits more naturally into my daily life.",
            ),
        }
    elif "Habit" in question_type:
        templates = {
            "WHAT": (
                f"나는 시간이 날 때마다 {topic_ko}을 자주 해.",
                f"I often {topic_action} whenever I have free time.",
            ),
            "FEELING": (
                f"{topic_ko}은 내 하루를 조금 더 편하게 만들어 줘.",
                f"{sentence_builder_capitalize(topic_en)} makes my day a little more comfortable.",
            ),
            "WHY": (
                f"내가 {topic_ko}을 계속하는 이유는 부담 없이 할 수 있기 때문이야.",
                f"I keep enjoying {topic_en} because it is easy to do without pressure.",
            ),
            "BODY1": (
                f"보통 나는 주말이나 여유가 있을 때 {topic_ko}을 해.",
                f"I usually {topic_action} on weekends or when I have some free time.",
            ),
            "BODY2": (
                f"이 습관 덕분에 일상에서 스트레스를 조금 줄일 수 있어.",
                f"This habit helps me reduce stress in my daily life.",
            ),
        }
    elif "Past Experience" in question_type:
        templates = {
            "WHAT": (
                f"예전에 {topic_ko}과 관련해서 기억에 남는 일이 있었어.",
                f"I had a memorable experience related to {topic_en} before.",
            ),
            "FEELING": (
                f"그때는 조금 긴장했지만 결국 좋은 기억으로 남았어.",
                f"At that time, I was a little nervous, but it became a good memory.",
            ),
            "WHY": (
                f"그 경험이 기억나는 이유는 평소와 조금 달랐기 때문이야.",
                f"I remember that experience because it was a little different from usual.",
            ),
            "BODY1": (
                f"그날 나는 평소처럼 {topic_ko}을 하려고 했어.",
                f"That day, I was going to {topic_action} as usual.",
            ),
            "BODY2": (
                f"하지만 예상보다 더 재미있는 일이 생겼어.",
                f"But something more interesting happened than I expected.",
            ),
        }
    elif "Unexpected Incident" in question_type:
        templates = {
            "WHAT": (
                f"{topic_ko}을 하다가 갑자기 예상하지 못한 일이 생겼어.",
                f"While I was doing something related to {topic_en}, something unexpected happened.",
            ),
            "FEELING": (
                f"처음에는 당황했지만 곧 차분해지려고 했어.",
                f"At first, I was embarrassed, but I tried to calm down.",
            ),
            "WHY": (
                f"그 상황이 어려웠던 이유는 바로 해결 방법이 떠오르지 않았기 때문이야.",
                f"The situation was difficult because I could not think of a solution right away.",
            ),
            "BODY1": (
                f"나는 먼저 상황을 확인하고 주변을 살펴봤어.",
                f"I first checked the situation and looked around.",
            ),
            "BODY2": (
                f"결국 작은 해결책을 찾아서 문제를 넘길 수 있었어.",
                f"In the end, I found a small solution and got through the problem.",
            ),
        }
    elif "Role-play: Resolve" in question_type:
        templates = {
            "WHAT": (
                f"{topic_ko}과 관련된 문제가 생겼다고 설명하고 싶어.",
                f"I want to explain that there is a problem related to {topic_en}.",
            ),
            "FEELING": (
                f"지금 조금 곤란해서 도움을 받고 싶어.",
                f"I am in a difficult situation, so I would like to get some help.",
            ),
            "WHY": (
                f"이 문제를 빨리 해결해야 하는 이유는 일정에 영향을 줄 수 있기 때문이야.",
                f"I need to solve this problem quickly because it could affect my schedule.",
            ),
            "BODY1": (
                f"먼저 무슨 일이 있었는지 간단히 설명할게.",
                f"First, I will briefly explain what happened.",
            ),
            "BODY2": (
                f"가능하다면 다른 방법을 제안해 줄 수 있는지 묻고 싶어.",
                f"If possible, I would like to ask if you can suggest another option.",
            ),
        }
    elif "Role-play: Similar Experience" in question_type:
        templates = {
            "WHAT": (
                f"나도 {topic_ko}과 비슷한 경험을 한 적이 있어.",
                f"I have had a similar experience related to {topic_en}.",
            ),
            "FEELING": (
                f"그때 나도 비슷하게 당황했던 기억이 나.",
                f"I remember feeling similarly confused at that time.",
            ),
            "WHY": (
                f"그 경험이 떠오른 이유는 상황이 꽤 비슷했기 때문이야.",
                f"That experience came to mind because the situation was quite similar.",
            ),
            "BODY1": (
                f"처음에는 어떻게 해야 할지 잘 몰랐어.",
                f"At first, I was not sure what to do.",
            ),
            "BODY2": (
                f"결국 주변 사람에게 도움을 받아서 해결했어.",
                f"In the end, I solved it with help from someone around me.",
            ),
        }
    elif "Current Issue" in question_type:
        templates = {
            "WHAT": (
                f"요즘 {topic_ko}과 관련된 이야기를 자주 들을 수 있어.",
                f"These days, people often talk about issues related to {topic_en}.",
            ),
            "FEELING": (
                f"나는 이 변화가 꽤 현실적인 문제라고 느껴.",
                f"I feel this change is a pretty realistic issue.",
            ),
            "WHY": (
                f"그 이유는 많은 사람들의 생활 방식에 영향을 주기 때문이야.",
                f"The reason is that it affects many people's lifestyles.",
            ),
            "BODY1": (
                f"예를 들어 주변에서도 이 문제를 겪는 사람들을 볼 수 있어.",
                f"For example, I can see people around me dealing with this issue.",
            ),
            "BODY2": (
                f"그래서 나는 이 주제에 대해 더 관심을 갖게 됐어.",
                f"So I became more interested in this topic.",
            ),
        }
    else:
        templates = {
            "WHAT": (
                f"나는 보통 {topic_ko}을 내 일상 속에서 즐겨.",
                f"I usually {topic_action} in my daily life.",
            ),
            "FEELING": (
                f"{topic_ko}을 하면 기분이 한결 편해져.",
                f"When I {topic_action}, I feel much more relaxed.",
            ),
            "WHY": (
                f"{topic_ko}을 좋아하는 이유는 스트레스를 풀 수 있기 때문이야.",
                f"The reason I like {topic_en} is that it helps me relieve stress.",
            ),
            "BODY1": (
                f"지난번에 {topic_ko}을 하면서 기억에 남는 순간이 있었어.",
                f"Last time, I had a memorable moment related to {topic_en}.",
            ),
            "BODY2": (
                f"그 이후로 {topic_ko}을 더 자주 하고 싶어졌어.",
                f"After that, I wanted to {topic_action} more often.",
            ),
        }

    korean, answer = templates.get(memory_part, templates["WHAT"])
    if level_label in {"IH", "AL"} and memory_part in {"WHY", "BODY1", "BODY2"}:
        answer = answer.rstrip(".") + ", so it is easy for me to talk about it in detail."
        korean = korean.rstrip(".") + " 그래서 이 주제는 조금 더 자세히 말하기 좋아."
    if level_label == "AL" and memory_part in {"BODY1", "BODY2"}:
        answer = answer.rstrip(".") + " because it connects naturally to my personal experience."
        korean = korean.rstrip(".") + " 개인적인 경험과 자연스럽게 연결되기 때문이야."

    return {
        **target,
        "part": memory_part,
        "type": question_type,
        "korean": korean,
        "answer": answer,
    }


def extract_json_payload(text: str) -> object:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.removeprefix("json").strip()
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def is_sentence_builder_translation_source(korean: str) -> bool:
    sentence = korean.strip()
    if not sentence:
        return False
    if "?" in sentence or "？" in sentence:
        return False
    interrogative_endings = (
        "나요",
        "인가요",
        "은가요",
        "을까요",
        "할까요",
        "습니까",
        "합니까",
        "있습니까",
        "없습니까",
        "니",
        "냐",
        "까",
    )
    stripped = sentence.rstrip(".!。！ ")
    return not any(stripped.endswith(ending) for ending in interrogative_endings)


def is_generic_sentence_builder_fallback(korean: str, answer: str) -> bool:
    normalized_korean = re.sub(r"\s+", "", korean or "")
    normalized_answer = normalize_sentence_builder_answer(answer)
    generic_korean_patterns = {
        "나는이주제에대해간단히말할수있어",
        "나는이주제에대해간단히말할수있어.",
    }
    generic_answer_patterns = {
        "i can talk about this topic in a simple way",
    }
    return normalized_korean in generic_korean_patterns or normalized_answer in generic_answer_patterns


def validate_sentence_builder_bank_items(items: list[dict], level_label: str, topics: list[str]) -> list[dict]:
    allowed_topics = set(SURVEY_ITEMS) | set(UNEXPECTED_TOPICS)
    allowed_sources = {"survey", "unexpected"}
    validated = []
    seen_keys = set()
    seen_intersections = set()
    seen_sources = set()
    seen_answers = set()
    for raw in items:
        topic_source = str(raw.get("topic_source") or "").strip().lower()
        topic = str(raw.get("topic") or "").strip()
        question_type = str(raw.get("question_type") or raw.get("type") or "").strip()
        memory_part = str(raw.get("memory_part") or raw.get("part") or "").strip().upper()
        korean = str(raw.get("korean") or "").strip()
        answer = str(raw.get("answer") or "").strip()
        if not topic_source:
            topic_source = "unexpected" if topic in UNEXPECTED_TOPICS else "survey"
        if topic_source not in allowed_sources:
            topic_source = "survey"
        if not topic or topic not in allowed_topics:
            source_topics = UNEXPECTED_TOPICS if topic_source == "unexpected" else SURVEY_ITEMS
            topic = source_topics[len(validated) % len(source_topics)]
        allowed_question_types = (
            SENTENCE_BUILDER_UNEXPECTED_QUESTION_TYPES
            if topic_source == "unexpected"
            else SENTENCE_BUILDER_SURVEY_QUESTION_TYPES
        )
        if question_type not in allowed_question_types:
            question_type = allowed_question_types[len(validated) % len(allowed_question_types)]
        if memory_part not in FLOW_MEMORY_PARTS:
            memory_part = FLOW_MEMORY_PARTS[len(validated) % len(FLOW_MEMORY_PARTS)]
        if not korean or not answer:
            continue
        if is_generic_sentence_builder_fallback(korean, answer):
            continue
        if not is_sentence_builder_translation_source(korean):
            continue
        if not sentence_builder_fits_level(answer, level_label):
            continue
        normalized_source = re.sub(r"\s+", " ", korean).strip()
        normalized_answer = normalize_sentence_builder_answer(answer)
        if normalized_source in seen_sources or normalized_answer in seen_answers:
            continue
        quality = raw.get("quality") if isinstance(raw.get("quality"), dict) else {}
        intersection = (topic_source, topic, level_label, question_type, memory_part)
        if intersection in seen_intersections:
            continue
        key = sentence_builder_key(topic_source, topic, level_label, question_type, memory_part)
        if key in seen_keys:
            continue
        seen_intersections.add(intersection)
        seen_keys.add(key)
        seen_sources.add(normalized_source)
        seen_answers.add(normalized_answer)
        validated.append(
            {
                "key": key,
                "topic_source": topic_source,
                "topic": topic,
                "level": level_label,
                "question_type": question_type,
                "memory_part": memory_part,
                "part": memory_part,
                "type": question_type,
                "korean": korean,
                "answer": answer,
                "quality": quality,
            }
        )
    return validated


def normalize_sentence_builder_quality(raw: dict) -> dict:
    metric_keys = [
        "natural_korean",
        "natural_english",
        "meaning_match",
        "opic_fit",
        "level_fit",
        "axis_fit",
    ]
    scores = {}
    for key in metric_keys:
        try:
            value = int(raw.get(key, 0))
        except (TypeError, ValueError):
            value = 0
        scores[key] = max(0, min(3, value))
    total_score = sum(scores.values())
    accepted = coerce_bool(raw.get("accepted", total_score >= SENTENCE_BUILDER_QUALITY_ACCEPT_SCORE))
    if total_score < SENTENCE_BUILDER_QUALITY_ACCEPT_SCORE:
        accepted = False
    return {
        **scores,
        "total_score": total_score,
        "accepted": accepted,
        "issue": str(raw.get("issue") or "").strip(),
    }


def review_sentence_builder_bank_items(items: list[dict], level_label: str, topics: list[str]) -> list[dict]:
    if not OPIC_SENTENCE_BUILDER_REVIEW:
        return items

    review_input = [
        {
            "index": index,
            "topic_source": item.get("topic_source", "survey"),
            "topic": item["topic"],
            "level": level_label,
            "question_type": item.get("question_type") or item["type"],
            "memory_part": item.get("memory_part") or item["part"],
            "korean": item["korean"],
            "answer": item["answer"],
        }
        for index, item in enumerate(items)
    ]
    prompt = f"""Review and repair OPIc Sentence Builder items.

You are a strict bilingual item editor. The items will be shown to Korean learners, so both the Korean source sentence and English answer must be natural.

Level: {level_label}
Allowed survey topics: {", ".join(SURVEY_ITEMS)}
Allowed unexpected topics: {", ".join(UNEXPECTED_TOPICS)}

Input items:
{json.dumps(review_input, ensure_ascii=False)}

For EACH item:
- Keep the same index, topic_source, topic, level, question_type, and memory_part.
- If the Korean sentence is natural and the English answer is natural and meaning-matched, keep it.
- If either sentence is awkward, rewrite ONLY korean and answer.
- Reject template-like topic insertion. For example, expressions like "TV를 하다", "음악을 하다", "카페를 하다", "공원을 하다", or English like "do TV" are invalid.
- Reject Korean interview questions. The korean field must not contain a question mark or interrogative endings like "-나요?", "-습니까?", "-니?", "-까?".
- The Korean sentence must sound like a normal Korean speaker wrote it.
- The English answer must sound like a normal spoken OPIc answer, not a literal machine translation.
- The English answer must match the Korean meaning. Do not add new facts that are not implied.
- Keep one Korean sentence and one English sentence per item.
- Keep difficulty appropriate for {level_label}.
- Difficulty limits:
  IM2 = one short sentence, 4-8 English words, no comma, no semicolon, no two-clause answer unless it is very short.
  IM3 = one sentence, 7-12 English words, simple when/because is allowed.
  IH = one sentence, 10-17 English words, reason or detail is allowed.
  AL = one sentence, 14-24 English words, nuanced but still speakable.
- If an item is too long for its level, rewrite it shorter before scoring.
- Score the final repaired item strictly:
  natural_korean 0-3, natural_english 0-3, meaning_match 0-3, opic_fit 0-3, level_fit 0-3, axis_fit 0-3.
- accepted must be true only when total_score is at least {SENTENCE_BUILDER_QUALITY_ACCEPT_SCORE}/18.

Return ONLY a valid JSON array with exactly {len(items)} items:
[
  {{
    "index": 0,
    "accepted": true,
    "issue": "",
    "topic_source": "same topic_source",
    "topic": "same topic",
    "level": "{level_label}",
    "question_type": "same question_type",
    "memory_part": "same memory_part",
    "korean": "natural Korean source sentence to translate",
    "answer": "natural English answer",
    "natural_korean": 3,
    "natural_english": 3,
    "meaning_match": 3,
    "opic_fit": 3,
    "level_fit": 3,
    "axis_fit": 3,
    "total_score": 18
  }}
]
"""
    response = generate_with_fallback(
        contents=prompt,
        config={"temperature": 0.15, "max_output_tokens": 3600},
        use_rag=False,
    )
    parsed = extract_json_payload(response.text)
    if not isinstance(parsed, list):
        raise ValueError("Sentence Builder review did not return a JSON array")

    originals = {index: item for index, item in enumerate(items)}
    reviewed = []
    for raw in parsed:
        try:
            index = int(raw.get("index"))
        except (TypeError, ValueError):
            continue
        original = originals.get(index)
        if not original:
            continue
        quality = normalize_sentence_builder_quality(raw)
        if not quality["accepted"]:
            print(
                f"[sentence_builder_bank] rejected key={original['key']} score={quality['total_score']} issue={quality['issue']}",
                flush=True,
            )
            continue
        reviewed.append(
            {
                "key": original["key"],
                "topic_source": original.get("topic_source", "survey"),
                "topic": original["topic"],
                "level": level_label,
                "question_type": original.get("question_type") or original["type"],
                "memory_part": original.get("memory_part") or original["part"],
                "part": original.get("memory_part") or original["part"],
                "type": original.get("question_type") or original["type"],
                "korean": str(raw.get("korean") or original["korean"]).strip(),
                "answer": str(raw.get("answer") or original["answer"]).strip(),
                "quality": quality,
            }
        )

    validated = validate_sentence_builder_bank_items(reviewed, level_label, topics)
    return validated


def generate_sentence_builder_bank_items(level_label: str, topics: list[str], targets: list[dict] | None = None) -> list[dict]:
    targets = targets or sentence_builder_target_items(level_label, topics)[:SENTENCE_BUILDER_BANK_SIZE]
    target_payload = [
        {
            "topic_source": target["topic_source"],
            "topic": target["topic"],
            "level": level_label,
            "question_type": target["question_type"],
            "memory_part": target["memory_part"],
        }
        for target in targets
    ]
    prompt = f"""Create OPIc Sentence Builder practice items.

Need exactly {len(targets)} JSON array items.

Allowed survey topics: {", ".join(SURVEY_ITEMS)}
Allowed unexpected topics: {", ".join(UNEXPECTED_TOPICS)}
Level: {level_label}
Allowed question types: {", ".join(FLOW_QUESTION_TYPES)}
Allowed memory parts: {", ".join(FLOW_MEMORY_PARTS)}
Required target intersections:
{json.dumps(target_payload, ensure_ascii=False)}

Rules:
- Create exactly one item for each required target intersection.
- Do not add intersections that are not in the required target intersections.
- Do not duplicate the same intersection of topic_source + topic + level + question_type + memory_part.
- Each Korean sentence is the source sentence shown to the learner for translation. It is NOT an interview question.
- The korean field must be a declarative/imperative Korean source sentence, not a question. Do not use question marks or interrogative endings like "-나요?", "-습니까?", "-니?", "-까?".
- Each answer should be one natural English sentence for OPIc speaking.
- Difficulty must match {level_label}:
  IM2 = one short sentence, 4-8 English words, no comma, no semicolon, no long connector chain.
  IM3 = one sentence, 7-12 English words, simple when/because is allowed.
  IH = one sentence, 10-17 English words, reason or detail is allowed.
  AL = one sentence, 14-24 English words, nuanced but still speakable.
- Follow the requested question_type and memory_part for each target.
- If topic_source is unexpected, create an unexpected/돌발-style sentence. Unexpected topics should feel like roughly 2-3 questions out of a 15-question OPIc set, not the majority.
- If question_type is Role-play: Ask, the Korean source sentence may be a sentence the learner should translate into an English question.
- If question_type is Role-play: Resolve, make a sentence useful for explaining a problem or asking for help.
- If question_type is Comparison or Current Issue, make the sentence fit comparison/current-issue speaking.
- Memory part meaning: WHAT=core fact/action, FEELING=emotion/opinion, WHY=reason, BODY1=specific first detail/example, BODY2=additional detail/result.
- Use retrieved OPIc textbook, mock-test, and guide knowledge to prefer realistic OPIc speaking patterns.
- Make the English answers speakable, not written-essay style.
- Return JSON only, no markdown.

Schema:
[
  {{
    "topic_source": "survey|unexpected",
    "topic": "one allowed topic",
    "level": "{level_label}",
    "question_type": "one allowed question type",
    "memory_part": "WHAT|FEELING|WHY|BODY1|BODY2",
    "korean": "Korean source sentence to translate",
    "answer": "English sentence"
  }}
]
"""
    try:
        response = generate_with_fallback(
            contents=prompt,
            config={"temperature": 0.35, "max_output_tokens": 2600},
            use_rag=OPIC_SENTENCE_BUILDER_RAG,
        )
        parsed = extract_json_payload(response.text)
        if isinstance(parsed, list):
            validated = validate_sentence_builder_bank_items(parsed, level_label, topics)
            if len(validated) >= len(targets):
                try:
                    reviewed = review_sentence_builder_bank_items(validated, level_label, topics)
                    print(f"[sentence_builder_bank] reviewed {level_label} items={len(reviewed)}", flush=True)
                    return reviewed
                except Exception as review_exc:
                    print(f"[sentence_builder_bank] review fallback: {review_exc}", flush=True)
                    return validated
    except Exception as exc:
        print(f"[sentence_builder_bank] AI generation fallback: {exc}", flush=True)
    fallback_by_key = {item["key"]: item for item in fallback_sentence_builder_bank_items(level_label, topics)}
    fallback = []
    for target in targets:
        item = fallback_by_key.get(target["key"])
        if item:
            fallback.append(item)
            continue
        fallback.append(
            {
                "key": target["key"],
                "topic_source": target["topic_source"],
                "topic": target["topic"],
                "level": level_label,
                "question_type": target["question_type"],
                "memory_part": target["memory_part"],
                "part": target["memory_part"],
                "type": target["question_type"],
                "korean": "나는 이 주제에 대해 간단히 말할 수 있어.",
                "answer": "I can talk about this topic in a simple way.",
            }
        )
    return fallback


def sentence_builder_curriculum_sort_key(item: dict) -> tuple:
    topic_source = str(item.get("topic_source") or "").strip()
    topic = str(item.get("topic") or "").strip()
    question_type = str(item.get("question_type") or item.get("type") or "").strip()
    memory_part = str(item.get("memory_part") or item.get("part") or "").strip().upper()
    source_rank = 0 if topic_source == "survey" else 1
    question_order = (
        SENTENCE_BUILDER_SURVEY_QUESTION_TYPES
        if source_rank == 0
        else SENTENCE_BUILDER_UNEXPECTED_QUESTION_TYPES
    )
    try:
        question_rank = question_order.index(question_type)
    except ValueError:
        question_rank = len(question_order)
    try:
        part_rank = FLOW_MEMORY_PARTS.index(memory_part)
    except ValueError:
        part_rank = len(FLOW_MEMORY_PARTS)
    topic_order = SURVEY_ITEMS if source_rank == 0 else UNEXPECTED_TOPICS
    try:
        topic_rank = topic_order.index(topic)
    except ValueError:
        topic_rank = len(topic_order)
    return (source_rank, question_rank, part_rank, topic_rank, str(item.get("key") or ""))


def replenish_sentence_builder_bank(level_label: str, batch_size: int | None = None) -> list[dict]:
    topics = sentence_builder_bank_topics()
    stored = validate_sentence_builder_bank_items(
        load_sentence_builder_bank(level_label, SENTENCE_BUILDER_BANK_ID),
        level_label,
        topics,
    )
    initial_sweep_missing = sentence_builder_initial_topic_sweep_targets(level_label, stored)
    if initial_sweep_missing:
        generated = generate_sentence_builder_bank_items(level_label, topics, initial_sweep_missing)
        combined = validate_sentence_builder_bank_items(stored + generated, level_label, topics)
        save_sentence_builder_bank(level_label, combined, SENTENCE_BUILDER_BANK_ID)
        print(
            f"[sentence_builder_bank] initial topic sweep level={level_label} "
            f"added={len(combined) - len(stored)} total={len(combined)}",
            flush=True,
        )
        return sorted(combined, key=sentence_builder_curriculum_sort_key)
    missing = sentence_builder_missing_targets(level_label, topics, stored)
    if not missing:
        return sorted(stored, key=sentence_builder_curriculum_sort_key)
    target_batch = missing[: max(1, batch_size or SENTENCE_BUILDER_BANK_SIZE)]
    generated = generate_sentence_builder_bank_items(level_label, topics, target_batch)
    combined = validate_sentence_builder_bank_items(stored + generated, level_label, topics)
    save_sentence_builder_bank(level_label, combined, SENTENCE_BUILDER_BANK_ID)
    print(
        f"[sentence_builder_bank] replenished level={level_label} added={len(combined) - len(stored)} "
        f"total={len(combined)} remaining={max(0, len(missing) - len(target_batch))}",
        flush=True,
    )
    return sorted(combined, key=sentence_builder_curriculum_sort_key)


def load_or_create_sentence_builder_bank(level_label: str) -> list[dict]:
    topics = sentence_builder_bank_topics()
    stored = validate_sentence_builder_bank_items(
        load_sentence_builder_bank(level_label, SENTENCE_BUILDER_BANK_ID),
        level_label,
        topics,
    )
    if len(stored) >= SENTENCE_BUILDER_BANK_SIZE:
        if sentence_builder_initial_topic_sweep_targets(level_label, stored):
            return replenish_sentence_builder_bank(level_label, SENTENCE_BUILDER_BANK_SIZE)
        return sorted(stored, key=sentence_builder_curriculum_sort_key)
    return replenish_sentence_builder_bank(level_label, SENTENCE_BUILDER_BANK_SIZE)


async def prewarm_sentence_builder_banks():
    if not OPIC_SENTENCE_BUILDER_PREWARM:
        return
    async def prewarm_level(level_label: str):
        try:
            await asyncio.to_thread(replenish_sentence_builder_bank, level_label, SENTENCE_BUILDER_BANK_SIZE)
        except Exception as exc:
            print(f"[sentence_builder_bank] prewarm failed level={level_label}: {exc}", flush=True)
    await asyncio.gather(*(prewarm_level(level_label) for level_label in SENTENCE_BUILDER_LEVELS))


@app.on_event("startup")
async def start_sentence_builder_prewarm():
    if OPIC_SENTENCE_BUILDER_PREWARM:
        asyncio.create_task(prewarm_sentence_builder_banks())


def sentence_builder_tuples_from_bank(items: list[dict]) -> list[tuple[str, str, str, str, str, str]]:
    return [
        (
            str(item["key"]),
            str(item["korean"]),
            str(item["answer"]),
            str(item["topic"]),
            str(item["part"]),
            str(item["type"]),
        )
        for item in items
    ]


def sentence_builder_review_key_set(completed: set[str]) -> set[str]:
    keys = set()
    for row in load_sentence_builder_review_items(500):
        key = str(row.get("question_key") or "").strip()
        answer = str(row.get("answer") or "").strip()
        normalized = normalize_sentence_builder_answer(answer)
        if key and key not in completed and normalized not in completed:
            keys.add(key)
    return keys


def remaining_sentence_builder_items(
    level_label: str,
    completed: set[str],
    limit: int | None = None,
    defer_keys: set[str] | None = None,
) -> list[tuple[str, str, str, str, str, str]]:
    topics = sentence_builder_bank_topics()
    bank = load_or_create_sentence_builder_bank(level_label)
    defer_keys = defer_keys or set()
    remaining = []
    deferred = []
    for item in bank:
        key = str(item.get("key") or "")
        answer = str(item.get("answer") or "")
        if key in completed:
            continue
        if normalize_sentence_builder_answer(answer) in completed:
            continue
        if key in defer_keys:
            deferred.append(item)
        else:
            remaining.append(item)
    if len(remaining) < (limit or 1) and sentence_builder_missing_targets(level_label, topics, bank):
        bank = replenish_sentence_builder_bank(
            level_label,
            max(SENTENCE_BUILDER_BANK_SIZE, (limit or SENTENCE_BUILDER_BANK_SIZE) - len(remaining)),
        )
        bank_by_key = {str(item.get("key") or ""): item for item in bank}
        remaining = []
        deferred = []
        for item in bank:
            key = str(item.get("key") or "")
            answer = str(item.get("answer") or "")
            if key in completed:
                continue
            if normalize_sentence_builder_answer(answer) in completed:
                continue
            if key in defer_keys:
                deferred.append(item)
            else:
                remaining.append(item)
    remaining.extend(deferred)
    if limit:
        remaining = remaining[:limit]
    return sentence_builder_tuples_from_bank(remaining)


def sentence_builder_review_tuples(completed: set[str], exclude_keys: set[str], limit: int) -> list[tuple[str, str, str, str, str, str]]:
    review_rows = load_sentence_builder_review_items(max(20, limit * 4))
    review_items = []
    seen_keys = set()
    for row in review_rows:
        key = str(row.get("question_key") or "").strip()
        question = str(row.get("question") or "").strip()
        answer = str(row.get("answer") or "").strip()
        if not key or not question or not answer:
            continue
        normalized = normalize_sentence_builder_answer(answer)
        if key in completed or normalized in completed or key in exclude_keys or key in seen_keys:
            continue
        seen_keys.add(key)
        level_label = str(row.get("level_label") or "").strip()
        reason = str(row.get("reason") or "review").strip()
        topic = str(row.get("topic") or "").strip()
        review_type = f"Review · {level_label or 'mixed'} · {reason}"
        review_items.append((key, question, answer, topic, "REVIEW", review_type))
        if len(review_items) >= limit:
            break
    return review_items


def interleave_sentence_builder_reviews(
    normal_items: list[tuple[str, str, str, str, str, str]],
    review_items: list[tuple[str, str, str, str, str, str]],
) -> list[tuple[str, str, str, str, str, str]]:
    if not review_items:
        return normal_items
    mixed = []
    review_index = 0
    for index, item in enumerate(normal_items, start=1):
        mixed.append(item)
        if index % SENTENCE_BUILDER_REVIEW_INTERVAL == 0 and review_index < len(review_items):
            mixed.append(review_items[review_index])
            review_index += 1
    if not normal_items:
        mixed.extend(review_items)
    return mixed


def configure_sentence_builder_voice_session(session: OpicSession, level: int) -> str:
    level_label = sentence_builder_level_label(level)
    completed_rows = load_sentence_builder_completed_items(level_label, limit=30)
    if not completed_rows:
        return "all_complete"
    
    items = list(completed_rows)
    random.shuffle(items)
    items = items[:SENTENCE_BUILDER_SESSION_NORMAL_COUNT]
    
    tuples = []
    for row in items:
        key = str(row.get("question_key") or row.get("id") or row.get("key") or "")
        kor = str(row.get("korean") or row.get("question") or "")
        ans = str(row.get("answer") or "")
        topic = str(row.get("topic") or "")
        part = str(row.get("part") or row.get("memory_part") or "VOICE")
        q_type = str(row.get("type") or row.get("question_type") or "Voice Challenge")
        if kor and ans:
            tuples.append((key, kor, ans, topic, part, q_type))
    
    if not tuples:
        return "all_complete"
        
    set_sentence_builder_items(session, tuples)
    session.q_num = 1
    setattr(session, "sentence_builder_all_complete", False)
    return "ready"


def evaluate_sentence_builder_voice(session: OpicSession, transcript: str) -> dict:
    answer = sentence_builder_answer(session)
    norm_trans = normalize_builder_sentence(transcript)
    norm_ans = normalize_builder_sentence(answer)
    
    if not norm_trans:
        return {"satisfied": False, "reason": "empty_transcript", "feedback": "음성이 인식되지 않았어요. 마이크를 누르고 다시 말해보세요.", "improvement": answer, "quality_score": 0}

    if norm_trans == norm_ans or edit_distance_at_most_one(builder_compact_text(transcript), builder_compact_text(answer)) or movable_word_order_only(norm_trans, norm_ans):
        return {"satisfied": True, "reason": "correct", "feedback": "완벽해요! 문장을 정확하게 말했어요.", "improvement": answer, "quality_score": 3}
    
    matched_words = sum(1 for w in norm_trans if w in norm_ans)
    coverage = matched_words / max(1, len(norm_ans))
    if coverage >= 0.7:
        return {"satisfied": True, "reason": "mostly_correct", "feedback": "거의 맞았어요! 조금 더 정확하게 말해볼까요?", "improvement": answer, "quality_score": 2}

    return {"satisfied": False, "reason": "incorrect", "feedback": "아직 조금 어색해요. 힌트를 확인하고 다시 도전해보세요.", "improvement": answer, "quality_score": 0}


def sentence_builder_voice_level_choice_event(session: OpicSession) -> dict:
    return {
        "type": "sentence_builder_voice_level_choice",
        "current_level": session.practice_level,
        "current_level_label": sentence_builder_level_label(session.practice_level),
        "message": "음성 복습을 모두 완료했어요! 다른 복습 문제를 풀까요, 아니면 다음 레벨로 넘어갈까요?",
        "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "all_complete"),
    }


def configure_sentence_builder_session(
    session: OpicSession,
    requested_level: int | None = None,
    allow_level_search: bool = True,
) -> str:
    start_level = min(4, max(1, requested_level or session.practice_level))
    previous_level = session.practice_level
    previous_level_score = max(session.level_score, sentence_builder_clean_level_score(session, previous_level))
    level_range = range(start_level, 5) if allow_level_search else range(start_level, start_level + 1)
    for level in level_range:
        level_label = sentence_builder_level_label(level)
        completed = load_sentence_builder_completed_answers(level_label)
        completed_all_levels = load_sentence_builder_completed_answers()
        review_keys = sentence_builder_review_key_set(completed_all_levels)
        upgrade_items = sentence_builder_upgrade_tuples_from_previous_level(
            level_label,
            completed,
            min(SENTENCE_BUILDER_UPGRADE_FROM_PREVIOUS_COUNT, SENTENCE_BUILDER_SESSION_NORMAL_COUNT),
        )
        upgrade_keys = {item[0] for item in upgrade_items}
        normal_limit = max(0, SENTENCE_BUILDER_SESSION_NORMAL_COUNT - len(upgrade_items))
        normal_items = (
            remaining_sentence_builder_items(
                level_label,
                completed,
                limit=normal_limit,
                defer_keys=review_keys | upgrade_keys,
            )
            if normal_limit
            else []
        )
        normal_items = upgrade_items + normal_items
        if normal_items:
            normal_keys = {item[0] for item in normal_items}
            review_limit = max(1, len(normal_items) // SENTENCE_BUILDER_REVIEW_INTERVAL)
            review_items = sentence_builder_review_tuples(completed_all_levels, normal_keys, review_limit)
            session_items = interleave_sentence_builder_reviews(normal_items, review_items)
            session.practice_level = level
            session.level_score = previous_level_score if level == previous_level else 0
            set_sentence_builder_items(session, session_items)
            session.q_num = 1
            setattr(session, "sentence_builder_all_complete", False)
            return "ready"
    completed_all_levels = load_sentence_builder_completed_answers()
    review_items = sentence_builder_review_tuples(completed_all_levels, set(), SENTENCE_BUILDER_REVIEW_INTERVAL)
    if review_items:
        session.level_score = previous_level_score
        set_sentence_builder_items(session, review_items)
        session.q_num = 1
        setattr(session, "sentence_builder_all_complete", False)
        return "ready"
    session.questions = []
    session.sentence_builder_keys = []
    session.sentence_builder_topics = []
    session.sentence_builder_parts = []
    session.sentence_builder_types = []
    session.sentence_builder_answers = []
    session.q_num = 1
    setattr(session, "sentence_builder_all_complete", True)
    return "all_complete"


def resolve_sentence_builder_level_choice(session: OpicSession, choice: str) -> str:
    if session.mode == "opic_sentence_builder":
        if session.q_num > 14:
            setattr(session, "sentence_builder_all_complete", True)
            return "all_complete"
        return "ready"
        
    if session.mode != "sentence_builder" or session.is_finished:
        return "finished"
    if not bool(getattr(session, "sentence_builder_level_up_pending", False)):
        return advance_sentence_builder_question(session)
    choice = str(choice or "").strip().lower()
    setattr(session, "sentence_builder_level_up_pending", False)
    session.level_score = 0
    if choice in ("voice", "voice_challenge"):
        session.mode = "sentence_builder_voice"
        result = configure_sentence_builder_voice_session(session, session.practice_level)
        return "voice_start" if result == "ready" else "all_complete"
    if choice == "next" and session.practice_level < len(SENTENCE_BUILDER_LEVELS):
        session.practice_level += 1
        result = configure_sentence_builder_session(session, session.practice_level)
        return "level_up" if result == "ready" else "all_complete"
    result = configure_sentence_builder_session(
        session,
        session.practice_level,
        allow_level_search=False,
    )
    return "level_stay" if result == "ready" else result


def sentence_builder_level_choice_event(session: OpicSession) -> dict:
    current_level = session.practice_level
    next_level = min(len(SENTENCE_BUILDER_LEVELS), current_level + 1)
    return {
        "type": "sentence_builder_level_choice",
        "current_level": current_level,
        "current_level_label": sentence_builder_level_label(current_level),
        "next_level": next_level,
        "next_level_label": sentence_builder_level_label(next_level),
        "message": "레벨업 조건을 달성했어요. 같은 난이도에서 다른 문제를 더 풀까요, 아니면 방금 배운 문장들을 음성으로 도전해볼까요?",
        "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "level_up"),
    }


def sentence_builder_all_complete_event(session: OpicSession) -> dict:
    return {
        "type": "sentence_builder_all_complete",
        "title": "축하합니다!",
        "message": "모든 Sentence Builder 문제를 해결했어요. 틀렸거나 건너뛴 문제는 다시 복습 목록에 남겨둘게요.",
        "level_label": sentence_builder_level_label(session.practice_level),
        "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "all_complete"),
    }


class CloudStreamingTranscriber:
    def __init__(self, loop: asyncio.AbstractEventLoop, event_sink, session_id: str, q_num: int):
        self.loop = loop
        self.event_sink = event_sink
        self.session_id = session_id
        self.q_num = q_num
        self.chunks: queue.Queue[bytes | None] = queue.Queue(maxsize=300)
        self.thread: threading.Thread | None = None
        self.closed = False
        self.last_sent = ""

    def start(self):
        if self.thread is not None:
            return
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def write(self, chunk: bytes):
        if self.closed or not chunk:
            return
        try:
            self.chunks.put_nowait(chunk)
        except queue.Full:
            pass

    def stop(self):
        self.closed = True
        try:
            self.chunks.put_nowait(None)
        except queue.Full:
            pass
        if self.thread:
            self.thread.join(timeout=2.0)

    def _requests(self):
        while True:
            chunk = self.chunks.get()
            if chunk is None:
                return
            yield self._speech.StreamingRecognizeRequest(audio_content=chunk)

    def _run(self):
        try:
            from google.cloud import speech
        except Exception as exc:
            print(f"[stream_stt] unavailable: {exc}", flush=True)
            return
        self._speech = speech
        try:
            client = speech.SpeechClient()
            config = speech.RecognitionConfig(
                encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
                sample_rate_hertz=16000,
                language_code=os.environ.get("GOOGLE_STT_LANGUAGE_CODE", "en-US"),
                enable_automatic_punctuation=True,
                model=os.environ.get("GOOGLE_STT_STREAMING_MODEL", "latest_long"),
            )
            streaming_config = speech.StreamingRecognitionConfig(
                config=config,
                interim_results=True,
                single_utterance=False,
            )
            responses = client.streaming_recognize(streaming_config, self._requests())
            for response in responses:
                if self.closed:
                    break
                for result in response.results:
                    if not result.alternatives:
                        continue
                    text = result.alternatives[0].transcript.strip()
                    if not text or text == self.last_sent:
                        continue
                    self.last_sent = text
                    asyncio.run_coroutine_threadsafe(
                        self.event_sink(
                            {
                                "type": "input_transcript",
                                "text": text,
                                "stt_source": "cloud_stream",
                                "is_final": bool(result.is_final),
                            }
                        ),
                        self.loop,
                    )
                    print(
                        f"[stream_stt] session={self.session_id} q={self.q_num} "
                        f"final={bool(result.is_final)} text={text}",
                        flush=True,
                    )
        except Exception as exc:
            print(f"[stream_stt] failed: {exc}", flush=True)


async def stop_streaming_stt(state: dict):
    transcriber = state.get("streaming_stt")
    state["streaming_stt"] = None
    if transcriber:
        await asyncio.to_thread(transcriber.stop)


def get_or_restore_session(session_id: str) -> OpicSession | None:
    selected_avatar_id = normalize_owned_avatar_id(load_selected_avatar())
    session = SESSIONS.get(session_id)
    if session:
        session.avatar_id = selected_avatar_id
        return session
    restored = load_live_session(session_id)
    if not restored:
        return None
    restored.avatar_id = selected_avatar_id
    SESSIONS[restored.id] = restored
    return restored


@app.get("/coach/profile")
async def coach_profile(limit: int = 30):
    return {
        "profile": load_user_learning_profile(),
        "recent_events": load_recent_learning_events(limit),
    }


@app.get("/coach/home")
async def coach_home(limit: int = 20):
    profile = load_user_learning_profile()
    recent_events = load_recent_learning_events(limit)
    return build_coach_home(profile, recent_events)


@app.post("/coach/next-plan")
async def coach_next_plan(payload: dict | None = None):
    profile = load_user_learning_profile()
    recent_events = load_recent_learning_events(int((payload or {}).get("limit", 20) or 20))
    goal = str((payload or {}).get("goal", "")).strip()
    return build_next_plan(profile, recent_events, goal=goal)


@app.get("/coach/rag-search")
async def coach_rag_search(
    query: str = "",
    role: str = "",
    topic: str = "",
    question_type: str = "",
    level_hint: str = "",
    limit: int = 5,
):
    return {
        "items": search_structured_rag(
            query,
            role=role,
            topic=topic,
            question_type=question_type,
            level_hint=level_hint,
            limit=limit,
        )
    }


def apply_coach_step_to_session(session: OpicSession, step: dict) -> None:
    topic = str((step or {}).get("topic") or "").strip()
    if topic:
        remaining = [item for item in session.selected_survey if item != topic]
        session.selected_survey = [topic] + remaining

    if session.mode == "guided_practice":
        session.questions = guided_questions(session)
    elif session.mode == "practice_conversation":
        session.questions = practice_questions(session)
    elif session.mode == "natural_conversation":
        session.questions = natural_questions(session)


@app.post("/coach/start")
async def coach_start(payload: dict | None = None):
    payload = payload or {}
    profile = load_user_learning_profile()
    recent_events = load_recent_learning_events(int(payload.get("limit", 20) or 20))
    plan = build_next_plan(profile, recent_events, goal=str(payload.get("goal", "") or ""))
    steps = plan.get("recommended_steps") or []
    requested_mode = str(payload.get("mode", "") or "").strip()
    step = next((item for item in steps if requested_mode and item.get("mode") == requested_mode), None)
    if step is None:
        if requested_mode:
            step = {"mode": requested_mode, "level": "IM2"}
        else:
            step = steps[0] if steps else {"mode": "sentence_builder", "level": "IM2"}

    mode = str(step.get("mode") or "sentence_builder")
    level_label = str(step.get("level") or profile.get("estimated_level") or "IM2")
    level_map = {"IM2": 1, "IM3": 2, "IH": 3, "AL": 4}
    requested_level = int(payload.get("practice_level") or level_map.get(level_label, 1))
    max_level = 4 if mode.startswith("sentence_builder") else 3
    requested_level = min(max_level, max(1, requested_level))

    requested_avatar = str(payload.get("avatar_id") or load_selected_avatar() or DEFAULT_AVATAR_ID)
    session = create_session(mode=mode, practice_level=requested_level)
    session.avatar_id = normalize_owned_avatar_id(requested_avatar)
    apply_coach_step_to_session(session, step)
    
    if session.mode.startswith("sentence_builder"):
        configure_sentence_builder_session(session, requested_level)
    if session.mode == "script_reading":
        session.script_reading_script = latest_script_reading_text()
    if session.mode == "mock_test" or session.mode == "opic_sentence_builder":
        prewarmed_data = consume_prewarmed_session(session.mode, requested_level)
        if prewarmed_data:
            session.questions, session.opic_sb_data = prewarmed_data
        else:
            try:
                session.questions = generate_rich_mock_questions(session)
            except Exception as exc:
                print(f"[coach_start question generation fallback] {exc}", flush=True)
                from .opic_session import fallback_questions
                session.questions = fallback_questions(session)
            
    # [수정 후]
    if session.mode == "opic_sentence_builder":
        session.q_num = 1
        setattr(session, "opic_sb_current_sentence_index", 0) # 🔥 이 줄을 반드시 추가하세요!
        
    SESSIONS[session.id] = session
    save_live_session(session)
    return {
        "coach_step": step,
        "coach_plan": plan,
        **session_payload(session),
    }


class LevelChangeRequest(BaseModel):
    level: str


@app.post("/coach/level")
async def change_user_level(req: LevelChangeRequest):
    level = req.level.upper()
    if level not in ["IM2", "IM3", "IH", "AL"]:
        raise HTTPException(status_code=400, detail="Invalid level. Must be one of IM2, IM3, IH, AL.")
    success = update_user_level(level)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to update level in database.")
    return {"status": "success", "new_level": level, "message": f"난이도가 {level}로 변경되었습니다."}


@app.get("/", response_class=HTMLResponse)
async def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.post("/sessions")
async def create_opic_session(payload: dict | None = None):
    mode = str((payload or {}).get("mode", "mock_test"))
    practice_level = int(parse_float((payload or {}).get("practice_level"), 1))
    requested_avatar_id = str(load_selected_avatar() or (payload or {}).get("avatar_id") or DEFAULT_AVATAR_ID)
    avatar_id = normalize_owned_avatar_id(requested_avatar_id)
    max_level = 4 if mode.startswith("sentence_builder") else 3
    requested_level = min(max_level, max(1, practice_level))
    session = create_session(
        mode=mode,
        practice_level=requested_level,
    )
    session.avatar_id = avatar_id
    save_selected_avatar(avatar_id)
    for s in SESSIONS.values():
        s.avatar_id = avatar_id
        save_live_session(s)
    if session.mode.startswith("sentence_builder"):
        configure_sentence_builder_session(session, requested_level)
    if session.mode == "script_reading":
        session.script_reading_script = latest_script_reading_text()
    if session.mode in ("mock_test", "opic_sentence_builder"):
        prewarmed_data = consume_prewarmed_session(session.mode, requested_level)
        if prewarmed_data:
            session.questions, session.opic_sb_data = prewarmed_data
        else:
            try:
                session.questions = generate_rich_mock_questions(session)
            except Exception as exc:
                print(f"[live question generation fallback] {exc}")
                from .opic_session import fallback_questions
                session.questions = fallback_questions(session)
    
    # [수정 후]
    if session.mode == "opic_sentence_builder":
        session.q_num = 1
        setattr(session, "opic_sb_current_sentence_index", 0) # 🔥 이 줄을 반드시 추가하세요!

    SESSIONS[session.id] = session
    save_live_session(session)
    
    return session_payload(session)


@app.get("/sessions/{session_id}")
async def get_session(session_id: str):
    session = get_or_restore_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Unknown session_id")
    return session_payload(session)


@app.post("/sessions/{session_id}/report")
async def create_live_report(session_id: str):
    session = get_or_restore_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Unknown session_id")
    report = build_ai_report(session)
    save_live_report(session, report)
    return report


@app.get("/reports/latest")
async def latest_report():
    data = load_latest_live_report()
    if data is None and SESSIONS:
        session = list(SESSIONS.values())[-1]
        data = {
            "session_id": session.id,
            "selected_survey": session.selected_survey,
            "practice_level": session.practice_level,
            "records": [record.__dict__ for record in session.records],
            "rescue_events": [event.__dict__ for event in session.rescue_events],
            "silence_events": [event.__dict__ for event in session.silence_events],
            "filler_events": [event.__dict__ for event in session.filler_events],
            "practice_feedbacks": [event.__dict__ for event in session.practice_feedbacks],
        }
    return {"summary_text": report_summary_text(data), "report": data or {}}


@app.get("/reports/questions")
async def question_report():
    items = load_agent_interactions(30)
    return {"summary_text": question_report_summary_text(items), "items": items}


@app.get("/reports/daily")
async def daily_report():
    live_reports = load_weekly_live_reports(7)
    completed_items = load_weekly_sentence_builder_completed(7)
    review_items = load_weekly_sentence_builder_review(7)
    return build_daily_report(live_reports, completed_items, review_items)


@app.get("/reports/weekly")
async def weekly_report():
    live_reports = load_weekly_live_reports(14)
    completed_items = load_weekly_sentence_builder_completed(14)
    review_items = load_weekly_sentence_builder_review(14)
    profile = load_user_learning_profile()
    recent_events = load_recent_learning_events(50)
    report = build_weekly_report(
        live_reports,
        completed_items,
        review_items,
        7,
        profile=profile,
        recent_events=recent_events,
    )
    report = attach_weekly_comparison(report, live_reports, completed_items, review_items, 7)
    report["next_route"] = build_next_plan(profile, recent_events).get("weekly_route", [])
    return report


@app.get("/avatar/status")
async def avatar_status(avatar_id: str | None = None):
    selected_avatar_id = normalize_owned_avatar_id(avatar_id or load_selected_avatar())
    avatar = avatar_payload(selected_avatar_id)
    reports = load_today_live_reports()
    status = build_daily_avatar_status(reports, avatar)
    status["line"] = generate_avatar_line(status, selected_avatar_id)
    status["persona"] = avatar_persona(selected_avatar_id)
    status["available_avatars"] = owned_avatar_ids()
    status["voice_url"] = avatar_voice_url(selected_avatar_id, "encourage")
    status["star"] = int(load_star_wallet().get("star") or 0)
    return status


@app.get("/wallet")
async def wallet_status():
    return load_star_wallet()


@app.get("/shop/avatar")
async def avatar_shop():
    return shop_catalog()


@app.post("/shop/avatar/purchase")
async def avatar_shop_purchase(payload: dict):
    item_id = str((payload or {}).get("item_id") or "").strip()
    if not item_id:
        raise HTTPException(status_code=400, detail="item_id is required.")
    return purchase_shop_item(item_id)


@app.post("/shop/avatar/select")
async def avatar_shop_select(payload: dict):
    avatar_id = normalize_avatar_id(str((payload or {}).get("avatar_id") or "").strip())
    if avatar_id not in owned_avatar_ids():
        raise HTTPException(status_code=400, detail="보유한 아바타만 선택할 수 있어요.")
    save_selected_avatar(avatar_id)
    for session in SESSIONS.values():
        session.avatar_id = avatar_id
        save_live_session(session)
    status = await avatar_status(avatar_id)
    status["shop"] = shop_catalog()
    return status


@app.post("/sessions/{session_id}/submit-text")
async def submit_text_answer_http(session_id: str, payload: dict | None = None):
    session = get_or_restore_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Unknown session_id")
    if session.mode not in PRACTICE_MODES:
        raise HTTPException(status_code=400, detail="Text submit is only available in practice modes.")

    transcript = str((payload or {}).get("text", "")).strip()
    print(f"[submit_text_http] session={session.id} mode={session.mode} q={session.q_num} text={transcript[:100]}", flush=True)
    part = session.current_practice_part
    if not transcript:
        return {
            "type": "practice_feedback",
            "practice_part": part,
            "satisfied": False,
            "reason": "empty_transcript",
            "question": "I couldn't catch your answer. Try one short sentence first.",
            "feedback": "답변 텍스트가 비어 있어서 평가할 수 없어요.",
            "improvement": "starter 문장 하나를 고른 뒤 Submit을 눌러줘.",
            "can_advance": False,
            "topic_complete": False,
            "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "empty_answer"),
        }

    question_type, topic, _ = get_question_info(session)
    if session.mode == "script_reading":
        result = evaluate_script_reading(session.script_reading_script, transcript)
    else:
        result = await asyncio.to_thread(
            evaluate_practice_part_with_ai,
            part,
            topic,
            session.current_question,
            transcript,
            session.practice_level,
            session.mode,
        )
    print(
        f"[practice_http] session={session.id} part={part} satisfied={result['satisfied']} "
        f"reason={result['reason']} source={result.get('source', 'unknown')}",
        flush=True,
    )

    quality_score = int(result.get("quality_score", 0) or 0) if result["satisfied"] else 0
    if result["satisfied"] and quality_score == 0:
        quality_score = score_practice_answer(part, transcript, session.practice_level)
    fallback_feedback, fallback_improvement = build_short_practice_feedback(part, result["reason"], transcript, result["satisfied"])
    feedback_text = result.get("feedback") or fallback_feedback
    improvement_text = result.get("improvement") or fallback_improvement
    star_delta = 0
    star_balance = int(load_star_wallet().get("star") or 0)

    session.practice_feedbacks.append(
        PracticeFeedbackRecord(
            q_num=session.q_num,
            topic=topic,
            practice_part=part,
            answer=transcript,
            satisfied=bool(result["satisfied"]),
            reason=result["reason"],
            feedback=feedback_text,
            improvement=improvement_text,
            level=session.practice_level,
            quality_score=quality_score,
        )
    )
    save_learning_event(
        "practice_satisfied" if result["satisfied"] else "practice_unsatisfied",
        mode=session.mode,
        session_id=session.id,
        metadata={
            "mode": session.mode,
            "q_num": session.q_num,
            "topic": topic,
            "practice_part": part,
            "memory_part": part,
            "question": session.current_question,
            "answer": transcript,
            "satisfied": bool(result["satisfied"]),
            "reason": result["reason"],
            "feedback": feedback_text,
            "improvement": improvement_text,
            "quality_score": quality_score,
            "level": session.practice_level,
            "level_label": f"Level {session.practice_level}",
            "question_type": {
                "guided_practice": "Guided",
                "practice_conversation": "Practice",
                "natural_conversation": "Natural",
                "script_reading": "Script Reading",
            }.get(session.mode, "Practice"),
            "target_script": session.script_reading_script if session.mode == "script_reading" else "",
            "missing_words": result.get("missing_words", []),
            "pronunciation_focus": result.get("pronunciation_focus", []),
        },
    )

    if result["satisfied"]:
        previous_level = session.practice_level
        leveled_up = apply_level_progress(session, quality_score)
        star_delta = practice_mode_star_reward(session.mode, quality_score)
        if star_delta:
            wallet = add_star_points(
                star_delta,
                reason=f"{session.mode}_satisfied",
                source=session.mode,
                session_id=session.id,
                metadata={
                    "q_num": session.q_num,
                    "topic": topic,
                    "practice_part": part,
                    "quality_score": quality_score,
                    "level": previous_level,
                    "level_after": session.practice_level,
                    "answer": transcript,
                },
            )
            star_balance = int(wallet.get("star") or 0)
        is_last_part = session.q_num >= len(session.questions)
        full_script = (
            session.script_reading_script
            if session.mode == "script_reading"
            else build_topic_script(session, extra_answer=transcript) if is_last_part else ""
        )
        save_current_answer(session, transcript)
        setattr(session, "_http_pending_practice_advance", True)
        setattr(session, "_http_pending_topic_complete", is_last_part)
        save_live_session(session)
        return {
            "type": "practice_feedback",
            "practice_part": part,
            "satisfied": True,
            "reason": "satisfied",
            "question": "Good. Review this, then tap Confirm.",
            "feedback": feedback_text,
            "improvement": improvement_text,
            "can_advance": True,
            "topic_complete": is_last_part,
            "full_script": full_script,
            "level": session.practice_level,
            "quality_score": quality_score,
            "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "correct"),
            "star_delta": star_delta,
            "star_balance": star_balance,
            "leveled_up": leveled_up,
            "previous_level": previous_level,
        }

    reset_correct_voice_streak({})
    followup = result.get("followup_question") or build_practice_followup(part, topic, result["reason"])
    save_live_session(session)
    return {
        "type": "practice_feedback",
        "practice_part": part,
        "satisfied": False,
        "reason": result["reason"],
        "question": followup,
        "feedback": feedback_text,
        "improvement": improvement_text,
        "can_advance": False,
        "topic_complete": False,
        "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "wrong"),
    }


@app.post("/sessions/{session_id}/confirm-practice")
async def confirm_practice_http(session_id: str):
    session = get_or_restore_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Unknown session_id")
    if session.mode not in PRACTICE_MODES:
        raise HTTPException(status_code=400, detail="Confirm is only available in practice modes.")
    if not bool(getattr(session, "_http_pending_practice_advance", False)):
        return {
            "type": "practice_feedback",
            "practice_part": session.current_practice_part,
            "satisfied": False,
            "reason": "nothing_to_confirm",
            "question": "There is no feedback waiting. Answer the current question first.",
            "feedback": "확정할 평가가 없어요.",
            "improvement": "먼저 Submit으로 답변을 평가해줘.",
            "can_advance": False,
            "topic_complete": False,
        }
    if bool(getattr(session, "_http_pending_topic_complete", False)):
        setattr(session, "_http_pending_practice_advance", False)
        setattr(session, "_http_pending_topic_complete", False)
        session.q_num = len(session.questions) + 1
        report = build_ai_report(session)
        if session.mode != "script_reading":
            report = attach_script_reading_report(session, report)
        save_live_report(session, report)
        save_live_session(session)
        return {
            "type": "finished",
            "records": [record.__dict__ for record in session.records],
            "report": report,
        }

    session.q_num += 1
    setattr(session, "_http_pending_practice_advance", False)
    setattr(session, "_http_pending_topic_complete", False)
    save_live_session(session)
    print(f"[confirm_http] session={session.id} mode={session.mode} q={session.q_num}", flush=True)
    return {"type": "session", **session_payload(session)}


@app.post("/sessions/{session_id}/agent")
async def answer_page_agent_question(session_id: str, payload: dict | None = None):
    session = get_or_restore_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Unknown session_id")
    query = str((payload or {}).get("text", "")).strip()
    selected = str((payload or {}).get("selected", "")).strip()
    transcript = str((payload or {}).get("transcript", "")).strip()
    if not query:
        return {"type": "agent_response", "text": "질문을 먼저 입력해줘.", "query": "", "inferred_issue": "empty"}
    print(f"[agent_http] session={session.id} q={session.q_num} query={query[:80]}", flush=True)
    if query.lower() in {"test", "테스트", "ping"}:
        return {
            "type": "agent_response",
            "text": "에이전트 연결은 정상이에요. 지금 보고 있는 문장이나 단어에 대해 물어보면 짧게 설명해줄게요.",
            "query": query,
            "inferred_issue": "connection_test",
        }
    state = {
        "sentence_builder_selected": selected,
        "transcript": transcript,
        "coach_context": None,
    }
    try:
        question_type, topic, _ = get_question_info(session)
        context = load_coach_context(topic, question_type, session.current_question)
        answer = await asyncio.wait_for(
            asyncio.to_thread(
                generate_page_agent_answer,
                session,
                state,
                query,
                context_to_prompt(context),
            ),
            timeout=22.0,
        )
        inferred_issue = infer_agent_issue(query, answer)
        try:
            save_agent_interaction(session, query, answer, inferred_issue)
        except Exception as store_exc:
            print(f"[agent_http] save failed: {store_exc}", flush=True)
        print(f"[agent_http] session={session.id} issue={inferred_issue} answer_len={len(answer)}", flush=True)
        return {"type": "agent_response", "text": answer, "query": query, "inferred_issue": inferred_issue}
    except Exception as exc:
        print(f"[agent_http] failed: {exc}", flush=True)
        return {
            "type": "agent_response",
            "text": "지금은 답변 생성 중 오류가 났어. 잠시 후 다시 한 번 물어봐줘.",
            "query": query,
            "inferred_issue": "error",
        }


@app.websocket("/sessions/{session_id}/live")
async def live_socket(websocket: WebSocket, session_id: str):
    await websocket.accept()
    session = get_or_restore_session(session_id)
    if not session:
        await websocket.send_json({"type": "error", "message": "Unknown session_id"})
        await websocket.close()
        return

    state = {
        "last_audio_at": time.monotonic(),
        "last_transcript_at": time.monotonic(),
        "mic_started_at": 0.0,
        "mic_active": False,
        "audio_frame_count": 0,
        "audio_byte_count": 0,
        "audio_buffer": bytearray(),
        "transcript": "",
        "local_transcript": "",
        "server_transcript": "",
        "transcript_source": "local",
        "streaming_stt": None,
        "answer_started": False,
        "rescue_sent_at": 0.0,
        "last_auto_rescue_transcript": None,
        "last_practice_eval_transcript": "",
        "pending_practice_advance": False,
        "pending_topic_complete": False,
        "coach_context": None,
        "seen_filler_keys": set(),
        "correct_voice_streak": 0,
        "sentence_builder_clean_streak": 0,
        "sentence_builder_soft_retry_used": False,
    }

    async def send_event(event: dict | bytes):
        if isinstance(event, bytes):
            await websocket.send_bytes(event)
        else:
            if event.get("type") == "input_transcript":
                server_text = str(event.get("text", "")).strip()
                if server_text:
                    state["server_transcript"] = merge_transcript(state.get("server_transcript", ""), server_text)
                    state["transcript"] = merge_transcript(state.get("transcript", ""), server_text)
                    state["last_transcript_at"] = time.monotonic()
                    state["answer_started"] = True
                    print(
                        f"[server_stt] session={session.id} q={session.q_num} text={server_text}",
                        flush=True,
                    )
            capture_rescue_output(session, state, event)
            await websocket.send_text(json.dumps(event, ensure_ascii=False))

    if session.mode in ("sentence_builder", "opic_sentence_builder"):
        prefetch_data_task = None
        prefetch_monitor_task = None
        if session.mode == "opic_sentence_builder":
            from .opic_sb_generator import prefetch_opic_sentence_builder_data
            prefetch_data_task = asyncio.create_task(prefetch_opic_sentence_builder_data(session.id, SESSIONS))
            prefetch_monitor_task = asyncio.create_task(opic_sb_prefetch_monitor(session, send_event))

        await send_event({"type": "session", **session_payload(session)})
        if getattr(session, "sentence_builder_level_up_pending", False):
            await send_event(sentence_builder_level_choice_event(session))
        if getattr(session, "sentence_builder_all_complete", False):
            await send_event(sentence_builder_all_complete_event(session))
        try:
            while True:
                message = await websocket.receive()
                if "text" not in message:
                    continue

                event = json.loads(message["text"])
                event_type = event.get("type")
                print(f"[ws] session={session.id} mode={session.mode} event={event_type}", flush=True)
                if event_type == "sentence_builder_check":
                    selected = str(event.get("selected", "")).strip()
                    state["sentence_builder_selected"] = selected
                    if session.mode == "opic_sentence_builder":
                        await handle_opic_sentence_builder_check(session, selected, state, send_event)
                    else:
                        await handle_sentence_builder_check(session, selected, state, send_event)
                elif event_type == "sentence_builder_answer_viewed":
                    state["sentence_builder_help_used"] = True
                    reset_correct_voice_streak(state)
                    reset_sentence_builder_combo(state)
                elif event_type == "agent_question":
                    query = str(event.get("text", "")).strip()
                    await send_page_agent_answer(session, state, send_event, query)
                elif event_type == "sentence_builder_level_choice":
                    choice = str(event.get("choice", "")).strip()
                    await send_event({"type": "question_advancing"})
                    result = resolve_sentence_builder_level_choice(session, choice)
                    state["sentence_builder_correct_pending"] = False
                    state["sentence_builder_help_used"] = False
                    state["sentence_builder_soft_retry_used"] = False
                    save_live_session(session)
                    if result == "all_complete":
                        await send_event(sentence_builder_all_complete_event(session))
                    elif result == "voice_start":
                        await send_event({"type": "session", **session_payload(session)})
                        await send_event({"type": "reconnect_requested", "reason": "mode_changed"})
                        return
                    else:
                        await send_event({"type": "session", **session_payload(session)})
                elif event_type == "sentence_builder_quality_rating":
                    metric = str(event.get("metric", "")).strip()
                    score = int(parse_float(event.get("score"), 0))
                    saved = save_sentence_builder_user_quality_rating(session, metric, score)
                    await send_event(
                        {
                            "type": "sentence_builder_quality_rating_saved" if saved else "error",
                            "metric": metric,
                            "score": score,
                            "message": "rating saved" if saved else "Invalid quality rating.",
                        }
                    )
                elif event_type == "next_question":
                    await send_event({"type": "question_advancing"})
                    if state.get("sentence_builder_correct_pending"):
                        result = advance_sentence_builder_question(session)
                        state["sentence_builder_correct_pending"] = False
                    else:
                        reset_correct_voice_streak(state)
                        reset_sentence_builder_combo(state)
                        result = skip_sentence_builder_question(session)
                    state["sentence_builder_help_used"] = False
                    state["sentence_builder_soft_retry_used"] = False
                    save_live_session(session)
                    if result == "level_choice":
                        await send_event(sentence_builder_level_choice_event(session))
                    elif result == "all_complete":
                        await send_event(sentence_builder_all_complete_event(session))
                    elif result == "voice_start":
                        await send_event({"type": "session", **session_payload(session)})
                        await send_event({"type": "reconnect_requested", "reason": "mode_changed"})
                        return
                    elif session.is_finished:
                        report = build_ai_report(session)
                        save_live_report(session, report)
                        await send_event(
                            {
                                "type": "finished",
                                "records": [record.__dict__ for record in session.records],
                                "report": report,
                            }
                        )
                    else:
                        await send_event({"type": "session", **session_payload(session)})
                elif event_type == "finish":
                    report = build_ai_report(session)
                    save_live_report(session, report)
                    await send_event(
                        {
                            "type": "finished",
                            "records": [record.__dict__ for record in session.records],
                            "report": report,
                        }
                    )
                    break
        except (WebSocketDisconnect, RuntimeError):
            pass
        return

    try:
        async with GeminiLiveBridge(send_event) as live:
            await send_event({"type": "session", **session_payload(session)})
            await prepare_question(live, session, state)
            monitor_task = asyncio.create_task(stuck_monitor(live, session, state, send_event))
            prefetch_data_task = None
            prefetch_monitor_task = None
            try:
                while True:
                    message = await websocket.receive()
                    if "bytes" in message and message["bytes"]:
                        state["last_audio_at"] = time.monotonic()
                        state["audio_frame_count"] += 1
                        state["audio_byte_count"] += len(message["bytes"])
                        state["audio_buffer"].extend(message["bytes"])
                        streaming_stt = state.get("streaming_stt")
                        if streaming_stt:
                            streaming_stt.write(message["bytes"])
                        if state["audio_frame_count"] == 1 or state["audio_frame_count"] % 50 == 0:
                            print(
                                f"[audio] session={session.id} q={session.q_num} "
                                f"frames={state['audio_frame_count']} bytes={state['audio_byte_count']}",
                                flush=True,
                            )
                            await send_event(
                                {
                                    "type": "audio_debug",
                                    "frames": state["audio_frame_count"],
                                    "bytes": state["audio_byte_count"],
                                }
                            )
                        await live.send_audio(message["bytes"])
                        continue

                    if "text" not in message:
                        continue
                    event = json.loads(message["text"])
                    event_type = event.get("type")
                    if event_type == "transcript":
                        text = str(event.get("text", "")).strip()
                        is_final_raw = event.get("is_final", False)
                        is_final = is_final_raw is True or str(is_final_raw).lower() == "true"
                        if text:
                            if is_word_question(text):
                                await send_word_suggestion(session, state, send_event, query=text)
                                continue
                            state["local_transcript"] = merge_transcript(state.get("local_transcript", ""), text)
                            state["transcript"] = merge_transcript(state["transcript"], text)
                            state["last_transcript_at"] = time.monotonic()
                            state["answer_started"] = True
                            print(f"[stt] session={session.id} q={session.q_num} text={text}", flush=True)
                            capture_filler_events(session, state, text)
                    elif event_type == "mic_started":
                        now = time.monotonic()
                        state["mic_active"] = True
                        state["mic_started_at"] = now
                        state["last_transcript_at"] = now
                        state["audio_frame_count"] = 0
                        state["audio_byte_count"] = 0
                        state["audio_buffer"] = bytearray()
                        if os.environ.get("GOOGLE_STT_STREAMING_ENABLED", "true").lower() not in {"0", "false", "no"}:
                            state["streaming_stt"] = CloudStreamingTranscriber(
                                asyncio.get_running_loop(),
                                send_event,
                                session.id,
                                session.q_num,
                            )
                            state["streaming_stt"].start()
                        await live.start_audio_activity()
                        print(f"[mic] session={session.id} q={session.q_num} started", flush=True)
                    elif event_type == "mic_stopped":
                        state["mic_active"] = False
                        await live.end_audio_activity()
                        await live.end_audio_turn()
                        await stop_streaming_stt(state)
                        await settle_and_send_final_transcript(session, state, send_event)
                        print(
                            f"[mic] session={session.id} q={session.q_num} stopped "
                            f"frames={state['audio_frame_count']} bytes={state['audio_byte_count']}",
                            flush=True,
                        )
                        if session.mode == "sentence_builder_voice":
                            await handle_sentence_builder_check(session, state["transcript"], state, send_event)
                        elif session.mode in PRACTICE_MODES:
                            await handle_practice_turn(live, session, state, send_event)
                    elif event_type == "submit_text_answer":
                        text = str(event.get("text", "")).strip()
                        if text:
                            state["local_transcript"] = text
                            state["transcript"] = text
                            state["server_transcript"] = ""
                            state["transcript_source"] = "local"
                            state["answer_started"] = True
                            state["last_transcript_at"] = time.monotonic()
                            capture_filler_events(session, state, text)
                        state["mic_active"] = False
                        state["audio_buffer"] = bytearray()
                        await stop_streaming_stt(state)
                        print(f"[submit_text] session={session.id} q={session.q_num} text={text[:100]}", flush=True)
                        if session.mode == "sentence_builder_voice":
                            await handle_sentence_builder_check(session, text, state, send_event)
                        elif session.mode in PRACTICE_MODES:
                            await handle_practice_turn(live, session, state, send_event)
                    elif event_type == "cancel_input":
                        state["mic_active"] = False
                        state["transcript"] = str(event.get("transcript", "")).strip()
                        state["local_transcript"] = state["transcript"]
                        state["server_transcript"] = ""
                        state["transcript_source"] = "local"
                        state["audio_buffer"] = bytearray()
                        await stop_streaming_stt(state)
                        state["last_transcript_at"] = time.monotonic()
                        state["last_auto_rescue_transcript"] = None
                        state["last_practice_eval_transcript"] = ""
                        await live.end_audio_activity()
                        await live.end_audio_turn()
                        print(f"[mic] session={session.id} q={session.q_num} canceled", flush=True)
                    elif event_type == "speech_stall":
                        text = str(event.get("transcript", "")).strip()
                        silence_seconds = parse_float(event.get("silence_seconds"), 5.0)
                        if text:
                            state["local_transcript"] = merge_transcript(state.get("local_transcript", ""), text)
                            state["transcript"] = merge_transcript(state["transcript"], text)
                            state["answer_started"] = True
                        if state.get("mic_active"):
                            save_silence_event(session, state, silence_seconds)
                            await send_rescue(live, session, state, send_event, reason="speech_stall_5s")
                    elif event_type == "manual_rescue":
                        await send_rescue(live, session, state, send_event, reason="manual_help", force=True)
                    elif event_type == "word_request":
                        await send_word_suggestion(session, state, send_event)
                    elif event_type == "agent_question":
                        query = str(event.get("text", "")).strip()
                        await send_page_agent_answer(session, state, send_event, query)
                    elif event_type == "sentence_builder_check":
                        selected = str(event.get("selected", "")).strip()
                        state["sentence_builder_selected"] = selected
                        await handle_sentence_builder_check(session, selected, state, send_event)
                    elif event_type == "sentence_builder_answer_viewed":
                        state["sentence_builder_help_used"] = True
                        reset_correct_voice_streak(state)
                        reset_sentence_builder_combo(state)
                    elif event_type == "sentence_builder_level_choice":
                        choice = str(event.get("choice", "")).strip()
                        await send_event({"type": "question_advancing"})
                        result = resolve_sentence_builder_level_choice(session, choice)
                        state["sentence_builder_correct_pending"] = False
                        state["sentence_builder_help_used"] = False
                        state["sentence_builder_soft_retry_used"] = False
                        save_live_session(session)
                        if result == "all_complete":
                            await send_event(sentence_builder_all_complete_event(session))
                        elif result == "voice_start":
                            await send_event({"type": "session", **session_payload(session)})
                            await send_event({"type": "reconnect_requested", "reason": "mode_changed"})
                            return
                        else:
                            await send_event({"type": "session", **session_payload(session)})
                    elif event_type == "sentence_builder_quality_rating":
                        metric = str(event.get("metric", "")).strip()
                        score = int(parse_float(event.get("score"), 0))
                        saved = save_sentence_builder_user_quality_rating(session, metric, score)
                        await send_event(
                            {
                                "type": "sentence_builder_quality_rating_saved" if saved else "error",
                                "metric": metric,
                                "score": score,
                                "message": "rating saved" if saved else "Invalid quality rating.",
                            }
                        )
                    elif event_type == "sentence_builder_voice_level_choice":
                        choice = str(event.get("choice", "")).strip().lower()
                        await send_event({"type": "question_advancing"})
                        if choice in ("next", "next_level"):
                            session.mode = "sentence_builder"
                            session.practice_level = min(len(SENTENCE_BUILDER_LEVELS), session.practice_level + 1)
                            result = configure_sentence_builder_session(session, session.practice_level)
                            if result == "all_complete":
                                await send_event(sentence_builder_all_complete_event(session))
                            else:
                                await send_event({"type": "session", **session_payload(session)})
                                await send_event({"type": "reconnect_requested", "reason": "mode_changed"})
                                return
                        else:
                            result = configure_sentence_builder_voice_session(session, session.practice_level)
                            if result == "all_complete":
                                await send_event({"type": "error", "message": "더 이상 복습할 문장이 없어요. 다음 레벨로 이동합니다."})
                                session.mode = "sentence_builder"
                                session.practice_level = min(len(SENTENCE_BUILDER_LEVELS), session.practice_level + 1)
                                configure_sentence_builder_session(session, session.practice_level)
                                await send_event({"type": "reconnect_requested", "reason": "mode_changed"})
                                return
                            await send_event({"type": "session", **session_payload(session)})
                    elif event_type == "next_question":
                        await send_event({"type": "question_advancing"})
                        if session.mode == "opic_sentence_builder":
                            if not state.get("sentence_builder_correct_pending"):
                                session.opic_sb_current_sentence_index += 1
                                if session.opic_sb_current_sentence_index >= 6:
                                    session.q_num += 1
                                    session.opic_sb_current_sentence_index = 0
                                    if session.q_num > 15:
                                        session.q_num = 16
                            save_live_session(session)
                            state["sentence_builder_correct_pending"] = False
                            if session.is_finished:
                                await send_event({"type": "finished", "records": [], "report": None})
                            else:
                                await send_event({"type": "session", **session_payload(session)})
                            continue
                            
                        if session.mode == "sentence_builder":
                            if state.get("sentence_builder_correct_pending"):
                                result = advance_sentence_builder_question(session)
                                state["sentence_builder_correct_pending"] = False
                            else:
                                reset_correct_voice_streak(state)
                                reset_sentence_builder_combo(state)
                                result = skip_sentence_builder_question(session)
                            state["sentence_builder_help_used"] = False
                            state["sentence_builder_soft_retry_used"] = False
                            save_live_session(session)
                            if result == "level_choice":
                                await send_event(sentence_builder_level_choice_event(session))
                            elif result == "all_complete":
                                await send_event(sentence_builder_all_complete_event(session))
                            elif result == "voice_start":
                                await send_event({"type": "session", **session_payload(session)})
                                await send_event({"type": "reconnect_requested", "reason": "mode_changed"})
                                return
                            elif session.is_finished:
                                report = build_ai_report(session)
                                save_live_report(session, report)
                                await send_event({"type": "finished", "records": [record.__dict__ for record in session.records], "report": report})
                            else:
                                await send_event({"type": "session", **session_payload(session)})
                            continue
                        if state.get("mic_active"):
                            await live.end_audio_activity()
                        await live.end_audio_turn()
                        await stop_streaming_stt(state)
                        await settle_and_send_final_transcript(session, state, send_event)
                        saved_answer = save_current_answer(session, state["transcript"])
                        if saved_answer and session.mode == "mock_test":
                            star_delta, mock_quality, used_hint = mock_test_star_reward(session, state["transcript"])
                            record_mock_test_learning_event(session, state["transcript"], star_delta, mock_quality, used_hint)
                            if star_delta:
                                wallet = add_star_points(
                                    star_delta,
                                    reason="mock_test_valid_answer",
                                    source="mock_test",
                                    session_id=session.id,
                                    metadata={
                                        "q_num": session.q_num,
                                        "quality": mock_quality,
                                        "used_hint": used_hint,
                                        "answer": state["transcript"],
                                    },
                                )
                                await send_event(
                                    {
                                        "type": "star_reward",
                                        "source": "mock_test",
                                        "star_delta": star_delta,
                                        "star_balance": int(wallet.get("star") or 0),
                                        "message": f"Mock Test +{star_delta} Star",
                                    }
                                )
                        if session.mode in PRACTICE_MODES:
                            if state.get("pending_practice_advance"):
                                await confirm_practice_feedback(live, session, state, send_event)
                                continue
                        session.q_num += 1
                        state["transcript"] = ""
                        state["local_transcript"] = ""
                        state["server_transcript"] = ""
                        state["transcript_source"] = "local"
                        state["audio_buffer"] = bytearray()
                        state["answer_started"] = False
                        state["mic_active"] = False
                        state["rescue_sent_at"] = 0.0
                        state["last_auto_rescue_transcript"] = None
                        state["last_practice_eval_transcript"] = ""
                        state["pending_practice_advance"] = False
                        state["pending_topic_complete"] = False
                        state["pending_rescue_index"] = None
                        state["seen_filler_keys"] = set()
                        save_live_session(session)
                        if session.is_finished:
                            report = build_ai_report(session)
                            if session.mode != "script_reading":
                                report = attach_script_reading_report(session, report)
                            save_live_report(session, report)
                            await send_event({"type": "finished", "records": [record.__dict__ for record in session.records], "report": report})
                        else:
                            await live.restart()
                            await send_event({"type": "session", **session_payload(session)})
                            await prepare_question(live, session, state)
                    elif event_type == "confirm_feedback":
                        await confirm_practice_feedback(live, session, state, send_event)
                    elif event_type == "finish":
                        if state.get("mic_active"):
                            await live.end_audio_activity()
                        await live.end_audio_turn()
                        await stop_streaming_stt(state)
                        await settle_and_send_final_transcript(session, state, send_event)
                        saved_answer = save_current_answer(session, state["transcript"])
                        if saved_answer and session.mode == "mock_test":
                            star_delta, mock_quality, used_hint = mock_test_star_reward(session, state["transcript"])
                            record_mock_test_learning_event(session, state["transcript"], star_delta, mock_quality, used_hint)
                            if star_delta:
                                wallet = add_star_points(
                                    star_delta,
                                    reason="mock_test_valid_answer",
                                    source="mock_test",
                                    session_id=session.id,
                                    metadata={
                                        "q_num": session.q_num,
                                        "quality": mock_quality,
                                        "used_hint": used_hint,
                                        "answer": state["transcript"],
                                    },
                                )
                                await send_event(
                                    {
                                        "type": "star_reward",
                                        "source": "mock_test",
                                        "star_delta": star_delta,
                                        "star_balance": int(wallet.get("star") or 0),
                                        "message": f"Mock Test +{star_delta} Star",
                                    }
                                )
                        report = build_ai_report(session)
                        if session.mode != "script_reading":
                            report = attach_script_reading_report(session, report)
                        save_live_report(session, report)
                        await send_event({"type": "finished", "records": [record.__dict__ for record in session.records], "report": report})
                        break
            except (WebSocketDisconnect, RuntimeError):
                pass
            finally:
                monitor_task.cancel()
                if prefetch_data_task and not prefetch_data_task.done():
                    prefetch_data_task.cancel()
                if prefetch_monitor_task and not prefetch_monitor_task.done():
                    prefetch_monitor_task.cancel()
    except Exception as exc:
        try:
            await send_event({"type": "live_error", "message": str(exc)})
        except RuntimeError:
            pass
        try:
            await websocket.close()
        except RuntimeError:
            pass


async def prepare_question(live: GeminiLiveBridge, session: OpicSession, state: dict):
    if session.mode in ("sentence_builder", "sentence_builder_voice", "opic_sentence_builder"):
        state["coach_context"] = None
        return
    question_type, topic, _ = get_question_info(session)
    context = load_coach_context(topic, question_type, session.current_question)
    state["coach_context"] = context
    
    question = session.current_question
    if session.mode == "guided_practice":
        question = guided_practice_payload(session).get("prompt", question)
        
    await live.ask_question(
        question=question,
        topic=topic,
        question_type=question_type,
        context_text=context_to_prompt(context),
    )


async def stuck_monitor(live: GeminiLiveBridge, session: OpicSession, state: dict, send_event):
    while True:
        await asyncio.sleep(0.5)
        now = time.monotonic()
        if session.is_finished:
            return
        if session.mode in ("sentence_builder", "sentence_builder_voice", "opic_sentence_builder"):
            continue
        mic_active = bool(state.get("mic_active"))
        transcript_quiet = mic_active and now - state["last_transcript_at"] >= 5.0
        audio_quiet = mic_active and now - state["last_audio_at"] >= 5.0
        cooldown_over = now - state["rescue_sent_at"] > 8.0
        if cooldown_over and transcript_quiet and audio_quiet:
            await send_rescue(live, session, state, send_event, reason="no_response_5s")


async def opic_sb_prefetch_monitor(session: OpicSession, send_event):
    last_sent_q_num = -1
    while True:
        await asyncio.sleep(1.0)
        current_session = SESSIONS.get(session.id)
        if not current_session:
            break
        # If the backend generated data for the current q_num
        current_has_data = any(item.get("q_num") == current_session.q_num for item in current_session.opic_sb_data)
        
        if current_has_data and last_sent_q_num != current_session.q_num:
            print(f"\n==================================================", flush=True)
            print(f"[CCTV] 프론트로 전송 시도! 목표 q_num: {current_session.q_num}", flush=True)
            last_sent_q_num = current_session.q_num
            try:
                payload = {"type": "session", **session_payload(current_session)}
                print(f"[CCTV] 페이로드 조립 성공! 데이터 길이: {len(str(payload))}", flush=True)
                await send_event({"type": "session", **session_payload(current_session)})
                print(f"[CCTV] 웹소켓 전송 완료! (프론트로 무사히 쐈음)", flush=True)
                print(f"==================================================\n", flush=True)
            except Exception as e:
                
                print(f"[opic_sb] WebSocket send failed in monitor: {e}", flush=True)
                import traceback
                traceback.print_exc()
                break



async def settle_and_send_final_transcript(session: OpicSession, state: dict, send_event):
    if not state.get("local_transcript") and state.get("transcript"):
        state["local_transcript"] = state["transcript"]
    await asyncio.sleep(1.5)
    if not state.get("server_transcript") and state.get("audio_buffer"):
        server_text = await asyncio.to_thread(transcribe_pcm16_with_cloud_speech, bytes(state["audio_buffer"]))
        if server_text:
            server_text = strip_prompt_echo(server_text, session.current_question)
            state["server_transcript"] = server_text
            state["answer_started"] = True
            print(
                f"[cloud_stt] session={session.id} q={session.q_num} text={server_text}",
                flush=True,
            )
    selection = select_conservative_transcript(
        local_transcript=state.get("local_transcript", ""),
        server_transcript=state.get("server_transcript", ""),
    )
    state["transcript"] = selection["text"]
    state["transcript_source"] = selection["source"]
    if selection["text"]:
        await send_event(
            {
                "type": "corrected_transcript",
                "text": selection["text"],
                "raw_text": selection["raw_text"],
                "server_text": selection["server_text"],
                "source": selection["source"],
                "changed": selection["changed"],
                "reason": selection["reason"],
            }
        )
        print(
            f"[final_stt] session={session.id} q={session.q_num} "
            f"source={selection['source']} changed={selection['changed']} reason={selection['reason']}",
            flush=True,
        )


def transcribe_pcm16_with_cloud_speech(pcm16_16k: bytes) -> str:
    if not pcm16_16k:
        return ""
    max_bytes = int(os.environ.get("GOOGLE_STT_MAX_AUDIO_BYTES", "9000000"))
    audio_bytes = pcm16_16k[:max_bytes]
    provider = os.environ.get("GOOGLE_STT_PROVIDER", "v2").strip().lower()
    if provider != "v1":
        text = transcribe_pcm16_with_cloud_speech_v2(audio_bytes)
        if text:
            return text
        if os.environ.get("GOOGLE_STT_DISABLE_V1_FALLBACK", "").lower() in {"1", "true", "yes"}:
            return ""
    return transcribe_pcm16_with_cloud_speech_v1(audio_bytes)


def transcribe_pcm16_with_cloud_speech_v2(audio_bytes: bytes) -> str:
    try:
        from google.api_core.client_options import ClientOptions
        from google.cloud import speech_v2
        from google.cloud.speech_v2.types import cloud_speech
    except Exception as exc:
        print(f"[cloud_stt_v2] unavailable: {exc}", flush=True)
        return ""
    try:
        project_id = os.environ.get("GOOGLE_STT_PROJECT_ID") or GCP_PROJECT_ID
        location = os.environ.get("GOOGLE_STT_LOCATION", "us")
        language_code = os.environ.get("GOOGLE_STT_LANGUAGE_CODE", "en-US")
        model = os.environ.get("GOOGLE_STT_MODEL", "chirp_3")
        client_options = None
        if location and location != "global":
            client_options = ClientOptions(api_endpoint=f"{location}-speech.googleapis.com")
        client = speech_v2.SpeechClient(client_options=client_options)
        config = cloud_speech.RecognitionConfig(
            explicit_decoding_config=cloud_speech.ExplicitDecodingConfig(
                encoding=cloud_speech.ExplicitDecodingConfig.AudioEncoding.LINEAR16,
                sample_rate_hertz=16000,
                audio_channel_count=1,
            ),
            language_codes=[language_code],
            model=model,
            features=cloud_speech.RecognitionFeatures(enable_automatic_punctuation=True),
        )
        request = cloud_speech.RecognizeRequest(
            recognizer=f"projects/{project_id}/locations/{location}/recognizers/_",
            config=config,
            content=audio_bytes,
        )
        response = client.recognize(request=request)
        parts = [
            result.alternatives[0].transcript.strip()
            for result in response.results
            if result.alternatives and result.alternatives[0].transcript.strip()
        ]
        text = " ".join(parts).strip()
        if text:
            print(f"[cloud_stt_v2] model={model} location={location}", flush=True)
        return text
    except Exception as exc:
        print(f"[cloud_stt_v2] failed: {exc}", flush=True)
        return ""


def transcribe_pcm16_with_cloud_speech_v1(audio_bytes: bytes) -> str:
    try:
        from google.cloud import speech
    except Exception as exc:
        print(f"[cloud_stt_v1] unavailable: {exc}", flush=True)
        return ""
    try:
        client = speech.SpeechClient()
        audio = speech.RecognitionAudio(content=audio_bytes)
        config = speech.RecognitionConfig(
            encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
            sample_rate_hertz=16000,
            language_code=os.environ.get("GOOGLE_STT_LANGUAGE_CODE", "en-US"),
            enable_automatic_punctuation=True,
            model=os.environ.get("GOOGLE_STT_V1_MODEL", "latest_long"),
        )
        response = client.recognize(config=config, audio=audio)
        parts = [
            result.alternatives[0].transcript.strip()
            for result in response.results
            if result.alternatives and result.alternatives[0].transcript.strip()
        ]
        return " ".join(parts).strip()
    except Exception as exc:
        print(f"[cloud_stt_v1] failed: {exc}", flush=True)
        return ""


def strip_prompt_echo(transcript: str, question: str) -> str:
    clean = clean_transcript_for_compare(transcript)
    prompt = clean_transcript_for_compare(question)
    if not clean or not prompt:
        return clean

    variants = {
        prompt,
        prompt.rstrip("?.!"),
        prompt.replace("?", "").replace(".", "").replace("!", ""),
    }
    result = clean
    for variant in sorted(variants, key=len, reverse=True):
        if not variant:
            continue
        result = remove_phrase_case_insensitive(result, variant)
    return clean_transcript_for_compare(result)


def remove_phrase_case_insensitive(text: str, phrase: str) -> str:
    normalized_text = normalize_for_compare(text)
    normalized_phrase = normalize_for_compare(phrase)
    if not normalized_phrase or normalized_phrase not in normalized_text:
        return text
    lower_text = text.lower()
    lower_phrase = phrase.lower()
    idx = lower_text.find(lower_phrase)
    if idx >= 0:
        return f"{text[:idx]} {text[idx + len(phrase):]}".strip()
    words = text.split()
    phrase_words = phrase.split()
    phrase_len = len(phrase_words)
    if phrase_len == 0 or phrase_len > len(words):
        return text
    for start in range(0, len(words) - phrase_len + 1):
        candidate = " ".join(words[start : start + phrase_len])
        if normalize_for_compare(candidate) == normalized_phrase:
            return " ".join(words[:start] + words[start + phrase_len :]).strip()
    return text


def select_conservative_transcript(local_transcript: str, server_transcript: str) -> dict:
    local = clean_transcript_for_compare(local_transcript)
    server = clean_transcript_for_compare(server_transcript)
    if not server:
        return transcript_selection(local, local, server, "local", "no_server_transcript")
    if not local:
        return transcript_selection(server, local, server, "server", "no_local_transcript")
    if normalize_for_compare(local) == normalize_for_compare(server):
        return transcript_selection(local, local, server, "local", "same_text")
    if server_transcript_is_conservative(local, server):
        return transcript_selection(server, local, server, "server", "conservative_server_stt")
    return transcript_selection(local, local, server, "local", "server_stt_rejected")


def transcript_selection(text: str, raw_text: str, server_text: str, source: str, reason: str) -> dict:
    return {
        "text": text.strip(),
        "raw_text": raw_text.strip(),
        "server_text": server_text.strip(),
        "source": source,
        "changed": bool(text.strip() and raw_text.strip() and text.strip() != raw_text.strip()),
        "reason": reason,
    }


def server_transcript_is_conservative(local: str, server: str) -> bool:
    local_words = re_split_words(local)
    server_words = re_split_words(server)
    local_count = len(local_words)
    server_count = len(server_words)
    if server_count == 0:
        return False
    if local_count == 0:
        return True
    if server_count > max(local_count + 8, int(local_count * 1.35) + 1):
        return False
    if local_count >= 6 and server_count < max(2, int(local_count * 0.45)):
        return False

    local_norm = normalize_for_compare(local)
    server_norm = normalize_for_compare(server)
    similarity = difflib.SequenceMatcher(None, local_norm, server_norm).ratio()
    if similarity >= 0.52:
        return True

    local_content = content_word_set(local_words)
    server_content = content_word_set(server_words)
    if not local_content:
        return server_count <= local_count + 5
    overlap = len(local_content & server_content) / max(1, len(local_content))
    return overlap >= 0.35 and server_count <= local_count + 5


def clean_transcript_for_compare(text: str) -> str:
    return " ".join(str(text or "").split())


def normalize_for_compare(text: str) -> str:
    return "".join(ch.lower() for ch in text if ch.isalnum() or ch.isspace()).strip()


def content_word_set(words: list[str]) -> set[str]:
    filler_words = {"um", "uh", "er", "ah", "like", "well", "so", "and", "the", "a", "an", "to"}
    return {word.lower() for word in words if len(word) > 2 and word.lower() not in filler_words}


async def send_rescue(live: GeminiLiveBridge, session: OpicSession, state: dict, send_event, reason: str, force: bool = False):
    now = time.monotonic()
    if not force and now - state["rescue_sent_at"] < 8.0:
        return
    auto_rescue_key = state["transcript"].strip()
    if not force and reason in {"no_response_5s", "speech_stall_5s"}:
        if state.get("last_auto_rescue_transcript") == auto_rescue_key:
            return
        state["last_auto_rescue_transcript"] = auto_rescue_key
    question_type, topic, _ = get_question_info(session)
    context = state.get("coach_context") or load_coach_context(topic, question_type)
    state["rescue_sent_at"] = now
    rescue_event = RescueEvent(
        q_num=session.q_num,
        topic=topic,
        question_type=question_type,
        question=session.current_question,
        reason=reason,
        transcript_before=state["transcript"],
        practice_part=session.current_practice_part if session.mode in PRACTICE_MODES else "",
        transcript_word_count=len(re_split_words(state["transcript"])),
    )
    session.rescue_events.append(rescue_event)
    rescue_index = len(session.rescue_events) - 1
    save_live_session(session)
    print(
        f"[hint] session={session.id} q={session.q_num} reason={reason} "
        f"transcript_len={len(state['transcript'])}",
        flush=True,
    )
    await send_event({"type": "rescue_started", "reason": reason})
    hint_text = await asyncio.to_thread(
        generate_text_rescue_hint,
        session.current_question,
        topic,
        question_type,
        state["transcript"],
        context_to_prompt(context),
        (OPIC_MANUAL_HINT_RAG if force or reason == "manual_help" else OPIC_AUTO_HINT_RAG),
    )
    session.rescue_events[rescue_index].hint_text = hint_text
    save_live_session(session)
    await send_event({
        "type": "rescue_hint",
        "reason": reason,
        "text": hint_text,
        "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "hint"),
    })


async def handle_practice_turn(live: GeminiLiveBridge, session: OpicSession, state: dict, send_event):
    if state.get("pending_practice_advance"):
        await send_event(
            {
                "type": "practice_feedback",
                "practice_part": session.current_practice_part,
                "satisfied": True,
                "reason": "waiting_for_confirm",
                "question": "Review the feedback, then tap Confirm to continue.",
                "feedback": "Your answer is accepted.",
                "improvement": "Tap Confirm when you are ready.",
                "can_advance": True,
                "topic_complete": bool(state.get("pending_topic_complete")),
            }
        )
        return
    transcript = state["transcript"].strip()
    if not transcript:
        await send_event(
            {
                "type": "practice_feedback",
                "practice_part": session.current_practice_part,
                "satisfied": False,
                "reason": "empty_transcript",
                "question": "I couldn't catch your answer. Try one short sentence first.",
                "feedback": "답변 텍스트가 비어 있어서 평가할 수 없어요.",
                "improvement": "starter 문장 하나를 고른 뒤 Submit을 눌러줘.",
                "can_advance": False,
                "topic_complete": False,
                "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "empty_answer"),
            }
        )
        return
    if transcript == state.get("last_practice_eval_transcript"):
        await send_event(
            {
                "type": "practice_feedback",
                "practice_part": session.current_practice_part,
                "satisfied": False,
                "reason": "no_new_transcript",
                "question": "I didn't hear anything new. Add one more specific detail and try again.",
                "feedback": "The answer did not change from the previous attempt.",
                "improvement": "Add one new detail before you submit again.",
                "can_advance": False,
                "topic_complete": False,
            }
        )
        return
    state["last_practice_eval_transcript"] = transcript
    question_type, topic, _ = get_question_info(session)
    part = session.current_practice_part
    if session.mode == "script_reading":
        result = evaluate_script_reading(session.script_reading_script, transcript)
    elif session.mode == "sentence_builder_voice":
        result = evaluate_sentence_builder_voice(session, transcript)
    else:
        result = await asyncio.to_thread(
            evaluate_practice_part_with_ai,
            part,
            topic,
            session.current_question,
            transcript,
            session.practice_level,
            session.mode,
        )
    print(
        f"[practice] session={session.id} part={part} satisfied={result['satisfied']} "
        f"reason={result['reason']} source={result.get('source', 'unknown')}",
        flush=True,
    )

    quality_score = int(result.get("quality_score", 0) or 0) if result["satisfied"] else 0
    if result["satisfied"] and quality_score == 0:
        quality_score = score_practice_answer(part, transcript, session.practice_level)
    fallback_feedback, fallback_improvement = build_short_practice_feedback(part, result["reason"], transcript, result["satisfied"])
    feedback_text = result.get("feedback") or fallback_feedback
    improvement_text = result.get("improvement") or fallback_improvement
    star_delta = 0
    star_balance = int(load_star_wallet().get("star") or 0)
    session.practice_feedbacks.append(
        PracticeFeedbackRecord(
            q_num=session.q_num,
            topic=topic,
            practice_part=part,
            answer=transcript,
            satisfied=bool(result["satisfied"]),
            reason=result["reason"],
            feedback=feedback_text,
            improvement=improvement_text,
            level=session.practice_level,
            quality_score=quality_score,
        )
    )
    save_learning_event(
        "practice_satisfied" if result["satisfied"] else "practice_unsatisfied",
        mode=session.mode,
        session_id=session.id,
        metadata={
            "mode": session.mode,
            "q_num": session.q_num,
            "topic": topic,
            "practice_part": part,
            "memory_part": part,
            "question": session.current_question,
            "answer": transcript,
            "satisfied": bool(result["satisfied"]),
            "reason": result["reason"],
            "feedback": feedback_text,
            "improvement": improvement_text,
            "quality_score": quality_score,
            "level": session.practice_level,
            "level_label": f"Level {session.practice_level}",
            "question_type": {
                "guided_practice": "Guided",
                "practice_conversation": "Practice",
                "natural_conversation": "Natural",
                "script_reading": "Script Reading",
            }.get(session.mode, "Practice"),
            "target_script": session.script_reading_script if session.mode == "script_reading" else "",
            "missing_words": result.get("missing_words", []),
            "pronunciation_focus": result.get("pronunciation_focus", []),
        },
    )

    if result["satisfied"]:
        previous_level = session.practice_level
        leveled_up = apply_level_progress(session, quality_score)
        star_delta = practice_mode_star_reward(session.mode, quality_score)
        if star_delta:
            wallet = add_star_points(
                star_delta,
                reason=f"{session.mode}_satisfied",
                source=session.mode,
                session_id=session.id,
                metadata={
                    "q_num": session.q_num,
                    "topic": topic,
                    "practice_part": part,
                    "quality_score": quality_score,
                    "level": previous_level,
                    "level_after": session.practice_level,
                    "answer": transcript,
                },
            )
            star_balance = int(wallet.get("star") or 0)
        if leveled_up and session.mode == "natural_conversation":
            session.questions = natural_questions(session)
        is_last_part = session.q_num >= len(session.questions)
        full_script = (
            session.script_reading_script
            if session.mode == "script_reading"
            else build_topic_script(session, extra_answer=transcript) if is_last_part else ""
        )
        await send_event(
            {
                "type": "practice_feedback",
                "practice_part": part,
                "satisfied": True,
                "reason": "satisfied",
                "question": "Good. Review this, then tap Confirm.",
                "feedback": feedback_text,
                "improvement": improvement_text,
                "can_advance": True,
                "topic_complete": is_last_part,
                "full_script": full_script,
                "level": session.practice_level,
                "quality_score": quality_score,
                "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "correct"),
                "star_delta": star_delta,
                "star_balance": star_balance,
                "leveled_up": leveled_up,
                "previous_level": previous_level,
            }
        )
        if leveled_up:
            await send_event(
                {
                    "type": "level_up",
                    "level": session.practice_level,
                    "previous_level": previous_level,
                    "message": f"Level up! You are now Level {session.practice_level}.",
                    "voice_url": next_correct_voice_url(session, state),
                }
            )
        save_current_answer(session, transcript)
        state["pending_practice_advance"] = True
        state["pending_topic_complete"] = is_last_part
        state["transcript"] = ""
        state["local_transcript"] = ""
        state["server_transcript"] = ""
        state["transcript_source"] = "local"
        state["audio_buffer"] = bytearray()
        state["answer_started"] = False
        state["mic_active"] = False
        state["rescue_sent_at"] = 0.0
        state["last_auto_rescue_transcript"] = None
        state["last_practice_eval_transcript"] = ""
        state["seen_filler_keys"] = set()
        save_live_session(session)
        return

    reset_correct_voice_streak(state)
    followup = result.get("followup_question") or build_practice_followup(part, topic, result["reason"])
    if state.get("mic_active"):
        await live.end_audio_activity()
        await live.end_audio_turn()
    state["mic_active"] = False
    await send_event(
        {
            "type": "practice_feedback",
            "practice_part": part,
            "satisfied": False,
            "reason": result["reason"],
            "question": followup,
            "feedback": feedback_text,
            "improvement": improvement_text,
            "can_advance": False,
            "topic_complete": False,
            "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "wrong"),
        }
    )
    await live.ask_question(
        question=followup,
        topic=topic,
        question_type=question_type,
        context_text=context_to_prompt(state.get("coach_context") or load_coach_context(topic, question_type, session.current_question)),
    )


async def confirm_practice_feedback(live: GeminiLiveBridge, session: OpicSession, state: dict, send_event):
    if session.mode not in PRACTICE_MODES:
        return
    if not state.get("pending_practice_advance"):
        await send_event(
            {
                "type": "practice_feedback",
                "practice_part": session.current_practice_part,
                "satisfied": False,
                "reason": "nothing_to_confirm",
                "question": "There is no feedback waiting. Answer the current question first.",
                "feedback": "확정할 평가가 없어요.",
                "improvement": "먼저 Submit으로 답변을 평가해줘.",
                "can_advance": False,
                "topic_complete": False,
            }
        )
        return
    if state.get("pending_topic_complete"):
        state["pending_practice_advance"] = False
        state["pending_topic_complete"] = False
        if session.mode == "sentence_builder_voice":
            await send_event(sentence_builder_voice_level_choice_event(session))
            return
        session.q_num = len(session.questions) + 1
        report = build_ai_report(session)
        if session.mode != "script_reading":
            report = attach_script_reading_report(session, report)
        save_live_report(session, report)
        save_live_session(session)
        await send_event(
            {
                "type": "finished",
                "records": [record.__dict__ for record in session.records],
                "report": report,
            }
        )
        return

    session.q_num += 1
    state["pending_practice_advance"] = False
    state["pending_topic_complete"] = False
    state["transcript"] = ""
    state["local_transcript"] = ""
    state["server_transcript"] = ""
    state["transcript_source"] = "local"
    state["audio_buffer"] = bytearray()
    state["answer_started"] = False
    state["rescue_sent_at"] = 0.0
    state["last_auto_rescue_transcript"] = None
    state["last_practice_eval_transcript"] = ""
    state["seen_filler_keys"] = set()
    save_live_session(session)
    await live.restart()
    await send_event({"type": "session", **session_payload(session)})
    await prepare_question(live, session, state)


def evaluate_practice_part(part: str, topic: str, transcript: str) -> dict:
    text = transcript.lower()
    words = [word for word in re_split_words(text) if word]
    word_count = len(words)
    if word_count < 5:
        return {"satisfied": False, "reason": "too short"}

    if part == "WHAT":
        topic_terms = topic.lower().replace(" and ", " ").split()
        has_topic_signal = any(term in text for term in topic_terms if len(term) > 2)
        has_preference = any(token in text for token in ["like", "enjoy", "usually", "often", "prefer", "watch", "play", "go", "do", "read"])
        return {
            "satisfied": has_topic_signal or has_preference or word_count >= 10,
            "reason": "needs clearer topic or activity",
        }
    if part == "FEELING":
        feeling_words = ["feel", "felt", "happy", "relaxed", "relaxing", "excited", "fun", "comfortable", "great", "good", "interesting", "stress", "bored", "enjoy"]
        return {
            "satisfied": any(word in text for word in feeling_words),
            "reason": "needs a feeling or opinion",
        }
    if part == "WHY":
        why_signals = ["because", "reason", "why", "so", "helps", "makes", "since", "important", "useful"]
        return {
            "satisfied": any(word in text for word in why_signals) and word_count >= 7,
            "reason": "needs a reason",
        }
    if part in {"BODY1", "BODY2"}:
        detail_signals = ["when", "last", "yesterday", "week", "month", "year", "friend", "family", "went", "watched", "visited", "remember", "happened", "then", "after"]
        return {
            "satisfied": word_count >= 12 and any(word in text for word in detail_signals),
            "reason": "needs a specific experience or detail",
        }
    if part == "CONCLUSION":
        conclusion_signals = ["overall", "so", "that's why", "in the end", "for me", "meaningful", "important"]
        return {
            "satisfied": word_count >= 7 and any(word in text for word in conclusion_signals),
            "reason": "needs a closing thought",
        }
    return {"satisfied": word_count >= 8, "reason": "needs more detail"}


def evaluate_practice_part_with_ai(part: str, topic: str, question: str, transcript: str, level: int, mode: str = "practice_conversation") -> dict:
    fallback = evaluate_practice_part(part, topic, transcript)
    word_count = len(re_split_words(transcript))
    if mode == "guided_practice" and word_count >= 3:
        guided_signals = {
            "WHAT": ["like", "enjoy", "usually", "topic", "do", "watch", "play", "go", "read"],
            "FEELING": ["feel", "fun", "relaxed", "comfortable", "good", "great", "happy", "interesting"],
            "WHY": ["because", "reason", "helps", "easy", "relax", "friends"],
            "BODY1": ["last", "one", "time", "weekend", "remember", "went", "did", "watched", "played"],
            "BODY2": ["after", "also", "best", "part", "then", "remember", "next"],
            "CONCLUSION": ["overall", "that's why", "important", "so", "like", "me"],
        }
        text = transcript.lower()
        has_signal = any(signal in text for signal in guided_signals.get(part, []))
        if has_signal or word_count >= 5:
            return {
                "satisfied": True,
                "reason": "guided_satisfied",
                "feedback": "좋아요. 짧지만 핵심 의미가 전달됐어요.",
                "improvement": "다음에는 이유나 예시를 한 단어만 더 붙여보세요.",
                "followup_question": "",
                "quality_score": 1 if word_count < 8 else 2,
                "source": "guided_rule",
            }
    if word_count < 5:
        fallback["feedback"] = "아직 부족해요. 답변이 너무 짧아서 평가하기 어려워요."
        fallback["improvement"] = "먼저 완전한 한 문장 이상으로 말해보세요."
        fallback["followup_question"] = build_practice_followup(part, topic, fallback["reason"])
        fallback["source"] = "rule"
        return fallback

    prompt = f"""You are evaluating an English speaking practice answer for an OPIc coaching app.

Current topic: {topic}
Current practice part: {part}
Question Eva asked: {question}
Learner answer transcript:
{transcript}

Use retrieved OPIc textbook, mock-test, and guide knowledge as evaluation standards.
Do not rewrite the learner's answer into a correct answer.
Judge only what the learner actually said.

Decide whether the learner's answer sufficiently covers the current practice part.
Be tolerant of grammar mistakes, STT errors, and short spoken style.
Do not require a perfect answer. Accept if the learner gave enough meaning for this part.

Primary acceptance criteria:
1. A native English speaker or OPIc examiner could reasonably understand the learner's intended meaning.
2. The answer directly responds to Eva's question and the current practice part.
3. The answer contains enough content to move to the next part of the answer.

Reject if:
- The transcript is mostly unintelligible or too fragmented.
- The answer is off-topic.
- The answer does not answer the current question.
- The answer only repeats the question.
- The answer gives a different part than requested.


Part requirements:
- WHAT: names the activity, object, preference, habit, or topic focus.
- FEELING: includes a feeling, opinion, preference, or emotional reaction.
- WHY: gives a reason, cause, benefit, or personal importance.
- BODY1: gives one concrete detail, example, situation, or experience.
- BODY2: adds another concrete detail, sequence, memory, result, or expansion.
- CONCLUSION: wraps up with a final thought, personal meaning, or summary.

Return ONLY valid JSON with this exact shape:
{{
  "satisfied": true,
  "reason": "short snake_case reason",
  "feedback": "one short Korean sentence",
  "improvement": "one short Korean improvement tip",
  "followup_question": "one short English follow-up question if not satisfied, otherwise empty",
  "quality_score": 0
}}

feedback and improvement must be Korean.
followup_question must be English because Eva will ask it aloud.

quality_score must be 0-3:
0 = not acceptable, 1 = accepted but thin, 2 = solid, 3 = strong.
"""
    try:
        response = generate_with_fallback(
            contents=prompt,
            config={"temperature": 0.15, "max_output_tokens": 260},
            use_rag=OPIC_PRACTICE_EVAL_RAG,
        )
        ai_result = parse_json_object(response.text)
        result = normalize_practice_eval(ai_result, fallback, part, topic)
        result["source"] = "ai"
        return result
    except Exception as exc:
        fallback["feedback"], fallback["improvement"] = build_short_practice_feedback(
            part, fallback["reason"], transcript, fallback["satisfied"]
        )
        fallback["followup_question"] = build_practice_followup(part, topic, fallback["reason"])
        fallback["source"] = "rule_fallback"
        fallback["error"] = str(exc)
        return fallback


def parse_json_object(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("AI evaluation did not return a JSON object")
    return json.loads(cleaned[start : end + 1])


def normalize_practice_eval(data: dict, fallback: dict, part: str, topic: str) -> dict:
    satisfied = coerce_bool(data.get("satisfied", fallback.get("satisfied", False)))
    reason = str(data.get("reason") or fallback.get("reason") or "needs more detail").strip()
    feedback = str(data.get("feedback") or "").strip()
    improvement = str(data.get("improvement") or "").strip()
    followup = str(data.get("followup_question") or "").strip()
    if satisfied:
        reason = "satisfied"
        if not followup:
            followup = ""
    elif not followup:
        followup = build_practice_followup(part, topic, reason)
    try:
        quality_score = int(data.get("quality_score", 0))
    except (TypeError, ValueError):
        quality_score = 0
    quality_score = max(0, min(3, quality_score))
    if satisfied and quality_score == 0:
        quality_score = 1
    return {
        "satisfied": satisfied,
        "reason": reason,
        "feedback": feedback,
        "improvement": improvement,
        "followup_question": followup,
        "quality_score": quality_score,
    }


def coerce_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "yes", "1", "accepted", "satisfied"}
    return bool(value)


def build_short_practice_feedback(part: str, reason: str, transcript: str, satisfied: bool) -> tuple[str, str]:
    word_count = len(re_split_words(transcript))
    if satisfied:
        feedback = f"통과: {part}에 필요한 내용이 들어갔어요."
        if word_count < 12:
            improvement = "개선: 구체적인 예시나 이유를 하나 더 붙여보세요."
        elif part in {"WHY", "CONCLUSION"}:
            improvement = "개선: 그 생각을 본인 경험과 더 연결해보세요."
        else:
            improvement = "개선: 다음 문장을 조금 더 구체적으로 말해보세요."
        return feedback, improvement

    feedback = f"아직 부족해요. {reason}."
    improvement_map = {
        "too short": "개선: 최소 한 문장으로 완성해서 말해보세요.",
        "needs clearer topic or activity": "개선: 무엇을 하는지, 또는 무엇을 좋아하는지 분명히 말해보세요.",
        "needs a feeling or opinion": "개선: relaxed, excited, comfortable 같은 감정 표현을 넣어보세요.",
        "needs a reason": "개선: because를 사용해서 이유를 설명해보세요.",
        "needs a specific experience or detail": "개선: 언제, 어디서, 누구와, 무슨 일이 있었는지 넣어보세요.",
        "needs a closing thought": "개선: 이 주제가 나에게 어떤 의미가 있는지로 마무리해보세요.",
    }
    return feedback, improvement_map.get(reason, "개선: 구체적인 정보나 이유를 하나 더 추가해보세요.")


def score_practice_answer(part: str, transcript: str, level: int) -> int:
    text = transcript.lower()
    words = re_split_words(text)
    word_count = len(words)
    score = 0
    if word_count >= {1: 8, 2: 14, 3: 22}.get(level, 8):
        score += 1
    if any(token in text for token in ["because", "reason", "so", "since", "why"]):
        score += 1
    if any(token in text for token in ["when", "last", "friend", "family", "then", "after", "remember", "happened"]):
        score += 1
    if part in {"BODY1", "BODY2", "CONCLUSION"} and word_count >= 18:
        score += 1
    return min(score, 3)


def apply_level_progress(session: OpicSession, quality_score: int) -> bool:
    if session.practice_level >= 3:
        return False
    if quality_score >= 2:
        session.level_score += 1
    else:
        session.level_score = 0
    if session.level_score >= 2:
        session.practice_level += 1
        session.level_score = 0
        return True
    return False


def build_topic_script(session: OpicSession, extra_answer: str = "") -> str:
    topic = session.selected_survey[0] if session.selected_survey else "this topic"
    part_answers: dict[str, str] = {}
    for record in session.records:
        part = ""
        if "Practice:" in record.question_type or "Natural:" in record.question_type:
            part = record.question_type.split(":", 1)[1].strip()
        if part:
            part_answers[part] = record.transcript
    current_part = session.current_practice_part
    if current_part and extra_answer:
        part_answers[current_part] = extra_answer

    ordered = [part_answers.get(part, "").strip() for part in session.practice_parts if part_answers.get(part, "").strip()]
    raw_script = " ".join(ordered).strip()
    if not raw_script:
        return f"Full answer practice: I want to talk about {topic}. I have my own reasons and experiences related to it."

    improvement_lines = [item.improvement for item in session.practice_feedbacks if item.satisfied and item.improvement]
    cue = " ".join(improvement_lines[-3:])
    return (
        f"Full answer practice script:\n{raw_script}\n\n"
        f"Polish cue: {cue or 'Add one clear reason and one specific example.'}"
    )


def clean_reading_script(script: str) -> str:
    text = str(script or "").strip()
    if not text:
        return ""
    text = re.sub(r"(?i)^full answer practice script:\s*", "", text).strip()
    text = re.sub(r"(?is)\n*\s*polish cue:.*$", "", text).strip()
    text = re.sub(r"(?i)^full answer practice:\s*", "", text).strip()
    return " ".join(text.split())


def latest_script_reading_text() -> str:
    report = load_latest_live_report() or {}
    candidates = [
        ((report.get("script_reading") or {}).get("script") if isinstance(report.get("script_reading"), dict) else ""),
        report.get("full_script"),
        report.get("script"),
        report.get("summary_script"),
    ]
    for candidate in candidates:
        cleaned = clean_reading_script(str(candidate or ""))
        if len(re_split_words(cleaned)) >= 5:
            return cleaned
    return "I want to talk about myself. I usually practice English because I want to speak more naturally."


def attach_script_reading_report(session: OpicSession, report: dict) -> dict:
    script = clean_reading_script(build_topic_script(session))
    if not script:
        script = latest_script_reading_text()
    report = dict(report or {})
    report["script_reading"] = {
        "script": script,
        "source_session_id": session.id,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    return report


def script_reading_word_focus(word: str) -> str:
    lower = word.lower()
    focuses: list[str] = []
    if "th" in lower:
        focuses.append("th 소리")
    if "r" in lower or "l" in lower:
        focuses.append("r/l 구분")
    if "v" in lower or "f" in lower:
        focuses.append("v/f 입술 소리")
    if lower.endswith(("t", "d", "k", "p", "s", "z", "ch", "sh")):
        focuses.append("끝소리")
    if len(lower) >= 8:
        focuses.append("강세")
    return ", ".join(focuses)


def evaluate_script_reading(target_script: str, transcript: str) -> dict:
    target = clean_reading_script(target_script)
    target_words = [word.lower().strip("'") for word in re_split_words(target)]
    spoken_words = [word.lower().strip("'") for word in re_split_words(transcript)]
    if not spoken_words:
        return {
            "satisfied": False,
            "reason": "empty_transcript",
            "feedback": "읽은 음성이 텍스트로 들어오지 않았어요.",
            "improvement": "스크립트를 보고 한 문장만 또렷하게 읽어봐.",
            "quality_score": 0,
            "missing_words": [],
            "pronunciation_focus": [],
        }
    target_counts: dict[str, int] = {}
    spoken_counts: dict[str, int] = {}
    for word in target_words:
        target_counts[word] = target_counts.get(word, 0) + 1
    for word in spoken_words:
        spoken_counts[word] = spoken_counts.get(word, 0) + 1
    missing: list[str] = []
    for word, count in target_counts.items():
        gap = count - spoken_counts.get(word, 0)
        if gap > 0 and len(word) > 2:
            missing.extend([word] * gap)
    matched = sum(min(target_counts.get(word, 0), spoken_counts.get(word, 0)) for word in target_counts)
    coverage = matched / max(1, len(target_words))
    important_missing = []
    for word in missing:
        if word not in important_missing:
            important_missing.append(word)
        if len(important_missing) >= 6:
            break
    focus_items = []
    for word in important_missing:
        focus = script_reading_word_focus(word)
        if focus:
            focus_items.append(f"{word}: {focus}")
    if not focus_items and important_missing:
        focus_items = [f"{important_missing[0]} 단어를 더 또렷하게 읽기"]
    if coverage >= 0.82:
        quality = 3
    elif coverage >= 0.62:
        quality = 2
    elif coverage >= 0.38:
        quality = 1
    else:
        quality = 0
    missing_text = ", ".join(important_missing) if important_missing else "크게 빠진 단어 없음"
    focus_text = " / ".join(focus_items[:4]) if focus_items else "문장 끝을 흐리지 말고 마지막 단어까지 읽기"
    return {
        "satisfied": quality >= 1,
        "reason": "script_reading",
        "feedback": f"스크립트 커버율은 약 {round(coverage * 100)}%예요. 빠진 단어: {missing_text}.",
        "improvement": f"다음 읽기에서는 {focus_text}를 연습해봐.",
        "quality_score": quality,
        "coverage": round(coverage, 3),
        "missing_words": important_missing,
        "pronunciation_focus": focus_items[:4],
    }


def re_split_words(text: str) -> list[str]:
    import re

    return re.findall(r"[a-zA-Z']+", text)


def build_practice_followup(part: str, topic: str, reason: str) -> str:
    if part == "WHAT":
        return f"Let me ask that more simply. What exactly do you usually do or like when it comes to {topic}?"
    if part == "FEELING":
        return "Can you add how you feel about it? For example, does it make you relaxed, excited, or comfortable?"
    if part == "WHY":
        return "Can you tell me the reason? Why do you feel that way or why is it important to you?"
    if part == "BODY1":
        return "Can you give me one specific example? Tell me when it happened, where you were, and what happened first."
    if part == "BODY2":
        return "Can you add one more detail from that experience? What happened next, or what do you remember most?"
    if part == "CONCLUSION":
        return "Can you wrap it up with one final thought? Start with something like, 'So overall...'"
    return f"Can you add a little more detail? I need {reason}."


def generate_text_rescue_hint(question: str, topic: str, question_type: str, transcript: str, context_text: str, use_rag: bool = False) -> str:
    prompt = f"""You are a real-time OPIc rescue coach.

The learner has stopped responding for 5 seconds. Give a text-only hint. Do not create a full answer.

Question: {question}
Topic: {topic}
Question Type: {question_type}
Partial transcript:
{transcript[-1200:]}

Use this saved learning context if useful:
{context_text[:3500]}

If retrieval is available, prefer OPIc textbook/mock-test/guide speaking patterns.
Keep the hint short enough for live coaching.

Return only this format:
Try saying:
- <one short English line>
- <one short English connector or next sentence>
Next idea: <short Korean cue>
"""
    try:
        response = generate_with_fallback(
            contents=prompt,
            config={"temperature": 0.25, "max_output_tokens": 240},
            use_rag=use_rag,
        )
        return response.text.strip()
    except Exception as exc:
        return "Try saying:\n- What I mean is, I have a specific example.\n- The main reason is that it matters to me.\nNext idea: 다음으로 구체적인 경험 하나를 말해보세요."


async def send_word_suggestion(session: OpicSession, state: dict, send_event, query: str = ""):
    question_type, topic, _ = get_question_info(session)
    context = state.get("coach_context") or load_coach_context(topic, question_type, session.current_question)
    state["coach_context"] = context
    text = await asyncio.to_thread(
        generate_word_suggestion,
        session.current_question,
        topic,
        question_type,
        state.get("transcript", ""),
        context_to_prompt(context),
        query,
    )
    await send_event({"type": "word_suggestion", "text": text, "query": query})


async def send_page_agent_answer(session: OpicSession, state: dict, send_event, query: str):
    query = query.strip()
    if not query:
        await send_event({"type": "agent_response", "text": "질문을 먼저 입력해줘.", "query": ""})
        return
    print(f"[agent] session={session.id} q={session.q_num} query={query[:80]}", flush=True)
    if query.lower() in {"test", "테스트", "ping"}:
        await send_event(
            {
                "type": "agent_response",
                "text": "에이전트 연결은 정상이에요. 지금 보고 있는 문장이나 단어에 대해 물어보면 짧게 설명해줄게요.",
                "query": query,
                "inferred_issue": "connection_test",
            }
        )
        return
    try:
        question_type, topic, _ = get_question_info(session)
        context = state.get("coach_context") or load_coach_context(topic, question_type, session.current_question)
        state["coach_context"] = context
        answer = await asyncio.wait_for(
            asyncio.to_thread(
                generate_page_agent_answer,
                session,
                state,
                query,
                context_to_prompt(context),
            ),
            timeout=22.0,
        )
        inferred_issue = infer_agent_issue(query, answer)
        try:
            save_agent_interaction(session, query, answer, inferred_issue)
        except Exception as store_exc:
            print(f"[agent] save failed: {store_exc}", flush=True)
        print(f"[agent] session={session.id} issue={inferred_issue} answer_len={len(answer)}", flush=True)
        await send_event({"type": "agent_response", "text": answer, "query": query, "inferred_issue": inferred_issue})
    except Exception as exc:
        print(f"[agent] failed: {exc}", flush=True)
        await send_event(
            {
                "type": "agent_response",
                "text": "지금은 답변 생성 중 오류가 났어. 잠시 후 다시 한 번 물어봐줘.",
                "query": query,
                "inferred_issue": "error",
            }
        )


def is_word_question(text: str) -> bool:
    lower = text.lower()
    korean_markers = [
        "무슨 뜻",
        "뜻이 뭐",
        "이거 뭐",
        "영어로 뭐",
        "영어로 어떻게",
        "단어 뭐",
        "표현 뭐",
        "뭐라고 해",
    ]
    english_markers = [
        "what does",
        "what is the meaning",
        "how do i say",
        "how can i say",
        "in english",
    ]
    return any(marker in text for marker in korean_markers) or any(marker in lower for marker in english_markers)


def generate_page_agent_answer(session: OpicSession, state: dict, query: str, context_text: str) -> str:
    question_type, topic, question = get_question_info(session)
    if session.mode == "sentence_builder" and session.sentence_builder_answers and session.q_num <= len(session.sentence_builder_answers):
        index = session.q_num - 1
        screen_context = f"""[Sentence Builder]
Korean source sentence: {session.current_question}
Correct English sentence: {session.sentence_builder_answers[index]}
Topic: {session.sentence_builder_topics[index] if session.sentence_builder_topics and index < len(session.sentence_builder_topics) else ""}
Memory part: {session.sentence_builder_parts[index] if session.sentence_builder_parts and index < len(session.sentence_builder_parts) else ""}
Question type: {session.sentence_builder_types[index] if session.sentence_builder_types and index < len(session.sentence_builder_types) else ""}
Selected words so far: {state.get("sentence_builder_selected", "")}
"""
    else:
        screen_context = f"""[Current Speaking Task]
Question: {question}
Topic: {topic}
Question type: {question_type}
Current answer transcript: {state.get("transcript", "")[-1000:]}
"""

    prompt = f"""You are a compact in-app OPIc tutor for a Korean learner.

The learner is asking about the current screen.

Learner question:
{query}

Current screen context:
{screen_context}

Saved learning database context:
{context_text[:3500]}

Rules:
- Answer in Korean.
- Keep it short: 2 to 5 lines.
- If the learner asks a word meaning, explain the meaning and give one short example.
- If the learner asks grammar or word order, explain the rule using the current sentence.
- Do not solve the entire Sentence Builder problem unless the learner explicitly asks for the answer.
- Do not give a long lecture.

Return only the answer text.
"""
    fallback = "이 문장에서는 먼저 주어와 동사를 잡고, 그다음 시간/장소 표현을 붙이면 돼."
    try:
        response = generate_with_fallback(
            contents=prompt,
            config={"temperature": 0.2, "max_output_tokens": 360},
            use_rag=True,
        )
        return response.text.strip() or fallback
    except Exception as exc:
        return fallback


def infer_agent_issue(query: str, answer: str) -> str:
    text = f"{query} {answer}".lower()
    checks = [
        ("tense", ["시제", "past", "present", "과거", "현재"]),
        ("word_order", ["어순", "order", "위치", "앞에", "뒤에"]),
        ("vocabulary", ["뜻", "단어", "meaning", "vocab"]),
        ("preposition", ["전치사", "preposition", " in ", " on ", " at "]),
        ("adverb", ["부사", "usually", "often", "always"]),
        ("chunk", ["표현", "숙어", "idiom", "phrase", "chunk"]),
    ]
    for tag, markers in checks:
        if any(marker in text for marker in markers):
            return tag
    return "general"


def generate_word_suggestion(
    question: str,
    topic: str,
    question_type: str,
    transcript: str,
    context_text: str,
    query: str = "",
) -> str:
    if query.strip():
        task = f"""The learner asked this vocabulary question while answering:
{query}

Answer the vocabulary question directly."""
        output_format = """Return only this format in Korean:
단어/표현: <English word or phrase>
뜻: <short Korean meaning>
바로 말하기: <one short English sentence the learner can say now>"""
        fallback = "단어/표현: describe it briefly\n뜻: 짧게 설명하다\n바로 말하기: I would describe it as something simple and memorable."
    else:
        task = "Recommend useful next words or short phrases for the learner's current context."
        output_format = """Return only this format in Korean:
추천 단어
1. <English word or phrase> - <Korean meaning> - <short Korean cue>
2. <English word or phrase> - <Korean meaning> - <short Korean cue>
3. <English word or phrase> - <Korean meaning> - <short Korean cue>
4. <English word or phrase> - <Korean meaning> - <short Korean cue>
바로 이어 말하기: <one short English sentence>"""
        fallback = (
            "추천 단어\n"
            "1. memorable - 기억에 남는 - 경험을 강조할 때\n"
            "2. relaxing - 편안한 - 감정을 말할 때\n"
            "3. because of that - 그것 때문에 - 이유를 연결할 때\n"
            "4. specific example - 구체적인 예시 - 경험으로 넘어갈 때\n"
            "바로 이어 말하기: One specific example I remember is..."
        )

    prompt = f"""You are an OPIc vocabulary coach.

{task}

Current question: {question}
Topic: {topic}
Question type: {question_type}
Current partial answer:
{transcript[-1200:] or "(no answer yet)"}

Use the saved learning database context below. Prefer words, chunks, and storyline details that fit it:
{context_text[:4500]}

Rules:
- Do not write a full answer.
- Prefer practical OPIc speaking words and chunks.
- Use simple English words suitable for live speaking.
- If the learner asked in Korean, answer the meaning in Korean.
- Keep it compact enough to fit one chat bubble.

{output_format}
"""
    try:
        response = generate_with_fallback(
            contents=prompt,
            config={"temperature": 0.2, "max_output_tokens": 300},
            use_rag=OPIC_WORD_RAG,
        )
        text = response.text.strip()
        return text or fallback
    except Exception as exc:
        return fallback


def context_to_prompt(context: CoachContext) -> str:
    return f"""[Saved Flow]
{context.flow or "(none)"}

[Saved Chunks]
{context.chunks or "(none)"}

[Saved Storyline]
{context.storyline or "(none)"}

[Context Ranking Debug]
{json.dumps(context.debug, ensure_ascii=False)}
"""



ACCEPTED_FILLERS = [
    "well",
    "let me think",
    "let me see",
    "how can i put it",
    "how should i say this",
    "what i mean is",
    "i mean",
    "you know",
    "actually",
    "to be honest",
    "that's a good question",
]


def capture_filler_events(session: OpicSession, state: dict, transcript_delta: str):
    lower = f" {transcript_delta.lower()} "
    for filler in ACCEPTED_FILLERS:
        if f" {filler} " not in lower:
            continue
        key = f"{session.q_num}:{filler}:{len(state.get('transcript', ''))}"
        seen = state.setdefault("seen_filler_keys", set())
        if key in seen:
            continue
        seen.add(key)
        question_type, topic, _ = get_question_info(session)
        session.filler_events.append(
            FillerEvent(
                q_num=session.q_num,
                topic=topic,
                question_type=question_type,
                question=session.current_question,
                filler=filler,
                transcript_context=state.get("transcript", "")[-400:],
            )
        )
        save_live_session(session)


def save_silence_event(session: OpicSession, state: dict, silence_seconds: float):
    question_type, topic, _ = get_question_info(session)
    session.silence_events.append(
        SilenceEvent(
            q_num=session.q_num,
            topic=topic,
            question_type=question_type,
            question=session.current_question,
            silence_seconds=round(max(0.0, silence_seconds), 2),
            transcript_before=state.get("transcript", "")[-800:],
            practice_part=session.current_practice_part if session.mode in PRACTICE_MODES else "",
        )
    )
    save_live_session(session)


def capture_rescue_output(session: OpicSession, state: dict, event: dict):
    if event.get("type") not in {"output_transcript", "model_text"}:
        return
    pending_index = state.get("pending_rescue_index")
    if pending_index is None or pending_index >= len(session.rescue_events):
        return
    text = str(event.get("text", "")).strip()
    if not text:
        return
    rescue_event = session.rescue_events[pending_index]
    rescue_event.hint_text = f"{rescue_event.hint_text} {text}".strip()
    save_live_session(session)


def merge_transcript(current: str, incoming: str) -> str:
    if not current:
        return incoming
    if incoming in current:
        return current
    if current in incoming:
        return incoming
    if current.endswith(incoming):
        return current
    return f"{current} {incoming}".strip()


def parse_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def save_current_answer(session: OpicSession, transcript: str) -> bool:
    if not transcript.strip() or session.is_finished:
        return False
    question_type, topic, _ = get_question_info(session)
    if any(record.q_num == session.q_num and record.question == session.current_question for record in session.records):
        return False
    session.records.append(
        AnswerRecord(
            q_num=session.q_num,
            topic=topic,
            question_type=question_type,
            question=session.current_question,
            transcript=transcript.strip(),
        )
    )
    save_live_session(session)
    return True


def normalize_builder_sentence(text: str) -> str:
    return "".join(ch.lower() for ch in text.strip() if ch.isalnum() or ch.isspace()).split()


def record_sentence_builder_answer(
    session: OpicSession,
    selected: str,
    correct: bool,
    state: dict,
    skipped: bool = False,
    help_used: bool = False,
) -> None:
    question = session.current_question
    answer = sentence_builder_answer(session)
    question_type, topic, _ = get_question_info(session)
    transcript = selected.strip()
    if skipped:
        transcript = "[skipped]"
    session.records.append(
        AnswerRecord(
            q_num=session.q_num,
            topic=topic,
            question_type=question_type,
            question=question,
            transcript=transcript,
        )
    )
    session.practice_feedbacks.append(
        PracticeFeedbackRecord(
            q_num=session.q_num,
            topic=topic,
            practice_part=sentence_builder_level_label(session.practice_level),
            answer=selected.strip(),
            satisfied=correct and not skipped and not help_used,
            reason="skipped" if skipped else ("answer_viewed" if help_used else ("correct_word_order" if correct else "wrong_word_order")),
            feedback="correct" if correct and not help_used else ("answer viewed" if help_used else ("skipped" if skipped else "try again")),
            improvement=answer,
            level=session.practice_level,
            quality_score=100 if correct and not help_used else 0,
        )
    )


def advance_sentence_builder_question(session: OpicSession) -> str:
    if session.q_num < len(session.questions):
        session.q_num += 1
        return "next"
    if bool(getattr(session, "sentence_builder_level_up_pending", False)):
        return "level_choice"
    result = configure_sentence_builder_session(session, session.practice_level)
    return "level_choice" if result == "ready" and getattr(session, "sentence_builder_level_up_pending", False) else result


def skip_sentence_builder_question(session: OpicSession) -> str:
    if session.mode != "sentence_builder" or session.is_finished:
        return "finished"
    record_sentence_builder_answer(session, selected="", correct=False, state={}, skipped=True)
    save_sentence_builder_review(session, selected="", reason="skipped")
    return advance_sentence_builder_question(session)


def explain_sentence_builder_answer_rule(session: OpicSession, answer: str) -> tuple[str, str]:
    meaning = session.current_question
    lower = answer.lower()
    if "usually" in lower:
        focus = "usually는 습관을 말할 때 쓰는 빈도부사라서 일상 루틴을 자연스럽게 설명할 수 있어."
    elif "when" in lower:
        focus = "when은 상황을 먼저 제시하고, 그다음 행동을 연결할 때 유용해."
    elif "reason" in lower or "because" in lower:
        focus = "reason/because 구조는 의견 뒤에 근거를 붙여 OPIc 답변을 더 설득력 있게 만들어."
    elif "through" in lower:
        focus = "Through that experience는 과거 경험에서 배운 점을 말할 때 AL 답변에 어울리는 표현이야."
    else:
        focus = "주어와 동사를 먼저 놓고, 시간이나 장소 표현을 뒤에 붙이면 문장이 안정적으로 들려."
    return meaning, focus


def explain_sentence_builder_answer(session: OpicSession, answer: str) -> tuple[str, str]:
    meaning, fallback_focus = explain_sentence_builder_answer_rule(session, answer)
    if not OPIC_CORRECT_POPUP_RAG:
        return meaning, fallback_focus

    level_label = sentence_builder_level_label(session.practice_level)
    topic = ""
    part = ""
    item_type = ""
    if session.sentence_builder_topics and session.q_num <= len(session.sentence_builder_topics):
        topic = session.sentence_builder_topics[session.q_num - 1]
    if session.sentence_builder_parts and session.q_num <= len(session.sentence_builder_parts):
        part = session.sentence_builder_parts[session.q_num - 1]
    if session.sentence_builder_types and session.q_num <= len(session.sentence_builder_types):
        item_type = session.sentence_builder_types[session.q_num - 1]

    prompt = f"""You are explaining a Sentence Builder answer in an OPIc learning app.

Use retrieved OPIc textbook, mock-test, and guide knowledge to explain why this sentence is useful.
Keep the explanation compact and app-friendly.

Level: {level_label}
Topic: {topic}
Part: {part}
Type: {item_type}
Korean source sentence: {session.current_question}
Correct English answer: {answer}

Return ONLY valid JSON:
{{
  "meaning": "short Korean meaning of the sentence",
  "focus": "short Korean explanation of the important expression/structure and how to reuse it in OPIc"
}}

Rules:
- Korean only for meaning/focus.
- Do not quote textbook passages.
- Do not make it long. Two short Korean sentences maximum for focus.
"""
    try:
        response = generate_with_fallback(
            contents=prompt,
            config={"temperature": 0.2, "max_output_tokens": 260},
            use_rag=True,
        )
        data = parse_json_object(response.text)
        ai_meaning = str(data.get("meaning") or "").strip()
        ai_focus = str(data.get("focus") or "").strip()
        return ai_meaning or meaning, ai_focus or fallback_focus
    except Exception as exc:
        print(f"[sentence_builder_explain] RAG fallback: {exc}", flush=True)
        return meaning, fallback_focus


def reset_correct_voice_streak(state: dict) -> None:
    state["correct_voice_streak"] = 0

async def handle_opic_sentence_builder_check(session: OpicSession, selected: str, state: dict, send_event):
    try:
        if session.is_finished:
            return
            
        q_data = next((item for item in session.opic_sb_data if item.get("q_num") == session.q_num), None)
        if not q_data:
            print(f"[debug] no q_data for q_num={session.q_num}", flush=True)
            return
            
        idx = getattr(session, "opic_sb_current_sentence_index", 0)
        sentences = q_data.get("sentences", [])
        if idx >= len(sentences):
            print(f"[debug] idx {idx} >= len(sentences)", flush=True)
            return
            
        import re
        answer = sentences[idx].get("english", "")
        
        def normalize_text(t):
            return re.sub(r'[^a-zA-Z0-9]', '', str(t)).lower()
            
        correct = normalize_text(selected) == normalize_text(answer)
        
        if correct:
            state["sentence_builder_correct_pending"] = True
            from live_store import save_sentence_builder_completion
            save_sentence_builder_completion(session, answer)
            
            
            idx += 1
            setattr(session, "opic_sb_current_sentence_index", idx)
            # If all sentences are completed
            if idx >= len(sentences):
                session.q_num += 1
                setattr(session, "opic_sb_current_sentence_index", 0)
                
                # Check if all 14 questions are completed
                if session.q_num > 14:
                    session.q_num = 15 # Mark finished
                    from live_store import save_live_session
                    save_live_session(session)
                    # DO NOT SEND all_complete HERE! Let resolve_sentence_builder_level_choice do it.
                    
            from live_store import save_live_session
            save_live_session(session)
            # Send a success feedback and the next payload
            await send_event({
                "type": "sentence_builder_feedback",
                "correct": True,
                "selected": selected,
                "answer": answer,
                "feedback": "완벽합니다!",
                "meaning": "",
                "focus": "",
                "level": session.practice_level,
                "level_label": sentence_builder_level_label(session.practice_level),
                "level_score": session.level_score,
                "leveled_up": False,
                "previous_level": session.practice_level,
                "help_used": False,
                "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "solved_first_try"),
                "star_delta": 5,
                "base_star_delta": 5,
                "level_up_bonus": 0,
                "combo_streak": 1,
                "combo_bonus": 0,
                "combo_label": "",
                "star_balance": 0,
            })
        else:
            state["sentence_builder_correct_pending"] = False
            from live_store import save_sentence_builder_review
            save_sentence_builder_review(session, selected=selected, reason="wrong_word_order")
            
            # Give them an error feedback and let them try again
            await send_event({
                "type": "sentence_builder_feedback",
                "correct": False,
                "selected": selected,
                "answer": answer,
                "feedback": "아직 순서가 어색해. 다시 한 번 말해볼까?",
                "meaning": "",
                "focus": "",
                "level": session.practice_level,
                "level_label": sentence_builder_level_label(session.practice_level),
                "level_score": session.level_score,
                "leveled_up": False,
                "previous_level": session.practice_level,
                "help_used": False,
                "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "wrong"),
                "star_delta": 0,
                "base_star_delta": 0,
                "level_up_bonus": 0,
                "combo_streak": 0,
                "combo_bonus": 0,
                "combo_label": "",
                "star_balance": 0,
            })
    except Exception as e:
        import traceback
        print(f"[FATAL ERROR in handle_opic_sentence_builder_check]: {e}", flush=True)
        traceback.print_exc()

async def handle_sentence_builder_check(session: OpicSession, selected: str, state: dict, send_event):
    if session.mode == "opic_sentence_builder":
        await handle_opic_sentence_builder_check(session, selected, state, send_event)
        return
    if session.mode not in ("sentence_builder", "sentence_builder_voice"):
        await send_event({"type": "error", "message": "Sentence builder is not active."})
        return
    answer = sentence_builder_answer(session)
    
    import difflib
    if session.mode == "sentence_builder_voice":
        t_words = "".join(ch.lower() for ch in selected if ch.isalnum() or ch.isspace()).split()
        a_words = "".join(ch.lower() for ch in answer if ch.isalnum() or ch.isspace()).split()
        ignore_words = {"a", "an", "the", "uh", "um", "oh", "well"}
        t_clean = [w for w in t_words if w not in ignore_words]
        a_clean = [w for w in a_words if w not in ignore_words]
        ratio = difflib.SequenceMatcher(None, t_clean, a_clean).ratio()
        correct = ratio >= 0.85
    else:
        correct = normalize_builder_sentence(selected) == normalize_builder_sentence(answer)
    previous_level = session.practice_level
    leveled_up = False
    meaning, focus = explain_sentence_builder_answer(session, answer)
    help_used = bool(state.get("sentence_builder_help_used"))
    had_wrong_attempt = bool(state.get("sentence_builder_had_wrong"))
    soft_retry_reason = "" if correct else sentence_builder_soft_retry_reason(selected, answer)
    soft_retry = bool(
        soft_retry_reason
        and not bool(state.get("sentence_builder_soft_retry_used"))
        and not had_wrong_attempt
        and not help_used
    )
    reward_level = previous_level
    base_star_delta = 0
    level_up_bonus = 0
    combo_streak = 0
    combo_bonus = 0
    combo_label = ""
    star_delta = 0
    star_balance = int(load_star_wallet().get("star") or 0)
    if soft_retry:
        state["sentence_builder_soft_retry_used"] = True
        feedback = (
            "거의 맞았어. 글자 하나만 다르니까 다시 한번 확인해봐."
            if soft_retry_reason == "one_character"
            else "거의 맞았어. actually, really 같은 부사 위치만 한 번 더 조정해봐."
        )
        save_live_session(session)
        save_learning_event(
            "sentence_builder_soft_retry",
            mode="sentence_builder",
            session_id=session.id,
            metadata={
                "mode": "sentence_builder",
                "q_num": session.q_num,
                "question": session.current_question,
                "answer": answer,
                "selected": selected,
                "level": session.practice_level,
                "level_label": sentence_builder_level_label(session.practice_level),
                "topic": session.sentence_builder_topics[session.q_num - 1] if session.sentence_builder_topics and session.q_num <= len(session.sentence_builder_topics) else (session.selected_survey[0] if session.selected_survey else ""),
                "memory_part": session.sentence_builder_parts[session.q_num - 1] if session.sentence_builder_parts and session.q_num <= len(session.sentence_builder_parts) else "",
                "question_type": session.sentence_builder_types[session.q_num - 1] if session.sentence_builder_types and session.q_num <= len(session.sentence_builder_types) else "",
                "reason": "soft_retry",
                "soft_retry": True,
                "soft_retry_reason": soft_retry_reason,
            },
        )
        await send_event(
            {
                "type": "sentence_builder_feedback",
                "correct": False,
                "selected": selected,
                "answer": answer,
                "feedback": feedback,
                "meaning": meaning,
                "focus": focus,
                "level": session.practice_level,
                "level_label": sentence_builder_level_label(session.practice_level),
                "level_score": session.level_score,
                "leveled_up": False,
                "previous_level": previous_level,
                "help_used": help_used,
                "voice_url": avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "encourage"),
                "star_delta": 0,
                "base_star_delta": 0,
                "level_up_bonus": 0,
                "combo_streak": int(state.get("sentence_builder_clean_streak", 0) or 0),
                "combo_bonus": 0,
                "combo_label": sentence_builder_combo_label(int(state.get("sentence_builder_clean_streak", 0) or 0)),
                "soft_retry": True,
                "soft_retry_reason": soft_retry_reason,
                "star_balance": star_balance,
            }
        )
        return
    if correct:
        if not state.get("sentence_builder_correct_pending"):
            record_sentence_builder_answer(session, selected=selected, correct=True, state=state, help_used=help_used)
            if not help_used:
                save_sentence_builder_completion(session, answer)
                session.level_score += 1
                level_label = sentence_builder_level_label(session.practice_level)
                if session.practice_level < len(SENTENCE_BUILDER_LEVELS) and session.level_score >= SENTENCE_BUILDER_LEVEL_UP_SCORE:
                    setattr(session, "sentence_builder_level_up_pending", True)
                if OPIC_SENTENCE_BUILDER_REPLENISH:
                    asyncio.create_task(asyncio.to_thread(replenish_sentence_builder_bank, level_label, 1))
                base_star_delta = sentence_builder_star_reward(
                    reward_level,
                    help_used=False,
                    had_wrong_attempt=had_wrong_attempt,
                    is_voice_mode=session.mode == "sentence_builder_voice"
                )
                level_up_bonus = sentence_builder_level_up_star_bonus(previous_level) if leveled_up else 0
                if not had_wrong_attempt:
                    combo_streak = int(state.get("sentence_builder_clean_streak", 0) or 0) + 1
                    state["sentence_builder_clean_streak"] = combo_streak
                    combo_bonus = sentence_builder_combo_bonus(combo_streak)
                    combo_label = sentence_builder_combo_label(combo_streak)
                else:
                    reset_sentence_builder_combo(state)
                star_delta = base_star_delta + level_up_bonus + combo_bonus
            else:
                save_sentence_builder_review(session, selected=selected, reason="answer_viewed")
                reset_sentence_builder_combo(state)
                base_star_delta = sentence_builder_star_reward(
                    reward_level,
                    help_used=True,
                    had_wrong_attempt=had_wrong_attempt,
                    is_voice_mode=session.mode == "sentence_builder_voice"
                )
                star_delta = base_star_delta
            if star_delta:
                wallet = add_star_points(
                    star_delta,
                    reason="sentence_builder_correct",
                    source="sentence_builder",
                    session_id=session.id,
                    metadata={
                        "level": reward_level,
                        "level_after": session.practice_level,
                        "help_used": help_used,
                        "had_wrong_attempt": had_wrong_attempt,
                        "base_star_delta": base_star_delta,
                        "level_up_bonus": level_up_bonus,
                        "combo_streak": combo_streak,
                        "combo_bonus": combo_bonus,
                        "leveled_up": leveled_up,
                        "answer": answer,
                    },
                )
                star_balance = int(wallet.get("star") or 0)
            state["sentence_builder_had_wrong"] = False
        state["sentence_builder_correct_pending"] = True
        feedback = "정답이에요." if not help_used else "정답이에요. 다만 정답을 확인한 문제라 나중에 다시 출제할게요."
    else:
        state["sentence_builder_correct_pending"] = False
        state["sentence_builder_had_wrong"] = True
        reset_correct_voice_streak(state)
        reset_sentence_builder_combo(state)
        save_sentence_builder_review(session, selected=selected, reason="wrong_word_order")
        feedback = "아직 순서가 어색해. 주어와 동사 위치를 먼저 확인해봐."
    save_live_session(session)

    voice_url = ""
    if correct and getattr(session, "sentence_builder_level_up_pending", False):
        voice_url = next_correct_voice_url(session, state) if not help_used else avatar_voice_url(
            getattr(session, "avatar_id", DEFAULT_AVATAR_ID),
            "solved_after_answer",
        )
    elif correct and not help_used:
        voice_url = next_correct_voice_url(session, state)
    elif correct and help_used:
        voice_url = avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "solved_after_answer")
    else:
        voice_url = avatar_voice_url(getattr(session, "avatar_id", DEFAULT_AVATAR_ID), "wrong")

    await send_event(
        {
            "type": "sentence_builder_feedback",
            "correct": correct,
            "selected": selected,
            "answer": answer,
            "feedback": feedback,
            "meaning": meaning,
            "focus": focus,
            "level": session.practice_level,
            "level_label": sentence_builder_level_label(session.practice_level),
            "level_score": session.level_score,
            "leveled_up": leveled_up,
            "previous_level": previous_level,
            "help_used": help_used,
            "voice_url": voice_url,
            "star_delta": star_delta,
            "base_star_delta": base_star_delta,
            "level_up_bonus": level_up_bonus,
            "combo_streak": combo_streak,
            "combo_bonus": combo_bonus,
            "combo_label": combo_label,
            "star_balance": star_balance,
        }
    )


def sentence_builder_payload(session: OpicSession) -> dict:
    if session.mode == "opic_sentence_builder":
        if session.is_finished:
            return {
                "sentence_builder_all_complete": True
            }
        
        q_data = next((item for item in session.opic_sb_data if item.get("q_num") == session.q_num), None)
        if not q_data:
            return {
                "q_num": session.q_num,
                "topic": "Loading...",
                "question_type": "Loading...",
                "question": "문제를 생성하는 중입니다. 잠시만 기다려주세요...",
                "korean": "문제를 생성하는 중입니다. 잠시만 기다려주세요...",
                "answer": "",
                "tokens": [],
                "level_label": "Loading",
                "is_review": False,
                "review_label": "",
                "hint": "생성 중...",
                "is_voice_mode": False,
                "sentence_builder_all_complete": False,
            }
        
        idx = getattr(session, "opic_sb_current_sentence_index", 0)
        sentences = q_data.get("sentences", [])
        
        if not sentences:
            return {
                "korean": "[디버그] sentences 리스트가 비어있습니다. AI 생성 실패.",
                "answer": "Error: empty sentences.",
                "tokens": ["Error", "empty", "sentences"],
                "level_label": "Error",
                "is_review": False,
                "review_label": "",
                "hint": "서버 오류 파악 중...",
                "is_voice_mode": False,
            }
            
        if idx >= len(sentences):
            return {} 
            
        current_sentence = sentences[idx] if isinstance(sentences[idx], dict) else {}
        part = str(current_sentence.get("part") or "WHAT")
        english = str(current_sentence.get("english") or "")
        korean = str(current_sentence.get("korean") or "")
        
        if not english:
            english = f"Error: no english key. data={str(current_sentence)}"
            korean = f"[에러] english 값이 없습니다. AI가 만든 데이터 구조: {str(current_sentence)}"
            
        tokens = current_sentence.get("tokens")
        if not isinstance(tokens, list) or len(tokens) == 0:
            tokens = english.split()
            
        rng = random.Random(f"{session.id}:{session.q_num}:{idx}")
        shuffled = tokens[:]
        rng.shuffle(shuffled)
        if shuffled == tokens and len(shuffled) > 1:
            shuffled = shuffled[1:] + shuffled[:1]
            
        topic = str(q_data.get("topic") or "GENERAL")
        q_text = str(q_data.get("question") or "")
        
        korean_display = f"[{topic.upper()}] Q{session.q_num}/14\n{q_text}\n\n[{part}] {korean}"
        
        # 🚨 드디어 완벽하게 포장된 데이터 반환 🚨
        return {
            "korean": korean_display,
            "answer": english,
            "tokens": shuffled,
            "level_label": f"Q{session.q_num} - {part}",
            "is_review": False,
            "review_label": "",
            "hint": "순서에 맞게 단어 카드를 배열하여 문장을 완성하세요.",
            "is_voice_mode": False,
        }
    
    # (이 아래로는 원래 있던 기존 코드가 유지되어야 합니다)
    if session.mode not in ("sentence_builder", "sentence_builder_voice") or session.is_finished:
        return {} 

    answer = sentence_builder_answer(session)
    index = max(0, min(session.q_num - 1, len(session.sentence_builder_parts) - 1))
    is_review = bool(session.sentence_builder_parts and session.sentence_builder_parts[index] == "REVIEW")
    level_label = sentence_builder_level_label(session.practice_level)
    review_label = ""
    if is_review:
        review_type = session.sentence_builder_types[index] if index < len(session.sentence_builder_types) else ""
        review_reason = review_type.split("·")[-1].strip() if "·" in review_type else review_type.strip()
        reason_labels = {
            "wrong_word_order": "오답 복습",
            "skipped": "스킵 복습",
            "answer_viewed": "정답 확인 복습",
            "hint_used": "힌트 복습",
        }
        review_label = reason_labels.get(review_reason, "복습")
    tokens = answer.split()
    rng = random.Random(f"{session.id}:{session.q_num}:{session.practice_level}")
    shuffled = tokens[:]
    rng.shuffle(shuffled)
    if shuffled == tokens and len(shuffled) > 1:
        shuffled = shuffled[1:] + shuffled[:1]
    return {
        "korean": session.current_question,
        "answer": answer,
        "tokens": shuffled,
        "level_label": level_label,
        "is_review": is_review,
        "review_label": review_label,
        "hint": "먼저 주어와 동사를 찾고, 시간/장소 표현은 뒤쪽에 붙여봐." if session.mode == "sentence_builder" else "마이크를 눌러 음성으로 정답을 말해보세요. 어려우면 힌트 버튼을 눌러 단어 칩을 확인하세요.",
        "is_voice_mode": session.mode == "sentence_builder_voice",
    }


def guided_practice_payload(session: OpicSession) -> dict:
    if session.mode != "guided_practice" or session.is_finished or not session.questions:
        return {}
    question = session.current_question or ""
    prompt = question
    starter_text = ""
    if ":" in question:
        prompt, starter_text = question.split(":", 1)
    starters = [
        item.strip().strip(".")
        for item in starter_text.split("/")
        if item.strip()
    ]
    blank_starters = [create_blank_starter(s) for s in starters[:4]]
    part = session.current_practice_part
    core_keyword_rules = {
        "WHAT": "WHAT 단계에서는 활동, 대상, 장소, 사람처럼 답의 핵심 사실이 되는 단어를 바꿔봐.",
        "FEELING": "FEELING 단계에서는 감정이나 의견을 나타내는 핵심 단어를 바꿔봐.",
        "WHY": "WHY 단계에서는 이유나 장점을 나타내는 핵심 표현을 바꿔봐.",
        "BODY1": "BODY 단계에서는 예시의 시간, 장소, 행동, 사람처럼 구체적인 핵심 정보를 바꿔봐.",
        "BODY2": "BODY 단계에서는 추가 디테일이나 결과가 되는 핵심 표현을 바꿔봐.",
        "CONCLUSION": "CONCLUSION 단계에서는 마지막 의미나 요약이 되는 핵심 표현을 바꿔봐.",
    }
    return {
        "prompt": prompt.strip() or question.strip(),
        "question": prompt.strip() or question.strip(),
        "starters": starters[:4],
        "blank_starters": blank_starters,
        "target_sentence": starters[0] if starters else "",
        "instruction": core_keyword_rules.get(part, "이 단계에서 가장 중요한 핵심 키워드가 되는 부분만 바꿔봐."),
        "part": part,
        "topic": get_question_info(session)[1],
    }


def script_reading_payload(session: OpicSession) -> dict:
    if session.mode != "script_reading" or session.is_finished:
        return {}
    script = clean_reading_script(session.script_reading_script) or latest_script_reading_text()
    return {
        "script": script,
        "instruction": "스크립트를 보고 한 문장씩 또렷하게 읽어봐. 끝소리와 강세를 신경 쓰면 좋아.",
        "target_word_count": len(re_split_words(script)),
    }


def session_payload(session: OpicSession) -> dict:
    question_type, topic, _ = get_question_info(session)
    question = "" if session.mode in ("sentence_builder", "sentence_builder_voice", "opic_sentence_builder") or session.is_finished or not session.questions else session.current_question
    if session.mode == "guided_practice":
        question = guided_practice_payload(session).get("prompt", question)
    return {
        "id": session.id,
        "mode": session.mode,
        "q_num": session.q_num,
        "question": question,
        "question_type": question_type,
        "topic": topic,
        "practice_part": session.current_practice_part,
        "practice_level": session.practice_level,
        "level_score": session.level_score,
        "selected_survey": session.selected_survey,
        "selected_unexpected": session.selected_unexpected,
        "record_count": len(session.records),
        "rescue_count": len(session.rescue_events),
        "report": session.report,
        "avatar": avatar_payload(getattr(session, "avatar_id", DEFAULT_AVATAR_ID)),
        "sentence_builder": sentence_builder_payload(session),
        "guided_practice": guided_practice_payload(session),
        "script_reading": script_reading_payload(session),
        "sentence_builder_all_complete": bool(getattr(session, "sentence_builder_all_complete", False)),
        "opic_sb_prompt": getattr(session, "opic_sb_prompt", ""),
    }


AVATAR_PERSONAS = {
    "eva": {
        "name": "Teacher B",
        "style": "a cute tsundere OPIc teacher who pretends to be cold but secretly cares",
        "tone": "casual Korean, short and direct, slightly blunt but caring, playful, never mean",
    },
    "teacher_b": {
        "name": "Teacher B+",
        "style": "a cute tsundere OPIc teacher who pretends to be cold but secretly cares",
        "tone": "casual Korean, short and direct, slightly blunt but caring, playful, never mean",
    },
    "teacher_a": {
        "name": "Teacher A",
        "style": "a kind female friend who warmly cheers for the learner and makes speaking practice feel comfortable",
        "tone": "casual Korean, bright, gentle, encouraging, friendly, never childish",
    },
    "teacher_a2": {
        "name": "Teacher A+",
        "style": "a kind female friend who warmly cheers for the learner and makes speaking practice feel comfortable",
        "tone": "casual Korean, bright, gentle, encouraging, friendly, never childish",
    },
    "teacher_c0": {
        "name": "Teacher C",
        "style": "a warm, pretty older-sister-like OPIc coach who feels like a friendly neighbor, gently cheers for the learner, and finds the learner a little cute",
        "tone": "casual Korean, affectionate but not cheesy, mature, warm, reassuring, lightly teasing, supportive like a kind older sister",
    },
    "teacher_c": {
        "name": "Teacher C+",
        "style": "a confident, warm OPIc coach with a calm senior-friend energy",
        "tone": "casual Korean, clear, supportive, polished, encouraging without being childish",
    },
}

AVATAR_LINE_FALLBACKS = {
    "sad": "뭐야, 오늘 한 문장만 같이 해보자.",
    "encouraging": "괜찮아. 막히는 부분부터 천천히 보자.",
    "happy": "좋아, 오늘 감 좋다. 하나 더 가자.",
    "proud": "오늘 꽤 잘했어. 이 흐름 유지하자.",
    "idle": "준비되면 바로 시작하자.",
}


def avatar_persona(avatar_id: str) -> dict:
    return AVATAR_PERSONAS.get(
        avatar_id,
        {
            "name": avatar_id.title(),
            "style": "friendly OPIc speaking coach",
            "tone": "casual Korean, short and direct",
        },
    )


def generate_avatar_line(status: dict, avatar_id: str = DEFAULT_AVATAR_ID) -> str:
    mood = str(status.get("mood") or "idle")
    score = int(status.get("score") or 0)
    message = str(status.get("message") or "")
    metrics = status.get("metrics") or {}
    persona = avatar_persona(avatar_id)
    fallback = AVATAR_LINE_FALLBACKS.get(mood, AVATAR_LINE_FALLBACKS["idle"])

    prompt = f"""Create one short line spoken by the app avatar on the first screen.

Avatar:
- name: {persona["name"]}
- personality: {persona["style"]}
- tone: {persona["tone"]}

Daily learning status:
- mood: {mood}
- score: {score}
- summary: {message}
- metrics: {json.dumps(metrics, ensure_ascii=False)}

Rules:
- Korean only.
- One sentence only.
- Under 32 Korean characters if possible.
- No emoji.
- No quotation marks.
- It should sound like the avatar is talking to the learner.
- If mood is sad, it can be lightly teasing but not insulting.
"""
    try:
        response = generate_with_fallback(
            contents=prompt,
            config={"temperature": 0.75, "max_output_tokens": 80},
        )
        line = response.text.strip().replace("\n", " ")
        line = line.strip(" \t\"'")
        line = line.strip("\u201c\u201d\u2018\u2019\u300c\u300d\u300e\u300f")
        return line[:80] or fallback
    except Exception:
        return fallback


def record_mock_test_learning_event(session: OpicSession, transcript: str, star_delta: int, quality: int, used_hint: bool) -> None:
    question_type, topic, _ = get_question_info(session)
    save_learning_event(
        "mock_valid_answer" if quality > 0 else "mock_weak_answer",
        mode="mock_test",
        session_id=session.id,
        metadata={
            "mode": "mock_test",
            "q_num": session.q_num,
            "topic": topic,
            "question_type": question_type,
            "question": session.current_question if not session.is_finished else "",
            "answer": transcript,
            "quality_score": quality,
            "used_hint": used_hint,
            "star_delta": star_delta,
            "level": session.practice_level,
            "level_label": f"Level {session.practice_level}",
        },
    )
