import os
import json
import asyncio
import edge_tts
import streamlit as st

@st.cache_data(show_spinner=False, max_entries=50)
def get_tts_audio(text, voice="en-US-AriaNeural"):
    async def _generate():
        communicate = edge_tts.Communicate(text, voice)
        audio_data = b""
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_data += chunk["data"]
        return audio_data
    return asyncio.run(_generate())

def save_session_state():
    state = {
        "q_num": st.session_state.q_num,
        "records": st.session_state.records,
        "selected_survey": st.session_state.selected_survey,
        "selected_unexpected": st.session_state.selected_unexpected,
        "backup_filename": st.session_state.backup_filename
    }
    with open("opic_state.json", "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def clear_session_state():
    if os.path.exists("opic_state.json"):
        os.remove("opic_state.json")
    if os.path.exists("auth_state.json"):
        os.remove("auth_state.json")

def get_question_info(q_num):
    if q_num == 1: return "Self-Introduction", "Self-Intro", False
    elif q_num in [2, 3, 4]: return ["Description", "Habit", "Past Experience"][q_num-2], st.session_state.selected_survey[0], False
    elif q_num in [5, 6, 7]: return ["Description", "Habit", "Past Experience"][q_num-5], st.session_state.selected_survey[1], False
    elif q_num in [8, 9, 10]: return ["Description", "Past Experience", "Unexpected Incident"][q_num-8], st.session_state.selected_unexpected[0], True
    elif q_num in [11, 12, 13]: return ["Role-play: Ask", "Role-play: Resolve", "Role-play: Similar Experience"][q_num-11], st.session_state.selected_survey[2], False
    elif q_num in [14, 15]: return ["Comparison", "Current Issue"][q_num-14], st.session_state.selected_unexpected[1], True
    return "General", "General", False