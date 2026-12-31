package com.iptv.scanner.editor.pro.data

import android.content.Context
import android.content.SharedPreferences
import com.iptv.scanner.editor.pro.data.store.BookmarkStore
import com.iptv.scanner.editor.pro.data.store.EpgSettingsStore
import com.iptv.scanner.editor.pro.data.store.FavoriteStore
import com.iptv.scanner.editor.pro.data.store.HistoryStore
import com.iptv.scanner.editor.pro.data.store.MusicQueueSnapshot
import com.iptv.scanner.editor.pro.data.store.MusicQueueStore
import com.iptv.scanner.editor.pro.data.store.NetworkSettingsStore
import com.iptv.scanner.editor.pro.data.store.PlayerSettingsStore
import com.iptv.scanner.editor.pro.data.store.QueueStore
import com.iptv.scanner.editor.pro.data.store.ResumeStore
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import org.json.JSONArray
import org.json.JSONObject

/**
 * 用户偏好持久化门面：委托 8 个域存储，保持对外 API 兼容。
 *
 * 域存储：
 * - FavoriteStore：收藏（idx + URL，O(1) 缓存查询）
 * - HistoryStore：历史（idx + URL）
 * - QueueStore：队列（idx + URL）
 * - PlayerSettingsStore：播放器设置（vo/hwdec/HDR/RTSP/反交错/类型/超时/重连/锁定/倍速/频道级）
 * - EpgSettingsStore：EPG 设置（时区偏移/缓存定时）
 * - NetworkSettingsStore：网络设置（Referer/Proxy/Headers）
 * - BookmarkStore：书签
 * - ResumeStore：续播位置
 *
 * 剩余设置（开机自启/分屏/分组/日志/主题/最近文件/管理服务器/提醒/TV/屏保/竖屏/OSD/强制TV）
 * 体量较小，保留在门面中。
 *
 * SharedPreferences 键名不变，仅重组方法分布，保证向后兼容。
 */
class UserPrefs private constructor() {

    private lateinit var prefs: SharedPreferences

    private lateinit var favoriteStore: FavoriteStore
    private lateinit var historyStore: HistoryStore
    private lateinit var queueStore: QueueStore
    private lateinit var playerSettingsStore: PlayerSettingsStore
    private lateinit var epgSettingsStore: EpgSettingsStore
    private lateinit var networkSettingsStore: NetworkSettingsStore
    private lateinit var bookmarkStore: BookmarkStore
    private lateinit var resumeStore: ResumeStore
    private lateinit var musicQueueStore: MusicQueueStore

    fun init(context: Context) {
        prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        favoriteStore = FavoriteStore(prefs)
        historyStore = HistoryStore(prefs)
        queueStore = QueueStore(prefs)
        playerSettingsStore = PlayerSettingsStore(prefs, context.applicationContext)
        epgSettingsStore = EpgSettingsStore(prefs)
        networkSettingsStore = NetworkSettingsStore(prefs)
        bookmarkStore = BookmarkStore(prefs)
        resumeStore = ResumeStore(prefs)
        musicQueueStore = MusicQueueStore(prefs)
        favoriteStore.initCache()
    }

    // -----------------------------------------------------------------
    // 收藏（委托 FavoriteStore）
    // -----------------------------------------------------------------

    fun getFavorites(): Set<Int> = favoriteStore.getFavorites()
    fun isFavorite(idx: Int): Boolean = favoriteStore.isFavorite(idx)
    fun setFavorites(favorites: Set<Int>) = favoriteStore.setFavorites(favorites)

    fun getFavoriteUrls(): Set<String> = favoriteStore.getFavoriteUrls()
    fun isFavoriteUrl(url: String): Boolean = favoriteStore.isFavoriteUrl(url)
    fun setFavoriteUrls(urls: Set<String>) = favoriteStore.setFavoriteUrls(urls)
    fun setFavoriteUrl(url: String, favorite: Boolean) = favoriteStore.setFavoriteUrl(url, favorite)
    fun setFavorite(idx: Int, favorite: Boolean) = favoriteStore.setFavorite(idx, favorite)

    /** Android 本地收藏是否已完成向 Python 真源的迁移（只迁移一次）。 */
    fun isFavoritesMigrated(): Boolean = prefs.getBoolean(KEY_FAVORITES_MIGRATED, false)

    fun markFavoritesMigrated() {
        prefs.edit().putBoolean(KEY_FAVORITES_MIGRATED, true).apply()
    }

    // -----------------------------------------------------------------
    // 历史（委托 HistoryStore）
    // -----------------------------------------------------------------

    fun getHistory(): List<Int> = historyStore.getHistory()
    fun addToHistory(idx: Int) = historyStore.addToHistory(idx)
    fun clearHistory() = historyStore.clearHistory()
    fun setHistory(history: List<Int>) = historyStore.setHistory(history)

    fun getHistoryUrls(): List<String> = historyStore.getHistoryUrls()
    fun addToHistoryUrl(url: String) = historyStore.addToHistoryUrl(url)
    fun setHistoryUrls(urls: List<String>) = historyStore.setHistoryUrls(urls)

    // -----------------------------------------------------------------
    // 队列（委托 QueueStore）
    // -----------------------------------------------------------------

    fun getQueue(): List<Int> = queueStore.getQueue()
    fun addToQueue(idx: Int) = queueStore.addToQueue(idx)
    fun removeFromQueue(idx: Int) = queueStore.removeFromQueue(idx)
    fun clearQueue() = queueStore.clearQueue()
    fun setQueue(queue: List<Int>) = queueStore.setQueue(queue)

    fun getQueueUrls(): List<String> = queueStore.getQueueUrls()
    fun addToQueueUrl(url: String) = queueStore.addToQueueUrl(url)
    fun removeFromQueueUrl(url: String) = queueStore.removeFromQueueUrl(url)
    fun setQueueUrls(urls: List<String>) = queueStore.setQueueUrls(urls)

    // -----------------------------------------------------------------
    // 音乐队列（委托 MusicQueueStore；与桌面 queue_mode/队列顺序/随机序同义）
    // -----------------------------------------------------------------

    fun getMusicQueueState(): MusicQueueSnapshot? = musicQueueStore.load()
    fun setMusicQueueState(snapshot: MusicQueueSnapshot) = musicQueueStore.save(snapshot)
    fun clearMusicQueueState() = musicQueueStore.clear()

    // -----------------------------------------------------------------
    // 上次播放频道（启动时恢复）
    // -----------------------------------------------------------------

    fun getLastChannelUrl(): String = prefs.getString(KEY_LAST_CHANNEL_URL, "") ?: ""
    fun setLastChannelUrl(url: String) {
        prefs.edit().putString(KEY_LAST_CHANNEL_URL, url).apply()
    }

    fun isAutoResumeOnStart(): Boolean = prefs.getBoolean(KEY_AUTO_RESUME, DEFAULT_AUTO_RESUME)
    fun setAutoResumeOnStart(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_AUTO_RESUME, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 播放器设置（委托 PlayerSettingsStore）
    // -----------------------------------------------------------------

    fun getVo(): String = playerSettingsStore.getVo()
    fun setVo(vo: String) = playerSettingsStore.setVo(vo)
    /** 用户是否显式选择过 vo（未选择时为 ABI 默认值） */
    fun hasExplicitVo(): Boolean = playerSettingsStore.hasExplicitVo()
    /** 默认 mediacodec_embed 是否已自动回退到 gpu */
    fun isVoAutoFallback(): Boolean = playerSettingsStore.isVoAutoFallback()
    fun setVoAutoFallback(fallback: Boolean) = playerSettingsStore.setVoAutoFallback(fallback)
    fun getHwdec(): String = playerSettingsStore.getHwdec()
    fun setHwdec(hwdec: String) = playerSettingsStore.setHwdec(hwdec)
    /** 用户手动改过渲染方式：默认值迁移不得覆盖 */
    fun markRenderPathUserChosen() = playerSettingsStore.markRenderPathUserChosen()

    /** 是否为 arm32 TV 设备（硬解只走 mediacodec_embed） */
    fun isArm32TvDevice(): Boolean = playerSettingsStore.isArm32TvDevice()

    /** 电视/盒子硬解是否必须走 mediacodec_embed（禁用 AImageReader/copy-back） */
    fun isTvEmbedRequired(): Boolean = playerSettingsStore.isTvEmbedRequired()

    /** 切换硬/软解时的目标 vo / hwdec */
    fun voForHardwareDecode(enabled: Boolean, currentVo: String): String =
        playerSettingsStore.voForHardwareDecode(enabled, currentVo)

    fun hwdecForHardwareDecode(enabled: Boolean, currentHwdec: String): String =
        playerSettingsStore.hwdecForHardwareDecode(enabled, currentHwdec)

    /** 是否处于「硬解导致崩溃」的设备黑名单（强制软解） */
    fun isHwdecBlacklisted(): Boolean = playerSettingsStore.isHwdecBlacklisted()

    /** 指定 vo+hwdec 组合是否命中崩溃黑名单 */
    fun isHwdecComboBlacklisted(vo: String, hwdec: String): Boolean =
        playerSettingsStore.isHwdecComboBlacklisted(vo, hwdec)

    /** 按设备纠正 hwdec（arm32 TV 的 copy-back 统一改为 mediacodec 直写） */
    fun normalizeHwdecForDevice(hwdec: String): String =
        playerSettingsStore.normalizeHwdecForDevice(hwdec)

    /** 存量 mediacodec-copy 已迁移的一次性提示（读取后即清除） */
    fun consumeHwdecCopybackNotice(): Boolean = playerSettingsStore.consumeHwdecCopybackNotice()

    /** 是否为手机（arm64 手持设备，GPU 路径走 AImageReader 直通） */
    fun isHandheldDevice(): Boolean = playerSettingsStore.isHandheldDevice()

    fun setHwdecBlacklisted(blacklisted: Boolean) = playerSettingsStore.setHwdecBlacklisted(blacklisted)
    fun isVoFallbackConfirmed(): Boolean = playerSettingsStore.isVoFallbackConfirmed()
    fun setVoFallbackConfirmed(confirmed: Boolean) = playerSettingsStore.setVoFallbackConfirmed(confirmed)

    /** 直写 Surface 起播兜底：初始化前打标记、首帧后清除、启动时判定上次是否崩在起播 */
    fun beginEmbedSession() = playerSettingsStore.beginEmbedSession()
    fun endEmbedSession() = playerSettingsStore.endEmbedSession()
    fun recoverPendingEmbedSession() = playerSettingsStore.recoverPendingEmbedSession()
    /** 判定 mediacodec_embed + mediacodec 不可用：写黑名单组合并置自动回退（evidence 必须由归因给出） */
    fun markEmbedComboUnusable(evidence: String) = playerSettingsStore.markEmbedComboUnusable(evidence)

    /** 清理硬解黑名单（用户重试硬解 / 归因迁移清理历史误拉黑） */
    fun clearHwdecBlacklist() = playerSettingsStore.clearHwdecBlacklist()
    fun getHdrMode(): String = playerSettingsStore.getHdrMode()
    fun setHdrMode(mode: String) = playerSettingsStore.setHdrMode(mode)

    // HLG 自动推断（默认自动，单频道可覆盖）
    fun getHlgInferMode(): String = playerSettingsStore.getHlgInferMode()
    fun setHlgInferMode(mode: String) = playerSettingsStore.setHlgInferMode(mode)
    fun isHlgInferHintShown(): Boolean = playerSettingsStore.isHlgInferHintShown()
    fun setHlgInferHintShown(shown: Boolean) = playerSettingsStore.setHlgInferHintShown(shown)

    // 坏包后只解关键帧（默认关闭，与桌面端 packet_loss_skip_nonkey 对齐）
    fun getPacketLossSkipNonkey(): Boolean = playerSettingsStore.getPacketLossSkipNonkey()
    fun setPacketLossSkipNonkey(enabled: Boolean) = playerSettingsStore.setPacketLossSkipNonkey(enabled)

    // 视频增强（运动补偿 / 分辨率提升 / 着色器）：与 PC 端 VideoEQ 一样持久化
    fun getVideoMcStrength(): String = playerSettingsStore.getVideoMcStrength()
    fun setVideoMcStrength(value: String) = playerSettingsStore.setVideoMcStrength(value)
    fun getVideoMcFps(): Int = playerSettingsStore.getVideoMcFps()
    fun setVideoMcFps(value: Int) = playerSettingsStore.setVideoMcFps(value)
    fun getVideoSrScale(): String = playerSettingsStore.getVideoSrScale()
    fun setVideoSrScale(value: String) = playerSettingsStore.setVideoSrScale(value)
    fun getVideoSrDetail(): Int = playerSettingsStore.getVideoSrDetail()
    fun setVideoSrDetail(value: Int) = playerSettingsStore.setVideoSrDetail(value)
    fun getVideoShaderPreset(): String = playerSettingsStore.getVideoShaderPreset()
    fun setVideoShaderPreset(value: String) = playerSettingsStore.setVideoShaderPreset(value)

    /** 色彩兼容模式（默认关闭，不改变现有用户画面） */
    fun isColorCompatMode(): Boolean = playerSettingsStore.isColorCompatMode()
    fun setColorCompatMode(enabled: Boolean) = playerSettingsStore.setColorCompatMode(enabled)

    /** 自动帧率：直播 / 点播各自开关，默认关闭（切模式会触发 HDMI 重新握手） */
    fun isAutoFrameRateLive(): Boolean = playerSettingsStore.isAutoFrameRateLive()
    fun setAutoFrameRateLive(enabled: Boolean) = playerSettingsStore.setAutoFrameRateLive(enabled)
    fun isAutoFrameRateVod(): Boolean = playerSettingsStore.isAutoFrameRateVod()
    fun setAutoFrameRateVod(enabled: Boolean) = playerSettingsStore.setAutoFrameRateVod(enabled)
    fun getRtspTransport(): String = playerSettingsStore.getRtspTransport()
    fun setRtspTransport(transport: String) = playerSettingsStore.setRtspTransport(transport)
    fun getExoSurfaceView(): Boolean = playerSettingsStore.getExoSurfaceView()
    fun setExoSurfaceView(useSurfaceView: Boolean) = playerSettingsStore.setExoSurfaceView(useSurfaceView)
    fun getDeinterlace(): String = playerSettingsStore.getDeinterlace()
    fun setDeinterlace(value: String) = playerSettingsStore.setDeinterlace(value)
    fun resetPlayerSettings() = playerSettingsStore.resetPlayerSettings()
    fun getPlayerType(): String = playerSettingsStore.getPlayerType()
    fun setPlayerType(type: String) = playerSettingsStore.setPlayerType(type)

    /** 开发者自检：强制杜比视界 profile（没有 p5 样本时用于验证转换/告警分支） */
    fun getDvProfileOverride(): Int? = playerSettingsStore.getDvProfileOverride()
    fun getTimeoutSwitchSource(): Int = playerSettingsStore.getTimeoutSwitchSource()
    fun setTimeoutSwitchSource(value: Int) = playerSettingsStore.setTimeoutSwitchSource(value)
    fun getTimeoutMs(): Long = playerSettingsStore.getTimeoutMs()
    fun getReconnectIndex(): Int = playerSettingsStore.getReconnectIndex()
    fun setReconnectIndex(value: Int) = playerSettingsStore.setReconnectIndex(value)
    fun getReconnectDelayMs(): Long = playerSettingsStore.getReconnectDelayMs()
    fun getProbeTimeoutIndex(): Int = playerSettingsStore.getProbeTimeoutIndex()
    fun setProbeTimeoutIndex(value: Int) = playerSettingsStore.setProbeTimeoutIndex(value)
    fun getProbeTimeoutMs(): Long = playerSettingsStore.getProbeTimeoutMs()
    fun getReadTimeoutIndex(): Int = playerSettingsStore.getReadTimeoutIndex()
    fun setReadTimeoutIndex(value: Int) = playerSettingsStore.setReadTimeoutIndex(value)
    fun getReadTimeoutMs(): Long = playerSettingsStore.getReadTimeoutMs()
    fun getScreenLock(): Boolean = playerSettingsStore.getScreenLock()
    fun setScreenLock(enabled: Boolean) = playerSettingsStore.setScreenLock(enabled)
    fun getLiquidGlass(): Boolean = playerSettingsStore.getLiquidGlass()
    fun setLiquidGlass(enabled: Boolean) = playerSettingsStore.setLiquidGlass(enabled)
    fun getGlassRefraction(): Boolean = playerSettingsStore.getGlassRefraction()
    fun setGlassRefraction(enabled: Boolean) = playerSettingsStore.setGlassRefraction(enabled)
    fun getGlassOpacity(dark: Boolean): Int = playerSettingsStore.getGlassOpacity(dark)
    fun setGlassOpacity(dark: Boolean, value: Int) = playerSettingsStore.setGlassOpacity(dark, value)
    fun getGlassFrost(dark: Boolean): Int = playerSettingsStore.getGlassFrost(dark)
    fun setGlassFrost(dark: Boolean, value: Int) = playerSettingsStore.setGlassFrost(dark, value)
    fun getGlassBorder(dark: Boolean): Int = playerSettingsStore.getGlassBorder(dark)
    fun setGlassBorder(dark: Boolean, value: Int) = playerSettingsStore.setGlassBorder(dark, value)
    fun getGlassBlur(dark: Boolean): Int = playerSettingsStore.getGlassBlur(dark)
    fun setGlassBlur(dark: Boolean, value: Int) = playerSettingsStore.setGlassBlur(dark, value)
    fun getGlassRefractionStrength(dark: Boolean): Int =
        playerSettingsStore.getGlassRefractionStrength(dark)
    fun setGlassRefractionStrength(dark: Boolean, value: Int) =
        playerSettingsStore.setGlassRefractionStrength(dark, value)
    fun getGlassScrim(dark: Boolean): Int = playerSettingsStore.getGlassScrim(dark)
    fun setGlassScrim(dark: Boolean, value: Int) = playerSettingsStore.setGlassScrim(dark, value)
    fun getGlassGloss(dark: Boolean): Int = playerSettingsStore.getGlassGloss(dark)
    fun setGlassGloss(dark: Boolean, value: Int) = playerSettingsStore.setGlassGloss(dark, value)
    fun getGlassDepth(dark: Boolean): Int = playerSettingsStore.getGlassDepth(dark)
    fun setGlassDepth(dark: Boolean, value: Int) = playerSettingsStore.setGlassDepth(dark, value)
    fun getGlassRimWidth(dark: Boolean): Int = playerSettingsStore.getGlassRimWidth(dark)
    fun setGlassRimWidth(dark: Boolean, value: Int) =
        playerSettingsStore.setGlassRimWidth(dark, value)
    fun getGlassTint(dark: Boolean): Int = playerSettingsStore.getGlassTint(dark)
    fun setGlassTint(dark: Boolean, value: Int) = playerSettingsStore.setGlassTint(dark, value)
    fun getGlassSampleTier(dark: Boolean): Int = playerSettingsStore.getGlassSampleTier(dark)
    fun setGlassSampleTier(dark: Boolean, value: Int) =
        playerSettingsStore.setGlassSampleTier(dark, value)
    fun getGlassDispersion(dark: Boolean): Int = playerSettingsStore.getGlassDispersion(dark)
    fun setGlassDispersion(dark: Boolean, value: Int) =
        playerSettingsStore.setGlassDispersion(dark, value)
    fun getGlassTintTone(dark: Boolean): Int = playerSettingsStore.getGlassTintTone(dark)
    fun setGlassTintTone(dark: Boolean, value: Int) =
        playerSettingsStore.setGlassTintTone(dark, value)
    fun getSpeedParams(): String = playerSettingsStore.getSpeedParams()
    fun setSpeedParams(params: String) = playerSettingsStore.setSpeedParams(params)
    fun getSpeedConfig(): SpeedConfig = playerSettingsStore.getSpeedConfig()
    fun isPerChannelPlayerSettings(): Boolean = playerSettingsStore.isPerChannelPlayerSettings()
    fun setPerChannelPlayerSettings(enabled: Boolean) = playerSettingsStore.setPerChannelPlayerSettings(enabled)
    fun getChannelSettings(idx: Int): ChannelPlayerSettings? = playerSettingsStore.getChannelSettings(idx)
    fun setChannelSettings(idx: Int, settings: ChannelPlayerSettings) = playerSettingsStore.setChannelSettings(idx, settings)
    fun removeChannelSettings(idx: Int) = playerSettingsStore.removeChannelSettings(idx)

    // -----------------------------------------------------------------
    // EPG 设置（委托 EpgSettingsStore）
    // -----------------------------------------------------------------

    fun getEpgTimezoneOffset(): Int = epgSettingsStore.getEpgTimezoneOffset()
    fun setEpgTimezoneOffset(value: Int) = epgSettingsStore.setEpgTimezoneOffset(value)
    fun getEpgTimezoneOffsetHours(): Int = epgSettingsStore.getEpgTimezoneOffsetHours()
    fun getEpgCacheSchedule(): Int = epgSettingsStore.getEpgCacheSchedule()
    fun setEpgCacheSchedule(value: Int) = epgSettingsStore.setEpgCacheSchedule(value)
    fun getEpgCacheHour(): Int = epgSettingsStore.getEpgCacheHour()
    fun getEpgRefreshIntervalHours(): Int = epgSettingsStore.getEpgRefreshIntervalHours()

    // -----------------------------------------------------------------
    // 网络设置（委托 NetworkSettingsStore）
    // -----------------------------------------------------------------

    fun getHttpReferer(): String = networkSettingsStore.getHttpReferer()
    fun setHttpReferer(value: String) = networkSettingsStore.setHttpReferer(value)
    fun getHttpProxy(): String = networkSettingsStore.getHttpProxy()
    fun setHttpProxy(value: String) = networkSettingsStore.setHttpProxy(value)
    fun getHttpHeaders(): String = networkSettingsStore.getHttpHeaders()
    fun setHttpHeaders(value: String) = networkSettingsStore.setHttpHeaders(value)

    // -----------------------------------------------------------------
    // 书签（委托 BookmarkStore）
    // -----------------------------------------------------------------

    fun getBookmarks(url: String): List<BookmarkItem> = bookmarkStore.getBookmarks(url)
    fun getAllBookmarks(): List<BookmarkItem> = bookmarkStore.getAllBookmarks()
    fun addBookmark(url: String, position: Long, name: String = ""): List<BookmarkItem> =
        bookmarkStore.addBookmark(url, position, name)
    fun deleteBookmark(url: String, position: Long): Boolean = bookmarkStore.deleteBookmark(url, position)
    fun clearBookmarks(url: String) = bookmarkStore.clearBookmarks(url)
    fun clearAllBookmarks() = bookmarkStore.clearAllBookmarks()

    // -----------------------------------------------------------------
    // 续播（委托 ResumeStore）
    // -----------------------------------------------------------------

    fun getResumeList(): List<ResumeItem> = resumeStore.getResumeList()
    fun getResume(url: String): ResumeItem? = resumeStore.getResume(url)
    fun saveResume(item: ResumeItem): List<ResumeItem> = resumeStore.saveResume(item)
    fun removeResume(url: String): Boolean = resumeStore.removeResume(url)
    fun clearResume() = resumeStore.clearResume()

    // -----------------------------------------------------------------
    // 开机自启动
    // -----------------------------------------------------------------

    fun getBootStart(): Boolean = prefs.getBoolean(KEY_BOOT_START, false)
    fun setBootStart(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_BOOT_START, enabled).apply()
    }

    fun isScreenSaverEnabled(): Boolean =
        prefs.getBoolean(KEY_SCREEN_SAVER_ENABLED, DEFAULT_SCREEN_SAVER_ENABLED)

    fun setScreenSaverEnabled(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_SCREEN_SAVER_ENABLED, enabled).apply()
    }

    fun getScreenSaverTimeoutMinutes(): Int =
        prefs.getInt(KEY_SCREEN_SAVER_TIMEOUT_MIN, DEFAULT_SCREEN_SAVER_TIMEOUT_MIN)
            .coerceIn(1, 60)

    fun setScreenSaverTimeoutMinutes(minutes: Int) {
        prefs.edit().putInt(KEY_SCREEN_SAVER_TIMEOUT_MIN, minutes.coerceIn(1, 60)).apply()
    }

    // -----------------------------------------------------------------
    // 分屏模式
    // -----------------------------------------------------------------

    fun getSplitMode(): Boolean = prefs.getBoolean(KEY_SPLIT_MODE, false)
    fun setSplitMode(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_SPLIT_MODE, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 横屏分屏模式（TV/横屏播放页：左视频+右常驻面板；关闭=全屏）
    // -----------------------------------------------------------------

    fun getLandscapeSplitMode(): Boolean = prefs.getBoolean(KEY_LANDSCAPE_SPLIT_MODE, true)
    fun setLandscapeSplitMode(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_LANDSCAPE_SPLIT_MODE, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 全屏播放页 TV 底栏布局样式（编号与名称见 TvLayout.TV_BOTTOM_BAR_STYLES）
    // -----------------------------------------------------------------

    fun getBottomBarStyle(): Int = prefs.getInt(KEY_BOTTOM_BAR_STYLE, 0)
    fun setBottomBarStyle(value: Int) {
        // 上界由 AppViewModel.setBottomBarStyle 按 TV_BOTTOM_BAR_STYLES.size 收口；
        // 这里若再写死一个较小的上界，样式清单扩到 12 项以后，选 12..17 会被截断成 11，
        // 重启后又变回别的样式（表现为「选了不生效」）
        prefs.edit().putInt(KEY_BOTTOM_BAR_STYLE, value.coerceAtLeast(0)).apply()
    }

    // -----------------------------------------------------------------
    // 二级分组模式（0=传统, 1=列表分组, 2=二级模式1, 3=二级模式2）
    // -----------------------------------------------------------------

    fun getGroupMode(): Int = prefs.getInt(KEY_GROUP_MODE, DEFAULT_GROUP_MODE)
    fun setGroupMode(value: Int) {
        prefs.edit().putInt(KEY_GROUP_MODE, value.coerceIn(0, 3)).apply()
    }

    // -----------------------------------------------------------------
    // 音乐播放页全屏可视化风格（0=极光频谱 1=环形脉冲 2=粒子流体 3=流动极光）
    // -----------------------------------------------------------------

    fun getMusicVisualizerStyle(): Int =
        prefs.getInt(KEY_MUSIC_VISUALIZER_STYLE, DEFAULT_MUSIC_VISUALIZER_STYLE).coerceIn(0, 3)
    fun setMusicVisualizerStyle(value: Int) {
        prefs.edit().putInt(KEY_MUSIC_VISUALIZER_STYLE, value.coerceIn(0, 3)).apply()
    }

    // -----------------------------------------------------------------
    // 音乐播放模式（0=顺序播放 1=随机播放）
    // -----------------------------------------------------------------

    fun getMusicPlayMode(): Int =
        prefs.getInt(KEY_MUSIC_PLAY_MODE, DEFAULT_MUSIC_PLAY_MODE).coerceIn(0, 1)
    fun setMusicPlayMode(value: Int) {
        prefs.edit().putInt(KEY_MUSIC_PLAY_MODE, value.coerceIn(0, 1)).apply()
    }

    // -----------------------------------------------------------------
    // 日志等级
    // -----------------------------------------------------------------

    fun getLogLevel(): String = prefs.getString(KEY_LOG_LEVEL, DEFAULT_LOG_LEVEL) ?: DEFAULT_LOG_LEVEL
    fun setLogLevel(level: String) {
        prefs.edit().putString(KEY_LOG_LEVEL, level).apply()
    }

    // -----------------------------------------------------------------
    // 存储权限说明弹窗（只自动弹一次，之后从关于页手动进入）
    // -----------------------------------------------------------------

    fun isStoragePermissionAsked(): Boolean = prefs.getBoolean(KEY_STORAGE_PERMISSION_ASKED, false)
    fun setStoragePermissionAsked() {
        prefs.edit().putBoolean(KEY_STORAGE_PERMISSION_ASKED, true).apply()
    }

    // -----------------------------------------------------------------
    // 主题模式
    // -----------------------------------------------------------------

    fun getThemeMode(): String = prefs.getString(KEY_THEME_MODE, DEFAULT_THEME_MODE) ?: DEFAULT_THEME_MODE
    fun setThemeMode(mode: String) {
        prefs.edit().putString(KEY_THEME_MODE, mode).apply()
    }

    // -----------------------------------------------------------------
    // 最近打开文件/URL
    // -----------------------------------------------------------------

    fun getRecentFiles(): List<RecentEntry> {
        val json = prefs.getString(KEY_RECENT_FILES, "[]") ?: "[]"
        return parseRecentFiles(json)
    }

    fun addRecentFile(entry: RecentEntry) {
        val cur = getRecentFiles().toMutableList()
        cur.removeAll { it.uri == entry.uri }
        cur.add(0, entry)
        if (cur.size > MAX_RECENT_FILES) {
            cur.subList(MAX_RECENT_FILES, cur.size).clear()
        }
        saveRecentFiles(cur)
    }

    fun removeRecentFile(uri: String) {
        val cur = getRecentFiles().toMutableList()
        cur.removeAll { it.uri == uri }
        saveRecentFiles(cur)
    }

    fun clearRecentFiles() {
        prefs.edit().putString(KEY_RECENT_FILES, "[]").apply()
    }

    private fun saveRecentFiles(list: List<RecentEntry>) {
        val arr = JSONArray()
        list.forEach { item ->
            arr.put(JSONObject().apply {
                put("uri", item.uri)
                put("name", item.name)
                put("type", item.type)
                put("ts", item.timestamp)
            })
        }
        prefs.edit().putString(KEY_RECENT_FILES, arr.toString()).apply()
    }

    private fun parseRecentFiles(json: String): List<RecentEntry> {
        if (json.isEmpty()) return emptyList()
        return try {
            val arr = JSONArray(json)
            (0 until arr.length()).mapNotNull { idx ->
                val obj = arr.optJSONObject(idx) ?: return@mapNotNull null
                RecentEntry(
                    uri = obj.optString("uri"),
                    name = obj.optString("name"),
                    type = obj.optString("type"),
                    timestamp = obj.optLong("ts", 0),
                )
            }
        } catch (e: Exception) {
            TraceLog.warnThrottled(
                "settings", "parse:recent_files",
                "最近打开列表解析失败，按空列表处理: ${e.javaClass.simpleName}: ${e.message?.take(200)}"
            )
            emptyList()
        }
    }

    // -----------------------------------------------------------------
    // 局域网管理设置
    // -----------------------------------------------------------------

    fun getAdminAutoStop(): Boolean = prefs.getBoolean(KEY_ADMIN_AUTO_STOP, DEFAULT_ADMIN_AUTO_STOP)
    fun setAdminAutoStop(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_ADMIN_AUTO_STOP, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 节目提醒
    // -----------------------------------------------------------------

    fun getReminders(): List<ReminderItem> {
        val json = prefs.getString(KEY_REMINDERS, "[]") ?: "[]"
        return parseReminders(json)
    }

    fun hasReminder(id: String): Boolean = getReminders().any { it.id == id }

    fun addReminder(item: ReminderItem): Boolean {
        val cur = getReminders().toMutableList()
        if (cur.any { it.id == item.id }) return false
        cur.add(item)
        saveReminders(cur)
        return true
    }

    fun removeReminder(id: String): Boolean {
        val cur = getReminders().toMutableList()
        val removed = cur.removeAll { it.id == id }
        if (removed) saveReminders(cur)
        return removed
    }

    fun clearReminders() {
        prefs.edit().putString(KEY_REMINDERS, "[]").apply()
    }

    fun setReminders(list: List<ReminderItem>) {
        saveReminders(list)
    }

    private fun saveReminders(list: List<ReminderItem>) {
        val arr = JSONArray()
        list.forEach { item ->
            arr.put(JSONObject().apply {
                put("id", item.id)
                put("channel_idx", item.channelIdx)
                put("channel_name", item.channelName)
                put("tvg_id", item.tvgId)
                put("program_title", item.programTitle)
                put("start_ts", item.startTs)
                put("stop_ts", item.stopTs)
                put("created_at", item.createdAt)
            })
        }
        prefs.edit().putString(KEY_REMINDERS, arr.toString()).apply()
    }

    private fun parseReminders(json: String): List<ReminderItem> {
        if (json.isEmpty()) return emptyList()
        return try {
            val arr = JSONArray(json)
            (0 until arr.length()).mapNotNull { idx ->
                val obj = arr.optJSONObject(idx) ?: return@mapNotNull null
                ReminderItem(
                    id = obj.optString("id"),
                    channelIdx = obj.optInt("channel_idx", -1),
                    channelName = obj.optString("channel_name"),
                    tvgId = obj.optString("tvg_id"),
                    programTitle = obj.optString("program_title"),
                    startTs = obj.optLong("start_ts", 0),
                    stopTs = obj.optLong("stop_ts", 0),
                    createdAt = obj.optLong("created_at", 0),
                )
            }
        } catch (e: Exception) {
            emptyList()
        }
    }

    // -----------------------------------------------------------------
    // 竖屏全屏模式
    // -----------------------------------------------------------------

    fun isPortraitFullscreen(): Boolean = prefs.getBoolean(KEY_PORTRAIT_FULLSCREEN, DEFAULT_PORTRAIT_FULLSCREEN)
    fun setPortraitFullscreen(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_PORTRAIT_FULLSCREEN, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 侧边栏风格显示设置开关项
    // -----------------------------------------------------------------

    fun isOsdShowTime(): Boolean = prefs.getBoolean(KEY_OSD_SHOW_TIME, true)
    fun setOsdShowTime(enabled: Boolean) { prefs.edit().putBoolean(KEY_OSD_SHOW_TIME, enabled).apply() }

    fun isOsdShowNetSpeed(): Boolean = prefs.getBoolean(KEY_OSD_SHOW_NETSPEED, true)
    fun setOsdShowNetSpeed(enabled: Boolean) { prefs.edit().putBoolean(KEY_OSD_SHOW_NETSPEED, enabled).apply() }

    fun isOsdHideChannelNum(): Boolean = prefs.getBoolean(KEY_OSD_HIDE_CHANNEL_NUM, false)
    fun setOsdHideChannelNum(enabled: Boolean) { prefs.edit().putBoolean(KEY_OSD_HIDE_CHANNEL_NUM, enabled).apply() }

    fun isOsdDisableEpg(): Boolean = prefs.getBoolean(KEY_OSD_DISABLE_EPG, false)
    fun setOsdDisableEpg(enabled: Boolean) { prefs.edit().putBoolean(KEY_OSD_DISABLE_EPG, enabled).apply() }

    fun isOsdDisableFavorite(): Boolean = prefs.getBoolean(KEY_OSD_DISABLE_FAVORITE, false)
    fun setOsdDisableFavorite(enabled: Boolean) { prefs.edit().putBoolean(KEY_OSD_DISABLE_FAVORITE, enabled).apply() }

    fun isOsdShowListIcon(): Boolean = prefs.getBoolean(KEY_OSD_SHOW_LIST_ICON, true)
    fun setOsdShowListIcon(enabled: Boolean) { prefs.edit().putBoolean(KEY_OSD_SHOW_LIST_ICON, enabled).apply() }

    fun isOsdShowBottomIcon(): Boolean = prefs.getBoolean(KEY_OSD_SHOW_BOTTOM_ICON, true)
    fun setOsdShowBottomIcon(enabled: Boolean) { prefs.edit().putBoolean(KEY_OSD_SHOW_BOTTOM_ICON, enabled).apply() }

    // -----------------------------------------------------------------
    // 频道显示（首页频道卡片的信息开关，默认全开与旧版展示一致）
    // -----------------------------------------------------------------

    fun isChannelShowLatency(): Boolean = prefs.getBoolean(KEY_CHANNEL_SHOW_LATENCY, true)
    fun setChannelShowLatency(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_CHANNEL_SHOW_LATENCY, enabled).apply()
    }

    fun isChannelShowResolution(): Boolean = prefs.getBoolean(KEY_CHANNEL_SHOW_RESOLUTION, true)
    fun setChannelShowResolution(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_CHANNEL_SHOW_RESOLUTION, enabled).apply()
    }

    fun isChannelShowGroupBadge(): Boolean = prefs.getBoolean(KEY_CHANNEL_SHOW_GROUP, true)
    fun setChannelShowGroupBadge(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_CHANNEL_SHOW_GROUP, enabled).apply()
    }

    fun isChannelShowThumbnail(): Boolean = prefs.getBoolean(KEY_CHANNEL_SHOW_THUMBNAIL, true)
    fun setChannelShowThumbnail(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_CHANNEL_SHOW_THUMBNAIL, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 订阅源刷新策略（配置页订阅源表单）
    // 自动刷新默认关闭：与此前「只由用户手动重载」的行为保持一致
    // -----------------------------------------------------------------

    fun isSourceAutoRefresh(): Boolean = prefs.getBoolean(KEY_SOURCE_AUTO_REFRESH, false)
    fun setSourceAutoRefresh(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_SOURCE_AUTO_REFRESH, enabled).apply()
    }

    /** 刷新间隔（分钟）：与 PC 端 update_interval 同语义，不足一天也折算成分钟 */
    fun getSourceRefreshIntervalMinutes(): Int =
        prefs.getInt(KEY_SOURCE_REFRESH_INTERVAL_MINUTES, DEFAULT_SOURCE_REFRESH_INTERVAL_MINUTES)

    fun setSourceRefreshIntervalMinutes(minutes: Int) {
        prefs.edit()
            .putInt(KEY_SOURCE_REFRESH_INTERVAL_MINUTES, minutes.coerceIn(1, 30 * 24 * 60))
            .apply()
    }

    // -----------------------------------------------------------------
    // 首页频道视图模式（channels=频道列表 epg=电视节目单 music=音乐播放）
    // -----------------------------------------------------------------

    fun getHomeChannelViewMode(): String =
        prefs.getString(KEY_HOME_CHANNEL_VIEW_MODE, KEY_HOME_CHANNEL_VIEW_CHANNELS) ?: KEY_HOME_CHANNEL_VIEW_CHANNELS

    fun setHomeChannelViewMode(value: String) {
        prefs.edit().putString(KEY_HOME_CHANNEL_VIEW_MODE, value).apply()
    }

    // -----------------------------------------------------------------
    // 界面模式（自动 / 手机 / 平板 / TV）
    // -----------------------------------------------------------------

    /** 手动界面模式：auto / phone / tablet / tv */
    fun getUiModePreference(): String =
        prefs.getString(KEY_UI_MODE_OVERRIDE, DEFAULT_UI_MODE_OVERRIDE) ?: DEFAULT_UI_MODE_OVERRIDE

    fun setUiModePreference(value: String) {
        prefs.edit().putString(KEY_UI_MODE_OVERRIDE, value).apply()
    }

    // -----------------------------------------------------------------
    // 强制 TV 模式（调试/模拟器用）
    // -----------------------------------------------------------------

    fun isForceTvMode(): Boolean = prefs.getBoolean("force_tv_mode", false)
    fun setForceTvMode(enabled: Boolean) { prefs.edit().putBoolean("force_tv_mode", enabled).apply() }

    companion object {
        /** SharedPreferences 文件名。internal 供启动早期（UserPrefs.init 之前）直接读取 */
        internal const val PREFS_NAME = "iptv_user_prefs"

        private const val KEY_LAST_CHANNEL_URL = "last_channel_url"
        private const val KEY_AUTO_RESUME = "auto_resume_on_start"
        // 启动自动续播默认打开：新装用户与配置里没有该键的升级用户都按开启处理。
        // 只有用户自己在设置里关过（键已写为 false）才按关闭走，读取时不会被默认值覆盖。
        private const val DEFAULT_AUTO_RESUME = true

        private const val KEY_BOOT_START = "boot_start"
        private const val KEY_SPLIT_MODE = "split_mode"
        private const val KEY_LANDSCAPE_SPLIT_MODE = "landscape_split_mode"
        private const val KEY_BOTTOM_BAR_STYLE = "bottom_bar_style"
        private const val KEY_GROUP_MODE = "group_mode"
        private const val KEY_MUSIC_VISUALIZER_STYLE = "music_visualizer_style"
        private const val DEFAULT_MUSIC_VISUALIZER_STYLE = 3
        private const val KEY_MUSIC_PLAY_MODE = "music_play_mode"
        private const val DEFAULT_MUSIC_PLAY_MODE = 0
        private const val DEFAULT_GROUP_MODE = 3

        private const val KEY_LOG_LEVEL = "log_level"
        private const val DEFAULT_LOG_LEVEL = "info"

        private const val KEY_STORAGE_PERMISSION_ASKED = "storage_permission_asked"

        private const val KEY_THEME_MODE = "theme_mode"
        private const val DEFAULT_THEME_MODE = "dark"

        // 屏保（默认开启：仅在「无操作 + 无面板 + 未播放」时出现，不会遮挡正在播放的视频；
        // 长时间停留首页/暂停时可省电并降低 OLED 烧屏风险）
        private const val KEY_SCREEN_SAVER_ENABLED = "screensaver_enabled"
        private const val KEY_SCREEN_SAVER_TIMEOUT_MIN = "screensaver_timeout_min"
        private const val DEFAULT_SCREEN_SAVER_ENABLED = true
        private const val DEFAULT_SCREEN_SAVER_TIMEOUT_MIN = 5

        private const val KEY_RECENT_FILES = "recent_files"
        private const val MAX_RECENT_FILES = 20

        private const val KEY_ADMIN_AUTO_STOP = "admin_auto_stop"
        private const val DEFAULT_ADMIN_AUTO_STOP = true

        /** 收藏已从 SharedPreferences 迁移到 Python 真源（M0 数据层收敛） */
        private const val KEY_FAVORITES_MIGRATED = "favorites_migrated_to_python"

        private const val KEY_REMINDERS = "epg_reminders"

        private const val KEY_PORTRAIT_FULLSCREEN = "portrait_fullscreen"
        private const val DEFAULT_PORTRAIT_FULLSCREEN = false

        private const val KEY_CHANNEL_SHOW_LATENCY = "channel_show_latency"
        private const val KEY_CHANNEL_SHOW_RESOLUTION = "channel_show_resolution"
        private const val KEY_CHANNEL_SHOW_GROUP = "channel_show_group"
        private const val KEY_CHANNEL_SHOW_THUMBNAIL = "channel_show_thumbnail"

        /** 订阅源自动刷新开关与间隔（分钟），与 PC 端 update_interval 同语义 */
        private const val KEY_SOURCE_AUTO_REFRESH = "source_auto_refresh"
        private const val KEY_SOURCE_REFRESH_INTERVAL_MINUTES = "source_update_interval_minutes"
        private const val DEFAULT_SOURCE_REFRESH_INTERVAL_MINUTES = 60

        private const val KEY_HOME_CHANNEL_VIEW_MODE = "home_channel_view_mode"
        private const val KEY_HOME_CHANNEL_VIEW_CHANNELS = "channels"

        private const val KEY_UI_MODE_OVERRIDE = "ui_mode_override"
        private const val DEFAULT_UI_MODE_OVERRIDE = "auto"

        // SharedPreferences key 值保留 "ku9_*" 以兼容用户已有设置
        private const val KEY_OSD_SHOW_TIME = "ku9_show_time"
        private const val KEY_OSD_SHOW_NETSPEED = "ku9_show_netspeed"
        private const val KEY_OSD_HIDE_CHANNEL_NUM = "ku9_hide_channel_num"
        private const val KEY_OSD_DISABLE_EPG = "ku9_disable_epg"
        private const val KEY_OSD_DISABLE_FAVORITE = "ku9_disable_favorite"
        private const val KEY_OSD_SHOW_LIST_ICON = "ku9_show_list_icon"
        private const val KEY_OSD_SHOW_BOTTOM_ICON = "ku9_show_bottom_icon"

        @Volatile
        private var INSTANCE: UserPrefs? = null

        fun getInstance(): UserPrefs =
            INSTANCE ?: synchronized(this) {
                INSTANCE ?: UserPrefs().also { INSTANCE = it }
            }

        fun init(context: Context) = getInstance().init(context)
    }
}
