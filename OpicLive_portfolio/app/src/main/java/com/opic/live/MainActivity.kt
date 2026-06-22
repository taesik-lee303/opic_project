package com.opic.live

import java.util.concurrent.ConcurrentHashMap
import android.Manifest
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.IconButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.viewmodel.compose.viewModel
import com.opic.live.ui.theme.OpicLiveTheme
import androidx.compose.foundation.Image
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.layout.ContentScale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest

private val avatarHttpClient = OkHttpClient()
private val avatarBitmapCache = ConcurrentHashMap<String, ImageBitmap>()
private lateinit var avatarDiskCacheDir: File
private val OpicSkyTop = Color(0xFFB8DDFF)
private val OpicSkyMid = Color(0xFFDDF8F4)
private val OpicSkyBottom = Color(0xFFF9FBFF)
private val OpicPrimary = Color(0xFF6F55E8)
private val OpicPrimaryDark = Color(0xFF3D3652)
private val OpicStar = Color(0xFFFFB84D)
private val OpicText = Color(0xFF202337)
private val OpicMuted = Color(0xFF6F7490)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        avatarDiskCacheDir = File(cacheDir, "avatars").also { it.mkdirs() }
        enableEdgeToEdge()
        setContent {
            OpicLiveTheme {
                val viewModel: OpicLiveViewModel = viewModel()
                val state by viewModel.state.collectAsState()
                val context = LocalContext.current
                val lifecycleOwner = LocalLifecycleOwner.current
                DisposableEffect(lifecycleOwner) {
                    val observer = LifecycleEventObserver { _, event ->
                        when (event) {
                            Lifecycle.Event.ON_STOP -> viewModel.onAppBackgrounded()
                            Lifecycle.Event.ON_START -> viewModel.onAppForegrounded()
                            else -> Unit
                        }
                    }
                    lifecycleOwner.lifecycle.addObserver(observer)
                    onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
                }
                val permissionLauncher = rememberLauncherForActivityResult(
                    ActivityResultContracts.RequestPermission()
                ) { granted ->
                    if (granted) viewModel.toggleMic()
                }
                val agentPermissionLauncher = rememberLauncherForActivityResult(
                    ActivityResultContracts.RequestPermission()
                ) { granted ->
                    if (granted) viewModel.toggleAgentMic()
                }

                Scaffold(modifier = Modifier.fillMaxSize()) { padding ->
                    OpicLiveScreen(
                        state = state,
                        onStart = viewModel::startSession,
                        onStartCoachRecommended = viewModel::startCoachRecommended,
                        onMic = {
                            val hasPermission = ContextCompat.checkSelfPermission(
                                context,
                                Manifest.permission.RECORD_AUDIO,
                            ) == PackageManager.PERMISSION_GRANTED
                            if (hasPermission) {
                                viewModel.toggleMic()
                            } else {
                                permissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                            }
                        },
                        onHint = viewModel::requestHint,
                        onWord = viewModel::requestWords,
                        onNext = viewModel::nextQuestion,
                        onConfirm = viewModel::confirmFeedback,
                        onCancelInput = viewModel::cancelCurrentInput,
                        onOpenMenu = viewModel::openMenu,
                        onOpenAvatarPicker = viewModel::openAvatarPicker,
                        onCloseAvatarPicker = viewModel::closeAvatarPicker,
                        onSelectAvatar = viewModel::selectAvatar,
                        onCloseMenu = viewModel::closeMenu,
                        onOpenReport = viewModel::openReport,
                        onOpenDailyReport = viewModel::openDailyReport,
                        onOpenWeeklyReport = viewModel::openWeeklyReport,
                        onOpenQuestionReport = viewModel::openQuestionReport,
                        onOpenAvatarShop = viewModel::openAvatarShop,
                        onCloseAvatarShop = viewModel::closeAvatarShop,
                        onPurchaseAvatarItem = viewModel::purchaseAvatarItem,
                        onCloseReport = viewModel::closeReport,
                        onFinish = viewModel::finish,
                        onSelectBuilderToken = viewModel::selectBuilderToken,
                        onRemoveBuilderToken = viewModel::removeBuilderTokenAt,
                        onSetBuilderKoreanColor = viewModel::setBuilderKoreanColor,
                        onCheckBuilder = viewModel::checkSentenceBuilder,
                        onShowBuilderAnswer = viewModel::showSentenceBuilderAnswer,
                        onSpeakBuilderAnswer = viewModel::speakSentenceBuilderAnswer,
                        onKeepBuilderLevel = viewModel::keepCurrentSentenceBuilderLevel,
                        onGoNextBuilderLevel = viewModel::goNextSentenceBuilderLevel,
                        onOpenBuilderQualityRating = viewModel::openSentenceBuilderQualityRating,
                        onCloseBuilderQualityRating = viewModel::closeSentenceBuilderQualityRating,
                        onRateBuilderQuality = viewModel::rateSentenceBuilderQuality,
                        onOpenPageAgent = viewModel::openPageAgent,
                        onClosePageAgent = viewModel::closePageAgent,
                        onAgentDraftChange = viewModel::updateAgentDraft,
                        onAskPageAgent = viewModel::askPageAgent,
                        onUseGuidedStarter = viewModel::useGuidedStarter,
                        onGuidedDraftChange = viewModel::updateGuidedDraft,
                        onSubmitGuidedDraft = viewModel::submitGuidedDraft,
                        onRestartGuided = viewModel::restartGuidedPractice,
                        onChangeLevel = viewModel::changeDifficultyLevel,
                        onAgentMic = {
                            val hasPermission = ContextCompat.checkSelfPermission(
                                context,
                                Manifest.permission.RECORD_AUDIO,
                            ) == PackageManager.PERMISSION_GRANTED
                            if (hasPermission) {
                                viewModel.toggleAgentMic()
                            } else {
                                agentPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                            }
                        },
                        onExitToHome = viewModel::exitToHome,
                        modifier = Modifier.padding(padding),
                    )
                }
            }
        }
    }
}

@Composable
private fun OpicLiveScreen(
    state: OpicLiveUiState,
    onStart: (SessionMode, Int) -> Unit,
    onStartCoachRecommended: (String, Int) -> Unit,
    onMic: () -> Unit,
    onHint: () -> Unit,
    onWord: () -> Unit,
    onNext: () -> Unit,
    onConfirm: () -> Unit,
    onCancelInput: () -> Unit,
    onOpenMenu: () -> Unit,
    onOpenAvatarPicker: () -> Unit,
    onCloseAvatarPicker: () -> Unit,
    onSelectAvatar: (String) -> Unit,
    onCloseMenu: () -> Unit,
    onOpenReport: () -> Unit,
    onOpenDailyReport: () -> Unit,
    onOpenWeeklyReport: () -> Unit,
    onOpenQuestionReport: () -> Unit,
    onOpenAvatarShop: () -> Unit,
    onCloseAvatarShop: () -> Unit,
    onPurchaseAvatarItem: (String) -> Unit,
    onCloseReport: () -> Unit,
    onFinish: () -> Unit,
    onSelectBuilderToken: (Int) -> Unit,
    onRemoveBuilderToken: (Int) -> Unit,
    onSetBuilderKoreanColor: (String) -> Unit,
    onCheckBuilder: () -> Unit,
    onShowBuilderAnswer: () -> Unit,
    onSpeakBuilderAnswer: () -> Unit,
    onKeepBuilderLevel: () -> Unit,
    onGoNextBuilderLevel: () -> Unit,
    onOpenBuilderQualityRating: () -> Unit,
    onCloseBuilderQualityRating: () -> Unit,
    onRateBuilderQuality: (String, Int) -> Unit,
    onOpenPageAgent: () -> Unit,
    onClosePageAgent: () -> Unit,
    onAgentDraftChange: (String) -> Unit,
    onAskPageAgent: () -> Unit,
    onUseGuidedStarter: (String) -> Unit,
    onGuidedDraftChange: (String) -> Unit,
    onSubmitGuidedDraft: () -> Unit,
    onRestartGuided: () -> Unit,
    onChangeLevel: (String) -> Unit,
    onAgentMic: () -> Unit,
    onExitToHome: () -> Unit,
    modifier: Modifier = Modifier,
) {
    AvatarPreloader(state)

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    listOf(
                        Color(0xFFE8EEF2),
                        Color(0xFFD4C8B4),
                        Color(0xFF827257),
                    )
                )
            )
    ) {
        if (state.showReport) {
            ReportStage(
                state = state,
                onClose = onCloseReport,
            )
        } else if (state.isConnected || state.qNum > 0) {
            ConversationStage(
                state = state,
                onStartSession = onStart,
                onMic = onMic,
                onHint = onHint,
                onWord = onWord,
                onNext = onNext,
                onConfirm = onConfirm,
                onCancelInput = onCancelInput,
                onFinish = onFinish,
                onSelectBuilderToken = onSelectBuilderToken,
                onRemoveBuilderToken = onRemoveBuilderToken,
                onSetBuilderKoreanColor = onSetBuilderKoreanColor,
                onCheckBuilder = onCheckBuilder,
                onShowBuilderAnswer = onShowBuilderAnswer,
                onSpeakBuilderAnswer = onSpeakBuilderAnswer,
                onKeepBuilderLevel = onKeepBuilderLevel,
                onGoNextBuilderLevel = onGoNextBuilderLevel,
                onOpenBuilderQualityRating = onOpenBuilderQualityRating,
                onCloseBuilderQualityRating = onCloseBuilderQualityRating,
                onRateBuilderQuality = onRateBuilderQuality,
                onOpenPageAgent = onOpenPageAgent,
                onClosePageAgent = onClosePageAgent,
                onAgentDraftChange = onAgentDraftChange,
                onAskPageAgent = onAskPageAgent,
                onUseGuidedStarter = onUseGuidedStarter,
                onGuidedDraftChange = onGuidedDraftChange,
                onSubmitGuidedDraft = onSubmitGuidedDraft,
                onRestartGuided = onRestartGuided,
                onAgentMic = onAgentMic,
                onExitToHome = onExitToHome,
            )
        } else {
            StartStage(
                state = state,
                onStart = onStart,
                onStartCoachRecommended = onStartCoachRecommended,
                onOpenMenu = onOpenMenu,
                onOpenAvatarPicker = onOpenAvatarPicker,
                onCloseAvatarPicker = onCloseAvatarPicker,
                onSelectAvatar = onSelectAvatar,
                onCloseMenu = onCloseMenu,
                onOpenReport = onOpenReport,
                onOpenDailyReport = onOpenDailyReport,
                onOpenWeeklyReport = onOpenWeeklyReport,
                onOpenQuestionReport = onOpenQuestionReport,
                onOpenAvatarShop = onOpenAvatarShop,
                onChangeLevel = onChangeLevel,
            )
        }
        if (state.showAvatarShop) {
            AvatarShopPanel(
                state = state,
                onPurchase = onPurchaseAvatarItem,
                onSelectAvatar = onSelectAvatar,
                onClose = onCloseAvatarShop,
                modifier = Modifier
                    .align(Alignment.Center)
                    .padding(horizontal = 18.dp),
            )
        }
    }
}

@Composable
private fun StartStage(
    state: OpicLiveUiState,
    onStart: (SessionMode, Int) -> Unit,
    onStartCoachRecommended: (String, Int) -> Unit,
    onOpenMenu: () -> Unit,
    onOpenAvatarPicker: () -> Unit,
    onCloseAvatarPicker: () -> Unit,
    onSelectAvatar: (String) -> Unit,
    onCloseMenu: () -> Unit,
    onOpenReport: () -> Unit,
    onOpenDailyReport: () -> Unit,
    onOpenWeeklyReport: () -> Unit,
    onOpenQuestionReport: () -> Unit,
    onOpenAvatarShop: () -> Unit,
    onChangeLevel: (String) -> Unit,
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    listOf(OpicSkyTop, OpicSkyMid, OpicSkyBottom)
                )
            )
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(start = 20.dp, end = 20.dp, top = 76.dp, bottom = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Surface(
                color = Color.White.copy(alpha = 0.72f),
                shape = RoundedCornerShape(30.dp),
                tonalElevation = 3.dp,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(278.dp),
            ) {
                Box(modifier = Modifier.fillMaxSize()) {
                    AvatarPortrait(
                        state = state,
                        modifier = Modifier
                            .align(Alignment.CenterEnd)
                            .fillMaxWidth(0.7f)
                            .fillMaxHeight(0.98f)
                            .padding(end = 2.dp, top = 4.dp)
                    )
                    Column(
                        modifier = Modifier
                            .align(Alignment.CenterStart)
                            .fillMaxWidth(0.58f)
                            .padding(start = 20.dp, top = 20.dp, bottom = 18.dp),
                    ) {
                        StarBadge(
                            text = "${state.starBalance} Star",
                            modifier = Modifier.padding(bottom = 12.dp),
                        )
                        Text(
                            text = avatarDisplayName(state.avatarId),
                            color = OpicText,
                            style = MaterialTheme.typography.headlineMedium,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Spacer(Modifier.height(8.dp))
                        Text(
                            text = state.avatarLine.ifBlank { "오늘 목표까지 조금만 더 가자." },
                            color = OpicMuted,
                            style = MaterialTheme.typography.bodyMedium,
                            maxLines = 3,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Spacer(Modifier.weight(1f))
                        Button(
                            onClick = onOpenAvatarPicker,
                            colors = ButtonDefaults.buttonColors(containerColor = OpicPrimary),
                            shape = RoundedCornerShape(999.dp),
                            modifier = Modifier.height(44.dp),
                            contentPadding = PaddingValues(horizontal = 18.dp, vertical = 0.dp),
                        ) {
                            Text("Avatar", color = Color.White, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                        }
                    }
                }
            }

            Spacer(Modifier.height(14.dp))
            DailyGoalCard(state = state)
            Spacer(Modifier.height(16.dp))
            CoachHomeCard(
                state = state,
                onStartCoachRecommended = onStartCoachRecommended,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(16.dp))

            ModeButton(
                title = "OPIc Sentence Builder",
                subtitle = "15 Questions: WHAT, FEELING, WHY...",
                color = Color(0xFF6D5BD0),
                modifier = Modifier.fillMaxWidth(),
                onClick = { onStart(SessionMode.OpicSentenceBuilder, 1) },
            )
            Spacer(Modifier.height(10.dp))
            ModeButton(
                title = "Sentence Builder",
                subtitle = "IM2 → AL word order",
                color = Color(0xFF5FC9B7),
                modifier = Modifier.fillMaxWidth(),
                onClick = { onStart(SessionMode.SentenceBuilder, 1) },
            )
            Spacer(Modifier.height(10.dp))
            ModeButton(
                title = "Guided Practice",
                subtitle = "Choose a starter and say one short line",
                color = Color(0xFF77BEEA),
                modifier = Modifier.fillMaxWidth(),
                onClick = { onStart(SessionMode.GuidedPractice, 1) },
            )
            Spacer(Modifier.height(10.dp))
            ModeButton(
                title = "Script Reading",
                subtitle = "Read your completed answer aloud",
                color = Color(0xFF6AC7D4),
                modifier = Modifier.fillMaxWidth(),
                onClick = { onStart(SessionMode.ScriptReading, 1) },
            )
            Spacer(Modifier.height(10.dp))
            ModeButton(
                title = "Practice",
                subtitle = "Short feedback",
                color = Color(0xFF5BA9F3),
                modifier = Modifier.fillMaxWidth(),
                onClick = { onStart(SessionMode.PracticeConversation, 1) },
            )
            Spacer(Modifier.height(10.dp))
            NaturalModeCard(
                onStart = onStart,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(10.dp))
            ModeButton(
                title = "Mock Test",
                subtitle = "15 questions",
                color = OpicPrimary,
                modifier = Modifier.fillMaxWidth(),
                onClick = { onStart(SessionMode.MockTest, 1) },
            )

            if (state.status == "creating session" || state.status.startsWith("error:")) {
                Spacer(Modifier.height(10.dp))
                Surface(
                    color = if (state.status.startsWith("error:")) Color(0xFFFFECEC) else Color.White.copy(alpha = 0.84f),
                    shape = RoundedCornerShape(16.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        text = state.status,
                        color = if (state.status.startsWith("error:")) Color(0xFFD95757) else Color(0xFF6D7A94),
                        style = MaterialTheme.typography.bodySmall,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                    )
                }
            }

            Spacer(Modifier.height(12.dp))
            Surface(
                color = Color.White.copy(alpha = 0.72f),
                shape = RoundedCornerShape(20.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 14.dp)) {
                    Text("Learning Status", color = Color(0xFF25283C), fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleSmall)
                    Spacer(Modifier.height(6.dp))
                    Text(
                        text = "Level score ${state.levelScore} · Question ${state.qNum} · Mood ${state.dailyMood}",
                        color = Color(0xFF6F7490),
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        }

        Row(
            modifier = Modifier
                .align(Alignment.TopCenter)
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            SoftCircleButton(text = "≡", onClick = onOpenMenu)
            TopGoalPill(state = state, modifier = Modifier.weight(1f))
            SoftPillButton(text = avatarDisplayName(state.avatarId), onClick = onOpenAvatarPicker)
        }

        if (state.showAvatarPicker) {
            AvatarPickerPanel(
                state = state,
                onSelectAvatar = onSelectAvatar,
                onClose = onCloseAvatarPicker,
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(end = 16.dp, top = 64.dp),
            )
        }
        if (state.showMenu) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color(0xFF1A2638).copy(alpha = 0.18f))
                    .zIndex(20f),
            ) {
                MenuPanel(
                    onReport = onOpenReport,
                    onDailyReport = onOpenDailyReport,
                    onWeeklyReport = onOpenWeeklyReport,
                    onQuestionReport = onOpenQuestionReport,
                    onAvatarShop = onOpenAvatarShop,
                    onClose = onCloseMenu,
                    modifier = Modifier
                        .align(Alignment.Center)
                        .padding(horizontal = 20.dp),
                )
            }
        }
    }
}
@Composable
private fun AvatarPickerPanel(
    state: OpicLiveUiState,
    onSelectAvatar: (String) -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        color = Color.White.copy(alpha = 0.94f),
        shape = RoundedCornerShape(18.dp),
        tonalElevation = 8.dp,
        modifier = modifier.width(180.dp),
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "Avatar",
                    color = Color(0xFF1C1A17),
                    fontWeight = FontWeight.Bold,
                    style = MaterialTheme.typography.titleSmall,
                )
                OutlinedButton(
                    onClick = onClose,
                    modifier = Modifier.size(32.dp),
                    shape = CircleShape,
                    contentPadding = PaddingValues(0.dp),
                ) {
                    Text("X", style = MaterialTheme.typography.labelSmall)
                }
            }
            Spacer(Modifier.height(8.dp))
            state.availableAvatarIds.forEach { avatarId ->
                Button(
                    onClick = { onSelectAvatar(avatarId) },
                    modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (avatarId == state.avatarId) Color(0xFF1D2733) else Color(0xFFE8E1D6),
                        contentColor = if (avatarId == state.avatarId) Color.White else Color(0xFF2F2922),
                    ),
                    shape = RoundedCornerShape(12.dp),
                ) {
                    Text(avatarDisplayName(avatarId))
                }
                Spacer(Modifier.height(6.dp))
            }
        }
    }
}

@Composable
private fun AvatarShopPanel(
    state: OpicLiveUiState,
    onPurchase: (String) -> Unit,
    onSelectAvatar: (String) -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val avatars = state.avatarShop.avatars.ifEmpty {
        listOf(
            AvatarShopAvatar(
                avatarId = state.avatarId,
                name = avatarDisplayName(state.avatarId),
                owned = true,
                ownedStates = state.avatarImageUrls.keys.toList(),
            )
        )
    }
    var selectedAvatarId by remember(avatars, state.avatarShop.selectedAvatarId) {
        mutableStateOf(state.avatarShop.selectedAvatarId.ifBlank { avatars.first().avatarId })
    }
    val selectedAvatar = avatars.firstOrNull { it.avatarId == selectedAvatarId } ?: avatars.first()
    val skinNextMap = mapOf(
        "eva" to "teacher_b",
        "teacher_a" to "teacher_a2",
        "teacher_c0" to "teacher_c",
    )
    val skinPreviousMap = skinNextMap.entries.associate { it.value to it.key }
    val skinUpgradeIds = skinNextMap.values.toSet()
    val visibleAvatarChips = avatars.filter { it.avatarId !in skinUpgradeIds }
    var selectedState by remember(selectedAvatar.avatarId) { mutableStateOf("idle") }
    val stateItems = selectedAvatar.stateItems.ifEmpty {
        listOf(AvatarShopItem(itemId = "state:${selectedAvatar.avatarId}:idle", kind = "state", state = "idle", title = "idle", owned = selectedAvatar.owned))
    }
    val selectedItem = stateItems.firstOrNull { it.state == selectedState || it.title == selectedState }
    val selectedStateKey = selectedItem?.state?.ifBlank { selectedItem.title } ?: selectedState
    val previewUrl = shopPreviewUrl(state, selectedAvatar.avatarId, selectedStateKey)
    val nextSkinAvatar = skinNextMap[selectedAvatar.avatarId]?.let { nextId ->
        avatars.firstOrNull { it.avatarId == nextId }
    }
    val previousSkinAvatar = skinPreviousMap[selectedAvatar.avatarId]?.let { previousId ->
        avatars.firstOrNull { it.avatarId == previousId }
    }
    val canSelectAvatar = selectedAvatar.owned
    val avatarPurchaseItem = selectedAvatar.avatarItem
    val statePurchaseItem = selectedItem?.takeIf { !it.owned && it.canBuy }
    val avatarPurchaseText = avatarPurchaseItem?.let { item ->
        if (item.discountPercent > 0) {
            "첫 구매 ${item.discountPercent}% DC · ${item.price} Star"
        } else {
            "${item.price} Star로 아바타 구매"
        }
    }.orEmpty()
    val ctaText = when {
        !selectedAvatar.owned && avatarPurchaseItem != null -> avatarPurchaseText
        !selectedAvatar.owned -> "잠금"
        statePurchaseItem != null -> "${statePurchaseItem.price} Star로 ${shopItemTitle(statePurchaseItem)} 구매"
        selectedAvatar.avatarId == state.avatarId -> "사용 중"
        canSelectAvatar -> "이 아바타 선택하기"
        else -> "잠금"
    }
    val ctaEnabled = (!selectedAvatar.owned && avatarPurchaseItem?.canBuy == true) ||
        (selectedAvatar.owned && statePurchaseItem != null) ||
        (selectedAvatar.owned && selectedAvatar.avatarId != state.avatarId)

    Surface(
        modifier = modifier
            .fillMaxWidth()
            .fillMaxHeight(0.84f),
        color = OpicSkyBottom,
        shape = RoundedCornerShape(30.dp),
        tonalElevation = 10.dp,
    ) {
        Column(modifier = Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("Avatar Shop", fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleLarge, color = OpicText)
                    Spacer(Modifier.height(6.dp))
                    StarBadge(text = "${state.starBalance} Star")
                }
                OutlinedButton(
                    onClick = onClose,
                    modifier = Modifier.size(36.dp),
                    shape = CircleShape,
                    contentPadding = PaddingValues(0.dp),
                ) {
                    Text("X")
                }
            }
            if (state.isAvatarShopLoading) {
                Text("상점 정보를 불러오는 중...", color = Color(0xFF6F7490))
            }
            if (state.avatarShopMessage.isNotBlank()) {
                Text(state.avatarShopMessage, color = Color(0xFF6E58D9), fontWeight = FontWeight.SemiBold)
            }
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f)
                    .clip(RoundedCornerShape(28.dp))
                    .background(Brush.verticalGradient(listOf(Color(0xFFEAF7FF), Color(0xFFF9FBFF)))),
                contentAlignment = Alignment.Center,
            ) {
                ShopAvatarPreview(
                    url = previewUrl,
                    avatarId = selectedAvatar.avatarId,
                    locked = !selectedAvatar.owned,
                    modifier = Modifier
                        .fillMaxWidth()
                        .fillMaxHeight()
                        .padding(12.dp),
                )
                if (previousSkinAvatar != null) {
                    Surface(
                        color = Color.White.copy(alpha = 0.88f),
                        shape = CircleShape,
                        tonalElevation = 6.dp,
                        modifier = Modifier
                            .align(Alignment.CenterStart)
                            .padding(start = 10.dp)
                            .size(44.dp)
                            .clickable { selectedAvatarId = previousSkinAvatar.avatarId },
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Text("<", color = Color(0xFF7B61FF), fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleLarge)
                        }
                    }
                    Surface(
                        color = Color(0xFF24202F).copy(alpha = 0.66f),
                        shape = RoundedCornerShape(999.dp),
                        modifier = Modifier
                            .align(Alignment.CenterStart)
                            .padding(start = 56.dp),
                    ) {
                        Text(avatarDisplayName(previousSkinAvatar.avatarId), color = Color.White, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp))
                    }
                }
                if (nextSkinAvatar != null) {
                    Surface(
                        color = Color.White.copy(alpha = 0.88f),
                        shape = CircleShape,
                        tonalElevation = 6.dp,
                        modifier = Modifier
                            .align(Alignment.CenterEnd)
                            .padding(end = 10.dp)
                            .size(44.dp)
                            .clickable { selectedAvatarId = nextSkinAvatar.avatarId },
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Text(">", color = Color(0xFF7B61FF), fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleLarge)
                        }
                    }
                    Surface(
                        color = Color(0xFF24202F).copy(alpha = 0.66f),
                        shape = RoundedCornerShape(999.dp),
                        modifier = Modifier
                            .align(Alignment.CenterEnd)
                            .padding(end = 56.dp),
                    ) {
                        Text(avatarDisplayName(nextSkinAvatar.avatarId), color = Color.White, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp))
                    }
                }
            }
            Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                Text(selectedAvatar.name, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleLarge, color = OpicText)
                Text(
                    when {
                        !selectedAvatar.owned -> "아바타 잠김"
                        selectedItem != null && !selectedItem.owned -> "${shopItemTitle(selectedItem)} state 잠김"
                        else -> "보유 state ${selectedAvatar.ownedStates.size}개"
                    },
                    color = OpicMuted,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            LazyRow(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxWidth()) {
                items(stateItems) { item ->
                    val key = item.state.ifBlank { item.title }
                    ShopStateCircle(
                        item = item,
                        avatarId = selectedAvatar.avatarId,
                        imageUrl = shopPreviewUrl(state, selectedAvatar.avatarId, key),
                        selected = key == selectedStateKey,
                        locked = !selectedAvatar.owned,
                        showPrice = selectedAvatar.owned && !item.owned && item.price > 0,
                        onClick = { if (selectedAvatar.owned) selectedState = key },
                    )
                }
            }
            LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                items(visibleAvatarChips) { avatar ->
                    ShopAvatarChip(
                        avatar = avatar,
                        selected = avatar.avatarId == selectedAvatar.avatarId,
                        onClick = { selectedAvatarId = avatar.avatarId },
                    )
                }
            }
            Button(
                onClick = {
                    when {
                        !selectedAvatar.owned && avatarPurchaseItem != null -> onPurchase(avatarPurchaseItem.itemId)
                        statePurchaseItem != null -> onPurchase(statePurchaseItem.itemId)
                        selectedAvatar.owned -> onSelectAvatar(selectedAvatar.avatarId)
                    }
                },
                enabled = ctaEnabled,
                colors = ButtonDefaults.buttonColors(
                    containerColor = Color(0xFF7B61FF),
                    disabledContainerColor = Color(0xFFD9D3EC),
                    disabledContentColor = Color(0xFF7D778F),
                ),
                shape = RoundedCornerShape(18.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .height(58.dp),
            ) {
                Text(ctaText, fontWeight = FontWeight.Bold)
            }
        }
    }
}

@Composable
private fun ShopAvatarPreview(
    url: String,
    avatarId: String,
    locked: Boolean,
    modifier: Modifier = Modifier,
) {
    var remoteBitmap by remember(url) { mutableStateOf(if (url.isBlank()) null else avatarBitmapCache[url]) }
    LaunchedEffect(url) {
        remoteBitmap = if (url.isBlank()) null else avatarBitmapCache[url] ?: loadRemoteAvatar(url)
    }
    Box(modifier = modifier, contentAlignment = Alignment.Center) {
        if (remoteBitmap != null) {
            Image(
                bitmap = remoteBitmap!!,
                contentDescription = "$avatarId shop avatar",
                modifier = Modifier.fillMaxSize(),
                contentScale = ContentScale.Fit,
            )
        } else {
            Text(avatarDisplayName(avatarId), color = Color(0xFF6F7490), fontWeight = FontWeight.Bold)
        }
        if (locked) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.White.copy(alpha = 0.42f)),
                contentAlignment = Alignment.Center,
            ) {
                Surface(color = Color(0xFF24202F).copy(alpha = 0.82f), shape = CircleShape) {
                    Text("LOCK", color = Color.White, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 18.dp, vertical = 10.dp))
                }
            }
        }
    }
}

@Composable
private fun ShopStateCircle(
    item: AvatarShopItem,
    avatarId: String,
    imageUrl: String,
    selected: Boolean,
    locked: Boolean,
    showPrice: Boolean,
    onClick: () -> Unit,
) {
    var remoteBitmap by remember(imageUrl) { mutableStateOf(if (imageUrl.isBlank()) null else avatarBitmapCache[imageUrl]) }
    LaunchedEffect(imageUrl) {
        remoteBitmap = if (imageUrl.isBlank()) null else avatarBitmapCache[imageUrl] ?: loadRemoteAvatar(imageUrl)
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.width(72.dp)) {
        Box(
            modifier = Modifier
                .size(64.dp)
                .clip(CircleShape)
                .background(if (selected) Color(0xFFE9E0FF) else Color(0xFFF1EEF8))
                .border(if (selected) 3.dp else 1.dp, if (selected) Color(0xFF7B61FF) else Color(0xFFD3CCEA), CircleShape)
                .clickable(enabled = !locked, onClick = onClick),
            contentAlignment = Alignment.Center,
        ) {
            if (remoteBitmap != null) {
                Image(
                    bitmap = remoteBitmap!!,
                    contentDescription = "$avatarId ${item.title}",
                    modifier = Modifier.fillMaxSize(),
                    contentScale = ContentScale.Crop,
                )
            } else {
                Text(shopStateInitial(item), fontWeight = FontWeight.Bold, color = Color(0xFF6E58D9))
            }
            if (locked) {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .background(Color.White.copy(alpha = 0.58f)),
                    contentAlignment = Alignment.Center,
                ) {
                    Surface(color = Color(0xFF24202F).copy(alpha = 0.78f), shape = CircleShape) {
                        Text("LOCK", color = Color.White, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 7.dp, vertical = 4.dp))
                    }
                }
            }
        }
        Text(shopItemTitle(item), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall, color = Color(0xFF524B63))
        if (showPrice) {
            Text("${item.price} Star", maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall, color = Color(0xFF7B61FF), fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun ShopAvatarChip(
    avatar: AvatarShopAvatar,
    selected: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        color = if (selected) Color(0xFF7B61FF) else Color(0xFFF1EEF8),
        shape = RoundedCornerShape(999.dp),
        modifier = Modifier.clickable(onClick = onClick),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text(if (avatar.owned) "●" else "LOCK", color = if (selected) Color.White else Color(0xFF7B61FF), style = MaterialTheme.typography.labelSmall)
            Text(avatar.name, color = if (selected) Color.White else Color(0xFF3D3652), fontWeight = FontWeight.Bold)
        }
    }
}

private fun shopPreviewUrl(state: OpicLiveUiState, avatarId: String, stateKey: String): String {
    if (avatarId == state.avatarId) {
        state.avatarImageUrls[stateKey]?.let { return it }
        state.avatarImageUrls["idle"]?.let { if (stateKey == "idle") return it }
    }
    val version = Regex("""[?&]v=([^&]+)""").find(state.avatarImageUrls.values.firstOrNull().orEmpty())?.groupValues?.getOrNull(1)
        ?: "2"
    val key = stateKey.ifBlank { "idle" }
    return "YOUR_CLOUD_URL$avatarId/$key.webp?v=$version"
}

private fun shopStateInitial(item: AvatarShopItem): String {
    val title = shopItemTitle(item)
    return title.take(1).ifBlank { "S" }
}

private fun shopItemTitle(item: AvatarShopItem): String {
    if (item.kind == "bundle") return item.title
    return when (item.title) {
        "idle" -> "기본"
        "speaking" -> "말하기"
        "listening" -> "듣기"
        "thinking" -> "생각"
        "hint" -> "힌트"
        "correct" -> "정답"
        "heart" -> "하트"
        "sad" -> "우울"
        "encouraging" -> "응원"
        "happy" -> "행복"
        "proud" -> "뿌듯"
        else -> item.title
    }
}

@Composable
private fun MenuPanel(
    onReport: () -> Unit,
    onDailyReport: () -> Unit,
    onWeeklyReport: () -> Unit,
    onQuestionReport: () -> Unit,
    onAvatarShop: () -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier.fillMaxWidth(),
        color = Color.White.copy(alpha = 0.98f),
        shape = RoundedCornerShape(34.dp),
        tonalElevation = 12.dp,
    ) {
        Column(modifier = Modifier.padding(22.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = "Menu",
                    color = Color(0xFF171B2A),
                    fontWeight = FontWeight.Black,
                    style = MaterialTheme.typography.headlineLarge,
                    modifier = Modifier.weight(1f),
                )
                OutlinedButton(
                    onClick = onClose,
                    modifier = Modifier.size(48.dp),
                    shape = CircleShape,
                    contentPadding = PaddingValues(0.dp),
                    colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White),
                ) {
                    Text("X", color = Color(0xFF777D8E), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                }
            }
            MenuItemButton("Avatar Shop", "Star로 아바타와 표정 구매", "A", onAvatarShop)
            MenuItemButton("Daily Report", "어제와 지난 7일 평균 비교", "D", onDailyReport)
            MenuItemButton("Weekly Report", "이번 주 학습 흐름과 약점", "W", onWeeklyReport)
            MenuItemButton("Question Report", "AI Tutor 질문과 답변 기록", "Q", onQuestionReport)
            MenuItemButton("Training", "Coming soon", "T", onClose, enabled = false)
        }
    }
}

@Composable
private fun MenuItemButton(
    title: String,
    subtitle: String,
    icon: String,
    onClick: () -> Unit,
    enabled: Boolean = true,
) {
    Button(
        onClick = onClick,
        enabled = enabled,
        colors = ButtonDefaults.buttonColors(
            containerColor = if (enabled) Color(0xFF171B2A) else Color(0xFFF1F4FA),
            disabledContainerColor = Color(0xFFF1F4FA),
            disabledContentColor = Color(0xFF9AA0B0),
        ),
        shape = RoundedCornerShape(999.dp),
        modifier = Modifier
            .fillMaxWidth()
            .height(76.dp),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 0.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Text(
                text = icon,
                color = if (enabled) Color.White else Color(0xFF9AA0B0),
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Black,
                modifier = Modifier.width(30.dp),
                textAlign = TextAlign.Center,
            )
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    title,
                    fontWeight = FontWeight.Black,
                    color = if (enabled) Color.White else Color(0xFF697083),
                    style = MaterialTheme.typography.titleMedium,
                )
                Spacer(Modifier.height(4.dp))
                Text(
                    subtitle,
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (enabled) Color.White.copy(alpha = 0.68f) else Color(0xFF9AA0B0),
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

private data class QuestionReportEntry(
    val question: String,
    val classification: String,
    val source: String,
    val answer: String,
)

private data class QuestionReportData(
    val summary: List<String>,
    val issues: List<Pair<String, String>>,
    val entries: List<QuestionReportEntry>,
)

private fun parseQuestionReportText(text: String): QuestionReportData {
    val summary = mutableListOf<String>()
    val issues = mutableListOf<Pair<String, String>>()
    val entries = mutableListOf<QuestionReportEntry>()
    var section = ""
    var question = ""
    var classification = ""
    var source = ""
    var answer = ""

    fun flushEntry() {
        if (question.isNotBlank() || answer.isNotBlank()) {
            entries.add(
                QuestionReportEntry(
                    question = question.ifBlank { "(질문 없음)" },
                    classification = classification,
                    source = source,
                    answer = answer.ifBlank { "(답변 없음)" },
                )
            )
        }
        question = ""
        classification = ""
        source = ""
        answer = ""
    }

    text.lines().map { it.trim() }.forEach { line ->
        when {
            line.isBlank() || line == "AI Tutor 질문 리포트" -> Unit
            line == "요약" || line == "안내" || line == "자주 물어본 지점" || line == "질문 기록" -> section = line
            line.startsWith("Q") && line.contains(".") -> {
                flushEntry()
                question = line.substringAfter(".").trim()
                section = "질문 기록"
            }
            line.startsWith("분류:") -> classification = line.removePrefix("분류:").trim()
            line.startsWith("문항:") -> source = line.removePrefix("문항:").trim()
            line.startsWith("답변:") -> answer = line.removePrefix("답변:").trim()
            line.startsWith("-") && section == "자주 물어본 지점" -> {
                val raw = line.removePrefix("-").trim()
                issues.add(raw.substringBefore(":").trim() to raw.substringAfter(":", "").trim())
            }
            line.startsWith("-") -> summary.add(line.removePrefix("-").trim())
            section == "요약" || section == "안내" -> summary.add(line)
            answer.isNotBlank() -> answer = "$answer $line"
        }
    }
    flushEntry()
    return QuestionReportData(summary = summary, issues = issues, entries = entries)
}

@Composable
private fun ReportStage(
    state: OpicLiveUiState,
    onClose: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(OpicSkyTop, OpicSkyMid, OpicSkyBottom)))
            .padding(18.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = when (state.reportTitle) {
                    "Question Report" -> "AI Tutor 질문 리포트"
                    "Daily Report" -> "일일 학습 리포트"
                    "Weekly Report" -> "주간 학습 리포트"
                    else -> state.reportTitle
                },
                color = OpicText,
                style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.weight(1f),
            )
            OutlinedButton(
                onClick = onClose,
                shape = CircleShape,
                modifier = Modifier.size(42.dp),
                contentPadding = PaddingValues(0.dp),
            ) {
                Text("X", fontWeight = FontWeight.Bold)
            }
        }
        Spacer(Modifier.height(14.dp))
        Surface(
            color = Color.White.copy(alpha = 0.88f),
            shape = RoundedCornerShape(28.dp),
            tonalElevation = 2.dp,
            modifier = Modifier.fillMaxSize(),
        ) {
            if (state.reportTitle == "Question Report") {
                QuestionReportContent(
                    text = state.reportText,
                    isLoading = state.isReportLoading,
                    modifier = Modifier.fillMaxSize(),
                )
            } else if (state.reportTitle == "Weekly Report" || state.reportTitle == "Daily Report") {
                WeeklyReportContent(
                    report = state.weeklyReport,
                    isLoading = state.isReportLoading,
                    modifier = Modifier.fillMaxSize(),
                )
            } else {
                Text(
                    text = if (state.isReportLoading) "Loading report..." else state.reportText,
                    color = Color(0xFF222222),
                    style = MaterialTheme.typography.bodyLarge,
                    modifier = Modifier
                        .fillMaxSize()
                        .verticalScroll(rememberScrollState())
                        .padding(18.dp),
                )
            }
        }
    }
}

@Composable
private fun QuestionReportContent(
    text: String,
    isLoading: Boolean,
    modifier: Modifier = Modifier,
) {
    if (isLoading) {
        Box(modifier = modifier, contentAlignment = Alignment.Center) {
            Text("리포트를 불러오는 중이야.", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold)
        }
        return
    }
    val report = remember(text) { parseQuestionReportText(text) }
    LazyColumn(
        modifier = modifier.padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(24.dp))
                    .background(
                        Brush.linearGradient(
                            colors = listOf(Color(0xFF8C73F6), Color(0xFF65C9F5)),
                            start = Offset.Zero,
                            end = Offset(800f, 420f),
                        )
                    )
                    .padding(18.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("AI Tutor Review", color = Color.White.copy(alpha = 0.82f), style = MaterialTheme.typography.labelLarge)
                    Text("질문 패턴을 정리했어", color = Color.White, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Text(
                        text = "최근 질문 ${report.entries.size}개 · 주요 지점 ${report.issues.size}개",
                        color = Color.White.copy(alpha = 0.88f),
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
        }

        if (report.summary.isNotEmpty()) {
            item {
                ReportCard(title = "요약") {
                    report.summary.take(4).forEach { line ->
                        Text("• $line", color = Color(0xFF3E4258), style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        }

        if (report.issues.isNotEmpty()) {
            item {
                ReportCard(title = "자주 물어본 지점") {
                    report.issues.forEach { (issue, count) ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(issue, color = Color(0xFF25283C), fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                            Surface(color = Color(0xFFE8E1FF), shape = RoundedCornerShape(999.dp)) {
                                Text(count.ifBlank { "1회" }, color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp))
                            }
                        }
                    }
                }
            }
        }

        items(report.entries) { entry ->
            ReportCard(title = entry.question) {
                if (entry.classification.isNotBlank()) {
                    Text(entry.classification, color = Color(0xFF6F55E8), style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                }
                if (entry.source.isNotBlank()) {
                    Text("문항", color = Color(0xFF9A8DC2), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                    Text(entry.source, color = Color(0xFF3E4258), style = MaterialTheme.typography.bodySmall)
                }
                Text("답변", color = Color(0xFF9A8DC2), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                Text(entry.answer, color = Color(0xFF202337), style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun WeeklyReportContent(
    report: WeeklyReport,
    isLoading: Boolean,
    modifier: Modifier = Modifier,
) {
    if (isLoading) {
        Box(modifier = modifier, contentAlignment = Alignment.Center) {
            Text("주간 리포트를 불러오는 중이야.", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold)
        }
        return
    }
    LazyColumn(
        modifier = modifier.padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(26.dp))
                    .background(
                        Brush.linearGradient(
                            colors = listOf(Color(0xFF7B61FF), Color(0xFF7BDFF2)),
                            start = Offset.Zero,
                            end = Offset(900f, 520f),
                        )
                    )
                    .padding(18.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("Weekly Report", color = Color.White.copy(alpha = 0.82f), style = MaterialTheme.typography.labelLarge)
                        Spacer(Modifier.height(6.dp))
                        Text("이번 주 학습 흐름", color = Color.White, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                        Spacer(Modifier.height(6.dp))
                        Text(
                            text = report.weekRange.ifBlank { "최근 7일" },
                            color = Color.White.copy(alpha = 0.86f),
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    }
                    WeeklyScoreRing(score = report.score.coerceIn(0, 100))
                }
            }
        }

        item {
            ReportCard(title = "요약") {
                Text(
                    text = report.summary.ifBlank { "이번 주 학습 기록이 아직 적습니다. Sentence Builder 한 세트부터 시작하세요." },
                    color = Color(0xFF3E4258),
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
        }

        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                WeeklyMetricTile(
                    title = "학습일",
                    value = "${report.studyDays}/${report.goalDays.coerceAtLeast(1)}",
                    caption = "이번 주 출석",
                    modifier = Modifier.weight(1f),
                )
                WeeklyMetricTile(
                    title = "완료",
                    value = "${report.completedCount}",
                    caption = "Sentence Builder",
                    modifier = Modifier.weight(1f),
                )
            }
        }

        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                WeeklyMetricTile(
                    title = "복습",
                    value = "${report.reviewCount}",
                    caption = "틀림/힌트 문항",
                    modifier = Modifier.weight(1f),
                )
                WeeklyMetricTile(
                    title = "정답률",
                    value = "${report.correctRate}%",
                    caption = "완료 대비 복습",
                    modifier = Modifier.weight(1f),
                )
            }
        }

        item {
            ReportCard(title = "학습 그래프") {
                WeeklyBarChart(daily = report.daily)
            }
        }

        item {
            ReportCard(title = "출석 체크") {
                AttendanceRow(daily = report.daily)
            }
        }

        if (report.weakParts.isNotEmpty() || report.weakTypes.isNotEmpty()) {
            item {
                ReportCard(title = "약한 지점") {
                    (report.weakParts + report.weakTypes).take(6).forEach { item ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = item.label,
                                color = Color(0xFF25283C),
                                fontWeight = FontWeight.SemiBold,
                                modifier = Modifier.weight(1f),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Surface(color = Color(0xFFE8E1FF), shape = RoundedCornerShape(999.dp)) {
                                Text(
                                    text = "${item.count}회",
                                    color = Color(0xFF6F55E8),
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                                )
                            }
                        }
                    }
                }
            }
        }

        item {
            ReportCard(title = "추천 훈련") {
                val recommendations = report.recommendations.ifEmpty {
                    listOf("오늘 Sentence Builder 5문제를 풀고 복습 데이터를 먼저 쌓아보세요.")
                }
                recommendations.forEach { line ->
                    Text("• $line", color = Color(0xFF3E4258), style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
    }
}

@Composable
private fun WeeklyScoreRing(score: Int) {
    Box(contentAlignment = Alignment.Center, modifier = Modifier.size(86.dp)) {
        Canvas(modifier = Modifier.fillMaxSize()) {
            val stroke = 9.dp.toPx()
            drawArc(
                color = Color.White.copy(alpha = 0.28f),
                startAngle = -90f,
                sweepAngle = 360f,
                useCenter = false,
                style = Stroke(width = stroke),
                size = Size(size.width - stroke, size.height - stroke),
                topLeft = Offset(stroke / 2f, stroke / 2f),
            )
            drawArc(
                color = Color.White,
                startAngle = -90f,
                sweepAngle = 360f * score.coerceIn(0, 100) / 100f,
                useCenter = false,
                style = Stroke(width = stroke),
                size = Size(size.width - stroke, size.height - stroke),
                topLeft = Offset(stroke / 2f, stroke / 2f),
            )
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text("$score", color = Color.White, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            Text("점", color = Color.White.copy(alpha = 0.78f), style = MaterialTheme.typography.labelSmall)
        }
    }
}

@Composable
private fun WeeklyMetricTile(
    title: String,
    value: String,
    caption: String,
    modifier: Modifier = Modifier,
) {
    Surface(
        color = Color.White.copy(alpha = 0.92f),
        shape = RoundedCornerShape(20.dp),
        modifier = modifier.height(92.dp),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(title, color = Color(0xFF8B8EA3), style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
            Text(value, color = Color(0xFF25283C), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            Text(caption, color = Color(0xFF6F7490), style = MaterialTheme.typography.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun WeeklyBarChart(daily: List<WeeklyDailyStat>) {
    val stats = daily.ifEmpty {
        listOf("월", "화", "수", "목", "금", "토", "일").map { WeeklyDailyStat(label = it) }
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .height(132.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.Bottom,
    ) {
        stats.forEach { stat ->
            val barHeight = (18 + stat.score.coerceIn(0, 100) * 74 / 100).dp
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Bottom,
                modifier = Modifier.weight(1f),
            ) {
                Text("${stat.score}", color = Color(0xFF8B8EA3), style = MaterialTheme.typography.labelSmall)
                Spacer(Modifier.height(4.dp))
                Box(
                    modifier = Modifier
                        .width(18.dp)
                        .height(barHeight)
                        .clip(RoundedCornerShape(999.dp))
                        .background(
                            if (stat.studied) {
                                Brush.verticalGradient(listOf(Color(0xFFFFBC58), Color(0xFF7B61FF)))
                            } else {
                                Brush.verticalGradient(listOf(Color(0xFFE8EDF5), Color(0xFFD9E0EC)))
                            }
                        ),
                )
                Spacer(Modifier.height(6.dp))
                Text(stat.label, color = Color(0xFF6F7490), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            }
        }
    }
}

@Composable
private fun AttendanceRow(daily: List<WeeklyDailyStat>) {
    val stats = daily.ifEmpty {
        listOf("월", "화", "수", "목", "금", "토", "일").map { WeeklyDailyStat(label = it) }
    }
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        stats.forEach { stat ->
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Surface(
                    color = if (stat.studied) Color(0xFFFFBC58) else Color(0xFFE8EDF5),
                    shape = CircleShape,
                    modifier = Modifier.size(30.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Text(
                            text = if (stat.studied) "✓" else "",
                            color = Color.White,
                            fontWeight = FontWeight.Bold,
                            style = MaterialTheme.typography.labelMedium,
                        )
                    }
                }
                Spacer(Modifier.height(5.dp))
                Text(stat.label, color = Color(0xFF6F7490), style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}

@Composable
private fun ReportCard(
    title: String,
    content: @Composable ColumnScope.() -> Unit,
) {
    Surface(
        color = Color.White.copy(alpha = 0.96f),
        shape = RoundedCornerShape(24.dp),
        modifier = Modifier.fillMaxWidth(),
        tonalElevation = 1.dp,
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(title, color = Color(0xFF25283C), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            content()
        }
    }
}

@Composable
private fun StarBadge(
    text: String,
    modifier: Modifier = Modifier,
) {
    Surface(
        color = OpicStar.copy(alpha = 0.22f),
        shape = RoundedCornerShape(999.dp),
        modifier = modifier,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text("★", color = OpicStar, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Black)
            Text(text, color = Color(0xFF9A6513), style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun SoftCircleButton(text: String, onClick: () -> Unit) {
    OutlinedButton(
        onClick = onClick,
        modifier = Modifier.size(42.dp),
        shape = CircleShape,
        contentPadding = PaddingValues(0.dp),
        colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White.copy(alpha = 0.7f)),
    ) {
        Text(text = text, color = OpicPrimary, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun SoftPillButton(text: String, onClick: () -> Unit) {
    OutlinedButton(
        onClick = onClick,
        shape = RoundedCornerShape(21.dp),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 0.dp),
        colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White.copy(alpha = 0.7f)),
        modifier = Modifier.height(42.dp),
    ) {
        Text(text = text, color = OpicPrimary, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun TopGoalPill(state: OpicLiveUiState, modifier: Modifier = Modifier) {
    val goal = 100
    val score = state.dailyScore.coerceIn(0, goal)
    val progress = score / goal.toFloat()
    Surface(
        color = Color.White.copy(alpha = 0.72f),
        shape = RoundedCornerShape(22.dp),
        modifier = modifier.height(42.dp),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text("Goal", color = Color(0xFFFF9B38), style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
            Box(
                modifier = Modifier
                    .weight(1f)
                    .height(10.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(Color(0xFFE9EDF8)),
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth(progress.coerceIn(0.04f, 1f))
                        .fillMaxHeight()
                        .clip(RoundedCornerShape(8.dp))
                        .background(Brush.horizontalGradient(listOf(Color(0xFFFFBC58), Color(0xFFFF8F70)))),
                )
            }
            Text("$score/100", color = Color(0xFF6B5A95), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun DailyGoalCard(state: OpicLiveUiState) {
    val goal = 100
    val score = state.dailyScore.coerceIn(0, goal)
    val progress = score / goal.toFloat()
    val remaining = (goal - score).coerceAtLeast(0)
    Surface(
        color = Color.White.copy(alpha = 0.9f),
        shape = RoundedCornerShape(26.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(horizontal = 18.dp, vertical = 16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Daily Goal", color = OpicText, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                Spacer(Modifier.weight(1f))
                Text("$score/100", color = Color(0xFFFF9B38), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
            Spacer(Modifier.height(10.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(14.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(Color(0xFFEAF0F8)),
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth(progress.coerceIn(0.04f, 1f))
                        .fillMaxHeight()
                        .clip(RoundedCornerShape(10.dp))
                        .background(Brush.horizontalGradient(listOf(Color(0xFFFFBF57), Color(0xFFFF8E6B)))),
                )
            }
            Spacer(Modifier.height(8.dp))
            Text(
                text = if (remaining == 0) "오늘 목표 완료. 리포트에서 약점만 확인하면 됩니다." else "오늘 목표까지 $remaining 포인트 남았습니다.",
                color = OpicMuted,
                style = MaterialTheme.typography.bodySmall,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun CoachHomeCard(
    state: OpicLiveUiState,
    onStartCoachRecommended: (String, Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    val coachHome = state.coachHome
    val firstStep = coachHome.todayPlan.recommendedSteps.firstOrNull()
    val weakText = coachHome.profileSummary.weaknessTags.take(3).joinToString(" · ")
    Surface(
        color = Color.White.copy(alpha = 0.78f),
        shape = RoundedCornerShape(24.dp),
        tonalElevation = 2.dp,
        modifier = modifier,
    ) {
        Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 15.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "AI Coach",
                        color = OpicPrimary,
                        style = MaterialTheme.typography.labelLarge,
                        fontWeight = FontWeight.Black,
                    )
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = coachHome.headline,
                        color = OpicText,
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Black,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Surface(
                    color = Color(0xFFFFBE4C),
                    shape = RoundedCornerShape(999.dp),
                ) {
                    Text(
                        text = coachHome.profileSummary.estimatedLevel,
                        color = Color(0xFF4A3178),
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.Black,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    )
                }
            }
            Spacer(Modifier.height(8.dp))
            Text(
                text = if (state.isCoachHomeLoading) "AI 코치가 오늘 루트를 정리하는 중이에요." else coachHome.message,
                color = OpicMuted,
                style = MaterialTheme.typography.bodySmall,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            if (weakText.isNotBlank()) {
                Spacer(Modifier.height(8.dp))
                Text(
                    text = "집중: $weakText",
                    color = Color(0xFF6D5BD0),
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (firstStep != null) {
                Spacer(Modifier.height(12.dp))
                Surface(
                    color = Color(0xFFF4F6FF),
                    shape = RoundedCornerShape(18.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = firstStep.title.ifBlank { "추천 훈련" },
                                color = OpicText,
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.Black,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Spacer(Modifier.height(4.dp))
                            Text(
                                text = listOfNotNull(
                                    firstStep.topic.takeIf { it.isNotBlank() },
                                    firstStep.questionType.takeIf { it.isNotBlank() },
                                    firstStep.memoryPart.takeIf { it.isNotBlank() },
                                ).joinToString(" · ").ifBlank { firstStep.reason },
                                color = OpicMuted,
                                style = MaterialTheme.typography.labelMedium,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        Button(
                            onClick = {
                                onStartCoachRecommended(
                                    firstStep.mode,
                                    coachStepLevel(firstStep),
                                )
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = OpicPrimary),
                            shape = RoundedCornerShape(999.dp),
                            modifier = Modifier.height(40.dp),
                            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 0.dp),
                        ) {
                            Text("Start", color = Color.White, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Black)
                        }
                        if (firstStep.mode == "sentence_builder") {
                            Spacer(Modifier.width(8.dp))
                            Button(
                                onClick = {
                                    onStartCoachRecommended(
                                        "sentence_builder_voice",
                                        coachStepLevel(firstStep),
                                    )
                                },
                                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF6D5BD0)),
                                shape = RoundedCornerShape(999.dp),
                                modifier = Modifier.height(40.dp),
                                contentPadding = PaddingValues(horizontal = 14.dp, vertical = 0.dp),
                            ) {
                                Text("🗣 음성", color = Color.White, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Black)
                            }
                        }
                    }
                }
            } else if (state.coachHomeMessage.isNotBlank()) {
                Spacer(Modifier.height(8.dp))
                Text(
                    text = state.coachHomeMessage,
                    color = Color(0xFFD95757),
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.Bold,
                )
            }
        }
    }
}

private fun coachModeToSessionMode(mode: String): SessionMode = when (mode) {
    "sentence_builder" -> SessionMode.SentenceBuilder
    "sentence_builder_voice" -> SessionMode.SentenceBuilderVoice
    "guided_practice" -> SessionMode.GuidedPractice
    "practice_conversation" -> SessionMode.PracticeConversation
    "natural_conversation" -> SessionMode.NaturalConversation
    "script_reading" -> SessionMode.ScriptReading
    "opic_sentence_builder" -> SessionMode.OpicSentenceBuilder
    "mock_test" -> SessionMode.MockTest
    else -> SessionMode.SentenceBuilder
}

private fun coachStepLevel(step: CoachPlanStep): Int {
    if (step.mode == "natural_conversation") return 1
    return when (step.level.uppercase()) {
        "IM2" -> 1
        "IM3" -> 2
        "IH" -> 3
        "AL" -> 4
        else -> step.level.toIntOrNull()?.coerceIn(1, 4) ?: 1
    }
}

@Composable
private fun ModeButton(
    title: String,
    subtitle: String,
    color: Color,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(24.dp)
    Surface(
        color = color,
        shape = shape,
        modifier = modifier
            .height(86.dp)
            .clip(shape)
            .clickable { onClick() },
        tonalElevation = 2.dp,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 14.dp),
            horizontalAlignment = Alignment.Start,
        ) {
            Text(title, fontWeight = FontWeight.Bold, color = Color.White, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(8.dp))
            Text(subtitle, style = MaterialTheme.typography.labelMedium, color = Color.White.copy(alpha = 0.84f), maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun SentenceBuilderModeCard(
    onStart: (SessionMode, Int) -> Unit,
    onChangeLevel: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        color = Color(0xFF5FC9B7),
        shape = RoundedCornerShape(24.dp),
        modifier = modifier.height(126.dp),
        tonalElevation = 2.dp,
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                text = "Sentence Builder",
                color = Color.White,
                fontWeight = FontWeight.Bold,
                style = MaterialTheme.typography.titleMedium,
            )
            Spacer(Modifier.height(5.dp))
            Text(
                text = "Choose a level and practice word order.",
                color = Color.White.copy(alpha = 0.84f),
                style = MaterialTheme.typography.labelMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.weight(1f))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                LevelButton("IM2", Modifier.weight(1f)) { onChangeLevel("IM2"); onStart(SessionMode.SentenceBuilder, 1) }
                LevelButton("IM3", Modifier.weight(1f)) { onChangeLevel("IM3"); onStart(SessionMode.SentenceBuilder, 2) }
                LevelButton("IH", Modifier.weight(1f))  { onChangeLevel("IH");  onStart(SessionMode.SentenceBuilder, 3) }
                LevelButton("AL", Modifier.weight(1f))  { onChangeLevel("AL");  onStart(SessionMode.SentenceBuilder, 4) }
            }
        }
    }
}

@Composable
private fun NaturalModeCard(
    onStart: (SessionMode, Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        color = Color(0xFF8C63DB),
        shape = RoundedCornerShape(24.dp),
        modifier = modifier.height(126.dp),
        tonalElevation = 2.dp,
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                text = "Natural Conversation",
                color = Color.White,
                fontWeight = FontWeight.Bold,
                style = MaterialTheme.typography.titleMedium,
            )
            Spacer(Modifier.height(5.dp))
            Text(
                text = "Choose a level and practice like a real conversation.",
                color = Color.White.copy(alpha = 0.84f),
                style = MaterialTheme.typography.labelMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.weight(1f))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                LevelButton("L1", Modifier.weight(1f)) { onStart(SessionMode.NaturalConversation, 1) }
                LevelButton("L2", Modifier.weight(1f)) { onStart(SessionMode.NaturalConversation, 2) }
                LevelButton("L3", Modifier.weight(1f)) { onStart(SessionMode.NaturalConversation, 3) }
            }
        }
    }
}

@Composable
private fun LevelButton(
    label: String,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    Button(
        onClick = onClick,
        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFFFBE4C)),
        shape = RoundedCornerShape(19.dp),
        modifier = modifier.height(42.dp),
        contentPadding = PaddingValues(0.dp),
    ) {
        Text(label, fontWeight = FontWeight.Bold, color = Color(0xFF4A3178), style = MaterialTheme.typography.labelLarge)
    }
}
@Composable
private fun ConversationStage(
    state: OpicLiveUiState,
    onStartSession: (SessionMode, Int) -> Unit,
    onMic: () -> Unit,
    onHint: () -> Unit,
    onWord: () -> Unit,
    onNext: () -> Unit,
    onConfirm: () -> Unit,
    onCancelInput: () -> Unit,
    onFinish: () -> Unit,
    onSelectBuilderToken: (Int) -> Unit,
    onRemoveBuilderToken: (Int) -> Unit,
    onSetBuilderKoreanColor: (String) -> Unit,
    onCheckBuilder: () -> Unit,
    onShowBuilderAnswer: () -> Unit,
    onSpeakBuilderAnswer: () -> Unit,
    onKeepBuilderLevel: () -> Unit,
    onGoNextBuilderLevel: () -> Unit,
    onOpenBuilderQualityRating: () -> Unit,
    onCloseBuilderQualityRating: () -> Unit,
    onRateBuilderQuality: (String, Int) -> Unit,
    onOpenPageAgent: () -> Unit,
    onClosePageAgent: () -> Unit,
    onAgentDraftChange: (String) -> Unit,
    onAskPageAgent: () -> Unit,
    onUseGuidedStarter: (String) -> Unit,
    onGuidedDraftChange: (String) -> Unit,
    onSubmitGuidedDraft: () -> Unit,
    onRestartGuided: () -> Unit,
    onAgentMic: () -> Unit,
    onExitToHome: () -> Unit,
) {
    Box(modifier = Modifier.fillMaxSize()) {
        WindowBackdrop()
        val avatarModifier = if (state.mode == SessionMode.SentenceBuilder || state.mode == SessionMode.SentenceBuilderVoice || state.mode == SessionMode.OpicSentenceBuilder) {
            Modifier
                .align(Alignment.TopCenter)
                .fillMaxWidth()
                .fillMaxHeight(0.82f)
                .padding(top = 48.dp)
        } else {
            Modifier
                .align(Alignment.Center)
                .fillMaxWidth()
                .fillMaxHeight(0.66f)
        }
        val correctPopupAvatarModifier = Modifier
            .align(Alignment.Center)
            .fillMaxWidth()
            .fillMaxHeight(1.0f)
        if (!state.showBuilderCorrectPopup && !state.showBuilderLevelChoicePopup) {
            AvatarPortrait(
                state = state,
                modifier = avatarModifier,
            )
        }

        TopBar(
            state = state,
            onFinish = onExitToHome,
            modifier = Modifier
                .align(Alignment.TopCenter)
                .padding(horizontal = 16.dp, vertical = 16.dp),
        )

        if (state.mode == SessionMode.SentenceBuilder || state.mode == SessionMode.SentenceBuilderVoice || state.mode == SessionMode.OpicSentenceBuilder) {
            if (!state.showBuilderCorrectPopup && !state.showBuilderLevelChoicePopup) {
                SentenceBuilderPanel(
                    state = state,
                    onSelectToken = onSelectBuilderToken,
                    onRemoveToken = onRemoveBuilderToken,
                    onSetKoreanColor = onSetBuilderKoreanColor,
                    onCheck = onCheckBuilder,
                    onShowAnswer = onShowBuilderAnswer,
                    onRateQuality = onOpenBuilderQualityRating,
                    onOpenAgent = onOpenPageAgent,
                    onNext = onNext,
                    modifier = Modifier
                        .align(Alignment.BottomCenter)
                        .padding(start = 18.dp, end = 18.dp, bottom = if (state.mode == SessionMode.SentenceBuilderVoice) 110.dp else 8.dp),
                )
            }
            if (state.showBuilderCorrectPopup) {
                AvatarPortrait(
                    state = state,
                    modifier = correctPopupAvatarModifier,
                )
                SentenceBuilderCorrectDialog(
                    state = state,
                    onNext = onNext,
                    onSpeakAnswer = onSpeakBuilderAnswer,
                    onOpenAgent = onOpenPageAgent,
                    modifier = Modifier.align(Alignment.Center),
                )
            }
            if (state.showBuilderLevelChoicePopup) {
                AvatarPortrait(
                    state = state,
                    modifier = correctPopupAvatarModifier,
                )
                SentenceBuilderLevelChoiceDialog(
                    state = state,
                    onStay = onKeepBuilderLevel,
                    onNextLevel = onGoNextBuilderLevel,
                    onVoiceChallenge = {
                        onStartSession(SessionMode.SentenceBuilderVoice, state.practiceLevel)
                    },
                    modifier = Modifier.align(Alignment.Center),
                )
            }
            if (state.showBuilderAllCompletePopup) {
                SentenceBuilderAllCompleteDialog(
                    state = state,
                    onFinish = onFinish,
                    modifier = Modifier.align(Alignment.Center),
                )
            }
            if (state.showBuilderQualityRating) {
                SentenceBuilderQualityRatingDialog(
                    onClose = onCloseBuilderQualityRating,
                    onRate = onRateBuilderQuality,
                    modifier = Modifier.align(Alignment.Center),
                )
            }
            if (state.showPageAgent) {
                PageAgentDialog(
                    state = state,
                    onClose = onClosePageAgent,
                    onDraftChange = onAgentDraftChange,
                    onAsk = onAskPageAgent,
                    onMic = onAgentMic,
                    modifier = Modifier.align(Alignment.Center),
                )
            }
        } else {
            QuestionCard(
                state = state,
                onWord = onWord,
                onHint = onHint,
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .padding(start = 18.dp, end = 18.dp, top = 78.dp),
            )

            if (state.mode == SessionMode.GuidedPractice || state.mode == SessionMode.NaturalConversation) {
                val blankStarter = state.blankStarter
                if (blankStarter != null && blankStarter.blankText.isNotBlank() && state.mode == SessionMode.NaturalConversation) {
                    BlankQuestionCard(
                        blankStarter = blankStarter,
                        onAnswerSubmit = onGuidedDraftChange,
                        modifier = Modifier
                            .align(Alignment.TopCenter)
                            .padding(start = 18.dp, end = 18.dp, top = 112.dp)
                    )
                } else if (state.mode == SessionMode.GuidedPractice) {
                    GuidedStarterPanel(
                        state = state,
                        onUseStarter = onUseGuidedStarter,
                        onDraftChange = onGuidedDraftChange,
                        onSubmit = onSubmitGuidedDraft,
                        onRestart = onRestartGuided,
                        modifier = Modifier
                            .align(Alignment.TopCenter)
                            .padding(start = 18.dp, end = 18.dp, top = 112.dp),
                    )
                }
            }

            if (state.mode == SessionMode.ScriptReading) {
                ScriptReadingPanel(
                    state = state,
                    modifier = Modifier
                        .align(Alignment.TopCenter)
                        .padding(start = 18.dp, end = 18.dp, top = 238.dp),
                )
            }

            QuestionOverlay(
                state = state,
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(start = 16.dp, end = 16.dp, bottom = 126.dp)
                    .fillMaxHeight(0.34f),
            )
        }

        if ((state.mode == SessionMode.SentenceBuilder || state.mode == SessionMode.SentenceBuilderVoice || state.mode == SessionMode.OpicSentenceBuilder) && state.builderComboLabel.isNotBlank() && !state.showPageAgent) {
            SentenceBuilderComboBadge(
                label = state.builderComboLabel,
                streak = state.builderComboStreak,
                bonus = state.builderComboBonus,
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(top = 78.dp, end = 18.dp)
                    .zIndex(30f),
            )
        }

        if (state.mode != SessionMode.SentenceBuilder && state.mode != SessionMode.OpicSentenceBuilder) {
            BottomControls(
                state = state,
                onMic = onMic,
                onHint = onHint,
                onNext = onNext,
                onConfirm = onConfirm,
                onCancelInput = onCancelInput,
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(horizontal = 14.dp, vertical = 16.dp),
            )
        }
    }
}

@Composable
private fun SentenceBuilderComboBadge(
    label: String,
    streak: Int,
    bonus: Int,
    modifier: Modifier = Modifier,
) {
    val mainText = label.uppercase()
    val mainStyle = MaterialTheme.typography.headlineLarge.copy(
        brush = Brush.linearGradient(
            listOf(
                Color(0xFFFFF16A),
                Color(0xFFFF4D00),
                Color(0xFFE9004C),
                Color(0xFF9A1BFF),
            ),
        ),
        shadow = Shadow(
            color = Color(0x99000000),
            offset = Offset(4f, 6f),
            blurRadius = 10f,
        ),
    )
    val subText = when {
        bonus > 0 -> "x$streak  +$bonus Star"
        streak > 1 -> "x$streak"
        else -> ""
    }
    Box(
        modifier = modifier
            .padding(horizontal = 2.dp, vertical = 2.dp)
            .rotate(-12f),
        contentAlignment = Alignment.Center,
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Box(contentAlignment = Alignment.Center) {
                Text(
                    text = mainText,
                    color = Color(0xFF5B001B),
                    fontWeight = FontWeight.Black,
                    style = MaterialTheme.typography.headlineLarge,
                    maxLines = 1,
                    modifier = Modifier.padding(start = 5.dp, top = 6.dp),
                )
                Text(
                    text = mainText,
                    color = Color.White.copy(alpha = 0.92f),
                    fontWeight = FontWeight.Black,
                    style = MaterialTheme.typography.headlineLarge,
                    maxLines = 1,
                    modifier = Modifier.padding(start = 1.dp, top = 1.dp),
                )
                Text(
                    text = mainText,
                    fontWeight = FontWeight.Black,
                    style = mainStyle,
                    maxLines = 1,
                )
            }
            if (subText.isNotBlank()) {
                Box(contentAlignment = Alignment.Center) {
                    Text(
                        text = subText,
                        color = Color(0x99000000),
                        fontWeight = FontWeight.Black,
                        style = MaterialTheme.typography.titleSmall,
                        maxLines = 1,
                        modifier = Modifier.padding(start = 2.dp, top = 2.dp),
                    )
                    Text(
                        text = subText,
                        style = MaterialTheme.typography.titleSmall.copy(
                            brush = Brush.horizontalGradient(
                                listOf(Color(0xFFFF2D55), Color(0xFFFFA000), Color(0xFFFFE35B)),
                            ),
                        ),
                        fontWeight = FontWeight.Black,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

@Composable
private fun SentenceBuilderCorrectDialog(
    state: OpicLiveUiState,
    onNext: () -> Unit,
    onSpeakAnswer: () -> Unit,
    onOpenAgent: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = Modifier.fillMaxSize(),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = Color.White.copy(alpha = 0.18f),
            shape = RoundedCornerShape(28.dp),
            modifier = modifier
                .padding(horizontal = 26.dp)
                .fillMaxWidth()
                .border(1.dp, Color.White.copy(alpha = 0.42f), RoundedCornerShape(28.dp)),
        ) {
            Column(
                modifier = Modifier.padding(22.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text(
                        text = "정답이에요",
                        color = Color(0xFF6F55E8),
                        style = MaterialTheme.typography.headlineSmall,
                        fontWeight = FontWeight.Bold,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedButton(
                        onClick = onOpenAgent,
                        enabled = state.isConnected,
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.height(34.dp),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 0.dp),
                        colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White.copy(alpha = 0.46f)),
                    ) {
                        Text("AI", color = Color(0xFF3D8AC8), fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelSmall)
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.Center,
                ) {
                    Text(
                        text = state.sentenceBuilder.answer,
                        color = Color(0xFF202337),
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.weight(1f),
                    )
                    IconButton(onClick = onSpeakAnswer) {
                        Text("Listen", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelSmall)
                    }
                }
                Surface(
                    color = Color.White.copy(alpha = 0.34f),
                    shape = RoundedCornerShape(18.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("의미", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelLarge)
                        Text(state.builderMeaning.ifBlank { state.sentenceBuilder.korean }, color = Color(0xFF202337), style = MaterialTheme.typography.bodyMedium)
                        Text("중요 표현/구조", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelLarge)
                        Text(state.builderFocus.ifBlank { state.sentenceBuilder.hint }, color = Color(0xFF202337), style = MaterialTheme.typography.bodyMedium)
                    }
                }
                CapsuleActionButton(
                    label = "Next",
                    onClick = onNext,
                    enabled = state.isConnected,
                    emphasize = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
    }
}

@Composable
private fun SentenceBuilderLevelChoiceDialog(
    state: OpicLiveUiState,
    onStay: () -> Unit,
    onNextLevel: () -> Unit,
    onVoiceChallenge: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = Modifier.fillMaxSize(),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = Color.White.copy(alpha = 0.22f),
            shape = RoundedCornerShape(30.dp),
            modifier = modifier
                .padding(horizontal = 24.dp)
                .fillMaxWidth()
                .border(1.dp, Color.White.copy(alpha = 0.48f), RoundedCornerShape(30.dp)),
        ) {
            Column(
                modifier = Modifier.padding(22.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(
                    text = "Level Up!",
                    color = Color(0xFFFF2A55),
                    style = MaterialTheme.typography.headlineMedium,
                    fontWeight = FontWeight.Black,
                    textAlign = TextAlign.Center,
                )
                Text(
                    text = state.builderLevelChoiceMessage.ifBlank {
                        "레벨업 조건을 달성했어요. 같은 난이도를 더 풀까요, 다음 난이도로 갈까요?"
                    },
                    color = Color(0xFF202337),
                    style = MaterialTheme.typography.bodyMedium,
                    fontWeight = FontWeight.Bold,
                    textAlign = TextAlign.Center,
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    OutlinedButton(
                        onClick = onStay,
                        enabled = state.isConnected,
                        modifier = Modifier
                            .weight(1f)
                            .height(58.dp),
                        shape = RoundedCornerShape(20.dp),
                        colors = ButtonDefaults.outlinedButtonColors(
                            containerColor = Color.White.copy(alpha = 0.62f),
                            contentColor = Color(0xFF4A4F67),
                        ),
                        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text("유지", fontWeight = FontWeight.Black, style = MaterialTheme.typography.titleSmall)
                            Text(state.builderLevelChoiceCurrentLabel, style = MaterialTheme.typography.labelSmall)
                        }
                    }
                    Button(
                        onClick = onNextLevel,
                        enabled = state.isConnected,
                        modifier = Modifier
                            .weight(1f)
                            .height(58.dp),
                        shape = RoundedCornerShape(20.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Color(0xFF6F55E8),
                            contentColor = Color.White,
                        ),
                        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text("다음 난이도", fontWeight = FontWeight.Black, style = MaterialTheme.typography.titleSmall)
                            Text(state.builderLevelChoiceNextLabel, style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
                if (state.mode == SessionMode.SentenceBuilder) {
                    Button(
                        onClick = onVoiceChallenge,
                        enabled = state.isConnected,
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(50.dp),
                        shape = RoundedCornerShape(20.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Color(0xFF5582A1),
                            contentColor = Color.White,
                        ),
                        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
                    ) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text("🗣", style = MaterialTheme.typography.titleMedium)
                            Text("이전 난이도 음성으로 도전하기", fontWeight = FontWeight.Black, style = MaterialTheme.typography.titleSmall)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SentenceBuilderAllCompleteDialog(
    state: OpicLiveUiState,
    onFinish: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.22f)),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = Color.White.copy(alpha = 0.97f),
            shape = RoundedCornerShape(28.dp),
            modifier = modifier
                .padding(horizontal = 26.dp)
                .fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(24.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(
                    text = state.builderAllCompleteTitle.ifBlank { "\uCD95\uD558\uD569\uB2C8\uB2E4!" },
                    color = Color(0xFF6F55E8),
                    style = MaterialTheme.typography.headlineSmall,
                    fontWeight = FontWeight.Bold,
                    textAlign = TextAlign.Center,
                )
                Text(
                    text = state.builderAllCompleteMessage.ifBlank { "\uBAA8\uB4E0 Sentence Builder \uBB38\uC81C\uB97C \uD574\uACB0\uD588\uC5B4\uC694." },
                    color = Color(0xFF202337),
                    style = MaterialTheme.typography.bodyLarge,
                    textAlign = TextAlign.Center,
                )
                CapsuleActionButton(
                    label = "Home",
                    onClick = onFinish,
                    enabled = true,
                    emphasize = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
    }
}

private val qualityMetricLabels = listOf(
    "natural_korean" to "한국어 자연스러움",
    "natural_english" to "영어 자연스러움",
    "meaning_match" to "의미 일치",
    "opic_fit" to "오픽 적합도",
    "level_fit" to "난이도 적합도",
    "axis_fit" to "유형/구성요소 적합도",
)

@Composable
private fun PageAgentDialog(
    state: OpicLiveUiState,
    onClose: () -> Unit,
    onDraftChange: (String) -> Unit,
    onAsk: () -> Unit,
    onMic: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.22f)),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = Color.White.copy(alpha = 0.97f),
            shape = RoundedCornerShape(28.dp),
            modifier = modifier
                .padding(horizontal = 22.dp)
                .fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(20.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = "AI Tutor",
                        color = Color(0xFF202337),
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedButton(
                        onClick = onClose,
                        shape = CircleShape,
                        modifier = Modifier.size(34.dp),
                        contentPadding = PaddingValues(0.dp),
                    ) {
                        Text("X", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold)
                    }
                }
                Text(
                    text = when {
                        state.isAgentThinking -> "답변을 생성하는 중이야."
                        state.isAgentMicOn -> "듣고 있어. 말한 내용이 아래에 들어오면 Stop을 눌러줘."
                        else -> "현재 문장, 정답, 선택한 단어를 기준으로 짧게 설명해줄게."
                    },
                    color = Color(0xFF6D7A94),
                    style = MaterialTheme.typography.bodySmall,
                )
                OutlinedTextField(
                    value = state.agentDraft,
                    onValueChange = onDraftChange,
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 112.dp),
                    placeholder = { Text("예: usually는 왜 여기 와? / 이 단어 뜻이 뭐야?") },
                    shape = RoundedCornerShape(18.dp),
                    maxLines = 4,
                )
                if (state.agentAnswer.isNotBlank()) {
                    Surface(
                        color = Color(0xFFEAF4FF),
                        shape = RoundedCornerShape(18.dp),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(
                            modifier = Modifier.padding(14.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Text(
                                text = "AI Tutor",
                                color = Color(0xFF3D8AC8),
                                style = MaterialTheme.typography.labelLarge,
                                fontWeight = FontWeight.Bold,
                            )
                            Text(
                                text = state.agentAnswer,
                                color = Color(0xFF17324A),
                                style = MaterialTheme.typography.bodyMedium,
                            )
                        }
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    CapsuleActionButton(
                        label = if (state.isAgentMicOn) "Stop" else "Mic",
                        onClick = onMic,
                        enabled = !state.isAgentThinking,
                        modifier = Modifier.weight(1f),
                    )
                    CapsuleActionButton(
                        label = if (state.isAgentThinking) "..." else "Ask",
                        onClick = onAsk,
                        enabled = state.isConnected && state.agentDraft.trim().isNotBlank() && !state.isAgentThinking,
                        emphasize = true,
                        modifier = Modifier.weight(1.4f),
                    )
                }
            }
        }
    }
}

@Composable
private fun SentenceBuilderQualityRatingDialog(
    onClose: () -> Unit,
    onRate: (String, Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    var selectedMetric by remember { mutableStateOf(qualityMetricLabels.first().first) }
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.22f)),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = Color.White.copy(alpha = 0.97f),
            shape = RoundedCornerShape(28.dp),
            modifier = modifier
                .padding(horizontal = 22.dp)
                .fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(20.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = "문항 품질 평가",
                        color = Color(0xFF202337),
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedButton(
                        onClick = onClose,
                        shape = CircleShape,
                        modifier = Modifier.size(34.dp),
                        contentPadding = PaddingValues(0.dp),
                    ) {
                        Text("X", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold)
                    }
                }
                Text(
                    text = "마음에 안 드는 항목을 고르고 점수를 주세요. 1은 나쁨, 3은 좋음입니다.",
                    color = Color(0xFF6D7A94),
                    style = MaterialTheme.typography.bodySmall,
                )
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    qualityMetricLabels.forEach { (metric, label) ->
                        val selected = selectedMetric == metric
                        Surface(
                            color = if (selected) Color(0xFFECE8FF) else Color(0xFFF4F7FB),
                            shape = RoundedCornerShape(14.dp),
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { selectedMetric = metric },
                        ) {
                            Text(
                                text = label,
                                color = if (selected) Color(0xFF6F55E8) else Color(0xFF202337),
                                fontWeight = if (selected) FontWeight.Bold else FontWeight.Normal,
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                            )
                        }
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    listOf(1, 2, 3).forEach { score ->
                        CapsuleActionButton(
                            label = score.toString(),
                            onClick = { onRate(selectedMetric, score) },
                            enabled = true,
                            emphasize = score == 1,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun TopBar(
    state: OpicLiveUiState,
    onFinish: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(
            text = "<",
            color = Color.White,
            style = MaterialTheme.typography.titleLarge,
            fontWeight = FontWeight.Bold,
        )
        Surface(
            color = Color.White.copy(alpha = 0.72f),
            shape = RoundedCornerShape(22.dp),
            modifier = Modifier
                .weight(1f)
                .height(38.dp),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text("Goal", color = Color(0xFFFF9B38), style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .height(10.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(Color(0xFFE9EDF8)),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth((state.dailyScore / 100f).coerceIn(0.04f, 1f))
                            .fillMaxHeight()
                            .clip(RoundedCornerShape(8.dp))
                            .background(Brush.horizontalGradient(listOf(Color(0xFFFFBF57), Color(0xFFFF8E6B)))),
                    )
                }
                Text("${state.dailyScore.coerceIn(0, 100)}/100", color = Color(0xFF6B5A95), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            }
        }
        OutlinedButton(
            onClick = onFinish,
            shape = CircleShape,
            modifier = Modifier.size(38.dp),
            contentPadding = PaddingValues(0.dp),
            colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White.copy(alpha = 0.72f)),
        ) {
            Text("X", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
        }
    }
}

private fun sentenceBuilderKoreanTextColor(color: String): Color = when (color.lowercase()) {
    "blue" -> Color(0xFF1267D8)
    "green" -> Color(0xFF158B52)
    "white" -> Color.White
    else -> Color(0xFF202337)
}

@Composable
private fun SentenceBuilderKoreanColorPicker(
    selected: String,
    onSelect: (String) -> Unit,
) {
    val colors = listOf(
        "blue" to Color(0xFF1267D8),
        "green" to Color(0xFF158B52),
        "black" to Color(0xFF202337),
        "white" to Color.White,
    )
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text("Text", color = Color(0xFF6D7A94), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
        colors.forEach { (key, value) ->
            val isSelected = selected == key
            Box(
                modifier = Modifier
                    .size(24.dp)
                    .clip(CircleShape)
                    .background(value)
                    .border(
                        width = if (isSelected) 3.dp else 1.dp,
                        color = if (isSelected) OpicPrimary else Color.White.copy(alpha = 0.82f),
                        shape = CircleShape,
                    )
                    .clickable { onSelect(key) },
            )
        }
    }
}

@Composable
private fun SentenceBuilderPanel(
    state: OpicLiveUiState,
    onSelectToken: (Int) -> Unit,
    onRemoveToken: (Int) -> Unit,
    onSetKoreanColor: (String) -> Unit,
    onCheck: () -> Unit,
    onShowAnswer: () -> Unit,
    onRateQuality: () -> Unit,
    onOpenAgent: () -> Unit,
    onNext: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val builder = state.sentenceBuilder
    val builderReady = builder.tokens.isNotEmpty() && builder.answer.isNotBlank()
    val builderLocked = state.status == "moving" || !builderReady
    val selectedTokens: List<String> = if (builderReady) {
        state.selectedBuilderTokenIndexes.mapNotNull { builder.tokens.getOrNull(it) }
    } else {
        emptyList()
    }
    val tokenIndexes: List<Int> = if (builderReady) builder.tokens.indices.toList() else emptyList()
    val isVoiceMode = state.mode == SessionMode.SentenceBuilderVoice
    Surface(
        color = Color.Transparent,
        shape = RoundedCornerShape(26.dp),
        modifier = modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier
                .padding(start = 18.dp, end = 18.dp, top = 18.dp, bottom = 10.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = if (state.opicSbPrompt.isNotBlank()) state.opicSbPrompt else "${builder.levelLabel.ifBlank { "IM2" }} · Q${state.qNum.coerceAtLeast(1)}",
                        color = Color.White,
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier
                            .clip(RoundedCornerShape(14.dp))
                            .background(Color(0xFF6F55E8))
                            .padding(horizontal = 10.dp, vertical = 5.dp),
                    )
                    Spacer(Modifier.width(8.dp))
                    if (builder.isReview) {
                        Text(
                            text = builder.reviewLabel.ifBlank { "복습" },
                            color = Color(0xFF6F55E8),
                            style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier
                                .clip(RoundedCornerShape(999.dp))
                                .background(Color(0xFFFFF1A8))
                                .padding(horizontal = 9.dp, vertical = 5.dp),
                        )
                        Spacer(Modifier.width(8.dp))
                    }
                    Text(
                        text = if (builder.isReview) "전에 흔들렸던 문항이야" else "Translate this sentence",
                        color = Color(0xFF6D7A94),
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedButton(
                        onClick = onOpenAgent,
                        enabled = builderReady && state.isConnected,
                        shape = CircleShape,
                        modifier = Modifier.size(34.dp),
                        contentPadding = PaddingValues(0.dp),
                        colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White.copy(alpha = 0.78f)),
                    ) {
                        Text("AI", color = Color(0xFF3D8AC8), fontWeight = FontWeight.Bold, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelSmall)
                    }
                    Spacer(Modifier.width(6.dp))
                    OutlinedButton(
                        onClick = onRateQuality,
                        enabled = builderReady && state.isConnected,
                        shape = CircleShape,
                        modifier = Modifier.size(34.dp),
                        contentPadding = PaddingValues(0.dp),
                        colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White.copy(alpha = 0.78f)),
                    ) {
                        Text("!", color = Color(0xFF6F55E8), fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
                    }
                }
                Spacer(Modifier.height(14.dp))
                Text(
                    text = if (builderReady) builder.korean.ifBlank { state.question.ifBlank { "번역할 문장을 불러오는 중이야." } } else "번역할 문장을 불러오는 중이야.",
                    color = sentenceBuilderKoreanTextColor(state.builderKoreanColor),
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(8.dp))
                SentenceBuilderKoreanColorPicker(
                    selected = state.builderKoreanColor,
                    onSelect = onSetKoreanColor,
                )
                Spacer(Modifier.height(24.dp))
                if (builder.isVoiceMode) {
                    Surface(
                        color = Color(0xFFF4F6FF).copy(alpha = 0.85f),
                        shape = RoundedCornerShape(24.dp),
                        modifier = Modifier.fillMaxWidth().padding(vertical = 12.dp),
                    ) {
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.padding(vertical = 28.dp, horizontal = 20.dp)
                        ) {
                            Surface(
                                color = Color(0xFF6D5BD0).copy(alpha = 0.12f),
                                shape = CircleShape,
                                modifier = Modifier.size(72.dp)
                            ) {
                                Box(contentAlignment = Alignment.Center, modifier = Modifier.fillMaxSize()) {
                                    Text("🎤", fontSize = 32.sp)
                                }
                            }
                            Spacer(Modifier.height(16.dp))
                            if (state.builderFeedback.isNotBlank() && state.status != "listening" && state.status != "processing") {
                                Text(
                                    text = state.builderFeedback,
                                    color = if (state.status == "correct") Color(0xFF4CAF50) else Color(0xFFE53935),
                                    style = MaterialTheme.typography.titleMedium,
                                    fontWeight = FontWeight.Bold,
                                    textAlign = TextAlign.Center
                                )
                                Spacer(Modifier.height(8.dp))
                            }

                            if (state.transcript.isNotBlank()) {
                                Text(
                                    text = state.transcript,
                                    color = Color(0xFF202337),
                                    style = MaterialTheme.typography.titleLarge,
                                    fontWeight = FontWeight.Black,
                                    textAlign = TextAlign.Center
                                )
                            } else {
                                Text(
                                    text = "음성 복습 모드",
                                    color = Color(0xFF6D5BD0),
                                    style = MaterialTheme.typography.titleLarge,
                                    fontWeight = FontWeight.Black,
                                )
                                Spacer(Modifier.height(8.dp))
                                Text(
                                    text = "하단의 마이크 버튼을 누르고,\n완성된 문장을 영어로 직접 말해보세요!",
                                    color = Color(0xFF4A5568),
                                    style = MaterialTheme.typography.bodyMedium,
                                    textAlign = TextAlign.Center,
                                    lineHeight = 22.sp,
                                )
                            }
                        }
                    }
                } else {
                    Surface(
                        color = Color.White.copy(alpha = 0.66f),
                        shape = RoundedCornerShape(18.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 86.dp, max = 206.dp),
                    ) {
                        Column(modifier = Modifier.padding(12.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (selectedTokens.isEmpty()) {
                                Text(
                                    text = if (builderReady) "단어를 눌러 영어 문장을 만들어줘" else "서버에서 번역할 문장을 가져오면 단어가 표시돼.",
                                    color = Color(0xFF9AA0B5),
                                    style = MaterialTheme.typography.bodyMedium,
                                )
                            } else {
                                selectedTokens.chunked(3).forEachIndexed { rowIndex, row ->
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        row.forEachIndexed { index, token ->
                                            TokenButton(
                                                text = token,
                                                selected = true,
                                                enabled = !builderLocked,
                                                onClick = { onRemoveToken(rowIndex * 3 + index) },
                                                modifier = Modifier.weight(1f),
                                            )
                                        }
                                        repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                                    }
                                }
                            }
                        }
                    }
                }
                if (state.builderFeedback.isNotBlank()) {
                    Spacer(Modifier.height(10.dp))
                    Text(
                        text = state.builderFeedback,
                        color = if (state.status == "correct") Color(0xFF2E7D5B) else Color(0xFF6B4A00),
                        style = MaterialTheme.typography.bodySmall,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
            if (!builder.isVoiceMode) {
                Column(
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Surface(
                        color = Color(0xFFC8EAFF).copy(alpha = 0.84f),
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 72.dp, max = 214.dp),
                    ) {
                        Column(
                            modifier = Modifier
                                .padding(8.dp)
                                .verticalScroll(rememberScrollState()),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            if (builderReady) {
                                tokenIndexes.chunked(3).forEach { row ->
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                                        row.forEach { tokenIndex ->
                                            if (state.selectedBuilderTokenIndexes.contains(tokenIndex)) {
                                                Spacer(Modifier.weight(1f).height(42.dp))
                                            } else {
                                                TokenButton(
                                                    text = builder.tokens[tokenIndex],
                                                    selected = false,
                                                    enabled = !builderLocked,
                                                    onClick = { onSelectToken(tokenIndex) },
                                                    modifier = Modifier.weight(1f),
                                                )
                                            }
                                        }
                                        repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                                    }
                                }
                            } else {
                                Text(
                                    // 이 부분을 수정해서 서버가 보낸 데이터의 개수를 직접 화면에 찍어봅니다.
                                    text = if (state.status.startsWith("error:")) state.status else "문제를 불러오는 중...\n(디버그) Tokens 개수: ${builder.tokens.size}, Answer 길이: ${builder.answer.length}",
                                    color = Color(0xFF5582A1),
                                    style = MaterialTheme.typography.bodyMedium,
                                    modifier = Modifier.padding(12.dp),
                                )
                            }
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        CapsuleActionButton(
                            label = "Answer",
                            onClick = onShowAnswer,
                            enabled = state.isConnected && !builderLocked,
                            modifier = Modifier.weight(1f),
                        )
                        CapsuleActionButton(
                            label = "Check",
                            onClick = onCheck,
                            enabled = state.isConnected && !builderLocked,
                            emphasize = true,
                            modifier = Modifier.weight(1.35f),
                        )
                        CapsuleActionButton(
                            label = "Skip",
                            onClick = onNext,
                            enabled = state.isConnected && !builderLocked,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }
        }
    }
}


private fun fallbackSentenceBuilderData(state: OpicLiveUiState): SentenceBuilderData {
    val levelLabel = when (state.practiceLevel.coerceIn(1, 4)) {
        1 -> "IM2"
        2 -> "IM3"
        3 -> "IH"
        else -> "AL"
    }
    val pairs = fallbackSentenceBuilderPairs(levelLabel)
    val index = (state.qNum - 1).coerceIn(0, pairs.lastIndex)
    val pair = pairs[index]
    val answer = pair.second
    return SentenceBuilderData(
        korean = state.question.ifBlank { pair.first },
        answer = answer,
        tokens = stableTokenOrder(answer),
        levelLabel = levelLabel,
        hint = "먼저 주어와 동사를 찾고, 시간 표현은 뒤쪽에 붙여봐.",
        isVoiceMode = state.mode == SessionMode.SentenceBuilderVoice,
    )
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

@Composable
private fun TokenButton(
    text: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    val shape = RoundedCornerShape(10.dp)
    val borderColor = if (selected) Color(0xFF6F55E8).copy(alpha = 0.68f) else Color(0xFF9ACBFF)
    Button(
        onClick = onClick,
        enabled = enabled,
        colors = ButtonDefaults.buttonColors(
            containerColor = if (selected) Color(0xFF6F55E8) else Color.White.copy(alpha = 0.98f),
            contentColor = if (selected) Color.White else Color(0xFF202337),
        ),
        shape = shape,
        modifier = modifier
            .height(42.dp)
            .border(1.dp, borderColor, shape),
        contentPadding = PaddingValues(horizontal = 4.dp, vertical = 0.dp),
    ) {
        Text(text = text, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
    }
}
@Composable
private fun QuestionCard(
    state: OpicLiveUiState,
    onWord: () -> Unit,
    onHint: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val metaText = if ((state.mode == SessionMode.GuidedPractice || state.mode == SessionMode.PracticeConversation || state.mode == SessionMode.NaturalConversation || state.mode == SessionMode.ScriptReading) && state.practicePart.isNotBlank()) {
        "${state.mode.label} L${state.practiceLevel} · ${state.practicePart} · ${state.topic}"
    } else if (state.qNum > 0) {
        "Question ${state.qNum} · ${state.topic}"
    } else {
        state.status
    }

    if (state.mode == SessionMode.GuidedPractice) {
        Text(
            text = metaText,
            color = Color(0xFF4F5D77),
            style = MaterialTheme.typography.labelLarge,
            fontWeight = FontWeight.Black,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 2.dp),
        )
        return
    }

    Surface(
        color = Color.White.copy(alpha = 0.94f),
        shape = RoundedCornerShape(24.dp),
        modifier = modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(18.dp)) {
            Text(
                text = metaText,
                color = Color(0xFF6D7A94),
                style = MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.height(10.dp))
            Text(
                text = if (state.mode == SessionMode.GuidedPractice) {
                    state.guidedPractice.question.ifBlank {
                        guidedPromptText(state.question).ifBlank { "Choose a starter and say one short sentence." }
                    }
                } else if (state.mode == SessionMode.ScriptReading) {
                    "Read the script aloud."
                } else {
                    state.question.ifBlank { "Session is getting ready." }
                },
                color = Color(0xFF202337),
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold,
                maxLines = 4,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.height(14.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                CapsuleActionButton(
                    label = "Word",
                    onClick = onWord,
                    enabled = state.isConnected,
                    modifier = Modifier.width(88.dp),
                    compact = true,
                )
                CapsuleActionButton(
                    label = "Hint",
                    onClick = onHint,
                    enabled = state.isConnected && !state.isMicOn,
                    modifier = Modifier.width(88.dp),
                    compact = true,
                    warm = true,
                )
            }
        }
    }
}

@Composable
private fun BlankQuestionCard(
    blankStarter: BlankStarter,
    onAnswerSubmit: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    var userInput by remember { mutableStateOf("") }

    Surface(
        color = Color.White.copy(alpha = 0.9f),
        shape = RoundedCornerShape(22.dp),
        modifier = modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(18.dp)) {
            Text(
                text = "빈칸을 채워보세요",
                color = OpicPrimary,
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.Black
            )
            Spacer(modifier = Modifier.height(12.dp))
            // 빈칸 텍스트 보여주기
            Text(
                text = blankStarter.blankText,
                color = OpicText,
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold
            )

            Spacer(modifier = Modifier.height(16.dp))

            // 정답 입력칸
            OutlinedTextField(
                value = userInput,
                onValueChange = { userInput = it },
                placeholder = { Text("여기에 정답 입력") },
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
                textStyle = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Bold),
            )

            Spacer(modifier = Modifier.height(12.dp))

            Button(
                onClick = { onAnswerSubmit(userInput) },
                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFFFBE4C)),
                shape = RoundedCornerShape(999.dp),
                modifier = Modifier.fillMaxWidth().height(48.dp)
            ) {
                Text("제출", color = Color(0xFF4A3178), fontWeight = FontWeight.Black)
            }
        }
    }
}

@Composable
private fun GuidedStarterPanel(
    state: OpicLiveUiState,
    onUseStarter: (String) -> Unit,
    onDraftChange: (String) -> Unit,
    onSubmit: () -> Unit,
    onRestart: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val choices = state.guidedPractice.starters.ifEmpty { guidedStarterChoices(state.question) }
    if (choices.isEmpty()) return
    Surface(
        color = Color.White.copy(alpha = 0.9f),
        shape = RoundedCornerShape(22.dp),
        modifier = modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "Starter",
                    color = OpicPrimary,
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.Black,
                    modifier = Modifier.weight(1f),
                )
                OutlinedButton(
                    onClick = onRestart,
                    enabled = state.isConnected && !state.isMicOn && state.status != "processing",
                    shape = RoundedCornerShape(999.dp),
                    modifier = Modifier.height(32.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 0.dp),
                ) {
                    Text("New", color = OpicPrimary, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Black)
                }
            }
            Spacer(Modifier.height(8.dp))
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(choices) { choice ->
                    Button(
                        onClick = { onUseStarter(choice) },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (state.transcript.trim() == choice) OpicPrimary else Color(0xFFEFF6FF),
                            contentColor = if (state.transcript.trim() == choice) Color.White else Color(0xFF202337),
                        ),
                        shape = RoundedCornerShape(999.dp),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 0.dp),
                        modifier = Modifier.height(40.dp),
                    ) {
                        Text(choice, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold, maxLines = 1)
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                OutlinedTextField(
                    value = state.transcript,
                    onValueChange = onDraftChange,
                    modifier = Modifier.weight(1f),
                    placeholder = {
                        Text(
                            text = state.guidedPractice.instruction.ifBlank { "칩을 고르면 여기 답변 초안이 들어와요." },
                            style = MaterialTheme.typography.bodySmall,
                        )
                    },
                    shape = RoundedCornerShape(12.dp),
                    maxLines = 2,
                    textStyle = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Bold),
                )
                Button(
                    onClick = onSubmit,
                    enabled = state.isConnected && state.transcript.isNotBlank() && !state.isMicOn && state.status != "processing",
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFFFBE4C)),
                    shape = RoundedCornerShape(999.dp),
                    modifier = Modifier.height(40.dp),
                    contentPadding = PaddingValues(horizontal = 14.dp, vertical = 0.dp),
                ) {
                    Text("Submit", color = Color(0xFF4A3178), style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Black)
                }
            }
        }
    }
}

@Composable
private fun ScriptReadingPanel(
    state: OpicLiveUiState,
    modifier: Modifier = Modifier,
) {
    val script = state.scriptReading.script.ifBlank {
        "I want to talk about myself. I usually practice English because I want to speak more naturally."
    }
    Surface(
        color = Color.White.copy(alpha = 0.9f),
        shape = RoundedCornerShape(22.dp),
        modifier = modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "Script",
                    color = OpicPrimary,
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.Black,
                )
                if (state.scriptReading.targetWordCount > 0) {
                    Text(
                        text = "${state.scriptReading.targetWordCount} words",
                        color = OpicMuted,
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
            Spacer(Modifier.height(8.dp))
            Surface(
                color = Color(0xFFF3FAFF).copy(alpha = 0.86f),
                shape = RoundedCornerShape(16.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 92.dp, max = 170.dp),
            ) {
                Text(
                    text = script,
                    color = OpicText,
                    style = MaterialTheme.typography.bodyMedium,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier
                        .padding(14.dp)
                        .verticalScroll(rememberScrollState()),
                )
            }
            Spacer(Modifier.height(8.dp))
            Text(
                text = state.scriptReading.instruction.ifBlank { "Mic을 누르고 스크립트를 그대로 읽은 다음 Done을 눌러줘." },
                color = OpicMuted,
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

private fun guidedPromptText(question: String): String {
    if (question.isBlank()) return ""
    val beforeColon = question.substringBefore(":", question)
    return beforeColon
        .replace("Guided ", "")
        .replace("Choose one and say one short sentence", "Choose one starter and say it")
        .replace("Choose one and add a reason", "Choose one starter and add a reason")
        .trim()
}

private fun guidedStarterChoices(question: String): List<String> {
    if (question.isBlank() || ":" !in question) return emptyList()
    return question.substringAfter(":")
        .split("/")
        .map { it.trim().trimEnd('.') }
        .filter { it.isNotBlank() }
        .take(4)
}

@Composable
private fun QuestionOverlay(
    state: OpicLiveUiState,
    modifier: Modifier = Modifier,
) {
    val listState = rememberLazyListState()
    val visibleMessages = state.messages.takeLast(18)

    LaunchedEffect(visibleMessages.size) {
        if (visibleMessages.isNotEmpty()) {
            listState.animateScrollToItem(visibleMessages.lastIndex)
        }
    }

    Column(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(max = 270.dp)
            .clip(RoundedCornerShape(22.dp))
            .background(Color.White.copy(alpha = 0.82f))
            .border(1.dp, Color.White.copy(alpha = 0.55f), RoundedCornerShape(22.dp))
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (state.isMicOn) {
            Text(
                text = "Listening...",
                color = Color(0xFF6F55E8),
                style = MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.Bold,
            )
        }
        LazyColumn(
            state = listState,
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(visibleMessages, key = { it.id }) { message ->
                ChatBubble(message = message, avatarId = state.avatarId)
            }
        }
    }
}

@Composable
private fun ChatBubble(message: ChatMessage, avatarId: String) {
    val isUser = message.speaker == ChatSpeaker.User
    val bubbleColor = when (message.speaker) {
        ChatSpeaker.Eva -> Color(0xFFF4FBFF)
        ChatSpeaker.User -> Color(0xFF6F55E8)
        ChatSpeaker.Coach -> Color(0xFFFFF0B8)
        ChatSpeaker.Word -> Color(0xFFE8F7DC)
        ChatSpeaker.Agent -> Color(0xFFEAF4FF)
    }
    val textColor = when (message.speaker) {
        ChatSpeaker.User -> Color.White
        ChatSpeaker.Coach -> Color(0xFF3A2D00)
        ChatSpeaker.Word -> Color(0xFF17351D)
        ChatSpeaker.Agent -> Color(0xFF17324A)
        else -> Color(0xFF202337)
    }
    val label = when (message.speaker) {
        ChatSpeaker.Eva -> avatarDisplayName(avatarId)
        ChatSpeaker.User -> "You"
        ChatSpeaker.Coach -> "Hint"
        ChatSpeaker.Word -> "Word"
        ChatSpeaker.Agent -> "AI Tutor"
    }

    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth(0.84f)
                .clip(
                    RoundedCornerShape(
                        topStart = 16.dp,
                        topEnd = 16.dp,
                        bottomStart = if (isUser) 16.dp else 5.dp,
                        bottomEnd = if (isUser) 5.dp else 16.dp,
                    )
                )
                .background(bubbleColor)
                .padding(horizontal = 12.dp, vertical = 9.dp),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Text(
                text = label,
                color = textColor.copy(alpha = 0.72f),
                style = MaterialTheme.typography.labelSmall,
                fontWeight = FontWeight.Bold,
            )
            Text(
                text = message.text,
                color = textColor,
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
private fun BottomControls(
    state: OpicLiveUiState,
    onMic: () -> Unit,
    onHint: () -> Unit,
    onNext: () -> Unit,
    onConfirm: () -> Unit,
    onCancelInput: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier.fillMaxWidth(),
        color = Color.White.copy(alpha = 0.78f),
        shape = RoundedCornerShape(28.dp),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            CapsuleActionButton(
                label = if (state.isMicOn) "Cancel" else "Hint",
                onClick = if (state.isMicOn) onCancelInput else onHint,
                enabled = state.isConnected,
                modifier = Modifier.weight(1f),
            )
            Button(
                onClick = onMic,
                enabled = state.isConnected,
                modifier = Modifier
                    .weight(1f)
                    .height(68.dp),
                shape = RoundedCornerShape(24.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (state.isMicOn) Color(0xFFD95757) else Color(0xFF6F55E8),
                    contentColor = Color.White,
                ),
                contentPadding = PaddingValues(0.dp),
            ) {
                Text(
                    text = if (state.isMicOn) "Done" else "Mic",
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.Bold,
                    textAlign = TextAlign.Center,
                )
            }
            CapsuleActionButton(
                label = if (state.awaitingConfirm) "Confirm" else "Next",
                onClick = if (state.awaitingConfirm) onConfirm else onNext,
                enabled = state.isConnected,
                emphasize = state.awaitingConfirm,
                modifier = Modifier.weight(1f),
            )
        }
    }
}
@Composable
private fun CapsuleActionButton(
    label: String,
    onClick: () -> Unit,
    enabled: Boolean,
    modifier: Modifier = Modifier,
    emphasize: Boolean = false,
    compact: Boolean = false,
    warm: Boolean = false,
) {
    val container = when {
        emphasize -> Color(0xFF2E7D5B)
        warm -> Color(0xFFFFF0B8)
        compact -> Color(0xFFF2F6FF)
        else -> Color.White.copy(alpha = 0.94f)
    }
    val content = when {
        emphasize -> Color.White
        warm -> Color(0xFF6B4A00)
        else -> Color(0xFF6F55E8)
    }
    OutlinedButton(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.height(if (compact) 34.dp else 68.dp),
        shape = RoundedCornerShape(if (compact) 17.dp else 24.dp),
        colors = ButtonDefaults.outlinedButtonColors(
            containerColor = container,
            contentColor = content,
            disabledContainerColor = Color.White.copy(alpha = 0.32f),
            disabledContentColor = Color(0xFF9AA0B5),
        ),
        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
    ) {
        Text(
            text = label,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            style = if (compact) MaterialTheme.typography.labelMedium else MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.Bold,
            textAlign = TextAlign.Center,
        )
    }
}
@Composable
private fun WindowBackdrop() {
    Canvas(modifier = Modifier.fillMaxSize()) {
        drawRect(
            brush = Brush.verticalGradient(
                listOf(Color(0xFFB8DDFF), Color(0xFFDDF8F4), Color(0xFFF9FBFF)),
                startY = 0f,
                endY = size.height,
            )
        )
        drawCircle(
            color = Color.White.copy(alpha = 0.34f),
            radius = size.width * 0.45f,
            center = Offset(size.width * 0.5f, size.height * 0.72f),
        )
        drawRect(
            brush = Brush.verticalGradient(
                listOf(Color.Transparent, Color.White.copy(alpha = 0.72f)),
                startY = size.height * 0.62f,
                endY = size.height,
            )
        )
    }
}
@Composable
private fun AvatarPreloader(state: OpicLiveUiState) {
    val urls = remember(state.avatarId, state.avatarImageUrls) {
        state.avatarImageUrls.values.filter { it.isNotBlank() }.distinct()
    }
    LaunchedEffect(urls) {
        urls.forEach { url ->
            if (!avatarBitmapCache.containsKey(url)) {
                loadRemoteAvatar(url)
            }
        }
    }
}

@Composable
private fun AvatarPortrait(
    state: OpicLiveUiState,
    modifier: Modifier = Modifier,
) {
    val avatarState = avatarStateKey(state)
    val fallbackImage = fallbackAvatarRes(avatarState)
    val remoteUrl = state.avatarImageUrls[avatarState]
        ?: state.avatarImageUrls["idle"]
        ?: ""
    var remoteBitmap by remember(remoteUrl) { mutableStateOf(if (remoteUrl.isBlank()) null else avatarBitmapCache[remoteUrl]) }

    LaunchedEffect(remoteUrl) {
        remoteBitmap = if (remoteUrl.isBlank()) null else avatarBitmapCache[remoteUrl] ?: loadRemoteAvatar(remoteUrl)
    }

    when {
        remoteBitmap != null -> {
            Image(
                bitmap = remoteBitmap!!,
                contentDescription = "${state.avatarId} avatar",
                modifier = modifier,
                contentScale = ContentScale.Crop,
            )
        }
        state.avatarId != "eva" -> {
            Box(
                modifier = modifier.background(Color(0xFFEDE7DD)),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = avatarDisplayName(state.avatarId),
                    color = Color(0xFF4D463D),
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.Bold,
                    textAlign = TextAlign.Center,
                )
            }
        }
        else -> {
            Image(
                painter = painterResource(id = fallbackImage),
                contentDescription = "${state.avatarId} avatar",
                modifier = modifier,
                contentScale = ContentScale.Crop,
            )
        }
    }
}
private fun avatarDisplayName(avatarId: String): String = when (avatarId) {
    "eva" -> "Teacher B"
    "teacher_b" -> "Teacher B+"
    "teacher_a" -> "Teacher A"
    "teacher_a2" -> "Teacher A+"
    "teacher_c0" -> "Teacher C"
    "teacher_c" -> "Teacher C+"
    else -> avatarId.replaceFirstChar { it.uppercase() }
}
private fun avatarStateKey(state: OpicLiveUiState): String = when {
    state.status == "correct" -> "heart"
    state.status == "hint loading" || state.status == "creating session" || state.status == "moving" -> "thinking"
    state.currentHint.isNotBlank() || state.status == "needs more detail" || state.status == "word" -> "hint"
    state.isMicOn -> "listening"
    state.isConnected || state.qNum > 0 -> "speaking"
    state.dailyMood in setOf("sad", "encouraging", "happy", "proud") -> state.dailyMood
    else -> "idle"
}

private fun fallbackAvatarRes(avatarState: String): Int = when (avatarState) {
    "heart", "correct", "happy", "proud" -> R.drawable.eva_correct
    "thinking" -> R.drawable.eva_thinking
    "hint", "sad", "encouraging" -> R.drawable.eva_hint
    "listening" -> R.drawable.eva_listening
    "speaking" -> R.drawable.eva_speaking
    else -> R.drawable.eva_idle
}

private suspend fun loadRemoteAvatar(url: String): ImageBitmap? = withContext(Dispatchers.IO) {
    if (url.isBlank()) return@withContext null
    avatarBitmapCache[url]?.let { return@withContext it }
    try {
        if (::avatarDiskCacheDir.isInitialized) {
            val cachedFile = File(avatarDiskCacheDir, avatarCacheFileName(url))
            if (cachedFile.exists() && cachedFile.length() > 0) {
                BitmapFactory.decodeFile(cachedFile.absolutePath)?.asImageBitmap()?.also {
                    avatarBitmapCache[url] = it
                    return@withContext it
                }
            }
        }

        val request = Request.Builder().url(url).build()
        avatarHttpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) return@withContext null
            val bytes = response.body?.bytes() ?: return@withContext null
            if (::avatarDiskCacheDir.isInitialized) {
                val cachedFile = File(avatarDiskCacheDir, avatarCacheFileName(url))
                cachedFile.writeBytes(bytes)
            }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()?.also {
                avatarBitmapCache[url] = it
            }
        }
    } catch (_: Exception) {
        null
    }
}

private fun avatarCacheFileName(url: String): String {
    val digest = MessageDigest.getInstance("SHA-256").digest(url.toByteArray(Charsets.UTF_8))
    return digest.joinToString(separator = "") { byte -> "%02x".format(byte) } + ".webp"
}

@Preview(showBackground = true)
@Composable
private fun OpicLiveScreenPreview() {
    OpicLiveTheme {
        OpicLiveScreen(
            state = OpicLiveUiState(
                qNum = 1,
                question = "Tell me about a memorable movie you watched recently. What happened, and why was it memorable?",
                questionType = "Past Experience",
                topic = "movies",
                status = "question",
                isConnected = true,
                messages = listOf(
                    ChatMessage(1, ChatSpeaker.Eva, "Tell me about a memorable movie you watched recently."),
                    ChatMessage(2, ChatSpeaker.User, "I watched a movie at home last weekend."),
                    ChatMessage(3, ChatSpeaker.Coach, "Try saying: The main reason I remember it is..."),
                ),
            ),
            onStart = { _, _ -> },
            onStartCoachRecommended = { _, _ -> },
            onMic = {},
            onHint = {},
            onWord = {},
            onNext = {},
            onConfirm = {},
            onCancelInput = {},
            onOpenMenu = {},
            onOpenAvatarPicker = {},
            onCloseAvatarPicker = {},
            onSelectAvatar = {},
            onCloseMenu = {},
            onOpenReport = {},
            onOpenDailyReport = {},
            onOpenWeeklyReport = {},
            onOpenQuestionReport = {},
            onOpenAvatarShop = {},
            onCloseAvatarShop = {},
            onPurchaseAvatarItem = {},
            onCloseReport = {},
            onFinish = {},
            onSelectBuilderToken = {},
            onRemoveBuilderToken = {},
            onSetBuilderKoreanColor = {},
            onCheckBuilder = {},
            onShowBuilderAnswer = {},
            onSpeakBuilderAnswer = {},
            onKeepBuilderLevel = {},
            onGoNextBuilderLevel = {},
            onOpenBuilderQualityRating = {},
            onCloseBuilderQualityRating = {},
            onRateBuilderQuality = { _, _ -> },
            onOpenPageAgent = {},
            onClosePageAgent = {},
            onAgentDraftChange = {},
            onAskPageAgent = {},
            onUseGuidedStarter = {},
            onGuidedDraftChange = {},
            onSubmitGuidedDraft = {},
            onRestartGuided = {},
            onAgentMic = {},
            onChangeLevel = {},
            onExitToHome = {},
        )
    }
}
