package com.iptv.scanner.editor.pro.media

import android.app.PendingIntent
import android.content.Intent
import android.os.Looper
import android.util.Log
import androidx.media3.datasource.DataSourceBitmapLoader
import androidx.media3.session.DefaultMediaNotificationProvider
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import com.iptv.scanner.editor.pro.MainActivityCompose
import com.iptv.scanner.editor.pro.R

/**
 * 音乐播放的系统媒体会话服务。
 *
 * 与 Auxio 同一种做法：会话的 Player 直接包住现有播放器（这里的 [MusicSessionPlayer]
 * 只是 mpv 状态的投影 + 命令转发），不另起一套播放状态。
 *
 * 提供的能力：
 * - 通知（封面 + 上一首/暂停/下一首），由 Media3 的默认通知实现生成；
 * - 锁屏媒体控制（框架 MediaSession）；
 * - 蓝牙耳机/车机的 AVRCP 元数据（标题/艺术家/专辑/时长/播放状态）；
 * - 播放期间前台服务保活，退到后台/锁屏继续播放；
 * - 耳机拔出与 becoming noisy 自动暂停（[AudioRouteMonitor]）。
 */
class MusicMediaSessionService : MediaSessionService() {

    companion object {
        private const val TAG = "MusicSessionService"
    }

    private var session: MediaSession? = null
    private var player: MusicSessionPlayer? = null
    private var routeMonitor: AudioRouteMonitor? = null

    override fun onCreate() {
        super.onCreate()
        val sessionPlayer = MusicSessionPlayer(Looper.getMainLooper())
        player = sessionPlayer

        val sessionActivity = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivityCompose::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_NEW_TASK
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        session = MediaSession.Builder(this, sessionPlayer)
            // 点通知/锁屏回到音乐页所在的主界面
            .setSessionActivity(sessionActivity)
            // 内嵌封面以 artworkData 传给会话，由这个 loader 解码成通知大图
            .setBitmapLoader(DataSourceBitmapLoader(this))
            .build()

        val notificationProvider = DefaultMediaNotificationProvider.Builder(this)
            .setChannelName(R.string.music_notification_channel)
            .build()
        notificationProvider.setSmallIcon(R.drawable.ic_launcher_foreground)
        setMediaNotificationProvider(notificationProvider)

        routeMonitor = AudioRouteMonitor(this).also { it.start() }
        Log.i(TAG, "media session created")
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = session

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val result = super.onStartCommand(intent, flags, startId)
        // 媒体按键可能把服务拉起来，但进程里既没有 UI 也没有已加载的播放路径时无法开始播放；
        // 此时必须立刻停掉，否则 Media3 无法在 5 秒内进入前台，系统会抛
        // ForegroundServiceDidNotStartInTimeException。
        if (intent?.action == Intent.ACTION_MEDIA_BUTTON && !MusicSessionHub.hasPlaybackSink()) {
            Log.w(TAG, "media button without playback sink, stop service to avoid FGS timeout")
            stopSelf()
        }
        return result
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        // 从最近任务划掉：音频仍在播就保持后台播放，否则结束服务（撤掉通知）
        if (!MusicSessionHub.state.value.playing) {
            Log.i(TAG, "task removed while paused, stop service")
            stopSelf()
        }
    }

    override fun onDestroy() {
        routeMonitor?.stop()
        routeMonitor = null
        runCatching { session?.release() }
        session = null
        runCatching { player?.release() }
        player = null
        MusicSessionHub.onServiceDestroyed()
        Log.i(TAG, "media session destroyed")
        super.onDestroy()
    }
}
