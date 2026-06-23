# 🚀 OPIc Live (실시간 AI OPIc 코칭 플랫폼)

**OPIc Live**는 단순히 정해진 퀴즈를 푸는 앱을 넘어, 실시간 음성 대화와 맞춤형 상태 관리를 통해 유기적인 영어 회화 학습 사이클을 제공하는 **AI OPIc 코칭 플랫폼**입니다. 
한국인 영어 학습자의 발화 패턴을 분석하고, 실시간 피드백 및 맞춤형 훈련(RAG 활용)을 통해 실제 OPIc 시험에서의 등급 상승을 돕습니다.

https://github.com/taesik-lee303/opic_project/edit/main/
---

## 🏗️ 1. 아키텍처 개요 (Architecture Overview)

무겁고 동기적인 기존 웹 앱 구조를 탈피하여, 모바일 환경에 최적화된 **비동기 실시간 음성/텍스트 통신 구조**로 설계되었습니다.

* **Client (Android):** Kotlin, Jetpack Compose UI, OkHttp WebSocket 통신, 로컬 마이크/스피커 제어 (PCM16)
* **Backend (FastAPI):** Python, 실시간 WebSocket 라우팅, 비동기 상태 관리 (`OpicSession`)
* **AI Engine (GCP):** Gemini 2.5 Flash/Pro, Gemini Live (실시간 음성), Vertex AI Search (RAG)
* **Database:** Google Cloud Firestore (유저 프로필, 세션 기록, 상점 재화 관리)

```mermaid
flowchart TD
    A[Android Client] <-->|"WebSocket (PCM16 Audio & JSON)"| B(FastAPI Backend)
    B <--> C[(Firestore DB)]
    B <-->|"Gemini Live API"| D[Gemini 2.5 Engine]
    B <-->|"Vertex AI Search"| E[OPIc RAG Knowledge]
```

---

## 💡 2. 본인 기여 핵심 코드 및 기능

### 2.1 비동기 기반의 실시간 세션 관리 (`main.py`, `opic_session.py`)
- **역할:** FastAPI의 WebSocket 엔드포인트를 활용하여 안드로이드 클라이언트와 실시간 양방향 통신 구현.
- **성과:** 유저의 세션 상태(문제 번호, 훈련 모드, 오디오 이벤트 기록 등)를 `OpicSession` 데이터 클래스로 메모리상에서 안전하게 관리하며, 상태 전이(State Machine)를 완벽하게 제어합니다.

### 2.2 AI 코치의 두뇌 및 맞춤형 처방 (`coach_brain.py`, `ai_engine.py`)
- **역할:** 단순 프롬프트 전달을 넘어, 유저의 `learning_profile` DB 데이터를 분석하여 홈 화면에 맞춤형 학습 플랜(`CoachTodayPlan`)을 생성.
- **성과:** OPIc 교재 가이드라인이 담긴 Vertex AI Search(RAG)를 연동하여, AI의 할루시네이션(거짓 정보)을 방지하고 정확한 문법 및 표현 피드백을 제공합니다.

### 2.3 게임 경제 시스템 연동 (`live_store.py`)
- **역할:** 유저의 학습 성취도(정답 여부 등)에 따라 Star Point(재화)를 부여하고, 아바타 해금(Inventory) 상태를 Firestore와 실시간으로 동기화.

### 2.4 안드로이드 단방향 아키텍처 (MVI/MVVM)
- **역할:** `OpicLiveViewModel.kt`에서 `OpicLiveUiState` StateFlow를 중앙 관리.
- **성과:** 서버에서 수신되는 비동기 이벤트(아바타 상태 변경, 실시간 STT 자막 등)를 UI에 충돌 없이 안전하게 렌더링합니다.

---

## 🛠️ 3. 트러블슈팅 (Troubleshooting) 경험

### 🚧 Issue 1: 안드로이드 자체 STT의 잦은 끊김 및 버퍼링 문제
- **상황:** 사용자가 대답을 고민하며 말을 멈출 때마다 STT 엔진이 문장을 끊어버려, 서버로 불완전한 문장이 여러 번 전송되는 문제 발생.
- **해결 (Silence Tracking):** 
  - 클라이언트 단에서 오디오 입력이 없는 묵음 구간(Silence)을 정밀하게 측정하도록 로직 수정.
  - 묵음이 발생할 때마다 서버로 `SilenceEvent`를 전송하고, 서버는 이 망설임 시간을 Firestore에 기록.
  - 이후 Gemini가 유저의 유창성(Fluency)을 평가할 때, "N초간 망설임"이라는 객관적 지표로 재활용하여 평가의 정확도를 대폭 상승시켰습니다.

### 🚧 Issue 2: AI 피드백의 할루시네이션 (부정확한 표현 추천)
- **상황:** 초기 버전에서 AI가 실제 OPIc 채점 기준과 맞지 않는 원어민 슬랭이나 과도하게 복잡한 문장을 모범 답안으로 제시하는 현상 발생.
- **해결 (RAG 도입 및 프롬프트 엔지니어링):**
  - 실제 OPIc 교재와 AL 등급 달성 가이드라인을 GCP Vertex AI Search 데이터스토어에 임베딩.
  - `ai_engine.py`에서 피드백을 생성하기 전, 유저의 발화 주제와 관련된 공식 가이드라인을 RAG로 검색하여 프롬프트 컨텍스트에 주입(`rag_context.py`).
  - 결과적으로 채점 기준에 완벽히 부합하는 신뢰도 높은 피드백 시스템을 구축했습니다.

### 🚧 Issue 3: 3가지 학습 모드의 단절 현상
- **상황:** `Sentence Builder` -> `Guided Practice` -> `Natural Conversation` 등 여러 모드가 독립적으로 동작하여, 유저가 앞에서 틀린 문장을 뒤에서 반복적으로 틀리는 현상 발생.
- **해결 (Context Passing):**
  - 유저가 특정 모드에서 실수한 문법/어휘 내역을 `coach_brain.py`가 Firestore `live_weakness_profile`에 즉시 업데이트.
  - 다음 학습 모드 진입 시, 해당 약점 데이터를 백그라운드에서 로드하여 AI의 초기 프롬프트(System Instruction)에 주입.
  - **"유저가 이전 세션에서 과거 시제를 자주 틀렸으니, 이번 대화에서는 과거 시제 질문을 유도해라"** 와 같은 유기적이고 연속적인 학습 경험을 완성했습니다.

---
*이 리포지토리는 포트폴리오 목적으로 로컬 테스트 및 API 키 등의 민감 정보가 블라인드 처리되어 있습니다.*
