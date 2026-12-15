package com.iptv.scanner.editor.pro.media

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioManager
import android.util.Log
import androidx.core.content.ContextCompat

/**
 * 耳机与音频通路监听。
 *
 * 只处理「已经不该外放出声」的两种情况：
 * - ACTION_AUDIO_BECOMING_NOISY：耳机拔出、蓝牙断开等导致的音频通路变化，立即暂停；
 * - ACTION_HEADSET_PLUG(state=0)：有头戴插孔的机型在拔出时补发，作为乱序兜底。
 *
 * 插入耳机不做任何动作（继续用当前音频通路播放）。
 * 注册在媒体会话服务里，因此只影响音频播放；服务销毁即注销。
 */
class AudioRouteMonitor(private val context: Context) {

    companion object {
        private const val TAG = "AudioRouteMonitor"
    }

    private var registered = false

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context?, intent: Intent?) {
            when (intent?.action) {
                AudioManager.ACTION_AUDIO_BECOMING_NOISY -> pauseForRouteChange("becoming noisy")
                Intent.ACTION_HEADSET_PLUG -> {
                    val state = intent.getIntExtra("state", -1)
                    if (state == 0) pauseForRouteChange("headset unplugged")
                }
            }
        }
    }

    fun start() {
        if (registered) return
        val filter = IntentFilter().apply {
            addAction(AudioManager.ACTION_AUDIO_BECOMING_NOISY)
            addAction(Intent.ACTION_HEADSET_PLUG)
        }
        try {
            ContextCompat.registerReceiver(
                context.applicationContext,
                receiver,
                filter,
                ContextCompat.RECEIVER_NOT_EXPORTED,
            )
            registered = true
        } catch (e: Throwable) {
            Log.w(TAG, "register audio route receiver failed: ${e.message}")
        }
    }

    fun stop() {
        if (!registered) return
        try {
            context.applicationContext.unregisterReceiver(receiver)
        } catch (_: Throwable) {
        }
        registered = false
    }

    private fun pauseForRouteChange(reason: String) {
        if (!MusicSessionHub.state.value.playing) return
        Log.i(TAG, "audio route changed ($reason), pause playback")
        MusicSessionHub.pause()
    }
}
