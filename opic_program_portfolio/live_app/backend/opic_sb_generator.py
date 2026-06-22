import asyncio
import json
from ai_engine import generate_with_fallback
from .opic_session import OpicSession, get_question_info
from .live_store import load_live_session, save_live_session

async def prefetch_opic_sentence_builder_data(session_id: str, sessions_cache: dict = None):
    try:
        print(f"[opic_sb] Task started for session_id={session_id}", flush=True)

        session = await asyncio.to_thread(load_live_session, session_id)
        if not session:
            print(f"[opic_sb] Session {session_id} not found in load_live_session!", flush=True)
            return
        if session.mode != "opic_sentence_builder":
            print(f"[opic_sb] Session mode is {session.mode}, not opic_sentence_builder!", flush=True)
            return

        level_map = {1: "IM2", 2: "IM3", 3: "IH", 4: "AL"}
        level_label = level_map.get(session.practice_level, "IM2")

        for q_num in range(1, 15):
            print(f"[opic_sb] Loop start for q_num={q_num}", flush=True)
            # Refresh session to not overwrite other concurrent updates
            session = await asyncio.to_thread(load_live_session, session_id)
            if not session:
                print(f"[opic_sb] Session {session_id} lost during loop for q_num={q_num}!", flush=True)
                break
                
            # Check if already generated
            if any(item.get("q_num") == q_num for item in session.opic_sb_data):
                print(f"[opic_sb] q_num={q_num} already generated. Skipping.", flush=True)
                continue

            question_type, topic, _ = get_question_info(session, q_num)
            question_text = session.questions[q_num - 1] if q_num <= len(session.questions) else "Fallback question"

            sys_inst = f"""You are an expert OPIc tutor.
The user is aiming for {level_label} level.
You need to generate a 6-sentence response answering the given OPIc question.
The structure MUST follow exactly 6 parts: WHAT, FEELING, WHY, BODY1, BODY2, CONCLUSION.

You MUST output ONLY a valid JSON Array. Do not include any markdown formatting like ```json.
The JSON MUST follow this exact structure as a list of objects (DO NOT wrap it in a dictionary).
CRITICAL RULE FOR TOKENS: The `tokens` array MUST contain every single word of the `english` sentence without omitting anything. You should group words into 3-4 natural chunks.

Example format:
[
  {{
    "part": "WHAT",
    "korean": "저는 어제 친구와 함께 새로운 카페에 갔습니다.",
    "english": "Yesterday, I went to a new cafe with my friend.",
    "tokens": ["Yesterday,", "I went to", "a new cafe", "with my friend."]
  }},
  {{
    "part": "FEELING",
    "korean": "...",
    "english": "...",
    "tokens": ["...", "..."]
  }}
]
"""

            prompt = f"""<QUESTION>\n{question_text}\n</QUESTION>"""
            
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    from functools import partial
                    print(f"[opic_sb] Debug: Attempt {attempt} starting for q_num={q_num}", flush=True)
                    func = partial(
                        generate_with_fallback,
                        contents=prompt,
                        system_instruction=sys_inst,
                        use_rag=False,
                        config={"temperature": 0.4 + (attempt * 0.2), "max_output_tokens": 2048, "response_mime_type": "application/json"}
                    )
                    print(f"[opic_sb] Debug: Calling asyncio.to_thread for q_num={q_num}", flush=True)
                    response = await asyncio.to_thread(func)
                    print(f"[opic_sb] Debug: Returned from asyncio.to_thread for q_num={q_num}", flush=True)
                    
                    # parse JSON
                    text = response.text.strip()
                    if text.startswith("```json"):
                        text = text[7:]
                    if text.endswith("```"):
                        text = text[:-3]
                    
                    print(f"\n\n🔥🔥🔥 [LLM이 만든 원본 데이터 시작] 🔥🔥🔥\n{text}\n🔥🔥🔥 [원본 데이터 끝] 🔥🔥🔥\n\n", flush=True)
                    
                    data = json.loads(text.strip())
                    
                    # Verify structure (relaxed check)
                    if isinstance(data, list) and len(data) > 2:
                        q_data = {
                            "q_num": q_num,
                            "topic": topic,
                            "question_type": question_type,
                            "question": question_text,
                            "sentences": data
                        }
                        
                        # Append to session
                        session = await asyncio.to_thread(load_live_session, session_id)
                        if not session:
                            break
                        
                        # Double check if another thread already generated it
                        if not any(item.get("q_num") == q_num for item in session.opic_sb_data):
                            session.opic_sb_data.append(q_data)
                            from .live_store import save_opic_sb_session_data
                            await asyncio.to_thread(save_opic_sb_session_data, session_id, session.opic_sb_data)
                            
                            if sessions_cache is not None and session_id in sessions_cache:
                                sessions_cache[session_id].opic_sb_data = list(session.opic_sb_data)

                            print(f"[opic_sb] Generated q_num={q_num} for session={session_id}", flush=True)
                        break # Success, break out of retry loop
                    else:
                        print(f"[opic_sb] Invalid data format for q_num={q_num}: {text}", flush=True)
                except Exception as exc:
                    print(f"[opic_sb] Failed to generate q_num={q_num} (attempt {attempt+1}): {exc}", flush=True)
                    
                await asyncio.sleep(1) # Small delay before retry
            else:
                # If all retries failed, insert a fallback so the UI doesn't hang!
                print(f"[opic_sb] All retries failed for q_num={q_num}. Inserting fallback.", flush=True)
                fallback_data = {
                    "q_num": q_num,
                    "topic": topic,
                    "question_type": question_type,
                    "question": question_text,
                    "sentences": [
                        {
                            "part": "ERROR",
                            "korean": "문제를 생성하는 데 실패했습니다. 다음 문제로 넘어가주세요.",
                            "english": "Failed to generate question.",
                            "tokens": ["Failed", "to", "generate", "question."]
                        }
                    ]
                }
                session = await asyncio.to_thread(load_live_session, session_id)
                if session and not any(item.get("q_num") == q_num for item in session.opic_sb_data):
                    session.opic_sb_data.append(fallback_data)
                    from .live_store import save_opic_sb_session_data
                    await asyncio.to_thread(save_opic_sb_session_data, session_id, session.opic_sb_data)
                    
                    if sessions_cache is not None and session_id in sessions_cache:
                        sessions_cache[session_id].opic_sb_data = list(session.opic_sb_data)

            await asyncio.sleep(1) # Small delay to avoid rate limits
    except Exception as fatal_e:
        import traceback
        traceback.print_exc()
        print(f"[opic_sb] FATAL ERROR in prefetch task: {fatal_e}", flush=True)
