package com.opic.live

sealed interface ServerEvent {
    val type: String
}

data class LiveReadyEvent(
    override val type: String = "live_ready",
    val model: String = "",
) : ServerEvent

data class SentenceBuilderData(
    val korean: String = "",
    val answer: String = "",
    val tokens: List<String> = emptyList(),
    val levelLabel: String = "IM2",
    val isReview: Boolean = false,
    val reviewLabel: String = "",
    val hint: String = "",
    val isVoiceMode: Boolean = false,
)

data class BlankStarter(
    val blankText: String = "",
    val answer: String = "",
    val original: String = ""
)

data class GuidedPracticeData(
    val prompt: String = "",
    val question: String = "",
    val starters: List<String> = emptyList(),
    val targetSentence: String = "",
    val blankText: String = "",
    val blankAnswer: String = "",
    val blankPrefix: String = "",
    val blankSuffix: String = "",
    val instruction: String = "",
    val part: String = "",
    val topic: String = "",
    val blankStarters: List<BlankStarter> = emptyList()
)

data class ScriptReadingData(
    val script: String = "",
    val instruction: String = "",
    val targetWordCount: Int = 0,
)

data class SessionEvent(
    override val type: String = "session",
    val id: String,
    val mode: String,
    val qNum: Int,
    val question: String,
    val questionType: String,
    val topic: String,
    val practicePart: String,
    val practiceLevel: Int = 1,
    val levelScore: Int = 0,
    val recordCount: Int = 0,
    val rescueCount: Int = 0,
    val avatarId: String = "teacher_a",
    val avatarImageUrls: Map<String, String> = emptyMap(),
    val sentenceBuilder: SentenceBuilderData = SentenceBuilderData(),
    val guidedPractice: GuidedPracticeData = GuidedPracticeData(),
    val scriptReading: ScriptReadingData = ScriptReadingData(),
    val blankStarter: BlankStarter? = null,
    val opicSbPrompt: String = "",
) : ServerEvent


data class AvatarStatus(
    val mood: String = "idle",
    val score: Int = 0,
    val message: String = "",
    val line: String = "",
    val avatarId: String = "teacher_a",
    val avatarImageUrls: Map<String, String> = emptyMap(),
    val availableAvatars: List<String> = listOf("teacher_a"),
    val voiceUrl: String = "",
    val star: Int = 0,
)

data class AvatarShopItem(
    val itemId: String = "",
    val kind: String = "",
    val state: String = "",
    val title: String = "",
    val price: Int = 0,
    val originalPrice: Int = 0,
    val discountPercent: Int = 0,
    val owned: Boolean = false,
    val canBuy: Boolean = false,
    val requires: List<String> = emptyList(),
)

data class AvatarShopAvatar(
    val avatarId: String = "",
    val name: String = "",
    val owned: Boolean = false,
    val ownedStates: List<String> = emptyList(),
    val avatarItem: AvatarShopItem? = null,
    val stateItems: List<AvatarShopItem> = emptyList(),
)

data class AvatarShop(
    val star: Int = 0,
    val selectedAvatarId: String = "teacher_a",
    val freeAvatarId: String = "teacher_a",
    val avatars: List<AvatarShopAvatar> = emptyList(),
)

data class WeeklyDailyStat(
    val label: String = "",
    val date: String = "",
    val score: Int = 0,
    val answered: Int = 0,
    val completed: Int = 0,
    val review: Int = 0,
    val hints: Int = 0,
    val studied: Boolean = false,
)

data class WeeklyCountItem(
    val label: String = "",
    val count: Int = 0,
)

data class WeeklyReport(
    val title: String = "주간 학습 리포트",
    val weekRange: String = "",
    val score: Int = 0,
    val studyDays: Int = 0,
    val goalDays: Int = 7,
    val completedCount: Int = 0,
    val reviewCount: Int = 0,
    val answerCount: Int = 0,
    val hintCount: Int = 0,
    val silenceCount: Int = 0,
    val fillerCount: Int = 0,
    val correctRate: Int = 0,
    val avgQuality: Double = 0.0,
    val levelLabel: String = "IM2",
    val daily: List<WeeklyDailyStat> = emptyList(),
    val weakParts: List<WeeklyCountItem> = emptyList(),
    val weakTypes: List<WeeklyCountItem> = emptyList(),
    val weakTopics: List<WeeklyCountItem> = emptyList(),
    val weaknessTags: List<WeeklyCountItem> = emptyList(),
    val nextRoute: List<CoachPlanStep> = emptyList(),
    val recommendations: List<String> = emptyList(),
    val summary: String = "",
    val comparisonText: String = "",
    val previousDayScore: Int = 0,
    val previousWeekAverageScore: Int = 0,
    val previousWeekScore: Int = 0,
    val improvementVsYesterdayPercent: Int = 0,
    val improvementVsLastWeekAvgPercent: Int = 0,
    val improvementVsLastWeekPercent: Int = 0,
)

data class CoachReadiness(
    val stage: String = "starter",
    val reason: String = "",
)

data class CoachProfileSummary(
    val estimatedLevel: String = "IM2",
    val eventCount: Int = 0,
    val weakTopics: List<String> = emptyList(),
    val strongTopics: List<String> = emptyList(),
    val weaknessTags: List<String> = emptyList(),
    val hintDependencyRate: Double = 0.0,
    val answerViewDependencyRate: Double = 0.0,
)

data class CoachPlanStep(
    val mode: String = "sentence_builder",
    val label: String = "",
    val title: String = "",
    val count: Int = 0,
    val level: String = "IM2",
    val topic: String = "",
    val questionType: String = "",
    val memoryPart: String = "",
    val reason: String = "",
    val weaknessTags: List<String> = emptyList(),
)

data class CoachTodayPlan(
    val goal: String = "오늘의 맞춤 오픽 훈련",
    val estimatedLevel: String = "IM2",
    val readiness: CoachReadiness = CoachReadiness(),
    val recommendedSteps: List<CoachPlanStep> = emptyList(),
    val weeklyRoute: List<CoachPlanStep> = emptyList(),
    val recentEventCount: Int = 0,
)

data class CoachHome(
    val headline: String = "오늘의 AI 코치 추천",
    val message: String = "Sentence Builder부터 가볍게 시작해보세요.",
    val profileSummary: CoachProfileSummary = CoachProfileSummary(),
    val todayPlan: CoachTodayPlan = CoachTodayPlan(),
)
data class TranscriptEvent(
    override val type: String,
    val text: String,
) : ServerEvent
data class CorrectedTranscriptEvent(
    override val type: String = "corrected_transcript",
    val text: String,
    val rawText: String = "",
    val serverText: String = "",
    val source: String = "local",
    val changed: Boolean = false,
    val reason: String = "",
) : ServerEvent


data class QuestionAdvancingEvent(
    override val type: String = "question_advancing",
) : ServerEvent
data class AudioDebugEvent(
    override val type: String = "audio_debug",
    val frames: Int,
    val bytes: Long,
) : ServerEvent

data class PracticeFeedbackEvent(
    override val type: String = "practice_feedback",
    val practicePart: String,
    val satisfied: Boolean,
    val reason: String,
    val question: String,
    val feedback: String = "",
    val meaning: String = "",
    val focus: String = "",
    val improvement: String = "",
    val canAdvance: Boolean = false,
    val topicComplete: Boolean = false,
    val fullScript: String = "",
    val voiceUrl: String = "",
    val starDelta: Int = 0,
    val starBalance: Int = 0,
) : ServerEvent

data class StarRewardEvent(
    override val type: String = "star_reward",
    val source: String = "",
    val starDelta: Int = 0,
    val starBalance: Int = 0,
    val message: String = "",
) : ServerEvent

data class SentenceBuilderFeedbackEvent(
    override val type: String = "sentence_builder_feedback",
    val correct: Boolean = false,
    val selected: String = "",
    val answer: String = "",
    val feedback: String = "",
    val meaning: String = "",
    val focus: String = "",
    val level: Int = 1,
    val levelLabel: String = "IM2",
    val levelScore: Int = 0,
    val leveledUp: Boolean = false,
    val previousLevel: Int = 1,
    val helpUsed: Boolean = false,
    val voiceUrl: String = "",
    val starDelta: Int = 0,
    val starBalance: Int = 0,
    val comboStreak: Int = 0,
    val comboBonus: Int = 0,
    val comboLabel: String = "",
    val softRetry: Boolean = false,
    val softRetryReason: String = "",
) : ServerEvent

data class LevelUpEvent(
    override val type: String = "level_up",
    val level: Int,
    val previousLevel: Int,
    val message: String,
    val voiceUrl: String = "",
) : ServerEvent

data class SentenceBuilderLevelChoiceEvent(
    override val type: String = "sentence_builder_level_choice",
    val currentLevel: Int = 1,
    val currentLevelLabel: String = "IM2",
    val nextLevel: Int = 2,
    val nextLevelLabel: String = "IM3",
    val message: String = "",
    val voiceUrl: String = "",
) : ServerEvent

data class RescueStartedEvent(
    override val type: String = "rescue_started",
    val reason: String,
) : ServerEvent

data class RescueHintEvent(
    override val type: String = "rescue_hint",
    val reason: String,
    val text: String,
    val voiceUrl: String = "",
) : ServerEvent

data class WordSuggestionEvent(
    override val type: String = "word_suggestion",
    val text: String,
    val query: String = "",
) : ServerEvent

data class AgentResponseEvent(
    override val type: String = "agent_response",
    val text: String,
    val query: String = "",
    val inferredIssue: String = "general",
) : ServerEvent

data class SentenceBuilderAllCompleteEvent(
    override val type: String = "sentence_builder_all_complete",
    val title: String = "",
    val message: String = "",
    val levelLabel: String = "AL",
    val voiceUrl: String = "",
) : ServerEvent

data class SentenceBuilderQualityRatingSavedEvent(
    override val type: String = "sentence_builder_quality_rating_saved",
    val metric: String = "",
    val score: Int = 0,
    val message: String = "",
) : ServerEvent

data class FinishedEvent(
    override val type: String = "finished",
) : ServerEvent

data class ErrorEvent(
    override val type: String,
    val message: String,
) : ServerEvent
