package com.iptv.scanner.editor.pro.player.probe

/**
 * 探针运行时状态（纯 Kotlin，无 Android 依赖，便于单测）。
 *
 * 只有一个语义：**播放会话期间降级**。
 * 播放时把探针从「取首帧 + 元数据」降级为「只取元数据」（不创建解码器、不解码），
 * 并且调用方原本的 [com.iptv.scanner.editor.pro.ui.PlaybackScanGate] 仍然整体挂起批量任务；
 * 这里兜住那些不走闸门的零散调用（单条补测、Python 侧扫描），保证播放时不会因为有
 * 探针在跑而抢 FCC 单播配额。
 *
 * 由 PlaybackScanGate 在 pause/resume 时写入，探针只读。
 */
object ProbeRuntime {

    /** 同时进行的探针上限（低并发是硬约束：每条探针都是一条真实媒体连接） */
    const val MAX_CONCURRENCY = 2

    /** 播放会话是否正在进行（含起播阶段）；true 时探针降级 */
    @Volatile
    var playbackActive: Boolean = false

    /** 当前是否允许解码首帧（播放期间不取帧，避免与播放器抢解码器与带宽） */
    fun allowFrameGrab(): Boolean = !playbackActive

    /** 仅供单测：复位 */
    internal fun resetForTest() {
        playbackActive = false
    }
}
