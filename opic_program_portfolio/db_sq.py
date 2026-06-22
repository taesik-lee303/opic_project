import os
try:
    import streamlit as st
except ImportError:
    class _StreamlitShim:
        @staticmethod
        def toast(message):
            print(message)

        @staticmethod
        def caption(message):
            print(message)

        @staticmethod
        def cache_data(*args, **kwargs):
            def decorator(func):
                func.clear = lambda: None
                return func
            return decorator

    st = _StreamlitShim()
from datetime import datetime
import firebase_admin
from firebase_admin import credentials, firestore
try:
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
except ImportError:
    Credentials = None
    build = None
    MediaFileUpload = None

# --- Firebase DB 초기화 ---
if not firebase_admin._apps:
    try:
        firebase_key_path = "firebase_key.json" if os.path.exists("firebase_key.json") else os.path.join("api", "firebase_key.json")
        cred = credentials.Certificate(firebase_key_path)
        firebase_admin.initialize_app(cred)
    except Exception as e:
        pass
firestore_db = firestore.client() if firebase_admin._apps else None

# --- 구글 드라이브 동기화 ---
DRIVE_FILE_ID = "1mGoy45BnjV3FnIDWQodekdWXFuAsBatM"

def sync_to_drive(backup_filename):
    try:
        if not Credentials or not build or not MediaFileUpload:
            st.toast("Google Drive dependency is not installed. Drive backup was skipped.")
            return
        if not os.path.exists("drive_key.json"):
            st.toast("⚠️ drive_key.json 파일이 없습니다. 드라이브 업로드를 생략합니다.")
            return
        creds = Credentials.from_service_account_file('drive_key.json', scopes=['https://www.googleapis.com/auth/drive'])
        service = build('drive', 'v3', credentials=creds)
        
        media = MediaFileUpload(backup_filename, mimetype='text/markdown', resumable=True)
        service.files().update(fileId=DRIVE_FILE_ID, media_body=media).execute()
    except Exception as e:
        st.toast(f"⚠️ 구글 드라이브 백업 실패: {e}")

# --- Firebase 연동 함수들 ---
def load_failed_questions():
    if firestore_db:
        try:
            doc = firestore_db.collection("user_data").document("failed_questions").get()
            if doc.exists:
                return doc.to_dict()
        except Exception as e:
            st.toast(f"🔥 오답 노트 불러오기 오류: {e}")
    return {}

def save_failed_questions(fqb):
    if firestore_db:
        try:
            firestore_db.collection("user_data").document("failed_questions").set(fqb)
        except Exception as e:
            st.toast(f"🔥 오답 노트 저장 오류: {e}")

def load_user_profile():
    if firestore_db:
        try:
            doc = firestore_db.collection("user_data").document("profile").get()
            if doc.exists:
                return doc.to_dict()
        except Exception as e:
            st.toast(f"🔥 프로필 불러오기 오류: {e}")
    return {}

def save_user_profile(weaknesses):
    if firestore_db:
        try:
            firestore_db.collection("user_data").document("profile").set({"weaknesses": weaknesses})
        except Exception as e:
            st.toast(f"🔥 프로필 저장 오류: {e}")

def load_user_scripts():
    if firestore_db:
        try:
            doc = firestore_db.collection("user_data").document("scripts").get()
            if doc.exists:
                return doc.to_dict()
        except: pass
    return {}

def save_user_scripts(scripts):
    if firestore_db:
        try:
            firestore_db.collection("user_data").document("scripts").set(scripts)
        except: pass

def load_user_level():
    if firestore_db:
        try:
            doc = firestore_db.collection("user_data").document("level").get()
            if doc.exists:
                return doc.to_dict()
        except: pass
    return {"current_level": "IM2", "success_count": 0}

def save_user_level(level_data):
    if firestore_db:
        try:
            firestore_db.collection("user_data").document("level").set(level_data)
        except: pass

def load_flow_outlines():
    if firestore_db:
        try:
            doc = firestore_db.collection("user_data").document("flow_outlines").get()
            if doc.exists:
                return doc.to_dict()
        except Exception as e:
            st.toast(f"🔥 흐름 암기 자료 불러오기 오류: {e}")
    return {}

def save_flow_outlines(outlines):
    if firestore_db:
        try:
            firestore_db.collection("user_data").document("flow_outlines").set(outlines)
        except Exception as e:
            st.toast(f"🔥 흐름 암기 자료 저장 오류: {e}")

def load_chunk_bank():
    if firestore_db:
        try:
            doc = firestore_db.collection("user_data").document("chunk_bank").get()
            if doc.exists:
                data = doc.to_dict()
                chunks = data.get("chunks", [])
                return chunks if isinstance(chunks, list) else []
        except Exception as e:
            st.toast(f"청크 은행 불러오기 오류: {e}")
    return []

def save_chunk_bank(chunks):
    if firestore_db:
        try:
            firestore_db.collection("user_data").document("chunk_bank").set({
                "chunks": chunks,
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            })
        except Exception as e:
            st.toast(f"청크 은행 저장 오류: {e}")

def load_learning_db():
    if firestore_db:
        try:
            # 불필요한 전체 로드를 막기 위해 최신 데이터 50개만 가져오도록 최적화
            docs = firestore_db.collection("learning_quizzes").limit(50).stream()
            return {"quizzes": [doc.to_dict() for doc in docs]}
        except Exception as e:
            st.toast(f"🔥 DB 불러오기 오류: {e}")
    return {"quizzes": []}

def save_learning_db(db):
    if firestore_db:
        try:
            for quiz in db["quizzes"]:
                firestore_db.collection("learning_quizzes").document(quiz["id"]).set(quiz)
        except Exception as e:
            st.toast(f"🔥 DB 저장 오류: {e}")

def save_mastered_sentence(topic, level, ko, en):
    if firestore_db:
        try:
            doc_ref = firestore_db.collection("mastered_storylines").document(topic)
            doc_ref.set({
                level: firestore.ArrayUnion([{
                    "ko": ko,
                    "en": en,
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                }])
            }, merge=True)
        except Exception as e:
            st.toast(f"🔥 마스터 문장 저장 오류: {e}")

def load_vocabulary():
    if firestore_db:
        try:
            doc = firestore_db.collection("user_data").document("vocabulary").get()
            if doc.exists:
                return doc.to_dict().get("words", [])
        except Exception as e:
            st.toast(f"🔥 단어장 불러오기 오류: {e}")
    return []

def save_vocabulary(words):
    if firestore_db:
        try:
            firestore_db.collection("user_data").document("vocabulary").set({"words": words})
        except Exception as e:
            st.toast(f"🔥 단어장 저장 오류: {e}")

@st.cache_data(show_spinner=False, ttl=300) # 5분간 캐시 유지
def get_legacy_reports(limit=10):
    if firestore_db:
        try:
            reports = firestore_db.collection("legacy_reports").order_by("uploaded_at", direction=firestore.Query.DESCENDING).limit(limit).stream()
            return [doc.to_dict() for doc in reports]
        except Exception as e:
            st.caption(f"기록 로드 실패: {e}")
    return []

def save_legacy_report(report_filename, report_content):
    if firestore_db:
        try:
            firestore_db.collection("legacy_reports").document(report_filename).set({
                "filename": report_filename,
                "content": report_content,
                "uploaded_at": firestore.SERVER_TIMESTAMP
            })
            # 새 리포트가 추가되었으므로 리포트 목록 캐시를 비워줌
            get_legacy_reports.clear()
            return True
        except Exception as e:
            st.toast(f"🔥 리포트 자동 저장 오류: {e}")
    return False
