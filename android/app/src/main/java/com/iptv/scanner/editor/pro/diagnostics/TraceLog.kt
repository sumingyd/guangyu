package com.iptv.scanner.editor.pro.diagnostics

import android.content.Context
import android.util.Log
import com.iptv.scanner.editor.pro.data.AppStorage
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit

/**
 * 关键事件落盘（写入与 Python 共用的 app.log）。
 *
 * 背景：Android 端播放链路（libmpv / MediaCodec / VO）的日志原本只走 logcat，
 * 而用户能导出的只有 Python 侧的 app.log，导致「播放中闪退」在现场日志里看不到
 * 任何起播/首帧/解码初始化信息。这里把少量关键节点直接追加到 app.log，
 * 位置与 Python 的 `utils.app_paths.get_log_dir()` 一致（AppStorage.logFile）。
 *
 * 使用约定（控制噪音）：
 * - 只记录「状态变化」：起播、换台、首帧、回退降档、初始化结果、失败原因；
 * - 不要放进循环、属性回调、每帧回调里；
 * - 播放地址统一经 [redactUrl] 脱敏后再落盘。
 *
 * 写盘异步（单线程 + 有界队列），不会阻塞播放线程；崩溃取证场景用
 * [errorBlocking] 同步写，保证进程被杀前日志已经落到文件。
 */
object TraceLog {
    private const val TAG = "TraceLog"

    /** 与 Python logging 的 `%(name)s` 对齐，便于一眼区分 Kotlin 侧事件 */
    private const val LOGGER_NAME = "playback"

    private const val QUEUE_CAPACITY = 64

    /** 单行最大长度，避免超大异常栈把 app.log 撑爆（Python 侧 5MB 轮转） */
    private const val MAX_MESSAGE_CHARS = 4000

    private val writeLock = Any()

    /** 限流时间戳：key -> 上次落盘时刻（毫秒） */
    private val throttleMarks = java.util.concurrent.ConcurrentHashMap<String, Long>()

    /** 被 60 秒窗口合并掉的条数：下次真正落盘时补一句，避免“静默丢” */
    private val throttledSuppressed = java.util.concurrent.ConcurrentHashMap<String, java.util.concurrent.atomic.AtomicInteger>()

    /** 队列满被丢弃的事件数：由写线程在下一行成功写入时补报 */
    private val droppedCount = java.util.concurrent.atomic.AtomicLong()

    private const val THROTTLE_WINDOW_MS = 60_000L

    private val timeFormat = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US)

    private val executor = ThreadPoolExecutor(
        1, 1, 0L, TimeUnit.MILLISECONDS,
        ArrayBlockingQueue(QUEUE_CAPACITY),
        { r -> Thread(r, "trace-log").apply { isDaemon = true } },
        // 队列满时丢新事件并计数（DiscardOldestPolicy 会静默丢，现场看不出漏了日志）
        java.util.concurrent.RejectedExecutionHandler { _, _ -> droppedCount.incrementAndGet() }
    )

    @Volatile
    private var logFile: File? = null

    /** 上次解析时光看权限状态得到的根目录：用于判断「根目录是否换了」 */
    @Volatile
    private var resolvedRootHint: String = ""

    @Volatile
    private var appendErrorLogged = false

    @Volatile
    private var appContext: Context? = null

    /**
     * 在 Application.onCreate 里调用一次；之后所有事件写入同一个 app.log。
     * 路径解析（含共享存储可写探测）放到写线程，避免主线程做磁盘 I/O。
     */
    fun init(context: Context) {
        if (appContext != null) return
        appContext = context.applicationContext
        event("trace", "TraceLog 初始化")
    }

    fun event(tag: String, message: String, url: String = "") =
        write('I', tag, message, url, blocking = false)

    fun warn(tag: String, message: String, url: String = "") =
        write('W', tag, message, url, blocking = false)

    fun error(tag: String, message: String, url: String = "") =
        write('E', tag, message, url, blocking = false)

    fun warnThrottled(tag: String, key: String, message: String) =
        writeThrottled('W', tag, key, message)

    fun errorThrottled(tag: String, key: String, message: String) =
        writeThrottled('E', tag, key, message)

    /**
     * 同一 [key] 在 [THROTTLE_WINDOW_MS] 内只落一条。
     *
     * 用于可能被分页/轮询/重试反复触发的失败路径（例如每次 getChannels 都失败）：
     * 首次失败完整记录，后续同 key 失败合并，既不丢现场也不刷满 app.log。
     */
    private fun writeThrottled(level: Char, tag: String, key: String, message: String) {
        val now = System.currentTimeMillis()
        val lastLogged = throttleMarks[key]
        if (lastLogged != null && now - lastLogged < THROTTLE_WINDOW_MS) {
            // 窗口内合并，但计数：下次真正落盘时把“合并了几条”写出来
            throttledSuppressed
                .computeIfAbsent(key) { java.util.concurrent.atomic.AtomicInteger() }
                .incrementAndGet()
            return
        }
        throttleMarks[key] = now
        // key 按入口函数/存储键生成，数量有限；超阈值时清空，避免无界增长
        if (throttleMarks.size > 128) {
            throttleMarks.clear()
            throttledSuppressed.clear()
        }
        val folded = throttledSuppressed.remove(key)?.get() ?: 0
        val text = if (folded > 0) "$message（60 秒窗口内另有 $folded 条同类被合并）" else message
        write(level, tag, text, url = "", blocking = false)
    }

    /**
     * 同步写入（不走队列）。仅用于进程即将终止的场景：
     * Java 未捕获异常、native 信号取证后的收尾等。
     */
    fun errorBlocking(tag: String, message: String, throwable: Throwable? = null) {
        val detail = if (throwable == null) {
            message
        } else {
            "$message\n${throwable.javaClass.name}: ${throwable.message}\n${throwable.stackTraceToString()}"
        }
        write('E', tag, detail, url = "", blocking = true)
    }

    /**
     * 同步落盘一条 INFO（不走队列）。
     *
     * 用于「必须在 X 秒内可见」的判定锚点（如 `[stop-request]`）：调用方拿它当
     * 计时起点，下一份日志可以直接量出「点击 → [stop-timeout]」的真实间隔，
     * 而不是从相邻日志行去猜。
     */
    fun eventBlocking(tag: String, message: String) =
        write('I', tag, message, url = "", blocking = true)

    /**
     * 同步落盘一段线程栈/诊断快照，供主线程卡死看门狗使用。
     *
     * 与 [errorBlocking] 一样不走队列、不经过主线程；上限放宽到 64KB，
     * 避免全线程栈被普通日志的 4KB 上限截断。
     */
    fun blockingDump(tag: String, message: String) {
        write('E', tag, message, url = "", blocking = true, maxChars = 64_000, keepTail = false)
    }

    private fun write(
        level: Char,
        tag: String,
        message: String,
        url: String,
        blocking: Boolean,
        maxChars: Int = MAX_MESSAGE_CHARS,
        keepTail: Boolean = true,
    ) {
        if (appContext == null) return
        val raw = buildString {
            append('[').append(tag).append("] ").append(message)
            if (url.isNotEmpty()) {
                append(" url=").append(redactUrl(url))
            }
        }
        // 普通日志超长时保留尾部（崩溃/错误原因通常在末尾）；线程栈 dump 保留头部，避免丢掉 main。
        val text = if (raw.length > maxChars) {
            if (keepTail) {
                "...(truncated)...\n" + raw.substring(raw.length - maxChars)
            } else {
                raw.substring(0, maxChars) + "\n...(truncated)..."
            }
        } else {
            raw
        }
        val line = formatLine("${timestamp()} - $LOGGER_NAME - ${levelName(level)} - $text")
        if (blocking) {
            // 同步路径不参与 writeLock：主线程全线程栈 dump 一次写 64KB，
            // 排在同一把锁后面会把 1.5s 的停止判定推到 10s 之后（现场 11.2s）。
            // 单次 append 是 O_APPEND 的整块 write，与其它行不会互相截断。
            resolveFile()?.let { appendUnlocked(it, line) }
        } else {
            executor.execute {
                val file = resolveFile() ?: return@execute
                // 队列满丢过事件：在这里补一条计数，保证现场能看出日志不完整
                val dropped = droppedCount.getAndSet(0)
                if (dropped > 0) {
                    append(
                        file,
                        formatLine(
                            "${timestamp()} - $LOGGER_NAME - WARNING - " +
                                "[trace] 写盘队列已满，丢弃 $dropped 条事件（本条日志不完整）"
                        )
                    )
                }
                append(file, line)
            }
        }
    }

    private fun formatLine(body: String): String = "$body\n"

    /**
     * 解析 app.log 路径（只在写线程或崩溃收尾线程调用）。
     *
     * 每次写入前先做一次轻量校验：只看权限状态推出的根目录是否还是上次那个、
     * 上次那个文件的父目录是否还在。两者都成立就直接复用缓存，不做 stat 风暴；
     * 任一不成立才重新解析（重新解析才做写探针）。
     *
     * 目标变了必须留下切换行：授权后从私有目录切到共享目录时，旧 app.log 会留在原地，
     * 两份日志互不相认，现场无法判断「这是第几段」。
     */
    private fun resolveFile(): File? {
        val context = appContext ?: return null
        val cached = logFile
        val hint = try {
            AppStorage.rootHint(context).absolutePath
        } catch (t: Throwable) {
            Log.w(TAG, "rootHint failed: ${t.message}")
            ""
        }
        // 轻量校验：根目录提示没变 + 父目录还在，就认为缓存仍然有效
        if (cached != null && hint == resolvedRootHint && hint.isNotEmpty() &&
            cached.parentFile?.exists() == true
        ) {
            return cached
        }
        synchronized(writeLock) {
            val current = logFile
            if (current != null && hint == resolvedRootHint && hint.isNotEmpty() &&
                current.parentFile?.exists() == true
            ) {
                return current
            }
            val file = try {
                AppStorage.logFile(context)
            } catch (t: Throwable) {
                Log.w(TAG, "resolve app.log failed: ${t.message}")
                null
            }
            logFile = file
            // 解析失败时不记 hint，下一次写入重试
            resolvedRootHint = if (file != null) hint else ""
            when {
                file == null -> return null
                current == null -> {
                    // 路径确定后补一行自检：现场日志能确认 Kotlin 事件写到哪个文件
                    appendUnlocked(file, "${timestamp()} - $LOGGER_NAME - INFO - [trace] TraceLog 就绪 file=${file.absolutePath}\n")
                }
                current.absolutePath != file.absolutePath -> {
                    // 旧段收尾一行、新段开头一行：两份文件都能自证是第几段
                    appendUnlocked(
                        current,
                        "${timestamp()} - $LOGGER_NAME - INFO - [trace] 日志目标已切换 -> file=${file.absolutePath}（本文件不再写入）\n"
                    )
                    appendUnlocked(
                        file,
                        "${timestamp()} - $LOGGER_NAME - INFO - [trace] 日志目标已切换 file=${file.absolutePath} old=${current.absolutePath}\n"
                    )
                }
            }
            return file
        }
    }

    private fun levelName(level: Char): String = when (level) {
        'E' -> "ERROR"
        'W' -> "WARNING"
        'D' -> "DEBUG"
        else -> "INFO"
    }

    /** SimpleDateFormat 非线程安全：调用方可能来自播放、UI、信号收尾等多个线程 */
    private fun timestamp(): String = synchronized(timeFormat) { timeFormat.format(Date()) }

    private fun append(file: File, line: String) {
        try {
            synchronized(writeLock) {
                file.parentFile?.mkdirs()
                file.appendText(line, Charsets.UTF_8)
            }
        } catch (t: Throwable) {
            if (!appendErrorLogged) {
                appendErrorLogged = true
                Log.w(TAG, "append app.log failed: ${t.message}")
            }
        }
    }

    /**
     * 同步追加，不参与 [writeLock]。
     *
     * 异步写线程与同步取证（[blockingDump]/[errorBlocking]）共用一把锁时，
     * 一次 64KB 的全线程栈 dump 会把「停止超时」这类必须 1.5s 内可见的判定
     * 挡在后面。O_APPEND 的整块 write 由内核保证偏移原子，
     * 因此同步路径可以不再串行等待异步写线程。
     */
    private fun appendUnlocked(file: File, line: String) {
        try {
            file.parentFile?.mkdirs()
            file.appendText(line, Charsets.UTF_8)
        } catch (t: Throwable) {
            if (!appendErrorLogged) {
                appendErrorLogged = true
                Log.w(TAG, "append app.log failed: ${t.message}")
            }
        }
    }

    /**
     * 播放地址脱敏，规则与 Python 的 `utils.general_utils.redact_url` 一致：
     * 带账号/密码的 URL 只保留 scheme://host[:port]/path，丢掉 userinfo 与查询串。
     */
    fun redactUrl(raw: String): String {
        if (raw.isEmpty()) return raw
        return try {
            val uri = java.net.URI(raw)
            if (uri.userInfo == null) {
                raw
            } else {
                val port = if (uri.port > 0) ":${uri.port}" else ""
                "${uri.scheme}://${uri.host ?: ""}$port${uri.rawPath ?: ""}"
            }
        } catch (_: Throwable) {
            raw
        }
    }
}
