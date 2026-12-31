package com.iptv.scanner.editor.pro.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * IPTV 数据模型。对应 android_bridge.py 中各入口函数返回的 JSON 结构。
 *
 * 设计要点：
 * - 所有类用 @Serializable，支持 kotlinx-serialization JSON 反序列化
 * - 字段命名与 Python 端保持一致（snake_case 转 camelCase 用 @SerialName 映射）
 * - 可空字段用 String?（Python 端可能返回 None）
 * - 默认值确保反序列化不失败
 */

// -----------------------------------------------------------------
// 状态与频道
// -----------------------------------------------------------------

@Serializable
data class IptvStatus(
    @SerialName("inited") val inited: Boolean = false,
    @SerialName("channels_total") val channelsTotal: Int = 0,
    @SerialName("source_loading") val sourceLoading: Boolean = false,
    @SerialName("source_message") val sourceMessage: String = "",
    /** 非空表示订阅源刷新失败但已使用缓存频道（如网络异常），UI 应提示用户数据未丢失 */
    @SerialName("source_warning") val sourceWarning: String = "",
    /** Python 侧 EPG 数据版本（最后加载/下载完成时间）。变化表示后台换了一份 EPG，Kotlin 需要重建缓存。 */
    @SerialName("epg_updated_at") val epgUpdatedAt: String = "",
    /** 距离上次 EPG 数据加载完成的秒数，-1 表示未知。 */
    @SerialName("epg_age_seconds") val epgAgeSeconds: Long = -1,
    /** Python 侧当前是否有 EPG 数据。 */
    @SerialName("epg_has_data") val epgHasData: Boolean = false,
    /**
     * Python 侧 EPG 是否仍在下载/解析。
     * 用来区分「节目单还在加载」与「这个频道本来就没有节目单」，避免两种情况都显示成空白。
     */
    @SerialName("epg_loading") val epgLoading: Boolean = false,
)

/** GitHub 加速代理配置（与 Python 端 config.ini [Network] 段共用同一份数据） */
@Serializable
data class GithubProxySettings(
    @SerialName("enabled") val enabled: Boolean = true,
    @SerialName("proxy") val proxy: String = "gh-proxy.com",
    @SerialName("proxies") val proxies: List<String> = emptyList(),
)

/** 台标来源选项（local / m3u / epg / rule） */
@Serializable
data class LogoSourceOption(
    val key: String = "",
    val label: String = "",
)

/** 台标来源设置：order 顺序即逐级兜底顺序 */
@Serializable
data class LogoSettings(
    val order: List<String> = emptyList(),
    @SerialName("rule_template") val ruleTemplate: String = "",
    val sources: List<LogoSourceOption> = emptyList(),
)

/** 图片加载失败后，Python 端重新解析出的频道台标 */
@Serializable
data class LogoUpdate(
    val index: Int = 0,
    val logo: String = "",
)

@Serializable
data class LogoFailureResponse(
    val updates: List<LogoUpdate> = emptyList(),
)

/**
 * 当前实际使用的存储路径（Python 端 get_storage_info 返回）。
 * shared=true 表示数据落在 /sdcard/GuangYu（文件管理器可见）。
 */
@Serializable
data class StorageInfo(
    @SerialName("platform") val platform: String = "",
    @SerialName("root") val root: String = "",
    @SerialName("config_dir") val configDir: String = "",
    @SerialName("log_dir") val logDir: String = "",
    @SerialName("cache_dir") val cacheDir: String = "",
    @SerialName("data_dir") val dataDir: String = "",
    @SerialName("export_dir") val exportDir: String = "",
    @SerialName("shared") val shared: Boolean = false,
    @SerialName("public_root") val publicRoot: String = "",
    @SerialName("private_root") val privateRoot: String = "",
    @SerialName("uninstall_note") val uninstallNote: String = "",
    @SerialName("degraded") val degraded: List<String> = emptyList(),
)

@Serializable
data class IptvChannel(
    @SerialName("id") val id: Int = 0,
    @SerialName("name") val name: String = "",
    @SerialName("url") val url: String = "",
    /**
     * 同一标题下的全部线路（url 恒为 urls[0]）。
     * 旧缓存/旧配置没有该字段时为空列表，按单线路处理。
     */
    @SerialName("urls") val urls: List<String> = emptyList(),
    @SerialName("group") val group: String = "",
    @SerialName("logo") val logo: String = "",
    @SerialName("tvg_id") val tvgId: String = "",
    @SerialName("tvg_name") val tvgName: String = "",
    @SerialName("tvg_chno") val tvgChno: String = "",
    @SerialName("tvg_shift") val tvgShift: String = "",
    @SerialName("catchup") val catchup: String = "",
    @SerialName("catchup_days") val catchupDays: String = "",
    @SerialName("catchup_source") val catchupSource: String = "",
    @SerialName("catchup_correction") val catchupCorrection: String = "",
    /**
     * m3u 的 fcc 扩展字段，仅用于保留反序列化契约。
     * FCC 运行时判定只看播放 URL 中的 `fcc=` 参数（见 FccHelper.resolve），不读取本字段。
     */
    @SerialName("fcc") val fcc: String = "",
    @SerialName("resolution") val resolution: String = "",
    /** valid: True=有效, False=无效, null=未检测（老缓存只有该字段） */
    @SerialName("valid") val valid: Boolean? = null,
    /** 三档有效性：valid / suspected / invalid；为空时回退到 valid 的布尔含义 */
    @SerialName("validity") val validity: String? = null,
    @SerialName("status") val status: String = "待检测",
    /** 频道来源：空=手动添加/本地频道，非空=订阅源 URL */
    @SerialName("source") val source: String = "",
    /** 本地频道所属本地列表条目 id；订阅频道与历史遗留频道可能为空 */
    @SerialName("local_source") val localSource: String = "",
)

@Serializable
data class IptvChannelsPage(
    @SerialName("total") val total: Int = 0,
    @SerialName("page") val page: Int = 1,
    @SerialName("size") val size: Int = 100,
    @SerialName("channels") val channels: List<IptvChannel> = emptyList(),
)

@Serializable
data class IptvGroup(
    @SerialName("name") val name: String = "",
    @SerialName("count") val count: Int = 0,
)

// -----------------------------------------------------------------
// 订阅源
// -----------------------------------------------------------------

@Serializable
data class IptvSource(
    @SerialName("source_id") val sourceId: String = "",
    @SerialName("url") val url: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("enabled") val enabled: Boolean = true,
    @SerialName("last_update") val lastUpdate: String? = null,
)

@Serializable
data class IptvEpgSource(
    @SerialName("url") val url: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("last_update") val lastUpdate: String? = null,
)

/**
 * 本地列表条目（与订阅源同构的一条：名称、频道数、启停）。
 * localSourceId 是稳定的身份标识，频道通过 local_source 字段指向它。
 */
@Serializable
data class IptvLocalSource(
    @SerialName("local_source_id") val localSourceId: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("enabled") val enabled: Boolean = true,
    @SerialName("kind") val kind: String = "",
    @SerialName("channel_count") val channelCount: Int = 0,
)

@Serializable
data class IptvSourceStatus(
    @SerialName("loading") val loading: Boolean = false,
    @SerialName("message") val message: String = "",
    // Python 端 context.get_source_load_status() 返回字段名为 'channels'（不是 channels_total）
    @SerialName("channels") val channelsTotal: Int = 0,
)

// -----------------------------------------------------------------
// 收藏（Python 侧为唯一真源）
// -----------------------------------------------------------------

@Serializable
data class IptvFavorite(
    @SerialName("url") val url: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("logo") val logo: String = "",
    @SerialName("group") val group: String = "",
    @SerialName("tvg_id") val tvgId: String = "",
)

@Serializable
data class IptvFavorites(
    @SerialName("favorites") val favorites: List<IptvFavorite> = emptyList(),
    @SerialName("urls") val urls: List<String> = emptyList(),
)

// -----------------------------------------------------------------
// EPG
// -----------------------------------------------------------------

@Serializable
data class IptvEpgProgram(
    @SerialName("title") val title: String = "",
    @SerialName("desc") val desc: String = "",
    @SerialName("start") val start: String = "",
    /** XMLTV 标准用 stop，部分接口用 end，两者都接受 */
    @SerialName("stop") val stop: String = "",
    @SerialName("end") val end: String = "",
    @SerialName("start_ts") val startTs: Long = 0,
    @SerialName("stop_ts") val stopTs: Long = 0,
) {
    /** 统一的结束时间戳：优先 stop_ts，其次尝试解析 stop/end 字符串 */
    val endTimestamp: Long
        get() = if (stopTs > 0) stopTs else 0L
}

@Serializable
data class IptvEpgList(
    @SerialName("programmes") val programmes: List<IptvEpgProgram> = emptyList(),
    @SerialName("matched") val matched: Boolean = false,
    /** 是否匹配到 EPG 频道（与"是否有节目"无关，便于信息弹窗展示匹配来源） */
    @SerialName("epg_matched") val epgMatched: Boolean = false,
    @SerialName("epg_id") val epgId: String = "",
    @SerialName("epg_name") val epgName: String = "",
    @SerialName("match_tier") val matchTier: String = "",
    @SerialName("epg_source_name") val epgSourceName: String = "",
    @SerialName("epg_source_url") val epgSourceUrl: String = "",
)

/** 频道 → EPG 的匹配来源（播放页信息弹窗展示用） */
data class EpgMatchMeta(
    val matched: Boolean = false,
    val epgId: String = "",
    val epgName: String = "",
    /** 命中层级：tvg-id 精确 / 归一化精确 / 别名表 / 核心词精确 / 未匹配 */
    val tier: String = "",
    val sourceName: String = "",
    val sourceUrl: String = "",
) {
    companion object {
        fun from(epg: IptvEpgList): EpgMatchMeta = EpgMatchMeta(
            matched = epg.epgMatched,
            epgId = epg.epgId,
            epgName = epg.epgName,
            tier = epg.matchTier,
            sourceName = epg.epgSourceName,
            sourceUrl = epg.epgSourceUrl,
        )
    }
}

@Serializable
data class IptvEpgStatus(
    @SerialName("has_epg_data") val hasEpgData: Boolean = false,
    @SerialName("channel_count") val channelCount: Int = 0,
    @SerialName("program_count") val programCount: Int = 0,
)

// -----------------------------------------------------------------
// 扫描
// -----------------------------------------------------------------

@Serializable
data class ScanStatus(
    @SerialName("running") val running: Boolean = false,
    @SerialName("total") val total: Int = 0,
    @SerialName("valid") val valid: Int = 0,
    /** 疑似：能连上但没解析出流，或只做了弱检查 */
    @SerialName("suspected") val suspected: Int = 0,
    @SerialName("invalid") val invalid: Int = 0,
    @SerialName("scanned") val scanned: Int = 0,
    @SerialName("message") val message: String = "",
    /** 'subscription' 或 'range' 或 null */
    @SerialName("mode") val mode: String? = null,
)

@Serializable
data class ScanResult(
    @SerialName("url") val url: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("valid") val valid: Boolean = false,
    /** 三档有效性：valid / suspected / invalid */
    @SerialName("validity") val validity: String = "",
    @SerialName("status") val status: String = "",
    @SerialName("latency") val latency: Int = 0,
    @SerialName("group") val group: String = "",
) {
    val isConfirmed: Boolean
        get() = validity == "valid" || (validity.isEmpty() && valid)

    val isSuspected: Boolean
        get() = validity == "suspected"

    val isUsable: Boolean
        get() = isConfirmed || isSuspected
}

// -----------------------------------------------------------------
// 节目提醒（与 PC 端 services/epg_reminder_service.py 对齐）
// -----------------------------------------------------------------

@Serializable
data class ReminderItem(
    /** 唯一 ID：channelIdx_programTitle_startTs，用于去重和删除 */
    @SerialName("id") val id: String = "",
    /** 频道在 channels 列表中的下标（切台用） */
    @SerialName("channel_idx") val channelIdx: Int = -1,
    @SerialName("channel_name") val channelName: String = "",
    @SerialName("tvg_id") val tvgId: String = "",
    @SerialName("program_title") val programTitle: String = "",
    /** 节目开始时间戳（毫秒） */
    @SerialName("start_ts") val startTs: Long = 0,
    /** 节目结束时间戳（毫秒） */
    @SerialName("stop_ts") val stopTs: Long = 0,
    /** 提醒创建时间戳（毫秒） */
    @SerialName("created_at") val createdAt: Long = 0,
)

// -----------------------------------------------------------------
// 续播位置（与 PC 端 controllers/resume_playback_controller.py 对齐）
//
// 以 URL 为唯一 key（PC 端用 url 作 dict key，Web 端用 uuid 但同时存 url）。
// Android 端采用 url 作 id 简化去重逻辑。
// -----------------------------------------------------------------

@Serializable
data class ResumeItem(
    /** 唯一 ID：使用 url（同一 URL 重复播放只保留最新位置） */
    @SerialName("id") val id: String = "",
    @SerialName("url") val url: String = "",
    /** 显示名：本地视频取文件名，频道取频道名 */
    @SerialName("name") val name: String = "",
    /** 频道下标（-1 表示本地视频，不在频道列表中） */
    @SerialName("channel_idx") val channelIdx: Int = -1,
    /** 播放位置（秒） */
    @SerialName("position") val position: Long = 0,
    /** 总时长（秒），直播流为 0 或不保存 */
    @SerialName("duration") val duration: Long = 0,
    /** 更新时间戳（毫秒） */
    @SerialName("updated_at") val updatedAt: Long = 0,
)

// -----------------------------------------------------------------
// 书签（与 PC 端 controllers/bookmark_controller.py 对齐）
//
// 以 URL 为分组 key（与 PC 端 bookmarks.json 结构一致）。
// 同 URL 同位置（0.5s 容差）的书签会被覆盖。
// -----------------------------------------------------------------

@Serializable
data class BookmarkItem(
    /** 唯一 ID：url_position（用于 Compose LazyColumn key） */
    @SerialName("id") val id: String = "",
    @SerialName("url") val url: String = "",
    /** 书签名（用户输入或自动生成） */
    @SerialName("name") val name: String = "",
    /** 书签位置（秒） */
    @SerialName("position") val position: Long = 0,
    /** 创建时间戳（毫秒） */
    @SerialName("created_at") val createdAt: Long = 0,
)

// -----------------------------------------------------------------
// 频道级播放器设置（per-channel override）
//
// 开启"频道记忆"后，每个频道可独立记忆播放器内核 / vo / hwdec / HDR 模式。
// 切换频道时自动应用该频道的设置（如有），实现不同频道用不同最佳配置。
// null 字段表示使用全局默认值。
// -----------------------------------------------------------------

@Serializable
data class ChannelPlayerSettings(
/** 播放器内核名称（仅 MPV），null=全局默认 */
val playerType: String? = null,
    /** 视频输出（gpu / mediacodec_embed），null=全局默认 */
    val vo: String? = null,
    /** 硬件解码模式（auto-copy / auto / no / mediacodec），null=全局默认 */
    val hwdec: String? = null,
    /** HDR 输出模式（disable / auto / tonemap / passthrough），null=全局默认 */
    val hdrMode: String? = null,
    /** HLG 自动推断档位（off / strict / compat / inherit），null=跟随全局 */
    val hlgInferMode: String? = null
)

// -----------------------------------------------------------------
// 频道映射
// -----------------------------------------------------------------

@Serializable
data class MappingEntry(
    @SerialName("unique_key") val uniqueKey: String = "",
    @SerialName("standard_name") val standardName: String = "",
    @SerialName("raw_name") val rawName: String = "",
    @SerialName("raw_names") val rawNames: List<String> = emptyList(),
    @SerialName("logo_url") val logoUrl: String? = null,
    @SerialName("group_name") val groupName: String? = null,
    @SerialName("tvg_id") val tvgId: String? = null,
    @SerialName("tvg_chno") val tvgChno: String? = null,
    @SerialName("tvg_shift") val tvgShift: String? = null,
    @SerialName("catchup") val catchup: String? = null,
    @SerialName("catchup_days") val catchupDays: String? = null,
    @SerialName("catchup_source") val catchupSource: String? = null,
    @SerialName("resolution") val resolution: String? = null,
)

// -----------------------------------------------------------------
// 字幕
// -----------------------------------------------------------------

@Serializable
data class SubtitleItem(
    @SerialName("source") val source: String = "",
    @SerialName("id") val id: String = "",
    @SerialName("file_name") val fileName: String = "",
    @SerialName("language") val language: String = "",
    @SerialName("language_id") val languageId: String = "",
    @SerialName("download_link") val downloadLink: String = "",
    @SerialName("zip_link") val zipLink: String = "",
    @SerialName("movie_name") val movieName: String = "",
    @SerialName("score") val score: Double = 0.0,
    @SerialName("rating") val rating: Double = 0.0,
    @SerialName("format") val format: String = "srt",
    @SerialName("encoding") val encoding: String = "UTF-8",
    @SerialName("title") val title: String = "",
    @SerialName("detail_url") val detailUrl: String = "",
    @SerialName("auto_download") val autoDownload: Boolean = false,
    @SerialName("bad") val bad: Boolean = false,
)

@Serializable
data class SubtitleSearchResponse(
    @SerialName("subtitles") val subtitles: List<SubtitleItem> = emptyList(),
    @SerialName("last_error") val lastError: String = "",
)

// -----------------------------------------------------------------
// 倍速双步进控制配置（与侧边栏 Speed_value 对齐）
// -----------------------------------------------------------------

/**
 * 倍速参数配置。
 *
 * @param min 最小倍速（如 0.5）
 * @param max 最大倍速（如 3.0）
 * @param slowStep 慢放步进（如 0.25，速度 < 1.0 时使用）
 * @param fastStep 快放步进（如 0.5，速度 >= 1.0 且 < threshold 时使用）
 * @param fastStep2 二级快放步进（如 1.0，速度 >= threshold 时使用）
 * @param fastStep2Threshold 二级快放触发阈值（如 2.0）
 */
@Serializable
data class SpeedConfig(
    val min: Double = 0.5,
    val max: Double = 3.0,
    val slowStep: Double = 0.25,
    val fastStep: Double = 0.5,
    val fastStep2: Double = 1.0,
    val fastStep2Threshold: Double = 2.0
) {
    /**
     * 根据当前速度计算加速后的新速度。
     * - 速度 < 1.0：用 slowStep（从慢放区域逐步加速到 1.0）
     * - 1.0 <= 速度 < threshold：用 fastStep
     * - 速度 >= threshold：用 fastStep2（大步进快速到达 max）
     */
    fun speedUp(current: Double): Double {
        val step = when {
            current < 1.0 -> slowStep
            current < fastStep2Threshold -> fastStep
            else -> fastStep2
        }
        return (current + step).coerceIn(min, max)
    }

    /**
     * 根据当前速度计算减速后的新速度。
     * - 速度 > threshold：用 fastStep2（从高速区域大步减速）
     * - 1.0 < 速度 <= threshold：用 fastStep
     * - 速度 <= 1.0：用 slowStep（逐步减速到 min）
     */
    fun speedDown(current: Double): Double {
        val step = when {
            current > fastStep2Threshold -> fastStep2
            current > 1.0 -> fastStep
            else -> slowStep
        }
        return (current - step).coerceIn(min, max)
    }

    /** 格式化为侧边栏配置字符串 */
    fun toConfigString(): String = "$min,$max,$slowStep,$fastStep,$fastStep2,$fastStep2Threshold"
}

// -----------------------------------------------------------------
// 通用响应
// -----------------------------------------------------------------

@Serializable
data class OkResponse(
    @SerialName("ok") val ok: Boolean = false,
)

@Serializable
data class CountResponse(
    @SerialName("ok") val ok: Boolean = false,
    @SerialName("count") val count: Int = 0,
)

@Serializable
data class ImportedResponse(
    @SerialName("imported") val imported: Int = 0,
    @SerialName("epg_url") val epgUrl: String = "",
)

@Serializable
data class ClearedResponse(
    @SerialName("cleared") val cleared: Int = 0,
    @SerialName("files_deleted") val filesDeleted: Int = 0,
    @SerialName("files_skipped") val filesSkipped: Int = 0,
)

@Serializable
data class DeletedResponse(
    @SerialName("deleted") val deleted: Int = 0,
    @SerialName("files_deleted") val filesDeleted: Int = 0,
    @SerialName("files_skipped") val filesSkipped: Int = 0,
)

@Serializable
data class IdxResponse(
    @SerialName("idx") val idx: Int = 0,
)

@Serializable
data class StartedResponse(
    @SerialName("started") val started: Boolean = false,
)

@Serializable
data class PlaybackSettingsResponse(
    @SerialName("settings") val settings: Map<String, String> = emptyMap(),
)

@Serializable
data class PathResponse(
    @SerialName("path") val path: String = "",
)

@Serializable
data class ClearCacheResponse(
    @SerialName("ok") val ok: Boolean = false,
    @SerialName("deleted_count") val deletedCount: Int = 0,
)

@Serializable
data class ThumbnailPathsResponse(
    @SerialName("ok") val ok: Boolean = false,
    @SerialName("paths") val paths: Map<String, String> = emptyMap(),
)

@Serializable
data class GenerateThumbnailBgResponse(
    @SerialName("ok") val ok: Boolean = false,
    @SerialName("path") val path: String = "",
    @SerialName("cached") val cached: Boolean = false,
)

@Serializable
data class M3uTextResponse(
    @SerialName("text") val text: String = "",
    @SerialName("count") val count: Int = 0,
)

// -----------------------------------------------------------------
// 局域网管理服务器
// -----------------------------------------------------------------

@Serializable
data class AdminServerInfo(
    @SerialName("url") val url: String = "",
    @SerialName("port") val port: Int = 0,
    @SerialName("running") val running: Boolean = false,
    @SerialName("already_running") val alreadyRunning: Boolean = false,
    @SerialName("error") val error: String = "",
    @SerialName("token") val token: String = "",
)

/** 设置访问令牌响应 */
@Serializable
data class TokenResponse(
    @SerialName("ok") val ok: Boolean = false,
    @SerialName("token") val token: String = "",
)

/** 虚拟遥控器命令轮询响应 */
@Serializable
data class RemoteCommandResponse(
    @SerialName("cmd") val cmd: String? = null,
)

// -----------------------------------------------------------------
// 最近打开（与 PC 端 recent_menu 对齐）
// -----------------------------------------------------------------

/**
 * 最近打开的文件/URL 条目。
 * @param uri 文件 URI 或 URL
 * @param name 显示名称
 * @param type 类型："playlist" / "url" / "video"
 * @param timestamp 打开时间戳（毫秒）
 */
data class RecentEntry(
    val uri: String,
    val name: String,
    val type: String,
    val timestamp: Long,
)

// -----------------------------------------------------------------
// 局域网同步（与 PC 端 services/lan_sync 对齐）
//
// 收藏与订阅源以 Python 为唯一真源，Kotlin 只做展示与操作入口。
// android_bridge.py 的 _ok(dict) 直接返回该 dict，peers / discovered 返回数组。
// -----------------------------------------------------------------

@Serializable
data class SyncSettings(
    @SerialName("enabled") val enabled: Boolean = false,
    @SerialName("device_name") val deviceName: String = "",
    @SerialName("port") val port: Int = 8787,
)

@Serializable
data class SyncPeer(
    @SerialName("device_id") val deviceId: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("host") val host: String = "",
    @SerialName("port") val port: Int = 0,
    @SerialName("last_sync") val lastSync: String = "",
    @SerialName("last_error") val lastError: String = "",
)

@Serializable
data class SyncDiscovered(
    @SerialName("device_id") val deviceId: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("host") val host: String = "",
    @SerialName("port") val port: Int = 0,
    /** Python 端 discovery 下发的是协议版本号（当前为数字 1） */
    @SerialName("protocol") val protocol: Int = 0,
    @SerialName("last_seen") val lastSeen: String = "",
)

@Serializable
data class SyncPairing(
    @SerialName("active") val active: Boolean = false,
    @SerialName("done") val done: Boolean = false,
    @SerialName("ok") val ok: Boolean = false,
    @SerialName("host") val host: String = "",
    @SerialName("port") val port: Int = 0,
    @SerialName("sas") val sas: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("error") val error: String = "",
)

@Serializable
data class SyncStatus(
    @SerialName("enabled") val enabled: Boolean = false,
    @SerialName("device_name") val deviceName: String = "",
    @SerialName("port") val port: Int = 8787,
    @SerialName("running") val running: Boolean = false,
    @SerialName("device_id") val deviceId: String = "",
    @SerialName("peers") val peers: Int = 0,
    @SerialName("discovered") val discovered: Int = 0,
    @SerialName("conflicts") val conflicts: Int = 0,
    @SerialName("syncing") val syncing: Boolean = false,
    @SerialName("last_sync") val lastSync: String = "",
    @SerialName("last_error") val lastError: String = "",
    @SerialName("sources_revision") val sourcesRevision: Int = 0,
    @SerialName("pairing") val pairing: SyncPairing = SyncPairing(),
)

/** 对端发起的配对请求（get_sync_pairing_request_json） */
@Serializable
data class SyncPairRequest(
    @SerialName("pending") val pending: Boolean = false,
    @SerialName("id") val id: String = "",
    @SerialName("name") val name: String = "",
    @SerialName("device_id") val deviceId: String = "",
    @SerialName("sas") val sas: String = "",
)

/** unpair_sync_peer 的返回：{removed} */
@Serializable
data class SyncOk(
    @SerialName("removed") val removed: Boolean = false,
)

/** 同步冲突摘要（get_sync_conflicts_json），summary 已由 Python 格式化为中文 */
@Serializable
data class SyncConflict(
    @SerialName("id") val id: Int = 0,
    @SerialName("summary") val summary: String = "",
    @SerialName("winner") val winner: String = "",
    @SerialName("created_at") val createdAt: String = "",
)

/** pair_sync_device / sync_now 的返回：{started} */
@Serializable
data class SyncStarted(
    @SerialName("started") val started: Boolean = false,
)

/** resolve_sync_pairing 的返回：{resolved} */
@Serializable
data class SyncResolved(
    @SerialName("resolved") val resolved: Boolean = false,
)
