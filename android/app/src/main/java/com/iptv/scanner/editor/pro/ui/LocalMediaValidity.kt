package com.iptv.scanner.editor.pro.ui

import android.app.Application
import android.content.ContentResolver
import android.net.Uri
import android.util.Log
import androidx.lifecycle.viewModelScope
import com.iptv.scanner.editor.pro.player.LocalMediaStreams
import com.iptv.scanner.editor.pro.player.ProgressHelper
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 本地媒体条目的有效性状态。
 *
 * 失效原因只有两类：文件被删/被移动，或 SAF 授权被撤销（content:// 打不开）。
 * 这里的结果只用于「提示 + 过滤」，不会删除用户的频道条目——
 * 用户重新选择同一个文件后仍然是一条新条目，旧条目的去留由用户自己决定。
 */
private val _invalidLocalMedia = MutableStateFlow<Set<String>>(emptySet())

/** UI 侧订阅：失效本地条目 URL 集合 */
internal val AppViewModel.localMediaInvalid: StateFlow<Set<String>>
    get() = _invalidLocalMedia

private var localMediaValidateJob: Job? = null
private var legacyCopySweepJob: Job? = null
private var legacyCopySwept = false

/** 该 URL 是否为本地媒体（content:// / file:// / 绝对路径），网络流一律返回 false */
internal fun isLocalMediaUrl(url: String): Boolean =
    url.isNotEmpty() && (url.startsWith("content://") ||
        url.startsWith("file://") ||
        url.startsWith("/")) && ProgressHelper.isLocalFile(url)

/**
 * 该 URL 要不要交给离屏探针（MediaExtractor）。
 *
 * 网络条目一律要探；本地条目里只有绝对路径 / file:// 能直接打开——content://（SAF）
 * 没有文件路径可交，探针只会抛一次 IOException，被记成「连不上」这种假失败，
 * 还会白占一批探针配额与退避名额。这类来源的可读性由 [probeLocalMedia] 判定。
 */
internal fun isProbeCandidate(url: String): Boolean =
    !isLocalMediaUrl(url) || !url.startsWith("content://")

/**
 * 失效本地条目的角标文案：本地条目不该复用网络角标，文案要落到文件本身。
 * - 绝对路径 / file://：文件被删、被移动 → 「文件不存在」
 * - content://：SAF 授权被撤销或文件已不在 → 「无法读取」
 */
internal fun localMediaInvalidLabel(url: String): String =
    if (url.startsWith("content://")) "无法读取" else "文件不存在"

internal fun AppViewModel.isLocalMediaInvalid(url: String): Boolean =
    isLocalMediaMarkedInvalid(url)

/** 无 ViewModel 接收者时的版本（音乐队列过滤等纯函数里用） */
internal fun isLocalMediaMarkedInvalid(url: String): Boolean =
    url in _invalidLocalMedia.value

/** 播放前的同步快检：只有绝对路径能同步 stat，content:// 交给 probeLocalMedia 异步确认 */
internal fun canOpenLocalMediaSync(url: String): Boolean {
    if (!isLocalMediaUrl(url)) return true
    if (url.startsWith("content://")) return true
    return File(url.removePrefix("file://")).isFile
}

/**
 * 真正探测一次是否可读。
 * - 绝对路径/file:// → File.isFile
 * - content:// → openFileDescriptor（能打开说明授权仍在、文件仍在）
 */
internal suspend fun probeLocalMedia(url: String, resolver: ContentResolver): Boolean {
    if (!isLocalMediaUrl(url)) return true
    return withContext(Dispatchers.IO) {
        try {
            if (url.startsWith("content://")) {
                resolver.openFileDescriptor(Uri.parse(url), "r")?.use { true } ?: false
            } else {
                File(url.removePrefix("file://")).isFile
            }
        } catch (e: Exception) {
            Log.w(AppViewModel.TAG, "probeLocalMedia failed: $url (${e.javaClass.simpleName})")
            false
        }
    }
}

internal fun markLocalMediaInvalid(url: String, invalid: Boolean) {
    if (url.isBlank()) return
    val current = _invalidLocalMedia.value
    _invalidLocalMedia.value = when {
        invalid -> current + url
        url in current -> current - url
        else -> current
    }
}

/** 失效条目的统一提示文案 */
internal const val LOCAL_MEDIA_INVALID_HINT = "文件已失效，请重新选择"

/**
 * 本地媒体导入引导：逐个选文件走的是「持久化 URI 授权」，
 * Android 对每个应用的持久化授权有数量上限（约 128 条），
 * 超过后旧授权会被回收，条目会在重启后变成失效。
 * 整库导入应使用「打开本地文件夹」（一个 tree 授权覆盖整棵目录）。
 */
internal const val LOCAL_MEDIA_IMPORT_HINT = "逐条上限约 128 个；大库请用「打开本地文件夹」"

/** 持久化授权申请失败（通常是达到 ~128 条上限）时的即时提示 */
internal const val LOCAL_MEDIA_PERSIST_FULL_HINT =
    "未能保存长期访问权限（可能已达 128 条上限），未加入列表；请改用「打开本地文件夹」"

/** 来源不可 seek（管道型 fd）时的一次性提示 */
internal const val LOCAL_MEDIA_UNSEEKABLE_HINT = "该来源不支持拖动进度，只能顺序播放"

/**
 * 失效提示的兜底通道。
 * OSD 只画在播放器图层上，从频道列表/面板里点失效条目时会被面板盖住，
 * 用户看起来像“点了没反应”，所以这里补一条 Toast。
 */
internal fun AppViewModel.toastLocalMediaInvalid() {
    runCatching {
        android.widget.Toast.makeText(
            getApplication(),
            LOCAL_MEDIA_INVALID_HINT,
            android.widget.Toast.LENGTH_SHORT
        ).show()
    }
}

/**
 * 启动后的后台批量校验：只扫本地频道，分批推进，任何一批都不阻塞 UI。
 * 已判定失效的条目会被音乐队列/自动切歌排除，并在列表与详情里显示「已失效」。
 */
internal fun AppViewModel.validateLocalMediaChannels() {
    localMediaValidateJob?.cancel()
    localMediaValidateJob = viewModelScope.launch {
        val resolver = getApplication<Application>().contentResolver
        val targets = channels.value
            .asSequence()
            .map { it.url }
            .filter { isLocalMediaUrl(it) }
            .distinct()
            .toList()
        if (targets.isEmpty()) {
            _invalidLocalMedia.value = emptySet()
            return@launch
        }
        val snapshot = targets.toMutableSet()
        var index = 0
        while (index < targets.size && isActive) {
            val chunk = targets.subList(index, minOf(index + 8, targets.size))
            for (url in chunk) {
                if (!isActive) break
                val ok = probeLocalMedia(url, resolver)
                if (ok) snapshot.remove(url) else snapshot.add(url)
            }
            _invalidLocalMedia.value = snapshot.toSet()
            index += chunk.size
        }
        val invalidCount = snapshot.size
        if (invalidCount > 0) {
            Log.w(AppViewModel.TAG, "validateLocalMediaChannels: $invalidCount/${targets.size} 条本地条目失效")
        } else {
            Log.i(AppViewModel.TAG, "validateLocalMediaChannels: ${targets.size} 条本地条目全部有效")
        }
    }
}

/**
 * 清理历史遗留的媒体副本（旧版本复制到 cacheDir 的那份）：
 * - cache/local_folder_media/ 整个目录只服务于已删除的懒拷贝逻辑，且从来不是频道 URL，直接删；
 * - cache/local_media_* 只有在没有任何频道引用时才删；
 *   仍被频道引用的旧条目原样保留（文件还在就还能播），不静默改用户数据。
 */
internal fun AppViewModel.sweepLegacyLocalMediaCopies() {
    if (legacyCopySwept) return
    legacyCopySwept = true
    if (legacyCopySweepJob?.isActive == true) return
    legacyCopySweepJob = viewModelScope.launch(Dispatchers.IO) {
        val app = getApplication<Application>()
        val cacheDir = app.cacheDir ?: return@launch
        val referenced = channels.value.mapTo(HashSet()) { it.url }
        runCatching {
            File(cacheDir, "local_folder_media").takeIf { it.isDirectory }?.deleteRecursively()
        }.onFailure { Log.w(AppViewModel.TAG, "sweepLegacyLocalMediaCopies folder failed: ${it.message}") }
        val removed = mutableListOf<String>()
        cacheDir.listFiles { file -> file.isFile && file.name.startsWith("local_media_") }
            ?.forEach { file ->
                if (file.absolutePath !in referenced && file.delete()) removed += file.name
            }
        if (removed.isNotEmpty()) {
            Log.i(AppViewModel.TAG, "sweepLegacyLocalMediaCopies: 删除 ${removed.size} 个无引用副本")
        }
    }
}

/**
 * 播放前确认条目仍可读；失效则标记并给出提示。
 * @return true 可继续播放
 */
internal suspend fun AppViewModel.ensureLocalMediaPlayable(url: String): Boolean {
    if (!isLocalMediaUrl(url)) return true
    if (probeLocalMedia(url, getApplication<Application>().contentResolver)) {
        markLocalMediaInvalid(url, false)
        return true
    }
    markLocalMediaInvalid(url, true)
    // 正在播放的 fd 来源失效时立刻退役，避免 demuxer 继续读坏句柄
    LocalMediaStreams.retireActive()
    return false
}
