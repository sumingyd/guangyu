package com.iptv.scanner.editor.pro.player.probe

/**
 * 探针运行时状态（纯 Kotlin，无 Android 依赖，便于单测）。
 *
 * 语义只有一条：**播放会话期间降级，而不是停止**。
 * 播放时同时只允许 [PLAYBACK_CONCURRENCY] 条探针连接（空闲时 [IDLE_CONCURRENCY] 条），
 * 并且每条之间留一点间隔，避免和播放器抢 FCC 单播配额；批量任务本身继续往前跑，
 * 不再整体挂起——电视端开机即起播，一旦整体挂起，预览图就永远不会生成
 * （现场：13 小时日志里 47 次「后台扫描暂停」，只有 1 次恢复）。
 *
 * 由 PlaybackScanGate 在 pause/resume 时写入，探针只读。
 */
object ProbeRuntime {

    /** 空闲时同时进行的探针上限：与 APTV 同档（每条探针 = 一条真实媒体连接） */
    const val IDLE_CONCURRENCY = 4

    /** 播放会话期间同时进行的探针上限：降级为 1 条，不与播放抢带宽与解码器 */
    const val PLAYBACK_CONCURRENCY = 1

    /** 播放会话期间相邻两条探针之间的间隔，进一步压低凑在一起的连接数 */
    const val PLAYBACK_ITEM_DELAY_MS = 400L

    /** 播放会话是否正在进行（含起播阶段）；true 时探针降级 */
    @Volatile
    var playbackActive: Boolean = false
        private set

    /** 正在播放的地址（空 = 没有播放会话）：探针对同一主机让路用 */
    @Volatile
    private var playingUrl: String = ""

    /**
     * 播放器上报的播放会话状态（起播/停止）。
     *
     * 与扫描闸门写的是同一份状态：闸门只在播放 URL 变化时写一次，播放器自己的
     * 起播/停止更及时，探针并发不会因为闸门漏写而一直停在空闲档（4 路）。
     */
    fun setPlaybackSessionActive(active: Boolean) {
        playbackActive = active
        if (!active) playingUrl = ""
    }

    /** 记录/清除正在播放的地址（播放会话入口写入，与 [setPlaybackSessionActive] 配合） */
    fun setPlayingUrl(url: String) {
        playingUrl = url
    }

    /**
     * 这条地址与正在播放的地址是否同一主机（host:port 粒度）。
     *
     * 播放中只跳过「正在播的那一条」压不住问题：同一条 FCC 单播来源上再开探针连接，
     * 抢的是同一份配额，画面照样会卡。所以按主机让路，等播放结束再补这一批。
     */
    fun sharesHostWithPlaying(url: String): Boolean {
        if (!playbackActive) return false
        val playing = playingUrl
        if (playing.isEmpty()) return false
        val playingHost = hostKey(playing) ?: return false
        val targetHost = hostKey(url) ?: return false
        return playingHost == targetHost
    }

    private fun hostKey(url: String): String? = try {
        val uri = java.net.URI(url)
        val host = uri.host?.lowercase() ?: return null
        if (uri.port > 0) "$host:${uri.port}" else host
    } catch (_: Throwable) {
        null
    }

    /** 当前允许的并发条数（播放期间自动降到 [PLAYBACK_CONCURRENCY]） */
    fun concurrency(): Int = if (playbackActive) PLAYBACK_CONCURRENCY else IDLE_CONCURRENCY

    /** 相邻两条探针之间的间隔（播放期间放慢，空闲时全速） */
    fun itemDelayMs(): Long = if (playbackActive) PLAYBACK_ITEM_DELAY_MS else 0L

    /**
     * 当前是否允许解码首帧。
     *
     * 播放期间仍允许：降级手段是「并发降到 1 + 加间隔」，不是「不取帧」。
     * 不取帧等于不生成预览图，而电视端几乎全程在播放，那样预览图永远补不齐。
     */
    fun allowFrameGrab(): Boolean = true

    /** 仅供单测：复位 */
    internal fun resetForTest() {
        playbackActive = false
        playingUrl = ""
    }
}
