package com.iptv.scanner.editor.pro.media

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.ListenableFuture
import com.google.common.util.concurrent.MoreExecutors
import com.iptv.scanner.editor.pro.mpv.MpvController
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.CopyOnWriteArrayList

/**
 * 音乐媒体会话中枢：进程内单例，连接「系统媒体会话」与「现有 mpv 播放器」。
 *
 * 职责边界：
 * - AppViewModel 把当前音频播放投影成 [MusicSessionState] 推进来（[publish]），
 *   不新建播放状态；
 * - MediaSession 的播放/暂停/上下曲/拖动回调经 [MusicSessionCommandSink] 落到
 *   现有 nextMusic/prevMusic/togglePause 上（[play]/[pause]/[seekTo]…）；
 * - 服务与通知的启动/停止也在这里统一处理，避免多处重复 startService。
 *
 * 没有活动 ViewModel（Activity 已销毁但进程仍在）时，播放/暂停/seek 直接操作
 * mpv 单例；上下曲依赖音乐页的队列，无法在没有 ViewModel 时安全推进，只记录日志。
 */
object MusicSessionHub {

    private const val TAG = "MusicSessionHub"

    private val mainHandler = Handler(Looper.getMainLooper())

    private val _state = MutableStateFlow(MusicSessionState())
    val state: StateFlow<MusicSessionState> = _state.asStateFlow()

    @Volatile
    private var sink: MusicSessionCommandSink? = null

    @Volatile
    private var serviceStarted = false

    /**
     * 应用侧到媒体会话服务的控制器。
     *
     * Media3 只有在有人连接会话时才会调用 onGetSession → 注册通知管理器 → 进前台，
     * 所以这里必须由应用自己连一个 MediaController（Auxio 同样做法）。
     * 它只用于建立连接，不承载播放状态。
     */
    @Volatile
    private var controllerFuture: ListenableFuture<MediaController>? = null

    /** 状态变化监听（会话侧据此 invalidateState，驱动通知/锁屏刷新） */
    private val listeners = CopyOnWriteArrayList<() -> Unit>()

    fun addStateListener(listener: () -> Unit) {
        listeners.addIfAbsent(listener)
    }

    fun removeStateListener(listener: () -> Unit) {
        listeners.remove(listener)
    }

    fun attachSink(commandSink: MusicSessionCommandSink) {
        sink = commandSink
    }

    fun detachSink(commandSink: MusicSessionCommandSink) {
        if (sink === commandSink) sink = null
    }

    fun publish(newState: MusicSessionState) {
        if (_state.value == newState) return
        _state.value = newState
        listeners.forEach { runCatching { it() } }
    }

    /**
     * 是否还有能真正执行播放的下游。
     *
     * 服务被媒体按键拉起、但进程里既没有 ViewModel 也没有已加载的播放路径时，
     * 无法开始播放；此时服务必须立刻停掉，否则会因未在 5 秒内进入前台而崩溃。
     */
    fun hasPlaybackSink(): Boolean {
        if (sink != null) return true
        return runCatching { MpvController.getInstance().getPath().isNotEmpty() }.getOrDefault(false)
    }

    // -----------------------------------------------------------------
    // 会话命令（通知 / 锁屏 / 蓝牙 / 车机）
    // -----------------------------------------------------------------

    fun play() = onMain {
        Log.i(TAG, "session play")
        sink?.onSessionPlay() ?: runCatching { MpvController.getInstance().setPause(false) }
    }

    fun pause() = onMain {
        Log.i(TAG, "session pause")
        sink?.onSessionPause() ?: runCatching { MpvController.getInstance().setPause(true) }
    }

    fun seekTo(positionMs: Long) = onMain {
        Log.i(TAG, "session seek -> ${positionMs}ms")
        sink?.onSessionSeekTo(positionMs)
            ?: runCatching { MpvController.getInstance().seekTo(positionMs / 1000.0) }
    }

    fun skipTo(index: Int) = onMain {
        Log.i(TAG, "session skip -> index $index")
        sink?.onSessionSkipTo(index)
    }

    fun next() = onMain {
        Log.i(TAG, "session next")
        sink?.onSessionNext()
    }

    fun previous() = onMain {
        Log.i(TAG, "session previous")
        sink?.onSessionPrevious()
    }

    fun stop() = onMain {
        Log.i(TAG, "session stop")
        sink?.onSessionStop() ?: runCatching { MpvController.getInstance().stop() }
    }

    // -----------------------------------------------------------------
    // 服务生命周期
    // -----------------------------------------------------------------

    /**
     * 启动（或复用）媒体会话服务。
     *
     * 用 startService 而不是 startForegroundService：前台化由 Media3 在播放真正开始后
     * 自己完成，避免「已 startForegroundService 但尚未播放」触发 5 秒超时崩溃。
     */
    fun startService(context: Context) {
        if (serviceStarted) return
        val app = context.applicationContext
        try {
            app.startService(Intent(app, MusicMediaSessionService::class.java))
            serviceStarted = true
            Log.i(TAG, "media session service started")
        } catch (e: Throwable) {
            Log.w(TAG, "start media session service failed: ${e.message}")
            return
        }
        connectController(app)
    }

    /**
     * 连接会话（触发 MediaSessionService.onGetSession 与通知/前台逻辑）。
     *
     * 不持有 Listener：状态同步走 [state] → MediaSessionPlayer，命令走 sink，
     * 这个 controller 仅用于建立进程内绑定。
     */
    private fun connectController(context: Context) {
        if (controllerFuture != null) return
        try {
            val token = SessionToken(context, ComponentName(context, MusicMediaSessionService::class.java))
            val future = MediaController.Builder(context, token).buildAsync()
            future.addListener(
                {
                    runCatching { future.get() }
                        .onSuccess { Log.i(TAG, "media session controller connected") }
                        .onFailure { Log.w(TAG, "media session controller connect failed: ${it.message}") }
                },
                MoreExecutors.directExecutor(),
            )
            controllerFuture = future
        } catch (e: Throwable) {
            Log.w(TAG, "build media session controller failed: ${e.message}")
        }
    }

    private fun disconnectController() {
        controllerFuture?.let { runCatching { MediaController.releaseFuture(it) } }
        controllerFuture = null
    }

    /** 音频播放结束/切回视频：撤掉通知并停掉服务（前台状态由 Media3 自行退出） */
    fun stopService(context: Context) {
        if (!serviceStarted) return
        val app = context.applicationContext
        serviceStarted = false
        disconnectController()
        try {
            app.stopService(Intent(app, MusicMediaSessionService::class.java))
            Log.i(TAG, "media session service stopped")
        } catch (e: Throwable) {
            Log.w(TAG, "stop media session service failed: ${e.message}")
        }
    }

    /** 服务被系统重建（进程重启）时复位本地标记，避免下次 startService 被误判为已在运行 */
    fun onServiceDestroyed() {
        serviceStarted = false
        disconnectController()
    }

    private fun onMain(block: () -> Unit) {
        if (Looper.myLooper() == Looper.getMainLooper()) block() else mainHandler.post(block)
    }
}
