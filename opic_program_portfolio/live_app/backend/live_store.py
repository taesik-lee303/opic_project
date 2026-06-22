from __future__ import annotations

from dataclasses import asdict, fields
from datetime import datetime, timedelta, timezone
import re

from firebase_admin import firestore

from db_sq import firestore_db

from .opic_session import AnswerRecord, FillerEvent, OpicSession, PracticeFeedbackRecord, RescueEvent, SilenceEvent, normalize_sentence_builder_answer, sentence_builder_level_label

DEFAULT_USER_ID = "default_user"
FREE_AVATAR_ID = "teacher_a"


def _now_iso() -> str:
    return datetime.utcnow().isoformat()


def _user_root(user_id: str = DEFAULT_USER_ID):
    if not firestore_db:
        return None
    return firestore_db.collection("users").document(user_id or DEFAULT_USER_ID)


def _bounded_counter(data: dict | None) -> dict:
    return {str(key): int(value or 0) for key, value in (data or {}).items() if str(key).strip()}


def _increment_counter(counter: dict, key: str, amount: int = 1) -> None:
    key = str(key or "").strip()
    if not key:
        return
    counter[key] = int(counter.get(key) or 0) + int(amount or 1)


def _top_counter_keys(counter: dict, limit: int = 5) -> list[str]:
    return [
        key
        for key, _ in sorted(
            _bounded_counter(counter).items(),
            key=lambda item: (-item[1], item[0]),
        )[: max(1, limit)]
    ]


def _session_sentence_builder_metadata(session: OpicSession) -> dict:
    level_label = sentence_builder_level_label(session.practice_level)
    index = max(0, session.q_num - 1)
    question_key = ""
    answer = ""
    topic = session.selected_survey[0] if session.selected_survey else ""
    memory_part = ""
    question_type = ""
    if session.sentence_builder_keys and index < len(session.sentence_builder_keys):
        question_key = session.sentence_builder_keys[index]
    if session.sentence_builder_answers and index < len(session.sentence_builder_answers):
        answer = session.sentence_builder_answers[index]
    if session.sentence_builder_topics and index < len(session.sentence_builder_topics):
        topic = session.sentence_builder_topics[index]
    if session.sentence_builder_parts and index < len(session.sentence_builder_parts):
        memory_part = session.sentence_builder_parts[index]
    if session.sentence_builder_types and index < len(session.sentence_builder_types):
        question_type = session.sentence_builder_types[index]
    return {
        "q_num": session.q_num,
        "question_key": question_key or f"{level_label}:{index}",
        "question": "" if session.is_finished else session.current_question,
        "answer": answer,
        "normalized_answer": normalize_sentence_builder_answer(answer),
        "level": session.practice_level,
        "level_label": level_label,
        "topic": topic,
        "memory_part": memory_part,
        "question_type": question_type,
    }


def _infer_weakness_tags(event_type: str, metadata: dict) -> list[str]:
    event_type = str(event_type or "")
    reason = str(metadata.get("reason") or "").strip()
    inferred_issue = str(metadata.get("inferred_issue") or "").strip()
    tags: set[str] = set()
    if event_type in {"sentence_builder_wrong", "sentence_builder_review"}:
        tags.add("word_order")
    if reason == "wrong_word_order":
        tags.add("word_order")
    if reason == "answer_viewed" or metadata.get("used_answer"):
        tags.add("answer_dependency")
    if reason == "skipped":
        tags.add("avoidance")
    if metadata.get("used_hint") or metadata.get("help_used"):
        tags.add("hint_dependency")
    if reason == "soft_retry" or metadata.get("soft_retry"):
        soft_reason = str(metadata.get("soft_retry_reason") or "").strip()
        tags.add("near_miss")
        if soft_reason == "one_character":
            tags.add("spelling_precision")
        elif soft_reason:
            tags.add(soft_reason)
    if event_type == "agent_question":
        tags.add("asked_tutor")
    if event_type in {"practice_unsatisfied", "mock_weak_answer"} and reason:
        tags.add(reason)
    if inferred_issue:
        for token in re.split(r"[^a-zA-Z0-9_가-힣]+", inferred_issue):
            token = token.strip().lower()
            if len(token) >= 2:
                tags.add(token)
    return sorted(tags)


def save_learning_event(
    event_type: str,
    mode: str = "",
    session_id: str = "",
    metadata: dict | None = None,
    user_id: str = DEFAULT_USER_ID,
) -> dict:
    metadata = dict(metadata or {})
    event_type = str(event_type or "").strip() or "unknown"
    mode = str(mode or metadata.get("mode") or "").strip()
    session_id = str(session_id or metadata.get("session_id") or "").strip()
    weakness_tags = sorted(set(metadata.get("weakness_tags") or _infer_weakness_tags(event_type, metadata)))
    payload = {
        "event_type": event_type,
        "mode": mode,
        "session_id": session_id,
        "metadata": metadata,
        "weakness_tags": weakness_tags,
        "created_at": _now_iso(),
    }
    if firestore_db:
        _user_root(user_id).collection("learning_events").document().set(payload)
        update_user_learning_profile(payload, user_id=user_id)
    return payload


def update_user_learning_profile(event: dict, user_id: str = DEFAULT_USER_ID) -> dict:
    if not firestore_db:
        return {}
    profile_ref = _user_root(user_id).collection("learning_profile").document("main")
    doc = profile_ref.get()
    profile = doc.to_dict() if doc.exists else {}
    metadata = event.get("metadata") or {}
    mode = str(event.get("mode") or metadata.get("mode") or "").strip()
    event_type = str(event.get("event_type") or "").strip()
    topic = str(metadata.get("topic") or "").strip()
    level_label = str(metadata.get("level_label") or "").strip()
    question_type = str(metadata.get("question_type") or metadata.get("type") or "").strip()
    memory_part = str(metadata.get("memory_part") or metadata.get("part") or "").strip()
    weakness_tags = [str(tag).strip() for tag in event.get("weakness_tags") or [] if str(tag).strip()]

    mode_counts = _bounded_counter(profile.get("mode_counts"))
    weak_topic_counts = _bounded_counter(profile.get("weak_topic_counts"))
    strong_topic_counts = _bounded_counter(profile.get("strong_topic_counts"))
    weakness_tag_counts = _bounded_counter(profile.get("weakness_tag_counts"))
    question_type_counts = _bounded_counter(profile.get("question_type_counts"))
    memory_part_counts = _bounded_counter(profile.get("memory_part_counts"))
    level_counts = _bounded_counter(profile.get("level_counts"))

    _increment_counter(mode_counts, mode)
    _increment_counter(question_type_counts, question_type)
    _increment_counter(memory_part_counts, memory_part)
    _increment_counter(level_counts, level_label)

    positive_events = {
        "sentence_builder_correct",
        "practice_satisfied",
        "mock_valid_answer",
    }
    weak_events = {
        "sentence_builder_review",
        "sentence_builder_wrong",
        "sentence_builder_skipped",
        "practice_unsatisfied",
    }
    if event_type in positive_events:
        _increment_counter(strong_topic_counts, topic)
    if event_type in weak_events or weakness_tags:
        _increment_counter(weak_topic_counts, topic)
    for tag in weakness_tags:
        _increment_counter(weakness_tag_counts, tag)

    recent_focus = [
        item
        for item in profile.get("recent_focus") or []
        if isinstance(item, dict)
    ]
    recent_focus.insert(
        0,
        {
            "event_type": event_type,
            "mode": mode,
            "topic": topic,
            "level_label": level_label,
            "question_type": question_type,
            "memory_part": memory_part,
            "weakness_tags": weakness_tags,
            "created_at": event.get("created_at", _now_iso()),
        },
    )

    total_events = int(profile.get("event_count") or 0) + 1
    answer_dependency = int(weakness_tag_counts.get("answer_dependency") or 0)
    hint_dependency = int(weakness_tag_counts.get("hint_dependency") or 0)
    opic_level_labels = {"IM2", "IM3", "IH", "AL"}
    estimated_level = level_label if level_label in opic_level_labels else (profile.get("estimated_level") or "IM2")
    payload = {
        "event_count": total_events,
        "estimated_level": estimated_level,
        "mode_counts": mode_counts,
        "weak_topic_counts": weak_topic_counts,
        "strong_topic_counts": strong_topic_counts,
        "weakness_tag_counts": weakness_tag_counts,
        "question_type_counts": question_type_counts,
        "memory_part_counts": memory_part_counts,
        "level_counts": level_counts,
        "weak_topics": _top_counter_keys(weak_topic_counts),
        "strong_topics": _top_counter_keys(strong_topic_counts),
        "weakness_tags": _top_counter_keys(weakness_tag_counts, 8),
        "hint_dependency_rate": round(hint_dependency / max(1, total_events), 3),
        "answer_view_dependency_rate": round(answer_dependency / max(1, total_events), 3),
        "recent_focus": recent_focus[:25],
        "updated_at": _now_iso(),
    }
    profile_ref.set(payload, merge=True)
    return payload


def load_user_learning_profile(user_id: str = DEFAULT_USER_ID) -> dict:
    if not firestore_db:
        return {
            "event_count": 0,
            "estimated_level": "IM2",
            "weak_topics": [],
            "strong_topics": [],
            "weakness_tags": [],
            "recent_focus": [],
        }
    doc = _user_root(user_id).collection("learning_profile").document("main").get()
    return doc.to_dict() if doc.exists else {
        "event_count": 0,
        "estimated_level": "IM2",
        "weak_topics": [],
        "strong_topics": [],
        "weakness_tags": [],
        "recent_focus": [],
    }


def update_user_level(level: str, user_id: str = DEFAULT_USER_ID) -> bool:
    if not firestore_db:
        return False
    
    profile_ref = _user_root(user_id).collection("learning_profile").document("main")
    doc = profile_ref.get()
    profile = doc.to_dict() if doc.exists else {}
    
    profile["estimated_level"] = level
    profile["updated_at"] = _now_iso()
    
    profile_ref.set(profile, merge=True)
    return True


def load_recent_learning_events(limit: int = 50, user_id: str = DEFAULT_USER_ID) -> list[dict]:
    if not firestore_db:
        return []
    docs = (
        _user_root(user_id)
        .collection("learning_events")
        .order_by("created_at", direction=firestore.Query.DESCENDING)
        .limit(max(1, limit))
        .stream()
    )
    items: list[dict] = []
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = doc.id
        items.append(data)
    return items


def load_star_wallet(user_id: str = DEFAULT_USER_ID) -> dict:
    if not firestore_db:
        return {"star": 0}
    doc = _user_root(user_id).collection("wallet").document("main").get()
    if not doc.exists:
        return {"star": 0}
    data = doc.to_dict() or {}
    return {"star": max(0, int(data.get("star") or 0)), "updated_at": data.get("updated_at", "")}


def add_star_points(
    delta: int,
    reason: str,
    source: str = "",
    session_id: str = "",
    metadata: dict | None = None,
    user_id: str = DEFAULT_USER_ID,
) -> dict:
    delta = int(delta or 0)
    if not firestore_db or delta == 0:
        wallet = load_star_wallet(user_id)
        wallet["delta"] = delta
        return wallet
    root = _user_root(user_id)
    wallet_ref = root.collection("wallet").document("main")
    current = load_star_wallet(user_id)
    new_star = max(0, int(current.get("star") or 0) + delta)
    payload = {"star": new_star, "updated_at": _now_iso()}
    wallet_ref.set(payload, merge=True)
    ledger_id = f"{int(datetime.utcnow().timestamp() * 1000)}_{abs(delta)}"
    root.collection("star_ledger").document(ledger_id).set(
        {
            "delta": delta,
            "balance_after": new_star,
            "reason": reason,
            "source": source,
            "session_id": session_id,
            "metadata": metadata or {},
            "created_at": _now_iso(),
        }
    )
    payload["delta"] = delta
    return payload


def ensure_default_avatar_inventory(user_id: str = DEFAULT_USER_ID) -> None:
    if not firestore_db:
        return
    root = _user_root(user_id)
    inventory_ref = root.collection("avatar_inventory").document(FREE_AVATAR_ID)
    if not inventory_ref.get().exists:
        inventory_ref.set(
            {
                "avatar_id": FREE_AVATAR_ID,
                "owned": True,
                "owned_states": ["idle"],
                "created_at": _now_iso(),
                "updated_at": _now_iso(),
            },
            merge=True,
        )
    profile_ref = root.collection("profile").document("main")
    if not profile_ref.get().exists:
        profile_ref.set({"selected_avatar_id": FREE_AVATAR_ID, "updated_at": _now_iso()}, merge=True)


def load_avatar_inventory(user_id: str = DEFAULT_USER_ID) -> dict:
    if not firestore_db:
        return {FREE_AVATAR_ID: {"avatar_id": FREE_AVATAR_ID, "owned": True, "owned_states": ["idle"]}}
    ensure_default_avatar_inventory(user_id)
    inventory: dict = {}
    for doc in _user_root(user_id).collection("avatar_inventory").stream():
        data = doc.to_dict() or {}
        avatar_id = str(data.get("avatar_id") or doc.id).strip()
        if not avatar_id:
            continue
        states = [str(item).strip() for item in data.get("owned_states") or [] if str(item).strip()]
        inventory[avatar_id] = {
            "avatar_id": avatar_id,
            "owned": bool(data.get("owned", False)),
            "owned_states": sorted(set(states)),
            "updated_at": data.get("updated_at", ""),
        }
    if FREE_AVATAR_ID not in inventory:
        inventory[FREE_AVATAR_ID] = {"avatar_id": FREE_AVATAR_ID, "owned": True, "owned_states": ["idle"]}
    return inventory


def load_selected_avatar(user_id: str = DEFAULT_USER_ID) -> str:
    if not firestore_db:
        return FREE_AVATAR_ID
    ensure_default_avatar_inventory(user_id)
    doc = _user_root(user_id).collection("profile").document("main").get()
    data = doc.to_dict() if doc.exists else {}
    return str((data or {}).get("selected_avatar_id") or FREE_AVATAR_ID).strip() or FREE_AVATAR_ID


def save_selected_avatar(avatar_id: str, user_id: str = DEFAULT_USER_ID) -> bool:
    if not firestore_db:
        return False
    ensure_default_avatar_inventory(user_id)
    _user_root(user_id).collection("profile").document("main").set(
        {"selected_avatar_id": avatar_id, "updated_at": _now_iso()},
        merge=True,
    )
    return True


def grant_avatar_states(avatar_id: str, states: list[str], user_id: str = DEFAULT_USER_ID) -> dict:
    avatar_id = str(avatar_id or "").strip()
    states = [str(state).strip() for state in states if str(state).strip()]
    if not avatar_id:
        return {}
    if not firestore_db:
        return {"avatar_id": avatar_id, "owned": True, "owned_states": sorted(set(states))}
    ensure_default_avatar_inventory(user_id)
    current = load_avatar_inventory(user_id).get(avatar_id, {})
    owned_states = set(current.get("owned_states") or [])
    owned_states.update(states)
    payload = {
        "avatar_id": avatar_id,
        "owned": True,
        "owned_states": sorted(owned_states),
        "updated_at": _now_iso(),
    }
    if not current:
        payload["created_at"] = _now_iso()
    _user_root(user_id).collection("avatar_inventory").document(avatar_id).set(payload, merge=True)
    return payload


def session_to_dict(session: OpicSession) -> dict:
    return {
        "id": session.id,
        "mode": session.mode,
        "selected_survey": session.selected_survey,
        "selected_unexpected": session.selected_unexpected,
        "questions": session.questions,
        "practice_parts": session.practice_parts,
        "q_num": session.q_num,
        "practice_level": session.practice_level,
        "level_score": session.level_score,
        "avatar_id": getattr(session, "avatar_id", ""),
        "records": [asdict(record) for record in session.records],
        "rescue_events": [asdict(event) for event in session.rescue_events],
        "filler_events": [asdict(event) for event in session.filler_events],
        "silence_events": [asdict(event) for event in session.silence_events],
        "practice_feedbacks": [asdict(event) for event in session.practice_feedbacks],
        "sentence_builder_keys": session.sentence_builder_keys,
        "sentence_builder_topics": session.sentence_builder_topics,
        "sentence_builder_parts": session.sentence_builder_parts,
        "sentence_builder_types": session.sentence_builder_types,
        "sentence_builder_answers": session.sentence_builder_answers,
        "script_reading_script": session.script_reading_script,
        "sentence_builder_level_up_pending": bool(getattr(session, "sentence_builder_level_up_pending", False)),
        "sentence_builder_level_feedback_start": int(getattr(session, "sentence_builder_level_feedback_start", 0) or 0),
        "sentence_builder_all_complete": bool(getattr(session, "sentence_builder_all_complete", False)),
        "opic_sb_current_sentence_index": int(getattr(session, "opic_sb_current_sentence_index", 0) or 0),
        "report": session.report,
        "blank_starters": session.blank_starters,
        "updated_at": datetime.utcnow().isoformat(),
    }


def save_live_session(session: OpicSession):
    if not firestore_db:
        return False
    firestore_db.collection("live_opic_sessions").document(session.id).set(session_to_dict(session), merge=True)
    return True


def load_opic_sb_session_data(session_id: str) -> list[dict]:
    if not firestore_db or not session_id:
        return []
    doc = firestore_db.collection("opic_sb_sessions").document(session_id).get()
    if not doc.exists:
        return []
    data = doc.to_dict() or {}
    return data.get("questions") or []


def save_opic_sb_session_data(session_id: str, questions: list[dict]) -> bool:
    if not firestore_db or not session_id:
        return False
    firestore_db.collection("opic_sb_sessions").document(session_id).set(
        {
            "questions": questions,
            "updated_at": datetime.utcnow().isoformat()
        },
        merge=True
    )
    return True


def _dataclass_list(cls, rows: list[dict] | None):
    allowed = {field.name for field in fields(cls)}
    items = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        try:
            items.append(cls(**{key: value for key, value in row.items() if key in allowed}))
        except TypeError:
            continue
    return items


def load_live_session(session_id: str) -> OpicSession | None:
    if not firestore_db or not session_id:
        return None
    doc = firestore_db.collection("live_opic_sessions").document(session_id).get()
    if not doc.exists:
        return None
    data = doc.to_dict() or {}
    questions = [str(item) for item in data.get("questions") or []]
    session = OpicSession(
        id=str(data.get("id") or session_id),
        selected_survey=[str(item) for item in data.get("selected_survey") or []],
        selected_unexpected=[str(item) for item in data.get("selected_unexpected") or []],
        questions=questions,
        mode=str(data.get("mode") or "mock_test"),
        practice_parts=[str(item) for item in data.get("practice_parts") or []],
        practice_level=int(data.get("practice_level") or 1),
        level_score=int(data.get("level_score") or 0),
        q_num=int(data.get("q_num") or 1),
        records=_dataclass_list(AnswerRecord, data.get("records")),
        rescue_events=_dataclass_list(RescueEvent, data.get("rescue_events")),
        filler_events=_dataclass_list(FillerEvent, data.get("filler_events")),
        silence_events=_dataclass_list(SilenceEvent, data.get("silence_events")),
        practice_feedbacks=_dataclass_list(PracticeFeedbackRecord, data.get("practice_feedbacks")),
        sentence_builder_keys=[str(item) for item in data.get("sentence_builder_keys") or []],
        sentence_builder_topics=[str(item) for item in data.get("sentence_builder_topics") or []],
        sentence_builder_parts=[str(item) for item in data.get("sentence_builder_parts") or []],
        sentence_builder_types=[str(item) for item in data.get("sentence_builder_types") or []],
        sentence_builder_answers=[str(item) for item in data.get("sentence_builder_answers") or []],
        script_reading_script=str(data.get("script_reading_script") or ""),
        report=data.get("report"),
        blank_starters=data.get("blank_starters") or [],
    )
    avatar_id = str(data.get("avatar_id") or "").strip()
    if avatar_id:
        session.avatar_id = avatar_id
    setattr(session, "sentence_builder_level_up_pending", bool(data.get("sentence_builder_level_up_pending", False)))
    setattr(session, "sentence_builder_level_feedback_start", int(data.get("sentence_builder_level_feedback_start") or 0))
    setattr(session, "sentence_builder_all_complete", bool(data.get("sentence_builder_all_complete", False)))
    setattr(session, "opic_sb_data", load_opic_sb_session_data(session.id))
    setattr(session, "opic_sb_current_sentence_index", int(data.get("opic_sb_current_sentence_index") or 0))
    return session


def load_sentence_builder_completed_answers(level_label: str | None = None) -> set[str]:
    if not firestore_db:
        return set()
    query = firestore_db.collection("sentence_builder_progress").document("default_user").collection("completed")
    completed: set[str] = set()
    for doc in query.stream():
        data = doc.to_dict() or {}
        question_key = str(data.get("question_key", "")).strip()
        item_level = str(data.get("level_label", "")).strip()
        if level_label and item_level != level_label and f":{level_label}:" not in question_key:
            continue
        answer = str(data.get("answer", "")).strip()
        normalized = str(data.get("normalized_answer", "")).strip()
        if question_key:
            completed.add(question_key)
        if normalized:
            completed.add(normalized)
        elif answer:
            completed.add(normalize_sentence_builder_answer(answer))
    return completed


def load_sentence_builder_completed_items(level_label: str | None = None, limit: int = 30) -> list[dict]:
    if not firestore_db:
        return []
    docs = (
        firestore_db.collection("sentence_builder_progress")
        .document("default_user")
        .collection("completed")
        .order_by("updated_at", direction=firestore.Query.DESCENDING)
        .limit(max(1, limit))
        .stream()
    )
    items: list[dict] = []
    for doc in docs:
        data = doc.to_dict() or {}
        item_level = str(data.get("level_label", "")).strip()
        question_key = str(data.get("question_key", "")).strip()
        if level_label and item_level != level_label and f":{level_label}:" not in question_key:
            continue
        data["id"] = doc.id
        items.append(data)
    return items


def load_sentence_builder_bank(level_label: str, bank_id: str = "default") -> list[dict]:
    if not firestore_db:
        return []
    doc = firestore_db.collection("sentence_builder_banks").document(f"{bank_id}_{level_label}").get()
    if not doc.exists:
        return []
    data = doc.to_dict() or {}
    items = data.get("items") or []
    return [item for item in items if isinstance(item, dict)]


def save_sentence_builder_bank(level_label: str, items: list[dict], bank_id: str = "default") -> bool:
    if not firestore_db:
        return False
    firestore_db.collection("sentence_builder_banks").document(f"{bank_id}_{level_label}").set(
        {
            "bank_id": bank_id,
            "level_label": level_label,
            "items": items,
            "item_count": len(items),
            "updated_at": datetime.utcnow().isoformat(),
        },
        merge=True,
    )
    return True


def save_opic_sb_completion(session: OpicSession, answer: str):
    if not firestore_db or not answer.strip():
        return False
    normalized = normalize_sentence_builder_answer(answer)
    if not normalized:
        return False
    level_label = sentence_builder_level_label(session.practice_level)
    question_key = f"{session.id}:{session.q_num}:{session.opic_sb_current_sentence_index}"
    doc_id = question_key.replace(":", "_").replace(" ", "_")[:140]
    
    q_data = next((item for item in getattr(session, "opic_sb_data", []) if item.get("q_num") == session.q_num), {})
    topic = q_data.get("topic", "")
    question_type = q_data.get("question_type", "")
    
    firestore_db.collection("opic_sb_progress").document("default_user").collection("completed").document(doc_id).set(
        {
            "question_key": question_key,
            "answer": answer,
            "normalized_answer": normalized,
            "question": session.current_question if not session.is_finished else "",
            "level": session.practice_level,
            "level_label": level_label,
            "topic": topic,
            "type": question_type,
            "last_session_id": session.id,
            "updated_at": datetime.utcnow().isoformat(),
        },
        merge=True,
    )
    return True


def save_opic_sb_review(session: OpicSession, selected: str, reason: str):
    if not firestore_db or session.is_finished:
        return False
    level_label = sentence_builder_level_label(session.practice_level)
    question_key = f"{session.id}:{session.q_num}:{session.opic_sb_current_sentence_index}"
    doc_id = question_key.replace(":", "_").replace(" ", "_")[:140]

    q_data = next((item for item in getattr(session, "opic_sb_data", []) if item.get("q_num") == session.q_num), {})
    topic = q_data.get("topic", "")
    question_type = q_data.get("question_type", "")
    
    idx = getattr(session, "opic_sb_current_sentence_index", 0)
    sentences = q_data.get("sentences", [])
    answer = sentences[idx].get("english", "") if idx < len(sentences) else ""

    firestore_db.collection("opic_sb_progress").document("default_user").collection("review").document(doc_id).set(
        {
            "question_key": question_key,
            "reason": reason,
            "selected": selected,
            "answer": answer,
            "normalized_answer": normalize_sentence_builder_answer(answer),
            "question": session.current_question,
            "level": session.practice_level,
            "level_label": level_label,
            "topic": topic,
            "type": question_type,
            "last_session_id": session.id,
            "updated_at": datetime.utcnow().isoformat(),
        },
        merge=True,
    )
    return True


def save_sentence_builder_completion(session: OpicSession, answer: str):
    if not firestore_db or not answer.strip():
        return False
    normalized = normalize_sentence_builder_answer(answer)
    if not normalized:
        return False
    level_label = sentence_builder_level_label(session.practice_level)
    question_key = ""
    if session.sentence_builder_keys and session.q_num <= len(session.sentence_builder_keys):
        question_key = session.sentence_builder_keys[session.q_num - 1]
    if not question_key:
        question_key = f"{level_label}:{max(session.q_num - 1, 0)}"
    doc_id = question_key.replace(":", "_").replace(" ", "_")[:140]
    firestore_db.collection("sentence_builder_progress").document("default_user").collection("completed").document(doc_id).set(
        {
            "question_key": question_key,
            "answer": answer,
            "normalized_answer": normalized,
            "question": session.current_question if not session.is_finished else "",
            "level": session.practice_level,
            "level_label": level_label,
            "topic": session.sentence_builder_topics[session.q_num - 1] if session.sentence_builder_topics and session.q_num <= len(session.sentence_builder_topics) else (session.selected_survey[0] if session.selected_survey else ""),
            "part": session.sentence_builder_parts[session.q_num - 1] if session.sentence_builder_parts and session.q_num <= len(session.sentence_builder_parts) else "",
            "type": session.sentence_builder_types[session.q_num - 1] if session.sentence_builder_types and session.q_num <= len(session.sentence_builder_types) else "",
            "last_session_id": session.id,
            "updated_at": datetime.utcnow().isoformat(),
        },
        merge=True,
    )
    event_metadata = _session_sentence_builder_metadata(session)
    event_metadata.update(
        {
            "mode": "sentence_builder",
            "answer": answer,
            "normalized_answer": normalized,
            "used_hint": False,
            "used_answer": False,
            "reason": "correct_word_order",
        }
    )
    save_learning_event(
        "sentence_builder_correct",
        mode="sentence_builder",
        session_id=session.id,
        metadata=event_metadata,
    )
    return True


def save_sentence_builder_review(session: OpicSession, selected: str, reason: str):
    if not firestore_db or session.is_finished:
        return False
    level_label = sentence_builder_level_label(session.practice_level)
    question_key = ""
    if session.sentence_builder_keys and session.q_num <= len(session.sentence_builder_keys):
        question_key = session.sentence_builder_keys[session.q_num - 1]
    if not question_key:
        question_key = f"{level_label}:{max(session.q_num - 1, 0)}"
    answer = ""
    if session.sentence_builder_answers and session.q_num <= len(session.sentence_builder_answers):
        answer = session.sentence_builder_answers[session.q_num - 1]
    doc_id = question_key.replace(":", "_").replace(" ", "_")[:140]
    firestore_db.collection("sentence_builder_progress").document("default_user").collection("review").document(doc_id).set(
        {
            "question_key": question_key,
            "reason": reason,
            "selected": selected,
            "answer": answer,
            "normalized_answer": normalize_sentence_builder_answer(answer),
            "question": session.current_question,
            "level": session.practice_level,
            "level_label": level_label,
            "topic": session.sentence_builder_topics[session.q_num - 1] if session.sentence_builder_topics and session.q_num <= len(session.sentence_builder_topics) else (session.selected_survey[0] if session.selected_survey else ""),
            "part": session.sentence_builder_parts[session.q_num - 1] if session.sentence_builder_parts and session.q_num <= len(session.sentence_builder_parts) else "",
            "type": session.sentence_builder_types[session.q_num - 1] if session.sentence_builder_types and session.q_num <= len(session.sentence_builder_types) else "",
            "last_session_id": session.id,
            "updated_at": datetime.utcnow().isoformat(),
        },
        merge=True,
    )
    event_type = {
        "answer_viewed": "sentence_builder_review",
        "wrong_word_order": "sentence_builder_wrong",
        "skipped": "sentence_builder_skipped",
    }.get(reason, "sentence_builder_review")
    event_metadata = _session_sentence_builder_metadata(session)
    event_metadata.update(
        {
            "mode": "sentence_builder",
            "selected": selected,
            "reason": reason,
            "used_answer": reason == "answer_viewed",
            "used_hint": reason in {"answer_viewed", "hint_used"},
        }
    )
    save_learning_event(
        event_type,
        mode="sentence_builder",
        session_id=session.id,
        metadata=event_metadata,
    )
    return True


def load_sentence_builder_review_items(limit: int = 20) -> list[dict]:
    if not firestore_db:
        return []
    docs = (
        firestore_db.collection("sentence_builder_progress")
        .document("default_user")
        .collection("review")
        .order_by("updated_at", direction=firestore.Query.ASCENDING)
        .limit(max(1, limit))
        .stream()
    )
    items: list[dict] = []
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = doc.id
        items.append(data)
    return items


def save_sentence_builder_user_quality_rating(session: OpicSession, metric: str, score: int):
    if not firestore_db or session.is_finished:
        return False
    allowed_metrics = {
        "natural_korean",
        "natural_english",
        "meaning_match",
        "opic_fit",
        "level_fit",
        "axis_fit",
    }
    metric = str(metric or "").strip()
    if metric not in allowed_metrics:
        return False
    score = max(1, min(3, int(score or 0)))
    level_label = sentence_builder_level_label(session.practice_level)
    question_key = ""
    if session.sentence_builder_keys and session.q_num <= len(session.sentence_builder_keys):
        question_key = session.sentence_builder_keys[session.q_num - 1]
    if not question_key:
        question_key = f"{level_label}:{max(session.q_num - 1, 0)}"
    answer = ""
    if session.sentence_builder_answers and session.q_num <= len(session.sentence_builder_answers):
        answer = session.sentence_builder_answers[session.q_num - 1]
    doc_id = f"{question_key}:{metric}".replace(":", "_").replace(" ", "_")[:160]
    firestore_db.collection("sentence_builder_quality_ratings").document("default_user").collection("ratings").document(doc_id).set(
        {
            "question_key": question_key,
            "metric": metric,
            "score": score,
            "answer": answer,
            "question": session.current_question,
            "level": session.practice_level,
            "level_label": level_label,
            "topic": session.sentence_builder_topics[session.q_num - 1] if session.sentence_builder_topics and session.q_num <= len(session.sentence_builder_topics) else "",
            "memory_part": session.sentence_builder_parts[session.q_num - 1] if session.sentence_builder_parts and session.q_num <= len(session.sentence_builder_parts) else "",
            "question_type": session.sentence_builder_types[session.q_num - 1] if session.sentence_builder_types and session.q_num <= len(session.sentence_builder_types) else "",
            "last_session_id": session.id,
            "updated_at": datetime.utcnow().isoformat(),
        },
        merge=True,
    )
    event_metadata = _session_sentence_builder_metadata(session)
    event_metadata.update(
        {
            "mode": "sentence_builder",
            "metric": metric,
            "score": score,
            "reason": "user_quality_rating",
            "weakness_tags": [f"quality_{metric}"] if score <= 2 else [],
        }
    )
    save_learning_event(
        "sentence_builder_quality_rating",
        mode="sentence_builder",
        session_id=session.id,
        metadata=event_metadata,
    )
    return True


def save_agent_interaction(session: OpicSession, query: str, answer: str, inferred_issue: str = ""):
    if not firestore_db or not query.strip():
        return False
    level_label = sentence_builder_level_label(session.practice_level)
    question_key = ""
    if session.sentence_builder_keys and session.q_num <= len(session.sentence_builder_keys):
        question_key = session.sentence_builder_keys[session.q_num - 1]
    doc_ref = firestore_db.collection("agent_interactions").document("default_user").collection("items").document()
    doc_ref.set(
        {
            "session_id": session.id,
            "mode": session.mode,
            "query": query.strip(),
            "answer": answer.strip(),
            "inferred_issue": inferred_issue.strip(),
            "question_key": question_key,
            "question": session.current_question,
            "level": session.practice_level,
            "level_label": level_label,
            "topic": session.sentence_builder_topics[session.q_num - 1] if session.sentence_builder_topics and session.q_num <= len(session.sentence_builder_topics) else (session.selected_survey[0] if session.selected_survey else ""),
            "memory_part": session.sentence_builder_parts[session.q_num - 1] if session.sentence_builder_parts and session.q_num <= len(session.sentence_builder_parts) else "",
            "question_type": session.sentence_builder_types[session.q_num - 1] if session.sentence_builder_types and session.q_num <= len(session.sentence_builder_types) else "",
            "created_at": datetime.utcnow().isoformat(),
        }
    )
    event_metadata = _session_sentence_builder_metadata(session) if session.mode == "sentence_builder" else {
        "q_num": session.q_num,
        "question": "" if session.is_finished else session.current_question,
        "level": session.practice_level,
        "level_label": level_label,
        "topic": session.selected_survey[0] if session.selected_survey else "",
        "question_type": "",
        "memory_part": "",
    }
    event_metadata.update(
        {
            "mode": session.mode,
            "query": query.strip(),
            "answer": answer.strip(),
            "inferred_issue": inferred_issue.strip(),
            "reason": "agent_question",
        }
    )
    save_learning_event(
        "agent_question",
        mode=session.mode,
        session_id=session.id,
        metadata=event_metadata,
    )
    return True


def load_agent_interactions(limit: int = 30) -> list[dict]:
    if not firestore_db:
        return []
    docs = (
        firestore_db.collection("agent_interactions")
        .document("default_user")
        .collection("items")
        .order_by("created_at", direction=firestore.Query.DESCENDING)
        .limit(max(1, limit))
        .stream()
    )
    items: list[dict] = []
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = doc.id
        items.append(data)
    return items


def question_report_summary_text(items: list[dict] | None) -> str:
    items = items or []
    if not items:
        return "\n".join(
            [
                "AI Tutor 질문 리포트",
                "",
                "요약",
                "- 아직 AI Tutor 질문 기록이 없습니다.",
                "",
                "안내",
                "- Sentence Builder나 Guided Practice 화면에서 AI 버튼을 눌러 문장, 단어, 표현을 질문하면 여기에 누적됩니다.",
            ]
        )

    issue_counts: dict[str, int] = {}
    topic_counts: dict[str, int] = {}
    part_counts: dict[str, int] = {}
    for item in items:
        issue = str(item.get("inferred_issue") or "general").strip() or "general"
        topic = str(item.get("topic") or "").strip()
        part = str(item.get("memory_part") or "").strip()
        issue_counts[issue] = issue_counts.get(issue, 0) + 1
        if topic:
            topic_counts[topic] = topic_counts.get(topic, 0) + 1
        if part:
            part_counts[part] = part_counts.get(part, 0) + 1

    top_issues = sorted(issue_counts.items(), key=lambda pair: pair[1], reverse=True)[:5]
    top_topics = sorted(topic_counts.items(), key=lambda pair: pair[1], reverse=True)[:3]
    top_parts = sorted(part_counts.items(), key=lambda pair: pair[1], reverse=True)[:3]

    lines = [
        "AI Tutor 질문 리포트",
        "",
        "요약",
        f"- 최근 질문 수: {len(items)}개",
        f"- 자주 물어본 지점: {', '.join(issue for issue, _ in top_issues[:3]) if top_issues else 'general'}",
    ]
    if top_topics:
        lines.append(f"- 질문이 많은 주제: {', '.join(topic for topic, _ in top_topics)}")
    if top_parts:
        lines.append(f"- 질문이 많은 구성요소: {', '.join(part for part, _ in top_parts)}")

    lines.extend(["", "약점 후보"])
    for issue, count in top_issues:
        lines.append(f"- {issue}: {count}회")

    lines.extend(["", "질문 기록"])
    for index, item in enumerate(items, start=1):
        query = " ".join(str(item.get("query") or "").split())
        answer = " ".join(str(item.get("answer") or "").split())
        issue = str(item.get("inferred_issue") or "general").strip()
        source = " ".join(str(item.get("question") or "").split())
        level = str(item.get("level_label") or "").strip()
        topic = str(item.get("topic") or "").strip()
        part = str(item.get("memory_part") or "").strip()
        meta = " · ".join(piece for piece in [level, topic, part, issue] if piece)

        lines.append("")
        lines.append(f"Q{index}. {query or '(질문 없음)'}")
        if meta:
            lines.append(f"분류: {meta}")
        if source:
            lines.append(f"당시 문항: {source}")
        lines.append(f"답변: {answer or '(답변 없음)'}")

    return "\n".join(lines)


def save_live_report(session: OpicSession, report: dict):
    session.report = report
    if not firestore_db:
        return False
    firestore_db.collection("live_opic_reports").document(session.id).set(
        {
            "session_id": session.id,
            "selected_survey": session.selected_survey,
            "selected_unexpected": session.selected_unexpected,
            "practice_level": session.practice_level,
            "level_score": session.level_score,
            "report": report,
            "rescue_events": [asdict(event) for event in session.rescue_events],
            "filler_events": [asdict(event) for event in session.filler_events],
            "silence_events": [asdict(event) for event in session.silence_events],
            "practice_feedbacks": [asdict(event) for event in session.practice_feedbacks],
            "records": [asdict(record) for record in session.records],
            "created_at": datetime.utcnow().isoformat(),
        }
    )
    firestore_db.collection("user_data").document("live_weakness_profile").set(
        {
            "latest_session_id": session.id,
            "latest_report": report,
            "latest_rescue_count": len(session.rescue_events),
            "updated_at": datetime.utcnow().isoformat(),
        },
        merge=True,
    )
    save_live_session(session)
    return True


def load_latest_live_report() -> dict | None:
    if not firestore_db:
        return None
    docs = (
        firestore_db.collection("live_opic_reports")
        .order_by("created_at", direction=firestore.Query.DESCENDING)
        .limit(1)
        .stream()
    )
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = doc.id
        return data
    return None


def load_today_live_reports() -> list[dict]:
    if not firestore_db:
        return []

    kst = timezone(timedelta(hours=9))
    now_kst = datetime.now(kst)
    start_kst = now_kst.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc_naive = start_kst.astimezone(timezone.utc).replace(tzinfo=None)
    start_iso = start_utc_naive.isoformat()

    docs = (
        firestore_db.collection("live_opic_reports")
        .where("created_at", ">=", start_iso)
        .order_by("created_at", direction=firestore.Query.DESCENDING)
        .stream()
    )
    reports = []
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = doc.id
        reports.append(data)
    return reports


KST = timezone(timedelta(hours=9))


def _recent_start_iso(days: int) -> str:
    now_kst = datetime.now(KST)
    start_kst = (now_kst - timedelta(days=max(1, days) - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start_kst.astimezone(timezone.utc).replace(tzinfo=None).isoformat()


def _parse_iso_date_kst(value: str | None):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(KST).date()


def load_weekly_live_reports(days: int = 7) -> list[dict]:
    if not firestore_db:
        return []
    docs = (
        firestore_db.collection("live_opic_reports")
        .where("created_at", ">=", _recent_start_iso(days))
        .order_by("created_at", direction=firestore.Query.DESCENDING)
        .stream()
    )
    reports = []
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = doc.id
        reports.append(data)
    return reports


def _load_weekly_sentence_builder_progress(collection_name: str, days: int = 7) -> list[dict]:
    if not firestore_db:
        return []
    docs = (
        firestore_db.collection("sentence_builder_progress")
        .document("default_user")
        .collection(collection_name)
        .where("updated_at", ">=", _recent_start_iso(days))
        .order_by("updated_at", direction=firestore.Query.DESCENDING)
        .stream()
    )
    items: list[dict] = []
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = doc.id
        items.append(data)
    return items


def load_weekly_sentence_builder_completed(days: int = 7) -> list[dict]:
    return _load_weekly_sentence_builder_progress("completed", days)


def load_weekly_sentence_builder_review(days: int = 7) -> list[dict]:
    return _load_weekly_sentence_builder_progress("review", days)


def build_weekly_report(
    reports: list[dict] | None,
    completed_items: list[dict] | None,
    review_items: list[dict] | None,
    days: int = 7,
) -> dict:
    reports = reports or []
    completed_items = completed_items or []
    review_items = review_items or []

    today = datetime.now(KST).date()
    start = today - timedelta(days=max(1, days) - 1)
    day_list = [start + timedelta(days=index) for index in range(max(1, days))]
    weekday_labels = ["월", "화", "수", "목", "금", "토", "일"]
    daily: dict[str, dict] = {
        day.isoformat(): {
            "date": day.strftime("%m/%d"),
            "label": weekday_labels[day.weekday()],
            "score": 0,
            "answered": 0,
            "completed": 0,
            "review": 0,
            "hints": 0,
            "studied": False,
        }
        for day in day_list
    }

    records: list[dict] = []
    feedbacks: list[dict] = []
    rescues: list[dict] = []
    silences: list[dict] = []
    fillers: list[dict] = []
    highest_level = 1
    weak_parts: dict[str, int] = {}
    weak_types: dict[str, int] = {}

    def add_count(bucket: dict[str, int], key: str | None):
        key = str(key or "").strip()
        if not key:
            return
        bucket[key] = bucket.get(key, 0) + 1

    for report in reports:
        report_date = _parse_iso_date_kst(report.get("created_at"))
        key = report_date.isoformat() if report_date else ""
        day_stat = daily.get(key)
        report_records = report.get("records") or []
        report_feedbacks = report.get("practice_feedbacks") or []
        report_rescues = report.get("rescue_events") or []
        report_silences = report.get("silence_events") or []
        report_fillers = report.get("filler_events") or []

        records.extend(report_records)
        feedbacks.extend(report_feedbacks)
        rescues.extend(report_rescues)
        silences.extend(report_silences)
        fillers.extend(report_fillers)
        try:
            highest_level = max(highest_level, int(report.get("practice_level", 1) or 1))
        except (TypeError, ValueError):
            pass

        if day_stat is not None:
            day_stat["answered"] += len(report_records)
            day_stat["hints"] += len(report_rescues)
            day_stat["studied"] = True

        for item in report_feedbacks:
            if not item.get("satisfied", False):
                add_count(weak_parts, item.get("practice_part"))
        for item in report_rescues:
            add_count(weak_parts, item.get("practice_part"))
            add_count(weak_types, item.get("question_type"))

    for item in completed_items:
        item_date = _parse_iso_date_kst(item.get("updated_at"))
        day_stat = daily.get(item_date.isoformat() if item_date else "")
        if day_stat is not None:
            day_stat["completed"] += 1
            day_stat["studied"] = True

    for item in review_items:
        item_date = _parse_iso_date_kst(item.get("updated_at"))
        day_stat = daily.get(item_date.isoformat() if item_date else "")
        if day_stat is not None:
            day_stat["review"] += 1
            day_stat["studied"] = True
        add_count(weak_parts, item.get("part") or item.get("memory_part"))
        add_count(weak_types, item.get("type") or item.get("question_type") or item.get("reason"))

    for day_stat in daily.values():
        score = 0
        score += min(day_stat["answered"], 3) * 12
        score += min(day_stat["completed"], 6) * 10
        score -= min(day_stat["review"], 5) * 3
        score -= min(day_stat["hints"], 5) * 2
        day_stat["score"] = max(0, min(100, score))

    satisfied_feedbacks = [item for item in feedbacks if item.get("satisfied", False)]
    quality_scores = [
        float(item.get("quality_score", 0) or 0)
        for item in satisfied_feedbacks
        if item.get("quality_score") is not None
    ]
    avg_quality = sum(quality_scores) / len(quality_scores) if quality_scores else 0.0
    completed_count = len(completed_items)
    review_count = len(review_items)
    answer_count = len(records)
    study_days = sum(1 for item in daily.values() if item["studied"])
    correct_base = completed_count + review_count
    correct_rate = int(round((completed_count / correct_base) * 100)) if correct_base else 0

    weekly_score = 0.0
    weekly_score += min(study_days / max(1, days), 1.0) * 24
    weekly_score += min(completed_count / 20, 1.0) * 30
    weekly_score += min(answer_count / 10, 1.0) * 18
    weekly_score += min(avg_quality / 3.0, 1.0) * 18
    weekly_score += min(correct_rate / 100, 1.0) * 10
    weekly_score -= min(review_count * 1.5, 14)
    weekly_score -= min(len(rescues) * 1.0, 10)
    weekly_score = int(max(0, min(100, round(weekly_score))))

    top_parts = sorted(weak_parts.items(), key=lambda pair: pair[1], reverse=True)[:5]
    top_types = sorted(weak_types.items(), key=lambda pair: pair[1], reverse=True)[:5]
    level_label = sentence_builder_level_label(highest_level)

    recommendations: list[str] = []
    if top_parts:
        recommendations.append(f"{top_parts[0][0]} 파트 문장을 짧게 3개 더 만들어서 입에 붙이세요.")
    if top_types:
        recommendations.append(f"{top_types[0][0]} 유형은 먼저 한국어 핵심 의미를 정리하고 영어 순서를 맞추는 연습이 좋습니다.")
    if review_count:
        recommendations.append("틀렸거나 힌트를 본 문항은 바로 다시 풀기보다, 오래된 순서로 섞어서 복습하세요.")
    if len(silences) or len(rescues):
        recommendations.append("막히는 구간은 완벽한 문장보다 주어와 동사를 먼저 말하는 훈련이 필요합니다.")
    if not recommendations:
        recommendations.append("이번 주 기록이 아직 적습니다. Sentence Builder 5문제부터 풀어 데이터부터 쌓아보세요.")

    if weekly_score >= 80:
        summary = "이번 주는 학습 흐름이 안정적입니다. 복습 문항만 조금 줄이면 더 좋습니다."
    elif weekly_score >= 50:
        summary = "이번 주는 기본 학습량은 확보됐습니다. 약한 파트를 반복해서 점수를 끌어올리면 됩니다."
    elif study_days:
        summary = "이번 주는 시작은 했지만 누적량이 부족합니다. 짧게라도 매일 이어가는 쪽이 좋습니다."
    else:
        summary = "이번 주 학습 기록이 아직 없습니다. 오늘 Sentence Builder 한 세트부터 시작하세요."

    return {
        "title": "주간 학습 리포트",
        "week_range": f"{start.strftime('%m/%d')} ~ {today.strftime('%m/%d')}",
        "score": weekly_score,
        "study_days": study_days,
        "goal_days": max(1, days),
        "completed_count": completed_count,
        "review_count": review_count,
        "answer_count": answer_count,
        "hint_count": len(rescues),
        "silence_count": len(silences),
        "filler_count": len(fillers),
        "correct_rate": correct_rate,
        "avg_quality": round(avg_quality, 2),
        "level_label": level_label,
        "daily": list(daily.values()),
        "weak_parts": [{"label": label, "count": count} for label, count in top_parts],
        "weak_types": [{"label": label, "count": count} for label, count in top_types],
        "recommendations": recommendations[:4],
        "summary": summary,
    }


def build_weekly_report(
    reports: list[dict] | None,
    completed_items: list[dict] | None,
    review_items: list[dict] | None,
    days: int = 7,
    profile: dict | None = None,
    recent_events: list[dict] | None = None,
) -> dict:
    reports = reports or []
    completed_items = completed_items or []
    review_items = review_items or []
    profile = profile or {}
    recent_events = recent_events or []

    today = datetime.now(KST).date()
    start = today - timedelta(days=max(1, days) - 1)
    day_list = [start + timedelta(days=index) for index in range(max(1, days))]
    weekday_labels = ["월", "화", "수", "목", "금", "토", "일"]
    daily: dict[str, dict] = {
        day.isoformat(): {
            "date": day.strftime("%m/%d"),
            "label": weekday_labels[day.weekday()],
            "score": 0,
            "answered": 0,
            "completed": 0,
            "review": 0,
            "hints": 0,
            "studied": False,
        }
        for day in day_list
    }

    records: list[dict] = []
    feedbacks: list[dict] = []
    rescues: list[dict] = []
    silences: list[dict] = []
    fillers: list[dict] = []
    highest_level = 1
    weak_parts: dict[str, int] = {}
    weak_types: dict[str, int] = {}
    weak_topics: dict[str, int] = {}
    weakness_tags: dict[str, int] = {}

    def add_count(bucket: dict[str, int], key: str | None):
        key = str(key or "").strip()
        if key:
            bucket[key] = bucket.get(key, 0) + 1

    for report in reports:
        report_date = _parse_iso_date_kst(report.get("created_at"))
        day_stat = daily.get(report_date.isoformat() if report_date else "")
        report_records = report.get("records") or []
        report_feedbacks = report.get("practice_feedbacks") or []
        report_rescues = report.get("rescue_events") or []
        report_silences = report.get("silence_events") or []
        report_fillers = report.get("filler_events") or []

        records.extend(report_records)
        feedbacks.extend(report_feedbacks)
        rescues.extend(report_rescues)
        silences.extend(report_silences)
        fillers.extend(report_fillers)
        try:
            highest_level = max(highest_level, int(report.get("practice_level", 1) or 1))
        except (TypeError, ValueError):
            pass

        if day_stat is not None:
            day_stat["answered"] += len(report_records) + len(report_feedbacks)
            day_stat["hints"] += len(report_rescues)
            day_stat["studied"] = True

        for item in report_feedbacks:
            if not item.get("satisfied", False):
                add_count(weak_parts, item.get("practice_part"))
                add_count(weak_types, item.get("question_type"))
                add_count(weak_topics, item.get("topic"))
        for item in report_rescues:
            add_count(weak_parts, item.get("practice_part"))
            add_count(weak_types, item.get("question_type"))
            add_count(weak_topics, item.get("topic"))

    for item in completed_items:
        item_date = _parse_iso_date_kst(item.get("updated_at"))
        day_stat = daily.get(item_date.isoformat() if item_date else "")
        if day_stat is not None:
            day_stat["completed"] += 1
            day_stat["studied"] = True

    for item in review_items:
        item_date = _parse_iso_date_kst(item.get("updated_at"))
        day_stat = daily.get(item_date.isoformat() if item_date else "")
        if day_stat is not None:
            day_stat["review"] += 1
            day_stat["studied"] = True
        add_count(weak_parts, item.get("part") or item.get("memory_part"))
        add_count(weak_types, item.get("type") or item.get("question_type") or item.get("reason"))
        add_count(weak_topics, item.get("topic"))

    for event in recent_events:
        for tag in event.get("weakness_tags") or []:
            add_count(weakness_tags, tag)
        if event.get("used_hint"):
            add_count(weakness_tags, "hint_dependency")
        if event.get("used_answer"):
            add_count(weakness_tags, "answer_dependency")
        add_count(weak_parts, event.get("memory_part"))
        add_count(weak_types, event.get("question_type"))
        add_count(weak_topics, event.get("topic"))

    for key, value in (profile.get("weakness_tag_counts") or {}).items():
        weakness_tags[str(key)] = max(weakness_tags.get(str(key), 0), int(value or 0))
    for key, value in (profile.get("weak_topic_counts") or {}).items():
        weak_topics[str(key)] = max(weak_topics.get(str(key), 0), int(value or 0))

    for day_stat in daily.values():
        score = 0
        score += min(day_stat["answered"], 3) * 12
        score += min(day_stat["completed"], 6) * 10
        score -= min(day_stat["review"], 5) * 3
        score -= min(day_stat["hints"], 5) * 2
        day_stat["score"] = max(0, min(100, score))

    satisfied_feedbacks = [item for item in feedbacks if item.get("satisfied", False)]
    quality_scores = [
        float(item.get("quality_score", 0) or 0)
        for item in satisfied_feedbacks
        if item.get("quality_score") is not None
    ]
    avg_quality = sum(quality_scores) / len(quality_scores) if quality_scores else 0.0
    completed_count = len(completed_items)
    review_count = len(review_items)
    answer_count = len(records)
    study_days = sum(1 for item in daily.values() if item["studied"])
    correct_base = completed_count + review_count
    correct_rate = int(round((completed_count / correct_base) * 100)) if correct_base else 0

    weekly_score = 0.0
    weekly_score += min(study_days / max(1, days), 1.0) * 24
    weekly_score += min(completed_count / 20, 1.0) * 30
    weekly_score += min(answer_count / 10, 1.0) * 18
    weekly_score += min(avg_quality / 3.0, 1.0) * 18
    weekly_score += min(correct_rate / 100, 1.0) * 10
    weekly_score -= min(review_count * 1.5, 14)
    weekly_score -= min(len(rescues) * 1.0, 10)
    weekly_score = int(max(0, min(100, round(weekly_score))))

    top_parts = sorted(weak_parts.items(), key=lambda pair: pair[1], reverse=True)[:5]
    top_types = sorted(weak_types.items(), key=lambda pair: pair[1], reverse=True)[:5]
    top_topics = sorted(weak_topics.items(), key=lambda pair: pair[1], reverse=True)[:5]
    top_tags = sorted(weakness_tags.items(), key=lambda pair: pair[1], reverse=True)[:5]
    level_label = sentence_builder_level_label(highest_level)

    tag_labels = {
        "word_order": "단어 순서",
        "near_miss": "아까운 오답",
        "spelling_precision": "세부 철자/표현",
        "hint_dependency": "힌트 의존",
        "answer_dependency": "정답 보기 의존",
        "past_tense": "과거 시제",
    }
    recommendations: list[str] = []
    if top_parts:
        recommendations.append(f"{top_parts[0][0]} 파트는 Sentence Builder로 짧게 잡고 Guided Practice에서 한 문장으로 말해 보세요.")
    if top_types:
        recommendations.append(f"{top_types[0][0]} 유형은 질문 의도와 답변 구조를 먼저 확인한 뒤 말하기로 넘어가는 편이 좋습니다.")
    if top_topics:
        recommendations.append(f"{top_topics[0][0]} 주제는 이번 주 약점으로 보입니다. 낮은 난이도부터 같은 축으로 다시 이어가세요.")
    if top_tags:
        recommendations.append(f"{tag_labels.get(top_tags[0][0], top_tags[0][0])} 약점이 반복됩니다. 다음 학습은 이 지점을 포함한 문장으로 배치하세요.")
    if review_count:
        recommendations.append("복습 문제는 오래된 순서로 섞어서 풀면 기억 고정에 더 좋습니다.")
    if len(silences) or len(rescues):
        recommendations.append("말이 막히는 구간은 긴 문장보다 주어와 동사를 먼저 말하는 훈련이 필요합니다.")
    if not recommendations:
        recommendations.append("이번 주 기록이 아직 적습니다. Sentence Builder 5문제부터 데이터를 쌓아 보세요.")

    if weekly_score >= 80:
        summary = "이번 주는 학습 흐름이 안정적입니다. 복습 문항만 조금 줄이면 다음 단계로 넘어가기 좋습니다."
    elif weekly_score >= 50:
        summary = "이번 주는 기본 학습량은 확보했습니다. 약한 파트를 반복해서 점수를 끌어올리면 됩니다."
    elif study_days:
        summary = "이번 주는 시작은 했지만 누적량이 부족합니다. 짧게라도 매일 이어가는 쪽이 좋습니다."
    else:
        summary = "이번 주 학습 기록이 아직 없습니다. 오늘 Sentence Builder 한 세트부터 시작하세요."

    return {
        "title": "주간 학습 리포트",
        "week_range": f"{start.strftime('%m/%d')} ~ {today.strftime('%m/%d')}",
        "score": weekly_score,
        "study_days": study_days,
        "goal_days": max(1, days),
        "completed_count": completed_count,
        "review_count": review_count,
        "answer_count": answer_count,
        "hint_count": len(rescues),
        "silence_count": len(silences),
        "filler_count": len(fillers),
        "correct_rate": correct_rate,
        "avg_quality": round(avg_quality, 2),
        "level_label": level_label,
        "daily": list(daily.values()),
        "weak_parts": [{"label": label, "count": count} for label, count in top_parts],
        "weak_types": [{"label": label, "count": count} for label, count in top_types],
        "weak_topics": [{"label": label, "count": count} for label, count in top_topics],
        "weakness_tags": [{"label": tag_labels.get(label, label), "count": count} for label, count in top_tags],
        "recommendations": recommendations[:4],
        "summary": summary,
    }


def _date_in_range(item_date, start, end) -> bool:
    return bool(item_date and start <= item_date <= end)


def _item_kst_date(item: dict, fields: tuple[str, ...]):
    for field in fields:
        parsed = _parse_iso_date_kst(item.get(field))
        if parsed:
            return parsed
    return None


def _period_learning_stats(
    reports: list[dict] | None,
    completed_items: list[dict] | None,
    review_items: list[dict] | None,
    start,
    end,
) -> dict:
    reports = reports or []
    completed_items = completed_items or []
    review_items = review_items or []
    records: list[dict] = []
    feedbacks: list[dict] = []
    rescues: list[dict] = []
    silences: list[dict] = []
    fillers: list[dict] = []
    studied_dates: set[str] = set()

    for report in reports:
        report_date = _parse_iso_date_kst(report.get("created_at"))
        if not _date_in_range(report_date, start, end):
            continue
        studied_dates.add(report_date.isoformat())
        records.extend(report.get("records") or [])
        feedbacks.extend(report.get("practice_feedbacks") or [])
        rescues.extend(report.get("rescue_events") or [])
        silences.extend(report.get("silence_events") or [])
        fillers.extend(report.get("filler_events") or [])

    completed_count = 0
    for item in completed_items:
        item_date = _item_kst_date(item, ("updated_at", "created_at"))
        if _date_in_range(item_date, start, end):
            completed_count += 1
            studied_dates.add(item_date.isoformat())

    review_count = 0
    for item in review_items:
        item_date = _item_kst_date(item, ("updated_at", "created_at"))
        if _date_in_range(item_date, start, end):
            review_count += 1
            studied_dates.add(item_date.isoformat())

    satisfied_feedbacks = [item for item in feedbacks if item.get("satisfied", False)]
    quality_scores = [
        float(item.get("quality_score", 0) or 0)
        for item in satisfied_feedbacks
        if item.get("quality_score") is not None
    ]
    avg_quality = sum(quality_scores) / len(quality_scores) if quality_scores else 0.0
    correct_base = completed_count + review_count
    correct_rate = int(round((completed_count / correct_base) * 100)) if correct_base else 0
    period_days = max(1, (end - start).days + 1)

    score = 0.0
    score += min(len(studied_dates) / period_days, 1.0) * 24
    score += min(completed_count / max(5, period_days * 3), 1.0) * 30
    score += min(len(records) / max(3, period_days * 2), 1.0) * 18
    score += min(avg_quality / 3.0, 1.0) * 18
    score += min(correct_rate / 100, 1.0) * 10
    score -= min(review_count * 1.5, 14)
    score -= min(len(rescues) * 1.0, 10)

    return {
        "score": int(max(0, min(100, round(score)))),
        "study_days": len(studied_dates),
        "completed_count": completed_count,
        "review_count": review_count,
        "answer_count": len(records),
        "hint_count": len(rescues),
        "silence_count": len(silences),
        "filler_count": len(fillers),
        "correct_rate": correct_rate,
        "avg_quality": round(avg_quality, 2),
    }


def _improvement_percent(current: int | float, previous: int | float) -> int:
    current = float(current or 0)
    previous = float(previous or 0)
    if previous <= 0:
        return 100 if current > 0 else 0
    return int(round(((current - previous) / previous) * 100))


def build_daily_report(
    reports: list[dict] | None,
    completed_items: list[dict] | None,
    review_items: list[dict] | None,
) -> dict:
    today = datetime.now(KST).date()
    yesterday = today - timedelta(days=1)
    last_week_start = today - timedelta(days=7)
    today_stats = _period_learning_stats(reports, completed_items, review_items, today, today)
    yesterday_stats = _period_learning_stats(reports, completed_items, review_items, yesterday, yesterday)
    previous_daily_scores = [
        _period_learning_stats(
            reports,
            completed_items,
            review_items,
            last_week_start + timedelta(days=index),
            last_week_start + timedelta(days=index),
        )["score"]
        for index in range(7)
    ]
    previous_week_average = int(round(sum(previous_daily_scores) / len(previous_daily_scores))) if previous_daily_scores else 0
    vs_yesterday = _improvement_percent(today_stats["score"], yesterday_stats["score"])
    vs_week_avg = _improvement_percent(today_stats["score"], previous_week_average)
    comparison_text = (
        "오늘 학습 기록이 아직 적어요. 한 문제만 풀어도 Daily Report가 채워집니다."
        if today_stats["score"] <= 0
        else f"어제보다 {vs_yesterday:+d}% 변화했고, 지난 7일 평균보다 {vs_week_avg:+d}% 변화했어요."
    )
    return {
        "title": "Daily Report",
        "week_range": today.strftime("%m/%d"),
        "score": today_stats["score"],
        "study_days": 1 if today_stats["study_days"] else 0,
        "goal_days": 1,
        "completed_count": today_stats["completed_count"],
        "review_count": today_stats["review_count"],
        "answer_count": today_stats["answer_count"],
        "hint_count": today_stats["hint_count"],
        "silence_count": today_stats["silence_count"],
        "filler_count": today_stats["filler_count"],
        "correct_rate": today_stats["correct_rate"],
        "avg_quality": today_stats["avg_quality"],
        "level_label": "",
        "daily": [
            {
                "date": today.strftime("%m/%d"),
                "label": "오늘",
                "score": today_stats["score"],
                "answered": today_stats["answer_count"],
                "completed": today_stats["completed_count"],
                "review": today_stats["review_count"],
                "hints": today_stats["hint_count"],
                "studied": bool(today_stats["study_days"]),
            }
        ],
        "weak_parts": [],
        "weak_types": [],
        "weak_topics": [],
        "weakness_tags": [],
        "next_route": [],
        "recommendations": [
            "오늘 점수가 낮으면 Sentence Builder 5문제부터 채워보세요.",
            "힌트를 많이 봤다면 같은 문장을 다시 한 번 말해보는 게 좋습니다.",
        ],
        "summary": comparison_text,
        "comparison_text": comparison_text,
        "previous_day_score": yesterday_stats["score"],
        "previous_week_average_score": previous_week_average,
        "improvement_vs_yesterday_percent": vs_yesterday,
        "improvement_vs_last_week_avg_percent": vs_week_avg,
    }


def attach_weekly_comparison(
    report: dict,
    reports: list[dict] | None,
    completed_items: list[dict] | None,
    review_items: list[dict] | None,
    days: int = 7,
) -> dict:
    today = datetime.now(KST).date()
    previous_end = today - timedelta(days=max(1, days))
    previous_start = previous_end - timedelta(days=max(1, days) - 1)
    previous = _period_learning_stats(reports, completed_items, review_items, previous_start, previous_end)
    current_score = int(report.get("score") or 0)
    previous_score = int(previous.get("score") or 0)
    delta = _improvement_percent(current_score, previous_score)
    report["previous_week_score"] = previous_score
    report["improvement_vs_last_week_percent"] = delta
    report["comparison_text"] = (
        f"지난주보다 {delta:+d}% 변화했어요."
        if current_score > 0 or previous_score > 0
        else "지난주와 이번 주 모두 기록이 적어요. 이번 주 학습 기록을 먼저 쌓아보세요."
    )
    return report


def build_daily_avatar_status(reports: list[dict] | None, avatar: dict) -> dict:
    reports = reports or []
    records = []
    feedbacks = []
    rescues = []
    silences = []
    fillers = []
    highest_level = 1

    for report in reports:
        records.extend(report.get("records") or [])
        feedbacks.extend(report.get("practice_feedbacks") or [])
        rescues.extend(report.get("rescue_events") or [])
        silences.extend(report.get("silence_events") or [])
        fillers.extend(report.get("filler_events") or [])
        try:
            highest_level = max(highest_level, int(report.get("practice_level", 1) or 1))
        except (TypeError, ValueError):
            pass

    record_count = len(records)
    satisfied_feedbacks = [item for item in feedbacks if item.get("satisfied")]
    satisfied_ratio = len(satisfied_feedbacks) / len(feedbacks) if feedbacks else (1.0 if record_count else 0.0)
    quality_scores = [
        float(item.get("quality_score", 0) or 0)
        for item in satisfied_feedbacks
        if item.get("quality_score") is not None
    ]
    avg_quality = sum(quality_scores) / len(quality_scores) if quality_scores else 0.0

    score = 0.0
    score += min(record_count, 4) * 10
    score += satisfied_ratio * 30
    score += min(avg_quality / 3.0, 1.0) * 25
    score += min(max(highest_level - 1, 0) * 5, 10)
    score -= min(len(rescues) * 3, 18)
    score -= min(len(silences) * 2, 12)
    score = int(max(0, min(100, round(score))))

    if record_count == 0:
        mood = "sad"
        message = "아직 오늘 연습 기록이 없어요. 짧게 한 토픽만 시작해도 Eva가 힘을 낼 거예요."
    elif score >= 80:
        mood = "proud"
        message = "오늘 흐름이 아주 좋아요. 답변 완성도와 지속력이 모두 안정적이에요."
    elif score >= 55:
        mood = "happy"
        message = "오늘 연습이 잘 쌓이고 있어요. 이 흐름으로 한 토픽만 더 이어가면 좋아요."
    elif score >= 25:
        mood = "encouraging"
        message = "조금 막힌 부분은 있었지만 충분히 좋아지고 있어요. 짧은 답변부터 다시 이어가요."
    else:
        mood = "sad"
        message = "오늘은 아직 말하기 흐름이 약해요. 쉬운 질문 하나로 워밍업해보세요."

    return {
        "mood": mood,
        "score": score,
        "message": message,
        "avatar": avatar,
        "metrics": {
            "report_count": len(reports),
            "record_count": record_count,
            "feedback_count": len(feedbacks),
            "satisfied_count": len(satisfied_feedbacks),
            "rescue_count": len(rescues),
            "silence_count": len(silences),
            "filler_count": len(fillers),
            "avg_quality": round(avg_quality, 2),
            "highest_level": highest_level,
        },
    }


def report_summary_text(data: dict | None) -> str:
    if not data:
        return "아직 연습 리포트가 없습니다.\n\n연습모드에서 토픽 하나를 완료하면 이곳에 결과가 표시됩니다."

    feedbacks = data.get("practice_feedbacks") or []
    rescues = data.get("rescue_events") or []
    silences = data.get("silence_events") or []
    fillers = data.get("filler_events") or []
    records = data.get("records") or []
    level = data.get("practice_level", 1)
    topics = data.get("selected_survey") or []
    topic = topics[0] if topics else "recent topic"

    weak_parts: dict[str, int] = {}
    for item in feedbacks:
        if not item.get("satisfied", False):
            part = item.get("practice_part") or "UNKNOWN"
            weak_parts[part] = weak_parts.get(part, 0) + 1
    for item in rescues:
        part = item.get("practice_part") or item.get("question_type", "UNKNOWN")
        weak_parts[part] = weak_parts.get(part, 0) + 1

    top_weak = sorted(weak_parts.items(), key=lambda pair: pair[1], reverse=True)[:3]
    avg_quality = 0.0
    scored = [item.get("quality_score", 0) for item in feedbacks if item.get("satisfied", False)]
    if scored:
        avg_quality = sum(scored) / len(scored)

    longest_silence = 0.0
    if silences:
        longest_silence = max(float(item.get("silence_seconds", 0) or 0) for item in silences)

    lines = [
        "오늘의 연습 요약",
        "",
        f"토픽: {topic}",
        f"현재 레벨: L{level}",
        f"완료한 답변 수: {len(records)}",
        f"평균 답변 품질: {avg_quality:.1f}/3",
        "",
        "말하기 흐름",
        f"힌트 사용: {len(rescues)}회",
        f"막힌 구간: {len(silences)}회",
        f"가장 긴 침묵: {longest_silence:.1f}초",
        f"필러 감지: {len(fillers)}회",
        "",
        "약점 포인트",
    ]
    if top_weak:
        lines.extend([f"- {part}: {count}회 보완 필요" for part, count in top_weak])
    else:
        lines.append("- 아직 뚜렷한 약점이 없습니다.")

    recommendation = "WHY 파트에서 because + 개인적인 이유 한 문장을 연습하세요."
    if top_weak:
        part = top_weak[0][0]
        if "BODY" in part:
            recommendation = "BODY 파트에서 언제, 어디서, 누구와, 무슨 일이 있었는지 한 번에 말하는 연습을 하세요."
        elif "CONCLUSION" in part:
            recommendation = "CONCLUSION 파트에서 마지막 한 문장으로 개인적인 의미를 정리하는 연습을 하세요."
        elif "FEELING" in part:
            recommendation = "FEELING 파트에서 감정 단어 하나와 그 이유를 함께 말하는 연습을 하세요."

    lines.extend(["", "추천 훈련", f"- {recommendation}"])
    return "\n".join(lines)


def save_opic_sb_session_data(session_id: str, opic_sb_data: list):
    if not firestore_db:
        return
    try:
        firestore_db.collection("live_opic_sessions").document(session_id).update({
            "opic_sb_data": opic_sb_data
        })
    except Exception as e:
        print(f"[save_opic_sb_session_data] Error saving data for {session_id}: {e}", flush=True)
