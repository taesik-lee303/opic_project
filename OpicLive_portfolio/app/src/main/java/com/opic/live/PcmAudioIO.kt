package com.opic.live

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaPlayer
import android.media.MediaRecorder
import androidx.core.content.ContextCompat
import java.util.concurrent.atomic.AtomicBoolean

class PcmAudioIO(private val context: Context) {
    private val recording = AtomicBoolean(false)
    private var recorder: AudioRecord? = null
    private var track: AudioTrack? = null
    private var voicePlayer: MediaPlayer? = null
    private var micThread: Thread? = null

    fun hasMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    @SuppressLint("MissingPermission")
    fun startMic(onPcm16: (ByteArray) -> Unit) {
        if (!hasMicPermission() || recording.get()) return
        val minBuffer = AudioRecord.getMinBufferSize(
            16000,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        val bufferSize = maxOf(minBuffer, 3200)
        recorder = AudioRecord(
            MediaRecorder.AudioSource.VOICE_RECOGNITION,
            16000,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
            bufferSize,
        )
        recording.set(true)
        recorder?.startRecording()
        micThread = Thread {
            val buffer = ByteArray(bufferSize)
            while (recording.get()) {
                val read = recorder?.read(buffer, 0, buffer.size) ?: 0
                if (read > 0) onPcm16(buffer.copyOf(read))
            }
        }.also { it.start() }
    }

    fun stopMic() {
        recording.set(false)
        recorder?.runCatching { stop() }
        recorder?.release()
        recorder = null
        micThread = null
    }

    fun startSpeaker() {
        if (track != null) return
        val minBuffer = AudioTrack.getMinBufferSize(
            24000,
            AudioFormat.CHANNEL_OUT_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        track = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setSampleRate(24000)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
            )
            .setBufferSizeInBytes(maxOf(minBuffer, 4800))
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
        track?.play()
    }

    fun playPcm24k(bytes: ByteArray) {
        track?.write(bytes, 0, bytes.size)
    }

    fun stopSpeaker() {
        track?.runCatching { stop() }
        track?.release()
        track = null
    }

    fun playVoiceUrl(url: String) {
        if (url.isBlank()) return
        stopVoice()
        voicePlayer = MediaPlayer().apply {
            setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            setDataSource(url)
            setOnPreparedListener { it.start() }
            setOnCompletionListener { player ->
                player.release()
                if (voicePlayer === player) {
                    voicePlayer = null
                }
            }
            setOnErrorListener { player, _, _ ->
                player.release()
                if (voicePlayer === player) {
                    voicePlayer = null
                }
                true
            }
            prepareAsync()
        }
    }

    fun stopVoice() {
        voicePlayer?.runCatching { stop() }
        voicePlayer?.release()
        voicePlayer = null
    }

    fun release() {
        stopMic()
        stopSpeaker()
        stopVoice()
    }
}
