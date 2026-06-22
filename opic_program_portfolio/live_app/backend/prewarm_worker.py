import asyncio
import copy
import uuid

from .opic_session import create_session, fallback_questions
from .question_generator import generate_rich_mock_questions
from .opic_sb_generator import prefetch_opic_sentence_builder_data
from .live_store import save_live_session, load_user_learning_profile, DEFAULT_USER_ID, load_selected_avatar, load_live_session

PREWARMED_SESSIONS = []

async def prewarm_opic_sb_queue():
    print("[Prewarm] Background worker started.", flush=True)
    while True:
        # Keep 1 prewarmed session in the queue
        if len(PREWARMED_SESSIONS) < 1:
            try:
                print(f"[Prewarm] Generating reserve session...", flush=True)
                # Load user preferences
                profile = load_user_learning_profile(DEFAULT_USER_ID)
                level_label = str(profile.get("estimated_level") or "IM2")
                level_map = {"IM2": 1, "IM3": 2, "IH": 3, "AL": 4}
                practice_level = level_map.get(level_label, 1)
                avatar_id = str(load_selected_avatar() or "teacher_a")
                
                dummy_id = f"prewarm-{uuid.uuid4()}"
                session = create_session(mode="opic_sentence_builder", practice_level=practice_level)
                session.id = dummy_id
                session.avatar_id = avatar_id
                session.q_num = 1
                setattr(session, "opic_sb_current_sentence_index", 0)
                
                # 1. Generate 15 questions
                try:
                    session.questions = await asyncio.to_thread(generate_rich_mock_questions, session)
                except Exception as exc:
                    print(f"[Prewarm] Questions generation failed: {exc}", flush=True)
                    session.questions = fallback_questions(session)
                    
                # Save dummy session to DB so prefetch can work
                save_live_session(session)
                
                # 2. Start prefetching the tokens for q_num=1
                asyncio.create_task(prefetch_opic_sentence_builder_data(dummy_id))
                
                # Wait for q_num=1 to be ready (timeout after 25s)
                ready = False
                for _ in range(50):
                    updated_session = await asyncio.to_thread(load_live_session, dummy_id)
                    if updated_session and any(item.get("q_num") == 1 for item in updated_session.opic_sb_data):
                        session = updated_session
                        ready = True
                        break
                    await asyncio.sleep(0.5)
                
                if ready:
                    PREWARMED_SESSIONS.append(session)
                    print(f"[Prewarm] Reserve session ready. Queue size: {len(PREWARMED_SESSIONS)}", flush=True)
                else:
                    print(f"[Prewarm] Timed out waiting for q_num=1 generation.", flush=True)
                    
            except Exception as e:
                print(f"[Prewarm] Exception in prewarm loop: {e}", flush=True)
        
        # Sleep before checking again
        await asyncio.sleep(5)

def consume_prewarmed_session(mode: str, practice_level: int) -> tuple[list[str], list[dict]] | None:
    """Returns (questions, opic_sb_data) if a suitable prewarmed session exists, else None."""
    if mode != "opic_sentence_builder":
        return None
    
    # Try to find exact practice level match
    for i, s in enumerate(PREWARMED_SESSIONS):
        if s.practice_level == practice_level:
            popped = PREWARMED_SESSIONS.pop(i)
            print(f"[Prewarm] Consumed prewarmed session (exact match) for level {practice_level}.", flush=True)
            return copy.deepcopy(popped.questions), copy.deepcopy(popped.opic_sb_data)
            
    # If no exact match, just return whatever is available
    if PREWARMED_SESSIONS:
        popped = PREWARMED_SESSIONS.pop(0)
        print(f"[Prewarm] Consumed prewarmed session (fallback match) for level {popped.practice_level}.", flush=True)
        return copy.deepcopy(popped.questions), copy.deepcopy(popped.opic_sb_data)
        
    return None
