package com.iptv.scanner.editor.pro.player

import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.ParcelFileDescriptor
import android.os.SystemClock
import android.system.Os
import android.system.OsConstants
import android.util.Log
import kotlinx.coroutines.flow.asSharedFlow

/**
 * 本地 content:// 媒体的文件描述符池。
 *
 * 背景：libmpv 只能打开文件路径或 URL，不能直接吃 SAF 的 content:// URI；
 * 旧实现把整份文件复制进 cacheDir/local_media_* 再播，几 GB 的片源会占双倍空间，
 * 且缓存被系统回收后频道条目永久失效。
 *
 * 现在的做法：用 ContentResolver.openFileDescriptor 拿到真实的 seekable fd，
 * 以 `fd://<fd>` 形式交给 mpv（mpv 的 fd 协议不会关闭该 fd），全程零拷贝。
 *
 * 生命周期：
 * - [open] 会先把上一条 fd 退役（不立即 close，mpv stop 是异步的）；
 * - 退役 fd 在 [RETIRE_GRACE_MS] 之后统一关闭，避免 demuxer 仍在读时读到被复用的 fd；
 * - 关闭前用 fstat 校验 dev/ino，若 fd 已被 mpv 关闭或被系统复用则跳过，绝不误关别人的 fd；
 * - [releaseAll] 用于停止播放/切换播放内核，[closeNow] 仅进程级收尾使用。
 */
object LocalMediaStreams {
    private const val TAG = "LocalMediaStreams"

    /** mpv stop 是异步命令，过早关闭会让仍在读的 demuxer 摸到已释放的 fd 号 */
    private const val RETIRE_GRACE_MS = 8_000L

    private class Slot(
        val sourceUrl: String,
        val pfd: ParcelFileDescriptor,
        val fd: Int,
        val dev: Long,
        val ino: Long,
    ) {
        var retiredAt: Long = 0L
    }

    private val lock = Any()
    private var active: Slot? = null
    private val retired = ArrayList<Slot>()
    private val handler = Handler(Looper.getMainLooper())

    /** 打开到不可 seek 的 fd（管道型 provider）时发一次，UI 据此提示「只能顺序播放」 */
    private val _unseekableEvents =
        kotlinx.coroutines.flow.MutableSharedFlow<String>(extraBufferCapacity = 4)
    val unseekableEvents: kotlinx.coroutines.flow.SharedFlow<String> =
        _unseekableEvents.asSharedFlow()

    @Volatile
    private var appContext: Context? = null

    /** 进程启动时注入 Application Context（IptvApplication.onCreate 调用） */
    fun init(context: Context) {
        appContext = context.applicationContext
    }

    /**
     * 把频道里的 URL 转成 mpv 能打开的形式：
     * content:// → fd://N（零拷贝）；其它（本地路径/网络流）原样返回。
     * 打不开时回退原 URL，让 mpv 自己报错，沿用既有的失败/换台链路。
     */
    fun mpvUrl(url: String): String {
        if (!url.startsWith("content://")) return url
        return open(url) ?: url
    }

    /** 当前活跃 fd 的来源 URL（content:// 原值） */
    val activeSourceUrl: String?
        get() = synchronized(lock) { active?.sourceUrl }

    /** 当前活跃 fd 号，调试/验证用 */
    val activeFd: Int?
        get() = synchronized(lock) { active?.fd }

    /** 用进程级 Application Context 打开（[init] 之后可用） */
    fun open(url: String): String? {
        val context = appContext ?: run {
            Log.e(TAG, "open: LocalMediaStreams not initialized")
            return null
        }
        return open(context, url)
    }

    /**
     * 打开 [url] 并把 fd:// 地址返回给播放器；打开失败返回 null。
     * 失败原因通常是授权被撤销、文件被删除、provider 不支持 openFileDescriptor。
     */
    fun open(context: Context, url: String): String? {
        val uri = Uri.parse(url)
        val pfd = try {
            context.contentResolver.openFileDescriptor(uri, "r")
        } catch (e: Exception) {
            Log.w(TAG, "openFileDescriptor failed: $url (${e.javaClass.simpleName}: ${e.message})")
            null
        } ?: return null
        val fd = pfd.fd
        if (fd < 0) {
            runCatching { pfd.close() }
            return null
        }
        val stat = runCatching { Os.fstat(pfd.fileDescriptor) }.getOrNull()
        // 管道型 fd（部分云盘 provider）不可 seek，mpv 只能顺序播放；
        // 这里只做记录，不阻止播放。
        val seekable = runCatching {
            Os.lseek(pfd.fileDescriptor, 0, OsConstants.SEEK_CUR)
        }.isSuccess
        val slot = Slot(url, pfd, fd, stat?.st_dev ?: 0L, stat?.st_ino ?: 0L)

        synchronized(lock) {
            retireLocked(active)
            active = slot
        }
        Log.i(
            TAG,
            "open fd=$fd seekable=$seekable size=${stat?.st_size ?: -1L} url=$url"
        )
        if (!seekable) _unseekableEvents.tryEmit(url)
        schedulePurge()
        return "fd://$fd"
    }

    /** 播放器即将加载其它来源：把当前 fd 退役，延迟关闭 */
    fun retireActive() {
        synchronized(lock) { retireLocked(active) }
        schedulePurge()
    }

    /** 停止播放 / 切换播放内核：退役并在宽限期后关闭全部 fd */
    fun releaseAll() {
        synchronized(lock) {
            retireLocked(active)
            schedulePurgeLocked()
        }
    }

    /** 进程级收尾：立即关闭所有还活着的 fd（幂等） */
    fun closeNow() {
        handler.removeCallbacks(purgeRunnable)
        synchronized(lock) {
            retireLocked(active)
            retired.forEach { closeGuarded(it) }
            retired.clear()
        }
    }

    /**
     * 把 mpv 上报的 `fd://N` 映射回原始 content:// URL。
     * 用于「onFileError 里判断 END_FILE 是否来自上一个频道」这类路径比较：
     * mpv 的 path 是 fd://N，与频道里存的 content:// 不可直接比。
     */
    fun sourceUrlOf(mpvPath: String): String? {
        if (!mpvPath.startsWith("fd://")) return null
        val fd = mpvPath.removePrefix("fd://").toIntOrNull() ?: return null
        synchronized(lock) {
            active?.takeIf { it.fd == fd }?.let { return it.sourceUrl }
            retired.firstOrNull { it.fd == fd }?.let { return it.sourceUrl }
        }
        return null
    }

    private fun retireLocked(slot: Slot?) {
        if (slot == null || active !== slot) return
        slot.retiredAt = SystemClock.elapsedRealtime()
        retired.add(slot)
        active = null
    }

    private fun schedulePurge() {
        synchronized(lock) { schedulePurgeLocked() }
    }

    private fun schedulePurgeLocked() {
        handler.removeCallbacks(purgeRunnable)
        if (retired.isNotEmpty()) handler.postDelayed(purgeRunnable, RETIRE_GRACE_MS)
    }

    private val purgeRunnable = Runnable {
        val now = SystemClock.elapsedRealtime()
        synchronized(lock) {
            val iterator = retired.iterator()
            while (iterator.hasNext()) {
                val slot = iterator.next()
                if (now - slot.retiredAt >= RETIRE_GRACE_MS) {
                    closeGuarded(slot)
                    iterator.remove()
                }
            }
            schedulePurgeLocked()
        }
    }

    private fun closeGuarded(slot: Slot) {
        // fstat 校验 dev/ino：mpv 若已自己关闭该 fd，或 fd 号已被系统复用，
        // 直接 close 会误关别人的句柄，这里只在「仍是当初那个文件」时关闭。
        val same = runCatching {
            val stat = Os.fstat(slot.pfd.fileDescriptor)
            stat.st_dev == slot.dev && stat.st_ino == slot.ino
        }.getOrDefault(false)
        if (!same) {
            Log.i(TAG, "skip close fd=${slot.fd} (closed by mpv or fd reused)")
            return
        }
        runCatching { slot.pfd.close() }
            .onSuccess { Log.i(TAG, "close fd=${slot.fd} url=${slot.sourceUrl}") }
            .onFailure { Log.w(TAG, "close fd=${slot.fd} failed: ${it.message}") }
    }
}
