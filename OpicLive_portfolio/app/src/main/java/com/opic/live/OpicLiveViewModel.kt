package com.opic.live

import android.app.Application
import android.speech.tts.TextToSpeech
import android.util.Log
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

sealed class SessionMode(val wireValue: String, val label: String) {
    data object MockTest : SessionMode("mock_test", "Mock")
    data object GuidedPractice : SessionMode("guided_practice", "Guided")
    data object PracticeConversation : SessionMode("practice_conversation", "Practice")
    data object NaturalConversation : SessionMode("natural_conversation", "Natural")
    data object ScriptReading : SessionMode("script_reading", "Reading")
    data object SentenceBuilder : SessionMode("sentence_builder", "Builder")
    data object SentenceBuilderVoice : SessionMode("sentence_builder_voice", "Voice Builder")
    data object OpicSentenceBuilder : SessionMode("opic_sentence_builder", "OPIc Builder")

    companion object {
        fun fromWireValue(value: String): SessionMode = when (value) {
            MockTest.wireValue -> MockTest
            GuidedPractice.wireValue -> GuidedPractice
            PracticeConversation.wireValue -> PracticeConversation
            NaturalConversation.wireValue -> NaturalConversation
            ScriptReading.wireValue -> ScriptReading
            SentenceBuilder.wireValue -> SentenceBuilder
            SentenceBuilderVoice.wireValue -> SentenceBuilderVoice
            OpicSentenceBuilder.wireValue -> OpicSentenceBuilder
            else -> MockTest
        }
    }
}

enum class ChatSpeaker { Eva, User, Coach, Word, Agent }

data class ChatMessage(
    val id: Int,
    val speaker: ChatSpeaker,
    val text: String,
)

data class OpicLiveUiState(
    val sessionId: String? = null,
    val mode: SessionMode = SessionMode.MockTest,
    val qNum: Int = 0,
    val question: String = "",
    val questionType: String = "",
    val topic: String = "",
    val practicePart: String = "",
    val practiceLevel: Int = 1,
    val levelScore: Int = 0,
    val transcript: String = "",
    val currentHint: String = "",
    val status: String = "idle",
    val isConnected: Boolean = false,
    val isMicOn: Boolean = false,
    val audioBytesSent: Long = 0L,
    val serverAudioBytesReceived: Long = 0L,
    val awaitingConfirm: Boolean = false,
    val showMenu: Boolean = false,
    val showAvatarPicker: Boolean = false,
    val showAvatarShop: Boolean = false,
    val showReport: Boolean = false,
    val reportTitle: String = "Practice Report",
    val reportText: String = "",
    val isReportLoading: Boolean = false,
    val weeklyReport: WeeklyReport = WeeklyReport(),
    val dailyMood: String = "idle",
    val dailyScore: Int = 0,
    val dailyMessage: String = "",
    val avatarLine: String = "",
    val avatarId: String = "teacher_a",
    val avatarImageUrls: Map<String, String> = emptyMap(),
    val availableAvatarIds: List<String> = listOf("teacher_a"),
    val starBalance: Int = 0,
    val avatarShop: AvatarShop = AvatarShop(),
    val isAvatarShopLoading: Boolean = false,
    val avatarShopMessage: String = "",
    val coachHome: CoachHome = CoachHome(),
    val isCoachHomeLoading: Boolean = false,
    val coachHomeMessage: String = "",
    val messages: List<ChatMessage> = emptyList(),
    val sentenceBuilder: SentenceBuilderData = SentenceBuilderData(),
    val guidedPractice: GuidedPracticeData = GuidedPracticeData(),
    val scriptReading: ScriptReadingData = ScriptReadingData(),
    val blankStarter: BlankStarter? = null,
    val selectedBuilderTokenIndexes: List<Int> = emptyList(),
    val builderFeedback: String = "",
    val builderComboLabel: String = "",
    val builderComboStreak: Int = 0,
    val builderComboBonus: Int = 0,
    val builderShowAnswer: Boolean = false,
    val showBuilderCorrectPopup: Boolean = false,
    val showBuilderQualityRating: Boolean = false,
    val showBuilderLevelChoicePopup: Boolean = false,
    val builderLevelChoiceCurrent: Int = 1,
    val builderLevelChoiceNext: Int = 2,
    val builderLevelChoiceCurrentLabel: String = "IM2",
    val builderLevelChoiceNextLabel: String = "IM3",
    val builderLevelChoiceMessage: String = "",
    val builderMeaning: String = "",
    val builderFocus: String = "",
    val builderKoreanColor: String = "black",
    val showBuilderAllCompletePopup: Boolean = false,
    val builderAllCompleteTitle: String = "",
    val builderAllCompleteMessage: String = "",
    val showPageAgent: Boolean = false,
    val agentDraft: String = "",
    val agentAnswer: String = "",
    val isAgentMicOn: Boolean = false,
    val isAgentThinking: Boolean = false,
    val opicSbPrompt: String = "",
)

class OpicLiveViewModel(application: Application) : AndroidViewModel(application), OpicLiveClient.Listener {
    private companion object {
        const val TAG = "OpicLive"
        const val ACTIVE_SESSION_ID_KEY = "active_session_id"
        const val ACTIVE_SESSION_ID_PREFIX = "active_session_id_"
        const val LAST_ACTIVE_MODE_KEY = "last_active_session_mode"
        const val DAILY_GOAL_DATE_KEY = "daily_goal_date"
        const val DAILY_GOAL_SCORE_KEY = "daily_goal_score"
        const val BUILDER_KOREAN_COLOR_KEY = "builder_korean_color"
    }

    private val audioIO = PcmAudioIO(application)
    private val speechToText = AndroidSpeechToText(
        context = application,
        onPartial = { text -> handleLocalTranscript(text, isFinal = false) },
        onFinal = { text -> handleLocalTranscript(text, isFinal = true) },
        onError = { message -> _state.update { it.copy(status = message) } },
    )
    private val client = OpicLiveClient(
        baseHttpUrl = AppConfig.baseHttpUrl,
        baseWsUrl = AppConfig.baseWsUrl,
        listener = this,
    )
    private val _state = MutableStateFlow(OpicLiveUiState())
    val state: StateFlow<OpicLiveUiState> = _state.asStateFlow()

    private var nextMessageId = 1
    private var activeUserMessageId: Int? = null
    private var stallJob: Job? = null
    private var agentTimeoutJob: Job? = null
    private var guidedSubmitTimeoutJob: Job? = null
    private var questionFallbackJob: Job? = null
    private var tts: TextToSpeech? = null
    private var shouldReconnectOnResume = false
    private var agentMicActive = false
    private val useAndroidSttOnlyForAnswer = false
    private var localFinalTranscript = ""
    private var localPartialTranscript = ""
    private var questionAudioReceived = false
    private val prefs = application.getSharedPreferences("opic_live_prefs", Application.MODE_PRIVATE)

    init {
        _state.update {
            it.copy(builderKoreanColor = prefs.getString(BUILDER_KOREAN_COLOR_KEY, "black") ?: "black")
        }
        tts = TextToSpeech(application) { status ->
            if (status == TextToSpeech.SUCCESS) {
                tts?.language = Locale.US
                tts?.setSpeechRate(0.86f)
            }
        }
        loadAvatarStatus(playGreeting = true)
        loadCoachHome()
        restoreActiveSessionIfAny()
    }

    fun setBuilderKoreanColor(color: String) {
        val normalized = when (color.lowercase()) {
            "blue", "green", "black", "white" -> color.lowercase()
            else -> "black"
        }
        prefs.edit().putString(BUILDER_KOREAN_COLOR_KEY, normalized).apply()
        _state.update { it.copy(builderKoreanColor = normalized) }
    }

    fun startSession(mode: SessionMode = SessionMode.MockTest, practiceLevel: Int = 1) {
        Log.d(TAG, "startSession mode=${mode.wireValue} level=$practiceLevel http=${AppConfig.baseHttpUrl} ws=${AppConfig.baseWsUrl}")
        _state.update {
            it.copy(
                status = "creating session",
                mode = mode,
                practiceLevel = practiceLevel,
                showMenu = false,
                showAvatarPicker = false,
            )
        }
        viewModelScope.launch {
            try {
                val savedSessionId = savedSessionIdForMode(mode)
                if (savedSessionId.isNotBlank()) {
                    runCatching {
                        withContext(Dispatchers.IO) { client.getSession(savedSessionId) }
                    }.onSuccess { restored ->
                        if (restored.mode == mode.wireValue) {
                            Log.d(TAG, "resuming saved session id=${restored.id} mode=${restored.mode} q=${restored.qNum}")
                            onServerEvent(restored)
                            audioIO.startSpeaker()
                            client.connect(restored.id)
                            _state.update { it.copy(sessionId = restored.id, isConnected = true, isMicOn = false, status = "reconnected") }
                            return@launch
                        }
                        clearLegacyActiveSession()
                    }.onFailure {
                        Log.w(TAG, "saved session unavailable: $savedSessionId", it)
                        if (isUnknownSessionError(it)) {
                            clearActiveSession(mode.wireValue)
                        } else {
                            _state.update { current ->
                                current.copy(
                                    status = "resume failed: ${it.message}",
                                    isConnected = false,
                                )
                            }
                            return@launch
                        }
                    }
                }
                val avatarId = _state.value.avatarId
                val sessionEvent = withContext(Dispatchers.IO) { client.createSession(mode.wireValue, practiceLevel, avatarId) }
                if (sessionEvent.mode != mode.wireValue) {
                    Log.e(TAG, "server returned unexpected mode requested=${mode.wireValue} returned=${sessionEvent.mode}")
                    _state.update {
                        it.copy(
                            status = "server mode mismatch: requested ${mode.wireValue}, got ${sessionEvent.mode}. Restart/update backend.",
                            isConnected = false,
                            qNum = 0,
                            sentenceBuilder = SentenceBuilderData(),
                            selectedBuilderTokenIndexes = emptyList(),
                        )
                    }
                    return@launch
                }
                Log.d(TAG, "session created id=${sessionEvent.id} mode=${sessionEvent.mode} q=${sessionEvent.qNum} answerLen=${sessionEvent.sentenceBuilder.answer.length} tokens=${sessionEvent.sentenceBuilder.tokens.size}")
                onServerEvent(sessionEvent)
                audioIO.startSpeaker()
                client.connect(sessionEvent.id)
                Log.d(TAG, "websocket connecting id=${sessionEvent.id}")
                _state.update { it.copy(sessionId = sessionEvent.id, isConnected = true) }
            } catch (e: Exception) {
                Log.e(TAG, "startSession failed", e)
                _state.update {
                    it.copy(
                        status = "error: ${e.message}",
                        isConnected = false,
                        qNum = 0,
                        sentenceBuilder = SentenceBuilderData(),
                        selectedBuilderTokenIndexes = emptyList(),
                    )
                }
            }
        }
    }

    fun toggleMic() {
        if (_state.value.isMicOn) stopMic() else startMic()
    }

    private fun startMic() {
        if (!audioIO.hasMicPermission()) {
            _state.update { it.copy(status = "mic permission required") }
            return
        }
        activeUserMessageId = null
        localFinalTranscript = ""
        localPartialTranscript = ""
        _state.update { it.copy(isMicOn = true, status = "listening", transcript = "", currentHint = "", audioBytesSent = 0L) }
        speechToText.start(Locale.US.toLanguageTag())
        client.micStarted()
        if (!useAndroidSttOnlyForAnswer) {
            audioIO.startMic { bytes ->
                client.sendAudioPcm16(bytes)
                _state.update { it.copy(audioBytesSent = it.audioBytesSent + bytes.size) }
            }
        }
        scheduleStallHint()
    }

    private fun stopMic() {
        stallJob?.cancel()
        guidedSubmitTimeoutJob?.cancel()
        speechToText.stop()
        audioIO.stopMic()
        val transcript = _state.value.transcript.trim()
        if (transcript.isNotBlank()) {
            localFinalTranscript = appendTranscript(localFinalTranscript, transcript)
            localPartialTranscript = ""
            client.sendTranscript(localFinalTranscript, true)
        }
        client.micStopped()
        _state.update { it.copy(isMicOn = false, status = "processing") }
    }

    fun cancelCurrentInput() {
        stallJob?.cancel()
        guidedSubmitTimeoutJob?.cancel()
        speechToText.stop()
        audioIO.stopMic()
        client.cancelInput(_state.value.transcript)
        activeUserMessageId = null
        localFinalTranscript = ""
        localPartialTranscript = ""
        _state.update { current ->
            current.copy(
                isMicOn = false,
                transcript = "",
                status = "input canceled",
                messages = current.messages.filterNot { it.id == activeUserMessageId },
            )
        }
    }

    fun useGuidedStarter(text: String) {
        if (_state.value.mode != SessionMode.GuidedPractice || text.isBlank()) return
        if (_state.value.isMicOn) stopMic()
        val draft = guidedSlotAnswerFromStarter(text)
        localFinalTranscript = draft
        localPartialTranscript = ""
        activeUserMessageId = null
        _state.update { current ->
            val fullAnswer = composeGuidedSubmission(current.guidedPractice, draft)
            current.copy(
                transcript = draft,
                status = "guided draft",
                messages = upsertActiveUserMessage(current.messages, fullAnswer),
            )
        }
    }

    fun updateGuidedDraft(text: String) {
        if (_state.value.mode != SessionMode.GuidedPractice && _state.value.mode != SessionMode.NaturalConversation) return
        localFinalTranscript = text
        localPartialTranscript = ""
        activeUserMessageId = null
        _state.update { current ->
            val fullAnswer = if (current.mode == SessionMode.GuidedPractice) composeGuidedSubmission(current.guidedPractice, text) else text
            current.copy(
                transcript = text,
                status = if (text.isBlank()) "guided blank" else "guided draft",
                messages = if (text.isBlank()) {
                    current.messages
                } else {
                    upsertActiveUserMessage(current.messages, fullAnswer)
                },
            )
        }
    }

    fun submitGuidedDraft() {
        val current = _state.value
        if ((current.mode != SessionMode.GuidedPractice && current.mode != SessionMode.NaturalConversation) || current.status == "processing") return
        val text = if (current.mode == SessionMode.GuidedPractice) {
            composeGuidedSubmission(current.guidedPractice, current.transcript).trim()
        } else {
            current.transcript.trim()
        }
        if (text.isBlank()) {
            _state.update { it.copy(status = "choose a starter first") }
            return
        }
        if (current.isMicOn) {
            _state.update { it.copy(status = "finish mic first") }
            return
        }
        _state.update { it.copy(isMicOn = false, status = "processing") }
        scheduleGuidedSubmitTimeout()
        viewModelScope.launch {
            val sessionId = current.sessionId
            if (sessionId.isNullOrBlank()) {
                guidedSubmitTimeoutJob?.cancel()
                _state.update { it.copy(status = "error: no session") }
                return@launch
            }
            runCatching {
                withContext(Dispatchers.IO) { client.submitTextAnswerHttp(sessionId, text) }
            }.onSuccess { event ->
                guidedSubmitTimeoutJob?.cancel()
                onServerEvent(event)
            }.onFailure { error ->
                guidedSubmitTimeoutJob?.cancel()
                _state.update {
                    it.copy(
                        status = "submit failed",
                        messages = appendChatMessage(
                            it.messages,
                            ChatSpeaker.Coach,
                            "Submit 실패: ${error.message}",
                        ),
                    )
                }
            }
        }
    }

    private fun guidedSlotAnswerFromStarter(text: String): String {
        val guided = _state.value.guidedPractice
        val answer = guided.blankAnswer.trim()
        if (answer.isNotBlank() && text.contains(answer, ignoreCase = true)) return answer
        return text
    }

    private fun composeGuidedSubmission(guided: GuidedPracticeData, draft: String): String {
        val value = draft.trim()
        if (value.isBlank()) return ""
        val prefix = guided.blankPrefix
        val suffix = guided.blankSuffix
        if (prefix.isBlank() && suffix.isBlank()) return value
        if (value.contains(prefix.trim(), ignoreCase = true) || value.contains(suffix.trim(), ignoreCase = true)) {
            return value
        }
        return (prefix + value + suffix).replace(Regex("\\s+"), " ").trim()
    }

    fun restartGuidedPractice() {
        val level = _state.value.practiceLevel.coerceAtLeast(1)
        if (_state.value.isMicOn) stopMic()
        client.close()
        clearActiveSession(SessionMode.GuidedPractice.wireValue)
        startSession(SessionMode.GuidedPractice, level)
    }

    fun startCoachRecommended(mode: String = "", practiceLevel: Int = 0) {
        Log.d(TAG, "startCoachRecommended mode=$mode level=$practiceLevel http=${AppConfig.baseHttpUrl} ws=${AppConfig.baseWsUrl}")
        _state.update {
            it.copy(
                status = "creating coach session",
                showMenu = false,
                showAvatarPicker = false,
            )
        }
        viewModelScope.launch {
            try {
                val avatarId = _state.value.avatarId
                val sessionEvent = withContext(Dispatchers.IO) {
                    client.createCoachSession(mode, practiceLevel, avatarId)
                }
                Log.d(TAG, "coach session created id=${sessionEvent.id} mode=${sessionEvent.mode} q=${sessionEvent.qNum}")
                onServerEvent(sessionEvent)
                audioIO.startSpeaker()
                client.connect(sessionEvent.id)
                _state.update { it.copy(sessionId = sessionEvent.id, isConnected = true) }
            } catch (e: Exception) {
                Log.e(TAG, "startCoachRecommended failed", e)
                _state.update {
                    it.copy(
                        status = "coach start error: ${e.message}",
                        isConnected = false,
                    )
                }
            }
        }
    }

    fun changeDifficultyLevel(level: String) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { client.changeUserLevel(level) }
                loadCoachHome() // 루트 갱신
            } catch (e: Exception) {
                Log.e(TAG, "Level change failed", e)
            }
        }
    }

    fun nextQuestion() {
        if (_state.value.status == "moving") return
        guidedSubmitTimeoutJob?.cancel()
        if (_state.value.isMicOn) stopMic()
        _state.update { current ->
            current.copy(
                transcript = "",
                currentHint = "",
                status = "moving",
                awaitingConfirm = false,
                showBuilderCorrectPopup = false,
                showBuilderLevelChoicePopup = false,
                showBuilderQualityRating = false,
                selectedBuilderTokenIndexes = emptyList(),
                builderFeedback = "",
                builderMeaning = "",
                builderFocus = "",
            )
        }
        activeUserMessageId = null
        if (_state.value.mode == SessionMode.SentenceBuilder || _state.value.mode == SessionMode.SentenceBuilderVoice || _state.value.mode == SessionMode.OpicSentenceBuilder) {
            client.chooseSentenceBuilderLevel("next")
        } else {
            client.nextQuestion()
        }
    }

    fun requestHint() = client.requestHint()
    fun requestWords() = client.requestWords()

    fun openPageAgent() {
        _state.update { it.copy(showPageAgent = true, agentDraft = "", agentAnswer = "") }
    }

    fun closePageAgent() {
        agentTimeoutJob?.cancel()
        if (agentMicActive) {
            agentMicActive = false
            speechToText.stop()
        }
        _state.update { it.copy(showPageAgent = false, agentDraft = "", agentAnswer = "", isAgentMicOn = false, isAgentThinking = false) }
    }

    fun updateAgentDraft(text: String) {
        _state.update { it.copy(agentDraft = text) }
    }

    fun toggleAgentMic() {
        if (agentMicActive) {
            agentMicActive = false
            speechToText.stop()
            _state.update { it.copy(isAgentMicOn = false, status = "agent ready") }
            return
        }
        if (!audioIO.hasMicPermission()) {
            _state.update { it.copy(status = "mic permission required") }
            return
        }
        if (_state.value.isMicOn) stopMic()
        agentMicActive = true
        _state.update { it.copy(isAgentMicOn = true, status = "agent listening") }
        speechToText.start(Locale.KOREA.toLanguageTag())
    }

    fun askPageAgent() {
        val current = _state.value
        val query = current.agentDraft.trim()
        if (query.isBlank()) {
            _state.update { it.copy(agentDraft = "", status = "agent needs question") }
            return
        }
        val sessionId = current.sessionId
        if (sessionId.isNullOrBlank()) {
            _state.update { it.copy(status = "agent disconnected", isAgentThinking = false, agentAnswer = "현재 세션을 찾지 못했어. 문제 화면을 다시 열어줘.") }
            return
        }
        if (agentMicActive) {
            agentMicActive = false
            speechToText.stop()
        }
        val selected = current.selectedBuilderTokenIndexes
            .mapNotNull { current.sentenceBuilder.tokens.getOrNull(it) }
            .joinToString(" ")
        val transcript = current.transcript
        _state.update { it.copy(isAgentMicOn = false, isAgentThinking = true, agentAnswer = "", status = "agent thinking") }
        agentTimeoutJob?.cancel()
        agentTimeoutJob = viewModelScope.launch {
            delay(25000)
            _state.update { current ->
                if (!current.isAgentThinking) current
                else current.copy(
                    isAgentThinking = false,
                    status = "agent timeout",
                    agentAnswer = "응답이 너무 오래 걸려서 중단했어. 서버 로그에 [agent]가 찍혔는지 확인해줘.",
                    messages = appendChatMessage(
                        current.messages,
                        ChatSpeaker.Agent,
                        "응답이 너무 오래 걸려서 중단했어. 서버 로그에 [agent]가 찍혔는지 확인해줘.",
                    ),
                )
            }
        }
        viewModelScope.launch {
            try {
                val event = withContext(Dispatchers.IO) {
                    client.askPageAgentHttp(sessionId, query, selected, transcript)
                }
                onServerEvent(event)
            } catch (e: Exception) {
                agentTimeoutJob?.cancel()
                _state.update {
                    it.copy(
                        isAgentThinking = false,
                        status = "agent error",
                        agentAnswer = "AI Tutor 요청에 실패했어. 서버가 켜져 있는지 확인해줘.\n오류: ${e.message}",
                    )
                }
            }
        }
    }

    fun selectBuilderToken(index: Int) {
        _state.update { current ->
            if (current.selectedBuilderTokenIndexes.contains(index)) current
            else current.copy(
                selectedBuilderTokenIndexes = current.selectedBuilderTokenIndexes + index,
                builderFeedback = "",
                builderShowAnswer = false,
            )
        }
    }

    fun removeBuilderTokenAt(position: Int) {
        _state.update { current ->
            if (position !in current.selectedBuilderTokenIndexes.indices) current
            else current.copy(
                selectedBuilderTokenIndexes = current.selectedBuilderTokenIndexes.toMutableList().also { it.removeAt(position) },
                builderFeedback = "",
                builderShowAnswer = false,
            )
        }
    }

    fun checkSentenceBuilder() {
        val current = _state.value
        if (current.status == "moving") return
        val builder = current.sentenceBuilder
        if (builder.tokens.isEmpty() || builder.answer.isBlank()) {
            _state.update { it.copy(builderFeedback = "문제를 불러오는 중이야.") }
            return
        }
        val selected = current.selectedBuilderTokenIndexes.mapNotNull { builder.tokens.getOrNull(it) }.joinToString(" ")
        if (selected.isBlank()) {
            _state.update { it.copy(builderFeedback = "먼저 단어를 눌러 문장을 만들어봐.") }
            return
        }
        client.checkSentenceBuilder(selected)
    }

    fun speakSentenceBuilderAnswer() {
        val answer = _state.value.sentenceBuilder.answer
        if (answer.isBlank()) return
        tts?.speak(answer, TextToSpeech.QUEUE_FLUSH, null, "sentence_builder_answer")
    }

    fun showSentenceBuilderAnswer() {
        _state.update { current ->
            if (current.status == "moving") return@update current
            val builder = current.sentenceBuilder
            if (builder.answer.isBlank()) {
                current.copy(builderFeedback = "정답을 아직 불러오지 못했어.")
            } else {
                client.sentenceBuilderAnswerViewed()
                current.copy(
                    builderFeedback = "Answer: ${builder.answer}",
                    builderShowAnswer = true,
                )
            }
        }
    }

    fun keepCurrentSentenceBuilderLevel() {
        chooseSentenceBuilderLevel("stay")
    }

    fun goNextSentenceBuilderLevel() {
        chooseSentenceBuilderLevel("next")
    }

    private fun chooseSentenceBuilderLevel(choice: String) {
        _state.update {
            it.copy(
                status = "moving",
                showBuilderLevelChoicePopup = false,
                showBuilderCorrectPopup = false,
            )
        }
        client.chooseSentenceBuilderLevel(choice)
    }

    fun openSentenceBuilderQualityRating() {
        _state.update { it.copy(showBuilderQualityRating = true) }
    }

    fun closeSentenceBuilderQualityRating() {
        _state.update { it.copy(showBuilderQualityRating = false) }
    }

    fun rateSentenceBuilderQuality(metric: String, score: Int) {
        client.rateSentenceBuilderQuality(metric, score)
        _state.update {
            it.copy(
                showBuilderQualityRating = false,
                builderFeedback = "문항 평가를 저장했어요.",
            )
        }
    }

    fun confirmFeedback() {
        if (!_state.value.awaitingConfirm) return
        if (_state.value.mode == SessionMode.GuidedPractice) {
            val sessionId = _state.value.sessionId
            _state.update { it.copy(awaitingConfirm = false, status = "moving") }
            viewModelScope.launch {
                if (sessionId.isNullOrBlank()) {
                    _state.update { it.copy(status = "error: no session") }
                    return@launch
                }
                runCatching {
                    withContext(Dispatchers.IO) { client.confirmPracticeHttp(sessionId) }
                }.onSuccess { event ->
                    onServerEvent(event)
                }.onFailure { error ->
                    _state.update { it.copy(status = "confirm failed: ${error.message}") }
                }
            }
            return
        }
        guidedSubmitTimeoutJob?.cancel()
        _state.update { it.copy(awaitingConfirm = false, status = "moving") }
        client.confirmFeedback()
    }

    fun onAppBackgrounded() {
        shouldReconnectOnResume = _state.value.sessionId != null && _state.value.status !in setOf("finished", "all complete", "idle")
        if (_state.value.isMicOn) stopMic()
        stallJob?.cancel()
        guidedSubmitTimeoutJob?.cancel()
        speechToText.stop()
        audioIO.stopMic()
        audioIO.stopSpeaker()
        tts?.stop()
        client.close()
        if (shouldReconnectOnResume) {
            _state.update { it.copy(isConnected = false, isMicOn = false, status = "paused") }
        }
    }

    fun onAppForegrounded() {
        loadAvatarStatus()
        loadCoachHome()
        val sessionId = _state.value.sessionId ?: return
        if (!shouldReconnectOnResume) return
        shouldReconnectOnResume = false
        audioIO.startSpeaker()
        client.connect(sessionId)
        _state.update { it.copy(isConnected = true, isMicOn = false, status = "reconnected") }
    }

    fun finish() {
        stallJob?.cancel()
        guidedSubmitTimeoutJob?.cancel()
        speechToText.stop()
        questionFallbackJob?.cancel()
        audioIO.stopMic()
        audioIO.stopSpeaker()
        client.finish()
        client.close()
        val current = _state.value
        clearActiveSession(current.mode.wireValue)
        _state.update {
            OpicLiveUiState(
                avatarId = current.avatarId,
                dailyMood = current.dailyMood,
                dailyScore = current.dailyScore,
                dailyMessage = current.dailyMessage,
                avatarLine = current.avatarLine,
                avatarImageUrls = current.avatarImageUrls,
                availableAvatarIds = current.availableAvatarIds,
                starBalance = current.starBalance,
                avatarShop = current.avatarShop,
                coachHome = current.coachHome,
                isCoachHomeLoading = current.isCoachHomeLoading,
                coachHomeMessage = current.coachHomeMessage,
            )
        }
    }

    fun exitToHome() {
        stallJob?.cancel()
        agentTimeoutJob?.cancel()
        guidedSubmitTimeoutJob?.cancel()
        questionFallbackJob?.cancel()
        if (_state.value.isMicOn) {
            speechToText.stop()
            audioIO.stopMic()
            client.micStopped()
        }
        if (agentMicActive) {
            agentMicActive = false
            speechToText.stop()
        }
        audioIO.stopSpeaker()
        audioIO.stopVoice()
        tts?.stop()
        client.close()
        shouldReconnectOnResume = false
        activeUserMessageId = null
        val current = _state.value
        _state.update {
            OpicLiveUiState(
                avatarId = current.avatarId,
                dailyMood = current.dailyMood,
                dailyScore = current.dailyScore,
                dailyMessage = current.dailyMessage,
                avatarLine = current.avatarLine,
                avatarImageUrls = current.avatarImageUrls,
                availableAvatarIds = current.availableAvatarIds,
                starBalance = current.starBalance,
                avatarShop = current.avatarShop,
                coachHome = current.coachHome,
                isCoachHomeLoading = current.isCoachHomeLoading,
                coachHomeMessage = current.coachHomeMessage,
                status = "paused",
            )
        }
    }

    fun openMenu() = _state.update { it.copy(showMenu = true) }
    fun closeMenu() = _state.update { it.copy(showMenu = false) }
    fun openAvatarPicker() = _state.update { it.copy(showAvatarPicker = true) }
    fun closeAvatarPicker() = _state.update { it.copy(showAvatarPicker = false) }
    fun closeAvatarShop() = _state.update { it.copy(showAvatarShop = false) }
    fun closeReport() = _state.update { it.copy(showReport = false) }

    fun refreshCoachHome() {
        loadCoachHome()
    }

    fun selectAvatar(avatarId: String) {
        _state.update { it.copy(avatarId = avatarId, showAvatarPicker = false) }
        viewModelScope.launch {
            try {
                val avatarStatus = withContext(Dispatchers.IO) { client.selectAvatar(avatarId) }
                applyAvatarStatus(avatarStatus)
            } catch (e: Exception) {
                _state.update { it.copy(status = "avatar select failed: ${e.message}") }
            }
        }
    }

    fun openAvatarShop() {
        _state.update { it.copy(showAvatarShop = true, showMenu = false, isAvatarShopLoading = true, avatarShopMessage = "") }
        viewModelScope.launch {
            try {
                val shop = withContext(Dispatchers.IO) { client.getAvatarShop() }
                _state.update { it.copy(avatarShop = shop, starBalance = shop.star, isAvatarShopLoading = false) }
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        isAvatarShopLoading = false,
                        avatarShopMessage = "Shop load failed: ${e.message}",
                    )
                }
            }
        }
    }

    fun purchaseAvatarItem(itemId: String) {
        _state.update { it.copy(isAvatarShopLoading = true, avatarShopMessage = "") }
        viewModelScope.launch {
            try {
                val shop = withContext(Dispatchers.IO) { client.purchaseAvatarItem(itemId) }
                _state.update {
                    it.copy(
                        avatarShop = shop,
                        starBalance = shop.star,
                        isAvatarShopLoading = false,
                        avatarShopMessage = "구매 완료",
                    )
                }
                loadAvatarStatus(shop.selectedAvatarId)
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        isAvatarShopLoading = false,
                        avatarShopMessage = e.message ?: "구매 실패",
                    )
                }
            }
        }
    }

    fun openReport() {
        _state.update { it.copy(showReport = true, reportTitle = "Practice Report", isReportLoading = true, showMenu = false) }
        viewModelScope.launch {
            val text = try {
                withContext(Dispatchers.IO) { client.getLatestReport() }
            } catch (e: Exception) {
                "Report load failed: ${e.message}"
            }
            _state.update { it.copy(reportText = text, isReportLoading = false) }
        }
    }

    fun openQuestionReport() {
        _state.update { it.copy(showReport = true, reportTitle = "Question Report", isReportLoading = true, showMenu = false) }
        viewModelScope.launch {
            val text = try {
                withContext(Dispatchers.IO) { client.getQuestionReport() }
            } catch (e: Exception) {
                "Question report load failed: ${e.message}"
            }
            _state.update { it.copy(reportText = text, isReportLoading = false) }
        }
    }

    fun openDailyReport() {
        _state.update {
            it.copy(
                showReport = true,
                reportTitle = "Daily Report",
                isReportLoading = true,
                showMenu = false,
                weeklyReport = WeeklyReport(title = "Daily Report"),
            )
        }
        viewModelScope.launch {
            val result = try {
                withContext(Dispatchers.IO) { client.getDailyReport() }
            } catch (e: Exception) {
                WeeklyReport(
                    title = "Daily Report",
                    summary = "Daily report load failed: ${e.message}",
                )
            }
            _state.update { it.copy(weeklyReport = result, isReportLoading = false) }
        }
    }

    fun openWeeklyReport() {
        _state.update {
            it.copy(
                showReport = true,
                reportTitle = "Weekly Report",
                isReportLoading = true,
                showMenu = false,
                weeklyReport = WeeklyReport(),
            )
        }
        viewModelScope.launch {
            val result = try {
                withContext(Dispatchers.IO) { client.getWeeklyReport() }
            } catch (e: Exception) {
                WeeklyReport(
                    title = "주간 학습 리포트",
                    summary = "Weekly report load failed: ${e.message}",
                )
            }
            _state.update { it.copy(weeklyReport = result, isReportLoading = false) }
        }
    }

    private fun loadAvatarStatus(avatarId: String? = null, playGreeting: Boolean = false) {
        viewModelScope.launch {
            try {
                val avatarStatus = withContext(Dispatchers.IO) { client.getAvatarStatus(avatarId) }
                applyAvatarStatus(avatarStatus)
                if (playGreeting) {
                    playDailyGreetingVoice(avatarStatus.voiceUrl)
                }
            } catch (_: Exception) {
                // Keep local defaults when the server is unavailable.
            }
        }
    }

    private fun loadCoachHome() {
        _state.update { it.copy(isCoachHomeLoading = true, coachHomeMessage = "") }
        viewModelScope.launch {
            try {
                val coachHome = withContext(Dispatchers.IO) { client.getCoachHome() }
                _state.update {
                    it.copy(
                        coachHome = coachHome,
                        isCoachHomeLoading = false,
                        coachHomeMessage = "",
                    )
                }
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        isCoachHomeLoading = false,
                        coachHomeMessage = "AI 코치 추천을 불러오지 못했어요.",
                    )
                }
            }
        }
    }

    private fun applyAvatarStatus(avatarStatus: AvatarStatus) {
        val dailyScore = rememberDailyScore(maxOf(avatarStatus.score, storedDailyScore()))
        _state.update {
            it.copy(
                dailyMood = avatarStatus.mood,
                dailyScore = dailyScore,
                dailyMessage = avatarStatus.message,
                avatarLine = avatarStatus.line,
                avatarId = avatarStatus.avatarId,
                avatarImageUrls = avatarStatus.avatarImageUrls,
                availableAvatarIds = avatarStatus.availableAvatars,
                starBalance = avatarStatus.star,
            )
        }
    }

    private fun todayKey(): String = SimpleDateFormat("yyyy-MM-dd", Locale.KOREA).format(Date())

    private fun storedDailyScore(): Int {
        val today = todayKey()
        if (prefs.getString(DAILY_GOAL_DATE_KEY, "") != today) {
            prefs.edit()
                .putString(DAILY_GOAL_DATE_KEY, today)
                .putInt(DAILY_GOAL_SCORE_KEY, 0)
                .apply()
            return 0
        }
        return prefs.getInt(DAILY_GOAL_SCORE_KEY, 0).coerceIn(0, 100)
    }

    private fun rememberDailyScore(score: Int): Int {
        val next = score.coerceIn(0, 100)
        prefs.edit()
            .putString(DAILY_GOAL_DATE_KEY, todayKey())
            .putInt(DAILY_GOAL_SCORE_KEY, next)
            .apply()
        return next
    }

    private fun restoreActiveSessionIfAny() {
        val modeValue = prefs.getString(LAST_ACTIVE_MODE_KEY, "").orEmpty()
        val sessionId = if (modeValue.isNotBlank()) {
            prefs.getString(activeSessionKey(modeValue), "").orEmpty()
        } else {
            prefs.getString(ACTIVE_SESSION_ID_KEY, "").orEmpty()
        }
        if (sessionId.isBlank()) return
        _state.update { it.copy(status = "restoring session") }
        viewModelScope.launch {
            try {
                val sessionEvent = withContext(Dispatchers.IO) { client.getSession(sessionId) }
                onServerEvent(sessionEvent)
                audioIO.startSpeaker()
                client.connect(sessionEvent.id)
                shouldReconnectOnResume = false
                _state.update { it.copy(sessionId = sessionEvent.id, isConnected = true, isMicOn = false, status = "reconnected") }
            } catch (e: Exception) {
                Log.w(TAG, "session restore failed: $sessionId", e)
                if (isUnknownSessionError(e)) {
                    clearActiveSession(modeValue.ifBlank { null })
                }
                _state.update { current ->
                    if (current.sessionId == null) {
                        current.copy(status = if (isUnknownSessionError(e)) "idle" else "resume failed: ${e.message}")
                    } else {
                        current
                    }
                }
            }
        }
    }

    private fun activeSessionKey(modeValue: String): String = "$ACTIVE_SESSION_ID_PREFIX$modeValue"

    private fun savedSessionIdForMode(mode: SessionMode): String {
        val modeSessionId = prefs.getString(activeSessionKey(mode.wireValue), "").orEmpty()
        if (modeSessionId.isNotBlank()) return modeSessionId
        val legacyMode = prefs.getString(LAST_ACTIVE_MODE_KEY, "").orEmpty()
        if (legacyMode.isBlank() || legacyMode == mode.wireValue) {
            return prefs.getString(ACTIVE_SESSION_ID_KEY, "").orEmpty()
        }
        return ""
    }

    private fun persistActiveSession(sessionId: String, modeValue: String) {
        prefs.edit()
            .putString(activeSessionKey(modeValue), sessionId)
            .putString(ACTIVE_SESSION_ID_KEY, sessionId)
            .putString(LAST_ACTIVE_MODE_KEY, modeValue)
            .apply()
    }

    private fun clearActiveSession(modeValue: String? = null) {
        val editor = prefs.edit()
        if (!modeValue.isNullOrBlank()) {
            editor.remove(activeSessionKey(modeValue))
        }
        val lastMode = prefs.getString(LAST_ACTIVE_MODE_KEY, "").orEmpty()
        if (modeValue.isNullOrBlank() || lastMode.isBlank() || lastMode == modeValue) {
            editor.remove(ACTIVE_SESSION_ID_KEY)
            editor.remove(LAST_ACTIVE_MODE_KEY)
        }
        editor.apply()
    }

    private fun clearLegacyActiveSession() {
        prefs.edit()
            .remove(ACTIVE_SESSION_ID_KEY)
            .remove(LAST_ACTIVE_MODE_KEY)
            .apply()
    }

    private fun isUnknownSessionError(error: Throwable): Boolean {
        val message = error.message.orEmpty()
        return "HTTP 404" in message || "Unknown session" in message || "Unknown session_id" in message
    }

    private fun playDailyGreetingVoice(voiceUrl: String) {
        if (voiceUrl.isBlank()) return
        val today = SimpleDateFormat("yyyy-MM-dd", Locale.KOREA).format(Date())
        val key = "daily_greeting_voice_played_date_${voiceUrl.hashCode()}"
        if (prefs.getString(key, "") == today) return
        prefs.edit().putString(key, today).apply()
        viewModelScope.launch(Dispatchers.IO) {
            runCatching { audioIO.playVoiceUrl(voiceUrl) }
                .onFailure { Log.w(TAG, "daily greeting voice playback failed: $voiceUrl", it) }
        }
    }

    private fun scheduleQuestionVoiceFallback(
        question: String,
        mode: SessionMode = SessionMode.MockTest,
        guidedPrompt: String = "",
    ) {
        questionFallbackJob?.cancel()
        questionAudioReceived = false
        if (question.isBlank()) return
        val spokenQuestion = if (mode == SessionMode.GuidedPractice) {
            guidedPrompt.ifBlank { guidedDisplayQuestion(question) }
        } else {
            question
        }
        questionFallbackJob = viewModelScope.launch {
            delay(3500)
            val current = _state.value
            if (!questionAudioReceived && current.isConnected && current.question == question && current.mode != SessionMode.SentenceBuilder && current.mode != SessionMode.SentenceBuilderVoice) {
                tts?.language = Locale.US
                tts?.speak(spokenQuestion, TextToSpeech.QUEUE_FLUSH, null, "question_fallback_${System.currentTimeMillis()}")
            }
        }
    }

    private fun guidedDisplayQuestion(question: String): String {
        if (question.isBlank()) return ""
        return question.substringBefore(":", question).trim().ifBlank { question.trim() }
    }

    override fun onServerEvent(event: ServerEvent) {
        playEventVoice(event)
        _state.update { current ->
            when (event) {
                is LiveReadyEvent -> current.copy(status = "live ready", isConnected = true)
                is SessionEvent -> {
                    activeUserMessageId = null
                    localFinalTranscript = ""
                    localPartialTranscript = ""
                    persistActiveSession(event.id, event.mode)
                    val mode = SessionMode.fromWireValue(event.mode)
                    val builderData = sentenceBuilderOrFallback(event)
                    val guidedQuestion = event.guidedPractice.question.ifBlank { guidedDisplayQuestion(event.question) }
                    if (mode == SessionMode.SentenceBuilder || mode == SessionMode.SentenceBuilderVoice) {
                        questionFallbackJob?.cancel()
                    } else {
                        scheduleQuestionVoiceFallback(event.question, mode, guidedQuestion.ifBlank { event.guidedPractice.prompt })
                    }
                    val coachQuestionText = if (mode == SessionMode.GuidedPractice) {
                        guidedQuestion.ifBlank { event.guidedPractice.prompt }
                    } else if (mode == SessionMode.ScriptReading) {
                        event.scriptReading.instruction.ifBlank { event.question }
                    } else {
                        event.question
                    }
                    current.copy(
                        sessionId = event.id,
                        mode = mode,
                        qNum = event.qNum,
                        question = event.question,
                        questionType = event.questionType,
                        topic = event.topic,
                        practicePart = event.practicePart,
                        practiceLevel = event.practiceLevel,
                        levelScore = event.levelScore,
                        isConnected = true,
                        isMicOn = false,
                        status = if (mode == SessionMode.SentenceBuilder || mode == SessionMode.SentenceBuilderVoice || mode == SessionMode.OpicSentenceBuilder) "builder ready" else "question",
                        currentHint = "",
                        transcript = "",
                        opicSbPrompt = event.opicSbPrompt,
                        avatarId = event.avatarId,
                        avatarImageUrls = event.avatarImageUrls,
                        sentenceBuilder = builderData,
                        guidedPractice = event.guidedPractice,
                        scriptReading = event.scriptReading,
                    blankStarter = event.blankStarter,
                        selectedBuilderTokenIndexes = emptyList(),
                        builderFeedback = "",
                        builderComboLabel = "",
                        builderComboStreak = 0,
                        builderComboBonus = 0,
                        builderShowAnswer = false,
                        showBuilderCorrectPopup = false,
                        showBuilderQualityRating = false,
                        showBuilderLevelChoicePopup = false,
                        showBuilderAllCompletePopup = false,
                        builderMeaning = "",
                        builderFocus = "",
                        messages = if (mode == SessionMode.SentenceBuilder || mode == SessionMode.SentenceBuilderVoice) emptyList() else listOf(
                            ChatMessage(nextMessageId++, ChatSpeaker.Eva, coachQuestionText)
                        ),
                    )
                }
                is TranscriptEvent -> {
                    if (event.type == "input_transcript") {
                        val transcript = appendTranscript(current.transcript, event.text)
                        localFinalTranscript = appendTranscript(localFinalTranscript, transcript)
                        localPartialTranscript = ""
                        current.copy(
                            transcript = transcript,
                            status = "listening",
                            messages = upsertActiveUserMessage(current.messages, transcript),
                        )
                    } else current
                }
                is CorrectedTranscriptEvent -> current.copy(
                    transcript = event.text,
                    messages = replaceLatestUserMessage(current.messages, event.text),
                ).also {
                    localFinalTranscript = event.text
                    localPartialTranscript = ""
                }
                is AudioDebugEvent -> current.copy(serverAudioBytesReceived = event.bytes)
                is QuestionAdvancingEvent -> current.copy(status = "moving")
                is PracticeFeedbackEvent -> {
                    guidedSubmitTimeoutJob?.cancel()
                    val starGainText = if (event.starDelta > 0) "\n+${event.starDelta} Star" else ""
                    val nextDailyScore = rememberDailyScore((current.dailyScore + if (event.satisfied) 10 else 0).coerceAtMost(100))
                    current.copy(
                        status = if (event.satisfied) "correct" else "needs more detail",
                        isMicOn = false,
                        awaitingConfirm = event.canAdvance,
                        dailyScore = nextDailyScore,
                        starBalance = if (event.starBalance > 0 || event.starDelta != 0) event.starBalance else current.starBalance,
                        messages = appendChatMessage(
                            current.messages,
                            ChatSpeaker.Eva,
                            buildPracticeFeedback(event) + starGainText,
                        ),
                    )
                }
                is StarRewardEvent -> current.copy(
                    status = event.message.ifBlank { "+${event.starDelta} Star" },
                    starBalance = if (event.starBalance > 0 || event.starDelta != 0) event.starBalance else current.starBalance,
                )
                is SentenceBuilderFeedbackEvent -> {
                    val builder = if (current.sentenceBuilder.answer.isBlank() && event.answer.isNotBlank()) current.sentenceBuilder.copy(answer = event.answer) else current.sentenceBuilder
                    val goalGain = if (event.correct) {
                        if (event.helpUsed) 2 else 10
                    } else 0
                    
                    if (event.correct && current.mode == SessionMode.OpicSentenceBuilder) {
                        viewModelScope.launch {
                            kotlinx.coroutines.delay(1200)
                            nextQuestion()
                        }
                    }
                    val starGainText = if (event.starDelta > 0) " +${event.starDelta} Star" else ""
                    val comboText = if (event.comboBonus > 0) " (Combo +${event.comboBonus})" else ""
                    val keepCombo = event.correct || event.softRetry
                    val nextDailyScore = rememberDailyScore((current.dailyScore + goalGain).coerceAtMost(100))
                    current.copy(
                        practiceLevel = event.level,
                        levelScore = event.levelScore,
                        dailyScore = nextDailyScore,
                        starBalance = if (event.starBalance > 0 || event.starDelta != 0) event.starBalance else current.starBalance,
                        status = if (event.correct) "correct" else if (event.softRetry) "almost" else "try again",
                        sentenceBuilder = builder,
                        builderFeedback = event.feedback + starGainText + comboText,
                        builderComboLabel = if (keepCombo) event.comboLabel else "",
                        builderComboStreak = if (keepCombo) event.comboStreak else 0,
                        builderComboBonus = if (event.correct) event.comboBonus else 0,
                        builderMeaning = event.meaning,
                        builderFocus = event.focus,
                        showBuilderCorrectPopup = event.correct && current.mode != SessionMode.OpicSentenceBuilder,
                        showBuilderLevelChoicePopup = false,
                        builderLevelChoiceCurrent = event.level,
                        builderLevelChoiceNext = (event.level + 1).coerceAtMost(4),
                        builderLevelChoiceCurrentLabel = event.levelLabel,
                        builderLevelChoiceNextLabel = levelLabelForBuilder((event.level + 1).coerceAtMost(4)),
                        builderLevelChoiceMessage = "레벨업 조건을 달성했어요. 같은 난이도에서 다른 문제를 더 풀까요, 아니면 다음 난이도로 갈까요?",
                        builderShowAnswer = !event.correct && !event.softRetry,
                    )
                }
                is LevelUpEvent -> current.copy(status = "level up", practiceLevel = event.level, levelScore = 0)
                is SentenceBuilderLevelChoiceEvent -> current.copy(
                    status = "level choice",
                    showBuilderCorrectPopup = false,
                    showBuilderLevelChoicePopup = true,
                    builderLevelChoiceCurrent = event.currentLevel,
                    builderLevelChoiceNext = event.nextLevel,
                    builderLevelChoiceCurrentLabel = event.currentLevelLabel,
                    builderLevelChoiceNextLabel = event.nextLevelLabel,
                    builderLevelChoiceMessage = event.message,
                )
                is SentenceBuilderAllCompleteEvent -> {
                    clearActiveSession(current.mode.wireValue)
                    current.copy(
                        status = "all complete",
                        isConnected = false,
                        isMicOn = false,
                        showBuilderCorrectPopup = false,
                        showBuilderQualityRating = false,
                        showBuilderLevelChoicePopup = false,
                        showBuilderAllCompletePopup = true,
                        builderAllCompleteTitle = event.title.ifBlank { "축하합니다!" },
                        builderAllCompleteMessage = event.message.ifBlank { "모든 Sentence Builder 문제를 해결했어요." },
                    )
                }
                is SentenceBuilderQualityRatingSavedEvent -> current.copy(
                    builderFeedback = "문항 평가를 저장했어요.",
                    showBuilderQualityRating = false,
                )
                is RescueStartedEvent -> current.copy(status = "hint loading")
                is RescueHintEvent -> current.copy(
                    currentHint = event.text,
                    status = "hint",
                    messages = appendChatMessage(current.messages, ChatSpeaker.Coach, event.text),
                )
                is WordSuggestionEvent -> current.copy(
                    status = "word",
                    messages = appendChatMessage(current.messages, ChatSpeaker.Word, event.text),
                )
                is AgentResponseEvent -> current.copy(
                    status = "agent",
                    showPageAgent = true,
                    isAgentMicOn = false,
                    isAgentThinking = false,
                    agentAnswer = event.text,
                    messages = appendChatMessage(current.messages, ChatSpeaker.Agent, event.text),
                ).also { agentTimeoutJob?.cancel() }
                is FinishedEvent -> {
                    clearActiveSession(current.mode.wireValue)
                    current.copy(status = "finished", isConnected = false, isMicOn = false)
                }
                is ErrorEvent -> {
                    guidedSubmitTimeoutJob?.cancel()
                    current.copy(status = "error: ${event.message}", isAgentThinking = false)
                }
            }
        }
    }

    override fun onAudio(bytes: ByteArray) {
        questionAudioReceived = true
        questionFallbackJob?.cancel()
        audioIO.playPcm24k(bytes)
    }

    override fun onClosed() {
        stallJob?.cancel()
        agentTimeoutJob?.cancel()
        guidedSubmitTimeoutJob?.cancel()
        questionFallbackJob?.cancel()
        speechToText.stop()
        audioIO.stopSpeaker()
        audioIO.stopVoice()
        _state.update { it.copy(status = "closed", isConnected = false, isMicOn = false) }
    }

    override fun onError(message: String) {
        agentTimeoutJob?.cancel()
        guidedSubmitTimeoutJob?.cancel()
        _state.update { it.copy(status = "error: $message", isAgentThinking = false) }
    }

    override fun onCleared() {
        stallJob?.cancel()
        agentTimeoutJob?.cancel()
        guidedSubmitTimeoutJob?.cancel()
        questionFallbackJob?.cancel()
        client.close()
        audioIO.release()
        speechToText.destroy()
        tts?.stop()
        tts?.shutdown()
        tts = null
        super.onCleared()
    }

    private fun playEventVoice(event: ServerEvent) {
        val voiceUrl = when (event) {
            is PracticeFeedbackEvent -> event.voiceUrl
            is SentenceBuilderFeedbackEvent -> event.voiceUrl
            is LevelUpEvent -> event.voiceUrl
            is SentenceBuilderLevelChoiceEvent -> event.voiceUrl
            is RescueHintEvent -> event.voiceUrl
            is SentenceBuilderAllCompleteEvent -> event.voiceUrl
            else -> ""
        }
        if (voiceUrl.isBlank()) return
        viewModelScope.launch(Dispatchers.IO) {
            runCatching { audioIO.playVoiceUrl(voiceUrl) }
                .onFailure { Log.w(TAG, "voice playback failed: $voiceUrl", it) }
        }
    }

    private fun scheduleStallHint() {
        stallJob?.cancel()
        stallJob = viewModelScope.launch {
            delay(5000)
            val current = _state.value
            if (current.isMicOn && current.transcript.isBlank()) {
                client.requestStallHint(current.transcript, 5.0)
            }
        }
    }

    private fun handleLocalTranscript(text: String, isFinal: Boolean) {
        if (agentMicActive) {
            _state.update { current ->
                current.copy(agentDraft = text, status = "agent listening")
            }
            return
        }
        if (!_state.value.isMicOn || text.isBlank()) return
        if (isFinal) {
            localFinalTranscript = appendTranscript(localFinalTranscript, text)
            localPartialTranscript = ""
            client.sendTranscript(localFinalTranscript, true)
        } else {
            localPartialTranscript = text.trim()
        }
        _state.update { current ->
            val transcript = transcriptDisplay(localFinalTranscript, localPartialTranscript)
            current.copy(
                transcript = transcript,
                messages = upsertActiveUserMessage(current.messages, transcript),
            )
        }
    }

    private fun scheduleGuidedSubmitTimeout() {
        guidedSubmitTimeoutJob?.cancel()
        guidedSubmitTimeoutJob = viewModelScope.launch {
            delay(10000)
            _state.update { current ->
                if (current.mode == SessionMode.GuidedPractice && current.status == "processing") {
                    current.copy(
                        status = "submit timeout",
                        messages = appendChatMessage(
                            current.messages,
                            ChatSpeaker.Coach,
                            "Submit 응답이 없어요. 서버 로그에 [submit_text]가 찍히는지 확인해줘.",
                        ),
                    )
                } else {
                    current
                }
            }
        }
    }

    private fun levelLabelForBuilder(level: Int): String = when (level.coerceIn(1, 4)) {
        1 -> "IM2"
        2 -> "IM3"
        3 -> "IH"
        else -> "AL"
    }

    private fun sentenceBuilderOrFallback(event: SessionEvent): SentenceBuilderData {
        if (event.mode != SessionMode.SentenceBuilder.wireValue &&
            event.mode != SessionMode.SentenceBuilderVoice.wireValue &&
            event.mode != SessionMode.OpicSentenceBuilder.wireValue) { // ◀ 이 조건 추가
            return event.sentenceBuilder
        }

        val levelLabel = levelLabelForBuilder(event.practiceLevel)
        val pairs = fallbackSentenceBuilderPairs(levelLabel)
        val index = (event.qNum - 1).coerceIn(0, pairs.lastIndex)
        val pair = pairs[index]
        val incoming = event.sentenceBuilder
        val answer = incoming.answer.ifBlank { pair.second }
        val tokens = if (incoming.tokens.isNotEmpty()) incoming.tokens else stableTokenOrder(answer)

        return SentenceBuilderData(
            korean = incoming.korean.ifBlank { event.question.ifBlank { pair.first } },
            answer = answer,
            tokens = tokens,
            levelLabel = incoming.levelLabel.ifBlank { levelLabel },
            hint = incoming.hint.ifBlank { "Find the subject and verb first, then add time or place expressions." },
            isVoiceMode = incoming.isVoiceMode || event.mode == SessionMode.SentenceBuilderVoice.wireValue,
        )
    }

    private fun upsertActiveUserMessage(messages: List<ChatMessage>, text: String): List<ChatMessage> {
        val id = activeUserMessageId ?: nextMessageId++.also { activeUserMessageId = it }
        val next = ChatMessage(id, ChatSpeaker.User, text)
        return if (messages.any { it.id == id }) messages.map { if (it.id == id) next else it } else messages + next
    }

    private fun replaceLatestUserMessage(messages: List<ChatMessage>, text: String): List<ChatMessage> {
        val id = activeUserMessageId ?: messages.lastOrNull { it.speaker == ChatSpeaker.User }?.id ?: return messages
        return messages.map { if (it.id == id) it.copy(text = text) else it }
    }

    private fun fallbackSentenceBuilderPairs(levelLabel: String): List<Pair<String, String>> = when (levelLabel) {
        "IM3" -> listOf(
            "나는 스트레스를 받을 때 산책을 해." to "I go for a walk when I feel stressed.",
            "나는 시간이 있으면 친구를 만나." to "I meet my friends when I have time.",
            "나는 기분 전환이 필요할 때 음악을 들어." to "I listen to music when I need a break.",
        )
        "IH" -> listOf(
            "내가 그것을 좋아하는 가장 큰 이유는 마음이 편해지기 때문이야." to "The main reason I like it is that it helps me refresh my mind.",
            "그 경험은 내 일상에 좋은 영향을 줬어." to "That experience had a positive effect on my daily life.",
            "나는 그 순간이 아직도 기억에 남아." to "I still remember that moment clearly.",
        )
        "AL" -> listOf(
            "그 경험을 통해 예상치 못한 상황에서도 침착하게 행동하는 법을 배웠어." to "Through that experience, I learned how to stay calm even in unexpected situations.",
            "시간이 지나면서 내 생각은 조금씩 달라졌어." to "Over time, my perspective has gradually changed.",
            "이런 변화는 사람들이 일상을 보내는 방식에도 영향을 준다고 생각해." to "I think this change also affects the way people live their daily lives.",
        )
        else -> listOf(
            "나는 보통 주말에 영화를 봐." to "I usually watch movies on weekends.",
            "나는 집에서 쉬는 걸 좋아해." to "I like relaxing at home.",
            "나는 이 주제에 관심이 있어." to "I am interested in this topic.",
        )
    }

    private fun stableTokenOrder(answer: String): List<String> {
        val tokens = answer.split(" ").filter { it.isNotBlank() }
        val ordered = tokens.sortedBy { it.hashCode() }
        return if (ordered == tokens && ordered.size > 1) ordered.drop(1) + ordered.first() else ordered
    }

    private fun appendChatMessage(messages: List<ChatMessage>, speaker: ChatSpeaker, text: String): List<ChatMessage> =
        if (text.isBlank()) messages else messages + ChatMessage(nextMessageId++, speaker, text)

    private fun transcriptDisplay(finalText: String, partialText: String): String =
        appendTranscript(finalText, partialText)

    private fun appendTranscript(base: String, addition: String): String {
        val left = base.trim()
        val right = addition.trim()
        if (left.isBlank()) return right
        if (right.isBlank()) return left
        if (left.contains(right, ignoreCase = true)) return left
        if (right.contains(left, ignoreCase = true)) return right

        val leftWords = left.split(Regex("\\s+")).filter { it.isNotBlank() }
        val rightWords = right.split(Regex("\\s+")).filter { it.isNotBlank() }
        val maxOverlap = minOf(leftWords.size, rightWords.size)
        for (size in maxOverlap downTo 1) {
            val leftTail = leftWords.takeLast(size).joinToString(" ").lowercase()
            val rightHead = rightWords.take(size).joinToString(" ").lowercase()
            if (leftTail == rightHead) {
                return (leftWords + rightWords.drop(size)).joinToString(" ").trim()
            }
        }
        return "$left $right".trim()
    }

    private fun buildPracticeFeedback(event: PracticeFeedbackEvent): String = buildString {
        if (event.feedback.isNotBlank()) append(event.feedback)
        if (event.improvement.isNotBlank()) {
            if (isNotEmpty()) append("\n")
            append(event.improvement)
        }
    }.ifBlank { if (event.satisfied) "좋아요. 계속 진행해보세요." else "조금만 더 구체적으로 말해볼까요?" }
}
