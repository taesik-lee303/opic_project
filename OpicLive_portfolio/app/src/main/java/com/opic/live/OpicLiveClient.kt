package com.opic.live

import android.util.Log
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.io.IOException
import java.net.URLEncoder

class OpicLiveClient(
    private val baseHttpUrl: String,
    private val baseWsUrl: String,
    private val listener: Listener,
    private val okHttpClient: OkHttpClient = OkHttpClient(),
) {
    interface Listener {
        fun onServerEvent(event: ServerEvent)
        fun onAudio(bytes: ByteArray)
        fun onClosed()
        fun onError(message: String)
    }

    private val json = Json { ignoreUnknownKeys = true }
    private var webSocket: WebSocket? = null

    @Throws(IOException::class)
    fun createSession(mode: String, practiceLevel: Int = 1, avatarId: String = "teacher_a"): SessionEvent {
        val payload = buildJsonObject {
            put("mode", mode)
            put("practice_level", practiceLevel)
            put("avatar_id", avatarId)
        }.toString()
        val body = payload.toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$baseHttpUrl/sessions")
            .post(body)
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Session create failed: HTTP ${response.code}")
            }
            val text = response.body?.string().orEmpty()
            val obj = json.parseToJsonElement(text) as JsonObject
            return decodeSessionEvent(obj)
        }
    }

    fun connect(sessionId: String) {
        val previousSocket = webSocket
        webSocket = null
        previousSocket?.close(1000, "replaced")

        val request = Request.Builder()
            .url("$baseWsUrl/sessions/$sessionId/live")
            .build()
        webSocket = okHttpClient.newWebSocket(request, socketListener)
    }

    @Throws(IOException::class)
    fun getSession(sessionId: String): SessionEvent {
        val request = Request.Builder()
            .url("$baseHttpUrl/sessions/$sessionId")
            .get()
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Session resume failed: HTTP ${response.code}")
            }
            val text = response.body?.string().orEmpty()
            val obj = json.parseToJsonElement(text) as JsonObject
            return decodeSessionEvent(obj)
        }
    }

    @Throws(IOException::class)
    fun createCoachSession(mode: String = "", practiceLevel: Int = 0, avatarId: String = "teacher_a"): SessionEvent {
        val payload = buildJsonObject {
            if (mode.isNotBlank()) put("mode", mode)
            if (practiceLevel > 0) put("practice_level", practiceLevel)
            put("avatar_id", avatarId)
        }.toString()
        val body = payload.toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$baseHttpUrl/coach/start")
            .post(body)
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException(response.body?.string().orEmpty().ifBlank { "Coach session create failed: HTTP ${response.code}" })
            }
            val text = response.body?.string().orEmpty()
            val obj = json.parseToJsonElement(text) as JsonObject
            return decodeSessionEvent(obj)
        }
    }

    @Throws(IOException::class)
    fun changeUserLevel(level: String): Boolean {
        val payload = buildJsonObject {
            put("level", level)
        }.toString()
        val body = payload.toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$baseHttpUrl/coach/level")
            .post(body)
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Level change failed: HTTP ${response.code}")
            }
            return true
        }
    }

    @Throws(IOException::class)
    fun getLatestReport(): String {
        val request = Request.Builder()
            .url("$baseHttpUrl/reports/latest")
            .get()
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Report load failed: HTTP ${response.code}")
            }
            val text = response.body?.string().orEmpty()
            val obj = json.parseToJsonElement(text) as JsonObject
            return obj.string("summary_text").ifBlank { "No report available." }
        }
    }

    @Throws(IOException::class)
    fun getQuestionReport(): String {
        val request = Request.Builder()
            .url("$baseHttpUrl/reports/questions")
            .get()
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Question report load failed: HTTP ${response.code}")
            }
            val text = response.body?.string().orEmpty()
            val obj = json.parseToJsonElement(text) as JsonObject
            return obj.string("summary_text").ifBlank { "No question report available." }
        }
    }

    @Throws(IOException::class)
    fun getWeeklyReport(): WeeklyReport {
        val request = Request.Builder()
            .url("$baseHttpUrl/reports/weekly")
            .get()
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Weekly report load failed: HTTP ${response.code}")
            }
            val text = response.body?.string().orEmpty()
            val obj = json.parseToJsonElement(text) as JsonObject
            return obj.weeklyReportLike("주간 학습 리포트")
        }
    }

    @Throws(IOException::class)
    fun getDailyReport(): WeeklyReport {
        val request = Request.Builder()
            .url("$baseHttpUrl/reports/daily")
            .get()
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Daily report load failed: HTTP ${response.code}")
            }
            val text = response.body?.string().orEmpty()
            val obj = json.parseToJsonElement(text) as JsonObject
            return obj.weeklyReportLike("Daily Report")
        }
    }

    @Throws(IOException::class)
    fun getCoachHome(): CoachHome {
        val request = Request.Builder()
            .url("$baseHttpUrl/coach/home")
            .get()
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Coach home load failed: HTTP ${response.code}")
            }
            val obj = json.parseToJsonElement(response.body?.string().orEmpty()) as JsonObject
            return obj.coachHome()
        }
    }


    @Throws(IOException::class)
    fun getAvatarStatus(avatarId: String? = null): AvatarStatus {
        val url = if (avatarId.isNullOrBlank()) {
            "$baseHttpUrl/avatar/status"
        } else {
            val encodedAvatarId = URLEncoder.encode(avatarId, "UTF-8")
            "$baseHttpUrl/avatar/status?avatar_id=$encodedAvatarId"
        }
        val request = Request.Builder()
            .url(url)
            .get()
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Avatar status load failed: HTTP ${response.code}")
            }
            val text = response.body?.string().orEmpty()
            val obj = json.parseToJsonElement(text) as JsonObject
            return AvatarStatus(
                mood = obj.string("mood").ifBlank { "idle" },
                score = obj.int("score"),
                message = obj.string("message"),
                line = obj.string("line"),
                avatarId = obj.avatarId(),
                avatarImageUrls = obj.avatarImageUrls(),
                availableAvatars = obj.stringList("available_avatars").ifEmpty { listOf("teacher_a") },
                voiceUrl = obj.string("voice_url"),
                star = obj.int("star"),
            )
        }
    }

    @Throws(IOException::class)
    fun getAvatarShop(): AvatarShop {
        val request = Request.Builder()
            .url("$baseHttpUrl/shop/avatar")
            .get()
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Shop load failed: HTTP ${response.code}")
            }
            val obj = json.parseToJsonElement(response.body?.string().orEmpty()) as JsonObject
            return obj.avatarShop()
        }
    }

    @Throws(IOException::class)
    fun purchaseAvatarItem(itemId: String): AvatarShop {
        val payload = buildJsonObject { put("item_id", itemId) }.toString()
        val body = payload.toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$baseHttpUrl/shop/avatar/purchase")
            .post(body)
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException(response.body?.string().orEmpty().ifBlank { "Purchase failed: HTTP ${response.code}" })
            }
            val obj = json.parseToJsonElement(response.body?.string().orEmpty()) as JsonObject
            return obj.avatarShop()
        }
    }

    @Throws(IOException::class)
    fun selectAvatar(avatarId: String): AvatarStatus {
        val payload = buildJsonObject { put("avatar_id", avatarId) }.toString()
        val body = payload.toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$baseHttpUrl/shop/avatar/select")
            .post(body)
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException(response.body?.string().orEmpty().ifBlank { "Avatar select failed: HTTP ${response.code}" })
            }
            val obj = json.parseToJsonElement(response.body?.string().orEmpty()) as JsonObject
            return AvatarStatus(
                mood = obj.string("mood").ifBlank { "idle" },
                score = obj.int("score"),
                message = obj.string("message"),
                line = obj.string("line"),
                avatarId = obj.avatarId(),
                avatarImageUrls = obj.avatarImageUrls(),
                availableAvatars = obj.stringList("available_avatars").ifEmpty { listOf("teacher_a") },
                voiceUrl = obj.string("voice_url"),
                star = obj.int("star"),
            )
        }
    }
    fun sendAudioPcm16(bytes: ByteArray) {
        webSocket?.send(bytes.toByteString(0, bytes.size))
    }

    fun sendTranscript(text: String, isFinal: Boolean) {
        sendEvent("transcript", "text" to text, "is_final" to isFinal.toString())
    }

    fun submitTextAnswer(text: String) {
        sendEvent("submit_text_answer", "text" to text)
    }

    @Throws(IOException::class)
    fun submitTextAnswerHttp(sessionId: String, text: String): PracticeFeedbackEvent {
        val payload = buildJsonObject { put("text", text) }.toString()
        val body = payload.toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$baseHttpUrl/sessions/$sessionId/submit-text")
            .post(body)
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException(response.body?.string().orEmpty().ifBlank { "Text submit failed: HTTP ${response.code}" })
            }
            val obj = json.parseToJsonElement(response.body?.string().orEmpty()) as JsonObject
            return decodePracticeFeedbackEvent(obj)
        }
    }

    fun micStarted() {
        sendEvent("mic_started")
    }

    fun micStopped() {
        sendEvent("mic_stopped")
    }

    fun cancelInput(transcript: String) {
        sendEvent("cancel_input", "transcript" to transcript)
    }

    fun requestHint() {
        sendEvent("manual_rescue")
    }

    fun requestWords() {
        sendEvent("word_request")
    }

    fun askPageAgent(text: String) {
        sendEvent("agent_question", "text" to text)
    }

    @Throws(IOException::class)
    fun askPageAgentHttp(sessionId: String, text: String, selected: String = "", transcript: String = ""): AgentResponseEvent {
        val payload = buildJsonObject {
            put("text", text)
            put("selected", selected)
            put("transcript", transcript)
        }.toString()
        val body = payload.toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$baseHttpUrl/sessions/$sessionId/agent")
            .post(body)
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("Agent request failed: HTTP ${response.code}")
            }
            val obj = json.parseToJsonElement(response.body?.string().orEmpty()) as JsonObject
            return AgentResponseEvent(
                text = obj.string("text"),
                query = obj.string("query"),
                inferredIssue = obj.string("inferred_issue").ifBlank { "general" },
            )
        }
    }

    fun requestStallHint(transcript: String, silenceSeconds: Double) {
        sendEvent(
            "speech_stall",
            "transcript" to transcript,
            "silence_seconds" to silenceSeconds.toString(),
        )
    }

    fun nextQuestion() {
        sendEvent("next_question")
    }

    fun confirmFeedback() {
        sendEvent("confirm_feedback")
    }

    @Throws(IOException::class)
    fun confirmPracticeHttp(sessionId: String): ServerEvent {
        val body = "{}".toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$baseHttpUrl/sessions/$sessionId/confirm-practice")
            .post(body)
            .build()
        okHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException(response.body?.string().orEmpty().ifBlank { "Confirm failed: HTTP ${response.code}" })
            }
            return decodeServerEvent(response.body?.string().orEmpty())
        }
    }

    fun checkSentenceBuilder(selected: String) {
        sendEvent("sentence_builder_check", "selected" to selected)
    }

    fun sentenceBuilderAnswerViewed() {
        sendEvent("sentence_builder_answer_viewed")
    }

    fun chooseSentenceBuilderLevel(choice: String) {
        sendEvent("sentence_builder_level_choice", "choice" to choice)
    }

    fun rateSentenceBuilderQuality(metric: String, score: Int) {
        sendEvent(
            "sentence_builder_quality_rating",
            "metric" to metric,
            "score" to score.coerceIn(1, 3).toString(),
        )
    }

    fun finish() {
        sendEvent("finish")
    }

    fun close() {
        val socket = webSocket
        webSocket = null
        socket?.close(1000, "client close")
    }

    private fun sendEvent(type: String, vararg values: Pair<String, String>) {
        val payload = buildJsonObject {
            put("type", type)
            values.forEach { (key, value) -> put(key, value) }
        }
        val socket = webSocket
        if (socket == null) {
            listener.onError("WebSocket is not connected")
            return
        }
        if (!socket.send(payload.toString())) {
            listener.onError("WebSocket send failed")
        }
    }

    private fun isActiveSocket(socket: WebSocket): Boolean = socket == webSocket



    private fun JsonObject.currentBlankStarter(): BlankStarter? {
        val qNum = this.int("q_num")
        val arr = this["blank_starters"]?.jsonArray ?: return null
        if (qNum > 0 && qNum - 1 < arr.size) {
            val obj = arr[qNum - 1] as? JsonObject ?: return null
            return BlankStarter(
                blankText = obj.string("blank_text"),
                answer = obj.string("answer"),
                original = obj.string("original")
            )
        }
        return null
    }

    private fun decodeSessionEvent(obj: JsonObject): SessionEvent = SessionEvent(
        id = obj.string("id").ifBlank { throw IOException("Session response has no id") },
        mode = obj.string("mode"),
        qNum = obj.int("q_num"),
        question = obj.string("question"),
        questionType = obj.string("question_type"),
        topic = obj.string("topic"),
        practicePart = obj.string("practice_part"),
        practiceLevel = obj.int("practice_level").coerceAtLeast(1),
        levelScore = obj.int("level_score"),
        recordCount = obj.int("record_count"),
        rescueCount = obj.int("rescue_count"),
        avatarId = obj.avatarId(),
        avatarImageUrls = obj.avatarImageUrls(),
        sentenceBuilder = obj.sentenceBuilderData(),
        guidedPractice = obj.guidedPracticeData(),
        scriptReading = obj.scriptReadingData(),
        blankStarter = obj.currentBlankStarter(),
        opicSbPrompt = obj.string("opic_sb_prompt"),
    )

    private fun decodeServerEvent(text: String): ServerEvent {
        val obj = json.parseToJsonElement(text) as JsonObject
        val type = obj["type"]?.jsonPrimitive?.contentOrNull.orEmpty()
        return when (type) {
            "live_ready" -> LiveReadyEvent(model = obj.string("model"))
            "session" -> decodeSessionEvent(obj)
            "input_transcript", "output_transcript" -> TranscriptEvent(type = type, text = obj.string("text"))
            "corrected_transcript" -> CorrectedTranscriptEvent(
                text = obj.string("text"),
                rawText = obj.string("raw_text"),
                serverText = obj.string("server_text"),
                source = obj.string("source"),
                changed = obj.boolean("changed"),
                reason = obj.string("reason"),
            )
            "audio_debug" -> AudioDebugEvent(frames = obj.int("frames"), bytes = obj.long("bytes"))
            "question_advancing" -> QuestionAdvancingEvent()
            "practice_feedback" -> decodePracticeFeedbackEvent(obj)
            "star_reward" -> StarRewardEvent(
                source = obj.string("source"),
                starDelta = obj.int("star_delta"),
                starBalance = obj.int("star_balance"),
                message = obj.string("message"),
            )
            "sentence_builder_feedback" -> SentenceBuilderFeedbackEvent(
                correct = obj.boolean("correct"),
                selected = obj.string("selected"),
                answer = obj.string("answer"),
                feedback = obj.string("feedback"),
                meaning = obj.string("meaning"),
                focus = obj.string("focus"),
                level = obj.int("level").coerceAtLeast(1),
                levelLabel = obj.string("level_label").ifBlank { "IM2" },
                levelScore = obj.int("level_score"),
                leveledUp = obj.boolean("leveled_up"),
                previousLevel = obj.int("previous_level").coerceAtLeast(1),
                helpUsed = obj.boolean("help_used"),
                voiceUrl = obj.string("voice_url"),
                starDelta = obj.int("star_delta"),
                starBalance = obj.int("star_balance"),
                comboStreak = obj.int("combo_streak"),
                comboBonus = obj.int("combo_bonus"),
                comboLabel = obj.string("combo_label"),
                softRetry = obj.boolean("soft_retry"),
                softRetryReason = obj.string("soft_retry_reason"),
            )
            "level_up" -> LevelUpEvent(
                level = obj.int("level"),
                previousLevel = obj.int("previous_level"),
                message = obj.string("message"),
                voiceUrl = obj.string("voice_url"),
            )
            "sentence_builder_level_choice" -> SentenceBuilderLevelChoiceEvent(
                currentLevel = obj.int("current_level").coerceAtLeast(1),
                currentLevelLabel = obj.string("current_level_label").ifBlank { "IM2" },
                nextLevel = obj.int("next_level").coerceAtLeast(1),
                nextLevelLabel = obj.string("next_level_label").ifBlank { "IM3" },
                message = obj.string("message"),
                voiceUrl = obj.string("voice_url"),
            )
            "sentence_builder_all_complete" -> SentenceBuilderAllCompleteEvent(
                title = obj.string("title"),
                message = obj.string("message"),
                levelLabel = obj.string("level_label"),
                voiceUrl = obj.string("voice_url"),
            )
            "sentence_builder_quality_rating_saved" -> SentenceBuilderQualityRatingSavedEvent(
                metric = obj.string("metric"),
                score = obj.int("score"),
                message = obj.string("message"),
            )
            "rescue_started" -> RescueStartedEvent(reason = obj.string("reason"))
            "rescue_hint" -> RescueHintEvent(reason = obj.string("reason"), text = obj.string("text"), voiceUrl = obj.string("voice_url"))
            "word_suggestion" -> WordSuggestionEvent(text = obj.string("text"), query = obj.string("query"))
            "agent_response" -> AgentResponseEvent(
                text = obj.string("text"),
                query = obj.string("query"),
                inferredIssue = obj.string("inferred_issue").ifBlank { "general" },
            )
            "finished" -> FinishedEvent()
            "live_error", "error" -> ErrorEvent(type = type, message = obj.string("message"))
            else -> ErrorEvent(type = type.ifBlank { "unknown" }, message = text)
        }
    }

    private fun decodePracticeFeedbackEvent(obj: JsonObject): PracticeFeedbackEvent = PracticeFeedbackEvent(
        practicePart = obj.string("practice_part"),
        satisfied = obj.boolean("satisfied"),
        reason = obj.string("reason"),
        question = obj.string("question"),
        feedback = obj.string("feedback"),
        meaning = obj.string("meaning"),
        focus = obj.string("focus"),
        improvement = obj.string("improvement"),
        canAdvance = obj.boolean("can_advance"),
        topicComplete = obj.boolean("topic_complete"),
        fullScript = obj.string("full_script"),
        voiceUrl = obj.string("voice_url"),
        starDelta = obj.int("star_delta"),
        starBalance = obj.int("star_balance"),
    )



    private fun JsonObject.sentenceBuilderData(): SentenceBuilderData {
        val builder = this["sentence_builder"] as? JsonObject ?: return SentenceBuilderData()
        return SentenceBuilderData(
            korean = builder.string("korean"),
            answer = builder.string("answer"),
            tokens = builder.stringList("tokens"),
            levelLabel = builder.string("level_label").ifBlank { "IM2" },
            isReview = builder.boolean("is_review"),
            reviewLabel = builder.string("review_label"),
            hint = builder.string("hint"),
            isVoiceMode = builder.boolean("is_voice_mode"),
        )
    }

    private fun JsonObject.guidedPracticeData(): GuidedPracticeData {
        val guided = this["guided_practice"] as? JsonObject ?: return GuidedPracticeData()
        val startersArray = guided["blank_starters"]?.jsonArray
        val startersList = startersArray?.mapNotNull { element -> element as? JsonObject }?.map { bs ->
            BlankStarter(
                blankText = bs.string("blank_text"),
                answer = bs.string("answer"),
                original = bs.string("original")
            )
        } ?: emptyList()

        return GuidedPracticeData(
            prompt = guided.string("prompt"),
            question = guided.string("question"),
            starters = guided.stringList("starters"),
            targetSentence = guided.string("target_sentence"),
            blankText = guided.string("blank_text"),
            blankAnswer = guided.string("blank_answer"),
            blankPrefix = guided.string("blank_prefix"),
            blankSuffix = guided.string("blank_suffix"),
            instruction = guided.string("instruction"),
            part = guided.string("part"),
            topic = guided.string("topic"),
            blankStarters = startersList
        )
    }

    private fun JsonObject.scriptReadingData(): ScriptReadingData {
        val reading = this["script_reading"] as? JsonObject ?: return ScriptReadingData()
        return ScriptReadingData(
            script = reading.string("script"),
            instruction = reading.string("instruction"),
            targetWordCount = reading.int("target_word_count"),
        )
    }

    private fun JsonObject.weeklyReportLike(defaultTitle: String): WeeklyReport = WeeklyReport(
        title = string("title").ifBlank { defaultTitle },
        weekRange = string("week_range"),
        score = int("score"),
        studyDays = int("study_days"),
        goalDays = int("goal_days").coerceAtLeast(1),
        completedCount = int("completed_count"),
        reviewCount = int("review_count"),
        answerCount = int("answer_count"),
        hintCount = int("hint_count"),
        silenceCount = int("silence_count"),
        fillerCount = int("filler_count"),
        correctRate = int("correct_rate"),
        avgQuality = double("avg_quality"),
        levelLabel = string("level_label").ifBlank { "IM2" },
        daily = weeklyDailyStats(),
        weakParts = weeklyCountItems("weak_parts"),
        weakTypes = weeklyCountItems("weak_types"),
        weakTopics = weeklyCountItems("weak_topics"),
        weaknessTags = weeklyCountItems("weakness_tags"),
        nextRoute = this["next_route"]?.jsonArray?.mapNotNull { it as? JsonObject }?.map { it.coachPlanStep() } ?: emptyList(),
        recommendations = stringList("recommendations"),
        summary = string("summary"),
        comparisonText = string("comparison_text"),
        previousDayScore = int("previous_day_score"),
        previousWeekAverageScore = int("previous_week_average_score"),
        previousWeekScore = int("previous_week_score"),
        improvementVsYesterdayPercent = int("improvement_vs_yesterday_percent"),
        improvementVsLastWeekAvgPercent = int("improvement_vs_last_week_avg_percent"),
        improvementVsLastWeekPercent = int("improvement_vs_last_week_percent"),
    )

    private fun JsonObject.weeklyDailyStats(): List<WeeklyDailyStat> =
        this["daily"]?.jsonArray?.mapNotNull { it as? JsonObject }?.map { item ->
            WeeklyDailyStat(
                label = item.string("label"),
                date = item.string("date"),
                score = item.int("score"),
                answered = item.int("answered"),
                completed = item.int("completed"),
                review = item.int("review"),
                hints = item.int("hints"),
                studied = item.boolean("studied"),
            )
        } ?: emptyList()

    private fun JsonObject.weeklyCountItems(key: String): List<WeeklyCountItem> =
        this[key]?.jsonArray?.mapNotNull { it as? JsonObject }?.map { item ->
            WeeklyCountItem(
                label = item.string("label"),
                count = item.int("count"),
            )
        } ?: emptyList()

    private fun JsonObject.avatarId(): String {
        val avatar = this["avatar"] as? JsonObject ?: return "teacher_a"
        return avatar.string("avatar_id").ifBlank { "teacher_a" }
    }

    private fun JsonObject.avatarImageUrls(): Map<String, String> {
        val avatar = this["avatar"] as? JsonObject ?: return emptyMap()
        val imageUrls = avatar["image_urls"] as? JsonObject ?: return emptyMap()
        return imageUrls.mapValues { (_, value) -> value.jsonPrimitive.contentOrNull.orEmpty() }
            .filterValues { it.isNotBlank() }
    }

    private fun JsonObject.avatarShop(): AvatarShop = AvatarShop(
        star = int("star"),
        selectedAvatarId = string("selected_avatar_id").ifBlank { "teacher_a" },
        freeAvatarId = string("free_avatar_id").ifBlank { "teacher_a" },
        avatars = this["avatars"]?.jsonArray?.mapNotNull { it as? JsonObject }?.map { item ->
            AvatarShopAvatar(
                avatarId = item.string("avatar_id"),
                name = item.string("name"),
                owned = item.boolean("owned"),
                ownedStates = item.stringList("owned_states"),
                avatarItem = (item["avatar_item"] as? JsonObject)?.avatarShopItem(),
                stateItems = item["state_items"]?.jsonArray?.mapNotNull { it as? JsonObject }?.map { stateItem ->
                    stateItem.avatarShopItem()
                } ?: emptyList(),
            )
        } ?: emptyList(),
    )

    private fun JsonObject.avatarShopItem(): AvatarShopItem = AvatarShopItem(
        itemId = string("item_id"),
        kind = string("kind"),
        state = string("state"),
        title = string("title"),
        price = int("price"),
        originalPrice = int("original_price"),
        discountPercent = int("discount_percent"),
        owned = boolean("owned"),
        canBuy = boolean("can_buy"),
        requires = stringList("requires"),
    )

    private fun JsonObject.coachHome(): CoachHome {
        val profile = this["profile_summary"] as? JsonObject ?: JsonObject(emptyMap())
        val plan = this["today_plan"] as? JsonObject ?: JsonObject(emptyMap())
        return CoachHome(
            headline = string("headline").ifBlank { "오늘의 AI 코치 추천" },
            message = string("message").ifBlank { "Sentence Builder부터 가볍게 시작해보세요." },
            profileSummary = CoachProfileSummary(
                estimatedLevel = profile.string("estimated_level").ifBlank { "IM2" },
                eventCount = profile.int("event_count"),
                weakTopics = profile.stringList("weak_topics"),
                strongTopics = profile.stringList("strong_topics"),
                weaknessTags = profile.stringList("weakness_tags"),
                hintDependencyRate = profile.double("hint_dependency_rate"),
                answerViewDependencyRate = profile.double("answer_view_dependency_rate"),
            ),
            todayPlan = plan.coachTodayPlan(),
        )
    }

    private fun JsonObject.coachTodayPlan(): CoachTodayPlan {
        val readinessObj = this["readiness"] as? JsonObject ?: JsonObject(emptyMap())
        return CoachTodayPlan(
            goal = string("goal").ifBlank { "오늘의 맞춤 오픽 훈련" },
            estimatedLevel = string("estimated_level").ifBlank { "IM2" },
            readiness = CoachReadiness(
                stage = readinessObj.string("stage").ifBlank { "starter" },
                reason = readinessObj.string("reason"),
            ),
            recommendedSteps = this["recommended_steps"]?.jsonArray?.mapNotNull { it as? JsonObject }?.map { it.coachPlanStep(string("estimated_level").ifBlank { "IM2" }) } ?: emptyList(),
            weeklyRoute = this["weekly_route"]?.jsonArray?.mapNotNull { it as? JsonObject }?.map { it.coachPlanStep(string("estimated_level").ifBlank { "IM2" }) } ?: emptyList(),
            recentEventCount = int("recent_event_count"),
        )
    }

    private fun JsonObject.coachPlanStep(defaultLevel: String = "IM2"): CoachPlanStep =
        CoachPlanStep(
            mode = string("mode").ifBlank { "sentence_builder" },
            label = string("label"),
            title = string("title"),
            count = int("count"),
            level = string("level").ifBlank { defaultLevel.ifBlank { "IM2" } },
            topic = string("topic"),
            questionType = string("question_type"),
            memoryPart = string("memory_part"),
            reason = string("reason"),
            weaknessTags = stringList("weakness_tags"),
        )

    private fun JsonObject.stringList(key: String): List<String> =
        this[key]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull } ?: emptyList()

    private fun JsonObject.string(key: String): String =
        this[key]?.jsonPrimitive?.contentOrNull.orEmpty()

    private fun JsonObject.int(key: String): Int =
        this[key]?.jsonPrimitive?.intOrNull ?: 0

    private fun JsonObject.long(key: String): Long =
        this[key]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L

    private fun JsonObject.double(key: String): Double =
        this[key]?.jsonPrimitive?.contentOrNull?.toDoubleOrNull() ?: 0.0

    private fun JsonObject.boolean(key: String): Boolean =
        this[key]?.jsonPrimitive?.contentOrNull?.toBooleanStrictOrNull() ?: false

    private val socketListener = object : WebSocketListener() {
        override fun onMessage(webSocket: WebSocket, text: String) {
            if (!isActiveSocket(webSocket)) return

            // 👇 이 줄을 추가하세요! (들어오는 모든 웹소켓 메시지를 로그캣에 출력)
            Log.d("OPIC_WS", "서버에서 받은 메시지: $text")

            try {
                listener.onServerEvent(decodeServerEvent(text))
            } catch (e: Exception) {
                listener.onError(e.message ?: "Failed to decode server event")
            }
        }


        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            if (!isActiveSocket(webSocket)) return
            listener.onAudio(bytes.toByteArray())
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            if (!isActiveSocket(webSocket)) return
            this@OpicLiveClient.webSocket = null
            listener.onClosed()
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            if (!isActiveSocket(webSocket)) return
            this@OpicLiveClient.webSocket = null
            listener.onError(t.message ?: "WebSocket failure")
        }
    }
}
