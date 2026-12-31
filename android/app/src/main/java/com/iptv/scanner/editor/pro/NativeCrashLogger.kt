package com.iptv.scanner.editor.pro

import android.app.ActivityManager
import android.app.ApplicationExitInfo
import android.content.Context
import android.content.SharedPreferences
import android.os.Build
import android.util.Log
import com.iptv.scanner.editor.pro.data.AppStorage
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.data.store.PlayerSettingsStore
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import java.io.File
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 原生崩溃（SIGSEGV/SIGABRT 等）日志收集器。
 *
 * ACRA 只能捕获 Java 层异常（UncaughtExceptionHandler），无法捕获 native 信号崩溃。
 * 本类通过后台 logcat 进程记录日志，下次启动时检测上次是否异常退出，
 * 若是则将 logcat 日志保存为崩溃报告。
 *
 * 工作原理：
 * 1. 应用启动时调用 [checkPreviousCrash]：检查 "session_alive" 标记文件
 *    - 若内容以 "true" 开头，说明上次没有正常退出
 *    - 但「没正常退出」不等于「native 崩溃」：ANR 弹窗后用户点关闭、播放中被系统回收、
 *      Java 异常（ACRA 已单独记录）都会留下同样的存活标记。只有拿到原生信号证据时才
 *      保存崩溃报告并拉黑硬解，见 [hasNativeSignalEvidence]
 * 2. 仅在进程真正退出时调用 [markCleanExit]：标记文件写入 "false"
 *    （Activity 因深浅色/语言/密度等配置变化销毁时不得标记，否则同进程内的
 *    后续 native 崩溃会永久漏报）
 * 3. 后台线程周期性 dump logcat（不按 pid 过滤，保留 debuggerd/system 侧栈），
 *    以环形缓冲方式写入临时文件，避免孤儿进程与无限增长
 *
 * 原生信号证据（两条来源，互相补充）：
 * - Android 11+：ActivityManager.getHistoricalProcessExitReasons() 给出上次退出原因。
 *   REASON_CRASH_NATIVE 直接算原生崩溃；REASON_ANR / ANR 后用户关闭（REASON_USER_REQUESTED）/
 *   REASON_LOW_MEMORY / REASON_CRASH 一律不算。
 *   注意 REASON_EXIT_SELF 不能一概当正常退出：实测索尼 Android 12 电视上 ffmpeg abort()
 *   被本应用信号处理器接住后自行退出，系统记成 EXIT_SELF(status=1) 且无 tombstone，
 *   因此 EXIT_SELF/SIGNALED 还需配合信号处理器写出的崩溃文件才算证据
 * - Android 10 及以下没有该接口：只认 [NativeSignalHandler] 在信号发生瞬间写下的
 *   crash_native_*.txt，且文件时间必须晚于本会话开始时间
 *   （会话开始时在标记文件里记了 start=，早于它的崩溃文件属于更早的会话）
 *
 * 拉黑判定还要看崩溃线程名与栈（[attributeCrashedThread]）：`probe-worker` 等应用自建线程上的
 * 原生崩溃不参与 mpv 硬解拉黑，只有线程是 mpv 自己的、或栈里出现 mpv/ffmpeg 模块时才算
 * 播放器侧崩溃；没有信号报告的会话保持原有判定。
 *
 * 崩溃报告保存路径：与 app.log 同一个目录（[crashDir]，来自 AppStorage.logFile），
 * 文件名 crash_<timestamp>.txt。不再另设私有目录，也不往外部目录镜像第二份。
 *
 * 与 ACRA 配合：
 * - Java 异常 → ACRA 捕获，保存到 getFilesDir()/ACRA/
 * - Native 崩溃 → 本类捕获，保存到日志目录（与 app.log 并列）
 * - 两种报告都可在 设置 > 崩溃日志 中查看
 */
object NativeCrashLogger {
    private const val TAG = "NativeCrashLogger"

    /** 会话标记文件（标记上次会话是否正常退出，可携带上次生效的 hwdec） */
    private const val SESSION_FILE = "session_alive"

    /** logcat 临时文件（后台线程周期性写入） */
    private const val LOGCAT_TEMP_FILE = "logcat_buffer.txt"

    /** logcat 临时文件最大大小（512KB，超出后只保留尾部） */
    private const val MAX_LOGCAT_FILE_SIZE = 512L * 1024

    /**
     * mpv / ffmpeg 侧模块：栈里出现这些才说明崩溃落在播放器解码/渲染链上。
     *
     * 只作为「是不是播放器侧崩溃」的**正向**证据：探针自己用的 MediaCodec 走的是系统
     * 媒体栈（libstagefright / libmedia_jni），不会出现这些模块。
     */
    private val PLAYER_LIB_MARKERS = listOf(
        "libplayer.so",
        "libmpv.so",
        "libavcodec",
        "libavformat",
        "libavutil",
        "libswscale",
        "libswresample",
        "libass.so",
    )

    /**
     * 应用自建线程（名字前缀）。
     *
     * 这些线程上的原生崩溃不参与 mpv 硬解拉黑：现场（一加 PKR110 / Android 16 / c2.qti）
     * 四份崩溃报告同一条栈，都在 `probe-worker` 上、栈里没有一个 mpv/ffmpeg 帧，
     * 却因为会话标记里 playing=1 被算成「硬解崩溃」。
     */
    private val APP_WORKER_THREAD_NAMES = listOf(
        "probe-",
        "scan-abort",
        "native-crash-logcat",
        "device-profile",
        "main-anr-watchdog",
    )

    /**
     * 回退目录名：仅当日志目录写不进去（只读挂载/权限异常）时使用，
     * 不是崩溃报告的正常落盘位置。
     */
    private const val FALLBACK_CRASH_DIR = "crash-reports"

    /** 最多保留的崩溃报告数量 */
    private const val MAX_CRASH_FILES = 20

    /** 日志采集周期（毫秒） */
    private const val COLLECT_INTERVAL_MS = 5000L

    /** 每次从系统缓冲区 dump 的行数（不按 pid 过滤，含 debuggerd/system 日志） */
    private const val DUMP_LINES = 800

    /** 黑名单已切换到「原生信号证据」判定的标记（用于一次性清理旧误判记录） */
    private const val KEY_BLACKLIST_EVIDENCE_RULE = "hwdec_blacklist_evidence_rule"

    /**
     * 崩溃报告目录：与 app.log 同一个目录，路径来源统一取 [AppStorage.logFile] 的父目录。
     *
     * 不跟随设置里的「数据目录」另建一套：共享目录可用时是 /sdcard/GuangYu/logs，
     * 未授予存储权限时是 Android/data/<包名>/files/GuangYu/logs，
     * 与 app.log 始终并列，用户/开发者拿日志时能一并拿到崩溃报告。
     */
    fun crashDir(context: Context): File =
        AppStorage.logFile(context).parentFile ?: AppStorage.logsDir(context)

    /** 日志目录写不进去时的回退目录（应用私有），只在异常路径使用 */
    private fun fallbackCrashDir(context: Context): File =
        File(context.applicationContext.filesDir, FALLBACK_CRASH_DIR)

    /**
     * 崩溃报告可能存在的目录：主目录（日志目录）+ 回退目录。
     *
     * 读取侧（启动检测、证据判定、列表）必须两个都看：写主目录失败时报告落在回退目录，
     * 只看主目录会让那次崩溃被当成「没有证据」。
     */
    fun crashDirs(context: Context): List<File> =
        listOf(crashDir(context), fallbackCrashDir(context))

    @Volatile
    private var collectorRunning = false

    private var collectorThread: Thread? = null

    /**
     * 停止日志采集线程，释放资源。
     * 仅在进程真正退出时调用（Activity.onDestroy 中不要调用）。
     */
    fun stop() {
        collectorRunning = false
        collectorThread?.interrupt()
        collectorThread = null
    }

    /**
     * 在 Application.onCreate 中调用。
     *
     * 1. 检查上次会话是否异常退出，若是则保存崩溃日志
     * 2. 启动后台日志采集
     * 3. 标记本次会话为 "alive"（未正常退出状态）
     */
    fun init(context: Context) {
        checkPreviousCrash(context)
        startLogcatCapture(context)
        markSessionAlive(context)
    }

    /**
     * 检查上次会话是否异常退出。
     * session_alive 文件内容以 "true" 开头只说明上次没有调用 markCleanExit；
     * 是否属于原生信号崩溃还要看证据（[hasNativeSignalEvidence]），证据不足时既不写崩溃报告、
     * 也不拉黑硬解——ANR 后用户点关闭、播放中被系统回收都会留下同样的存活标记。
     */
    private fun checkPreviousCrash(context: Context) {
        try {
            val p = prefs(context)
            clearLegacyBlacklistOnce(p)

            val sessionFile = File(context.filesDir, SESSION_FILE)
            if (!sessionFile.exists()) return
            val content = sessionFile.readText().trim()
            if (!content.startsWith("true")) return

            val playingFlag = if (content.contains("playing=")) {
                content.substringAfter("playing=").substringBefore("|").trim()
            } else {
                null
            }
            val sessionStart = content.substringAfter("start=", "")
                .substringBefore("|").trim().toLongOrNull() ?: 0L
            val lastHwdec = content.substringAfter("hwdec=", "").substringBefore("|").trim()
            val lastVo = content.substringAfter("vo=", "").substringBefore("|").trim()

            // 先落一条「上次没有正常退出」的现场：即使后续拿不到原生证据，
            // 也能从 app.log 区分「播放中进程消失」与「用户正常退出」
            TraceLog.warn(
                "session",
                "上次会话未正常退出 playing=$playingFlag vo=${lastVo.ifEmpty { "?" }} " +
                    "hwdec=${lastHwdec.ifEmpty { "?" }} start=$sessionStart"
            )

            // 信号处理器当场写下的那半份证据：既是崩溃归因的输入，也是报告合并的来源
            val evidence = signalEvidenceOfSession(context, sessionStart)
            if (!hasNativeSignalEvidence(context, sessionStart, evidence)) {
                Log.i(TAG, "previous session ended without native signal evidence " +
                    "(playing=$playingFlag), skip crash report and hwdec blacklist")
                TraceLog.warn(
                    "session",
                    "无原生信号证据（非 native crash：可能是 ANR 后被关闭、容器/系统回收或 Java 异常），跳过崩溃报告与硬解黑名单"
                )
                return
            }

            // 上次会话确实是原生信号崩溃：保存日志缓冲区 + 系统缓冲区 dump（并入信号报告）
            saveCrashReport(context, evidence)

            // 崩溃归因：不能只看 playing/hwdec/vo 三个标量，要结合崩溃线程名与栈。
            // 探针线程上的 MediaCodec/ART 崩溃与 mpv 硬解无关，拉黑硬解只会让这台设备
            // 白白退回软解，下次照样在探针里崩。
            val attribution = attributeCrashedThread(evidence)
            TraceLog.warn(
                "crash",
                "崩溃线程归因=${attribution.kind.label} thread=${evidence?.threadName?.ifEmpty { "?" } ?: "?"} " +
                    "栈含播放器模块=${attribution.playerFrames} 报告=${evidence?.file?.name ?: "none"}"
            )
            if (attribution.kind == CrashedThreadKind.APP_WORKER) {
                Log.i(TAG, "native crash on app worker thread '${evidence?.threadName}', skip hwdec blacklist")
                TraceLog.warn(
                    "crash",
                    "崩溃发生在应用自建线程（${evidence?.threadName}），栈里没有播放器解码链，不拉黑硬解"
                )
                return
            }

            if (playingFlag == "0") {
                // 崩溃时并不在播放：硬解没有参与，拉黑硬解没有依据
                Log.i(TAG, "native crash happened while idle, keep crash report but skip hwdec blacklist")
                TraceLog.error("crash", "native 崩溃发生在未播放状态，已保留报告但不拉黑硬解")
                return
            }

            // 上次会话是硬解：说明该 vo+hwdec 组合导致原生崩溃，
            // 加入设备黑名单（按组合记录），本次会话强制软解（用户手动切回硬解时解除）
            val crashedHwdec = lastHwdec
            val crashedVo = lastVo
            if (crashedHwdec.isNotEmpty() && crashedHwdec != "no") {
                // 直接写 SharedPreferences：此时 UserPrefs 门面尚未 init
                p.edit()
                    .putBoolean(PlayerSettingsStore.KEY_HWDEC_CRASH_BLACKLIST, true)
                    // 记录证据来源：有证据的记录才会在默认路径迁移时被保留
                    .putString(PlayerSettingsStore.KEY_HWDEC_CRASH_EVIDENCE, "native")
                    // 旧格式没有 vo=：不写组合，由 isHwdecComboBlacklisted 按遗留规则
                    // 只挡 gpu+auto-copy，避免历史 auto-copy 崩溃挡住新的直写 Surface 方案
                    .apply {
                        if (crashedVo.isNotEmpty()) {
                            putString(
                                PlayerSettingsStore.KEY_HWDEC_CRASH_COMBO,
                                "$crashedVo|$crashedHwdec"
                            )
                        } else {
                            remove(PlayerSettingsStore.KEY_HWDEC_CRASH_COMBO)
                        }
                    }
                    .apply()
                Log.w(TAG, "previous session crashed with vo=${crashedVo.ifEmpty { "?" }} " +
                    "hwdec=$crashedHwdec, this combo blacklisted for this device")
                TraceLog.warn(
                    "crash",
                    "已按原生崩溃证据拉黑硬解组合 vo=${crashedVo.ifEmpty { "?" }} hwdec=$crashedHwdec（本次会话起强制软解）"
                )
            }
        } catch (e: Exception) {
            Log.w(TAG, "checkPreviousCrash failed: ${e.message}")
        }
    }

    /**
     * 上次进程死亡是否有「原生信号崩溃」证据。
     *
     * @param sessionStart 上次会话开始时间（epoch 毫秒，0 表示旧格式标记文件没记）
     * @param evidence 信号处理器写下的报告（本会话期间的那一份，没有则为 null）
     */
    private fun hasNativeSignalEvidence(
        context: Context,
        sessionStart: Long,
        evidence: SignalEvidence?,
    ): Boolean {
        val report = evidence?.file
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val exit = lastExit(context, sessionStart)
            if (exit != null) {
                val native = when (exit.reason) {
                    // debuggerd 直接判定为原生崩溃，最干净的一种
                    ApplicationExitInfo.REASON_CRASH_NATIVE -> true
                    // 实测（索尼 Android 12 电视）：ffmpeg abort() 被本应用的信号处理器接住后
                    // 自行退出，进程以 status=1 正常退出，系统记成 EXIT_SELF 而不是 CRASH_NATIVE，
                    // 也不产生 tombstone。这类真崩溃只能靠信号处理器当场写下的
                    // crash_native_*.txt 认出来，光看 reason 会漏判成「正常退出」
                    ApplicationExitInfo.REASON_EXIT_SELF,
                    ApplicationExitInfo.REASON_SIGNALED ->
                        exit.status != 0 && report != null
                    // ANR（含 ANR 弹窗后用户点关闭，系统记成 USER_REQUESTED）、
                    // 后台回收、Java 异常崩溃都不算原生信号崩溃
                    else -> false
                }
                Log.i(TAG, "last exit reason=${exitReasonName(exit.reason)} status=${exit.status} " +
                    "report=${report?.name ?: "none"} -> nativeCrash=$native")
                return native
            }
        }
        // Android 10 及以下没有退出原因接口：只认信号处理器当场写下的 crash_native_*.txt
        if (sessionStart <= 0L) {
            Log.i(TAG, "session start unknown (legacy session file), refuse to blacklist without evidence")
            return false
        }
        Log.i(TAG, "native crash report evidence=${report?.name ?: "none"} (sessionStart=$sessionStart)")
        return report != null
    }

    /**
     * 本会话期间由 [NativeSignalHandler] 写出的原生信号崩溃报告。
     * 早于会话开始的属于历史崩溃，不能拿来拉黑。
     */
    private fun nativeCrashReportOfSession(context: Context, sessionStart: Long): File? {
        if (sessionStart <= 0L) return null
        return newestNativeCrashReport(context)?.takeIf { it.lastModified() >= sessionStart - 2000 }
    }

    /**
     * 信号处理器当场写下的那半份证据（`crash_native_*.txt`）。
     *
     * 崩溃归因与报告合并都读这一份：它由 [NativeSignalHandler] 在信号发生的同一线程上写出，
     * 不依赖 logcat 是否可读，带信号、fault 地址、寄存器、stack scan 与实时 backtrace。
     */
    private class SignalEvidence(val file: File, val text: String) {

        /** 崩溃线程名（报告里的 `thread:` 行），读不到时为空串 */
        val threadName: String = text.lineSequence()
            .firstOrNull { it.startsWith("thread:") }
            ?.removePrefix("thread:")
            ?.trim()
            .orEmpty()
    }

    /** 崩溃线程归因结论 */
    private enum class CrashedThreadKind(val label: String) {
        /** 线程是 mpv 自己的，或栈里出现 mpv/ffmpeg 模块 */
        PLAYER("播放器解码/渲染链"),

        /** 应用自建的探针/扫描/日志线程：与 mpv 硬解无关 */
        APP_WORKER("应用自建线程"),

        /** 既不像播放器也不像自建线程 */
        UNKNOWN("无法确定"),

        /** 没有信号报告（只有系统退出原因），保持原有判定 */
        NO_EVIDENCE("无信号报告"),
    }

    private class CrashAttribution(
        val kind: CrashedThreadKind,
        val playerFrames: Boolean,
    )

    /** 本会话期间信号处理器写下的证据；没有报告时返回 null */
    private fun signalEvidenceOfSession(context: Context, sessionStart: Long): SignalEvidence? {
        val file = nativeCrashReportOfSession(context, sessionStart) ?: return null
        val text = try {
            file.readText()
        } catch (e: Exception) {
            Log.w(TAG, "read native signal report failed: ${e.message}")
            ""
        }
        return SignalEvidence(file, text)
    }

    /**
     * 崩溃线程归因：结合崩溃线程名与栈，而不只看 playing/hwdec/vo 三个标量。
     *
     * 判定顺序：
     * 1. 线程名是应用自建的（`probe-worker` / `probe-watchdog` / `scan-abort` …）→
     *    [CrashedThreadKind.APP_WORKER]，不参与 mpv 硬解拉黑；
     * 2. 线程名是 mpv 自己的（`mpv/…`），或栈里出现 mpv/ffmpeg 模块 →
     *    [CrashedThreadKind.PLAYER]，可以按硬解崩溃处理；
     * 3. 其余算 [CrashedThreadKind.UNKNOWN]：没有指向播放器的证据，也没有指向自建线程的
     *    证据，按原规则（playing + hwdec）走，避免更早的系统版本失去兜底能力。
     *
     * 没有信号报告时是 [CrashedThreadKind.NO_EVIDENCE]：只有系统退出原因可用，
     * 同样按原规则走。
     */
    private fun attributeCrashedThread(evidence: SignalEvidence?): CrashAttribution {
        if (evidence == null || evidence.text.isBlank()) {
            return CrashAttribution(CrashedThreadKind.NO_EVIDENCE, false)
        }
        val thread = evidence.threadName.lowercase(Locale.ROOT)
        val text = evidence.text.lowercase(Locale.ROOT)
        val playerFrames = PLAYER_LIB_MARKERS.any { text.contains(it) }
        val kind = when {
            APP_WORKER_THREAD_NAMES.any { thread.startsWith(it) } -> CrashedThreadKind.APP_WORKER
            thread.startsWith("mpv") || playerFrames -> CrashedThreadKind.PLAYER
            else -> CrashedThreadKind.UNKNOWN
        }
        return CrashAttribution(kind, playerFrames)
    }

    /** 读取系统记录的最近一次进程退出信息（API 30+），失败返回 null 由文件证据兜底 */
    private fun lastExit(context: Context, sessionStart: Long): ApplicationExitInfo? {
        // Android 8.0/9/10 没有该接口；这里自带版本分支，避免任何调用路径上踩到
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return null
        return try {
            val am = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager ?: return null
            val exits = am.getHistoricalProcessExitReasons(context.packageName, 0, 8)
            // 只取本会话之后（或时间未知时取最新）的那条
            exits
                .filter { sessionStart <= 0L || it.timestamp >= sessionStart }
                .maxByOrNull { it.timestamp }
        } catch (e: Exception) {
            Log.w(TAG, "getHistoricalProcessExitReasons failed: ${e.message}")
            null
        }
    }

    private fun exitReasonName(reason: Int): String = when (reason) {
        ApplicationExitInfo.REASON_CRASH_NATIVE -> "CRASH_NATIVE"
        ApplicationExitInfo.REASON_CRASH -> "CRASH"
        ApplicationExitInfo.REASON_ANR -> "ANR"
        ApplicationExitInfo.REASON_USER_REQUESTED -> "USER_REQUESTED"
        ApplicationExitInfo.REASON_USER_STOPPED -> "USER_STOPPED"
        ApplicationExitInfo.REASON_LOW_MEMORY -> "LOW_MEMORY"
        ApplicationExitInfo.REASON_SIGNALED -> "SIGNALED"
        ApplicationExitInfo.REASON_EXIT_SELF -> "EXIT_SELF"
        ApplicationExitInfo.REASON_INITIALIZATION_FAILURE -> "INIT_FAILURE"
        ApplicationExitInfo.REASON_OTHER -> "OTHER"
        else -> "reason#$reason"
    }

    /** 最新的原生信号崩溃报告（[NativeSignalHandler] 写出的 crash_native_*.txt） */
    private fun newestNativeCrashReport(context: Context): File? {
        return crashDirs(context)
            .asSequence()
            .flatMap { it.listFiles()?.asSequence() ?: emptySequence() }
            .filter { it.isFile && it.name.startsWith("crash_native_") }
            .maxByOrNull { it.lastModified() }
    }

    /**
     * 旧判定只看「会话标记 + 播放中」，会把 ANR 弹窗后用户点关闭、播放中被系统回收
     * 也当成硬解崩溃写进黑名单（现场日志里 vo=gpu + hwdec=mediacodec 就是这样被误判的）。
     * 新判定只认原生信号证据，升级时把这类没有证据的旧记录清掉一次；
     * 若设备真的还会崩，下次启动会按证据重新拉黑。
     */
    private fun clearLegacyBlacklistOnce(p: SharedPreferences) {
        if (p.getBoolean(KEY_BLACKLIST_EVIDENCE_RULE, false)) return
        p.edit().putBoolean(KEY_BLACKLIST_EVIDENCE_RULE, true).apply()
        val hadBlacklist = p.getBoolean(PlayerSettingsStore.KEY_HWDEC_CRASH_BLACKLIST, false) ||
            p.contains(PlayerSettingsStore.KEY_HWDEC_CRASH_COMBO)
        if (!hadBlacklist) return
        p.edit()
            .putBoolean(PlayerSettingsStore.KEY_HWDEC_CRASH_BLACKLIST, false)
            .remove(PlayerSettingsStore.KEY_HWDEC_CRASH_COMBO)
            .remove(PlayerSettingsStore.KEY_HWDEC_CRASH_EVIDENCE)
            .apply()
        Log.i(TAG, "legacy hwdec blacklist cleared: written before evidence-based rule")
    }

    /**
     * 保存崩溃报告。
     * 从日志缓冲区读取最近日志（取尾部，不截断崩溃点），并额外 dump 系统缓冲区
     * （不按 pid 过滤，保留 debuggerd/system_server 侧调用栈）。
     *
     * 信号处理器当场写下的那半份（信号、fault 地址、pc/sp/lr、pc_sym/lr_sym、stack scan、
     * backtrace）要并进来：过去主报告只有 logcat，一份看不全，还得再翻 crash_native_*.txt。
     * 内联不进去（正文读不到/为空）时，把原文附在报告尾部，保证单份自包含。
     */
    private fun saveCrashReport(context: Context, evidence: SignalEvidence? = null) {
        try {
            val timestamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.getDefault()).format(Date())
            val fileName = "crash_$timestamp.txt"

            // 信号处理器报告正文：同一份内容既用于内联，也用于尾部兜底
            val signalText = evidence?.let { e ->
                try {
                    e.file.readText()
                } catch (t: Exception) {
                    Log.w(TAG, "read signal report for merge failed: ${t.message}")
                    ""
                }
            }.orEmpty()
            val signalInline = evidence != null && signalText.isNotBlank()

            // 从临时文件读取尾部：崩溃点位于日志末尾，截取头部会把关键信息丢掉
            val tempLogcat = File(context.filesDir, LOGCAT_TEMP_FILE)
            val logcatContent = if (tempLogcat.exists()) {
                readTail(tempLogcat, MAX_LOGCAT_FILE_SIZE.toInt())
            } else {
                "(logcat buffer not found)"
            }

            // 系统缓冲区 dump：crash 缓冲区（tombstone/debuggerd）+ 全量最近日志，
            // 不按 pid 过滤，避免丢掉系统侧有用栈
            val dumpLogcat = dumpRecent(dumpCrashBuffer = true, lines = 3000)

            // 组装崩溃报告
            val report = buildString {
                appendLine("=== ISEP Native Crash Report ===")
                appendLine("Time: ${Date()}")
                appendLine("Device: ${Build.MANUFACTURER} ${Build.MODEL}")
                appendLine("Android: ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
                appendLine("ABI: ${Build.SUPPORTED_ABIS.joinToString(", ")}")
                appendLine("App Version: ${getAppVersion(context)}")
                if (evidence != null) {
                    appendLine("Signal Report: ${evidence.file.name} thread=${evidence.threadName.ifEmpty { "?" }}")
                }
                if (evidence != null && signalInline) {
                    // 内联在最前面：崩溃现场（信号/寄存器/栈）比 logcat 尾巴更直接
                    appendLine()
                    appendLine("=== Signal Handler Report (on-crash) ===")
                    appendLine(signalText)
                }
                appendLine()
                appendLine("=== Logcat Buffer (tail, from background collector) ===")
                appendLine(logcatContent)
                appendLine()
                appendLine("=== Logcat Dump (system + crash buffers, unfiltered) ===")
                appendLine(dumpLogcat)
                if (evidence != null && !signalInline) {
                    // 合并不到正文：至少把 crash_native_*.txt 原文附在报告尾部，单份自包含
                    appendLine()
                    appendLine("=== Attached ${evidence.file.name} (raw, at tail) ===")
                    appendLine(
                        signalText.ifBlank {
                            try {
                                evidence.file.readText()
                            } catch (t: Exception) {
                                "(crash_native 读取失败: ${t.javaClass.simpleName}: ${t.message})"
                            }
                        }
                    )
                }
            }

            // 落到与 app.log 同一个目录；写不进去时回退私有目录，路径以实际写入点为准
            val crashFile = writeCrashReport(context, fileName, report)
            Log.i(TAG, "Crash report saved: ${crashFile.absolutePath}")
            TraceLog.error("crash", "native 崩溃报告已保存: ${crashFile.absolutePath}")

            // 清理临时日志文件
            tempLogcat.delete()

            // 清理过旧的崩溃报告（按实际落盘目录清理）
            cleanupOldCrashReports(crashFile.parentFile ?: crashDir(context))
        } catch (e: Exception) {
            Log.e(TAG, "saveCrashReport failed", e)
        }
    }

    /**
     * 写崩溃报告：优先日志目录（与 app.log 同目录），失败时回退到应用私有目录。
     *
     * 回退必须记一条日志：日志目录不可写通常意味着存储异常，报告躺在私有目录里
     * 又没有任何记录，现场就只剩「没有崩溃报告」这一种解释。
     */
    private fun writeCrashReport(context: Context, fileName: String, content: String): File {
        val primaryDir = crashDir(context)
        try {
            primaryDir.mkdirs()
            val file = File(primaryDir, fileName)
            file.writeText(content)
            return file
        } catch (e: Exception) {
            val fallbackDir = fallbackCrashDir(context)
            TraceLog.warn(
                "crash",
                "崩溃报告写入日志目录失败，回退到应用私有目录 " +
                    "dir=${primaryDir.absolutePath} fallback=${fallbackDir.absolutePath} " +
                    "reason=${e.javaClass.simpleName}: ${e.message?.take(120)}"
            )
            Log.w(TAG, "crash report write to log dir failed (${e.message}), fallback=${fallbackDir.absolutePath}")
            fallbackDir.mkdirs()
            return File(fallbackDir, fileName).apply { writeText(content) }
        }
    }

    /** 读取文件尾部 maxBytes 字节（避免截断崩溃点所在的尾部内容） */
    private fun readTail(file: File, maxBytes: Int): String {
        return try {
            val length = file.length()
            if (length <= maxBytes) {
                file.readText()
            } else {
                java.io.RandomAccessFile(file, "r").use { raf ->
                    raf.seek(length - maxBytes)
                    val buf = ByteArray(maxBytes)
                    val read = raf.read(buf)
                    String(buf, 0, read, Charsets.UTF_8)
                }
            }
        } catch (e: Exception) {
            "(read logcat tail failed: ${e.message})"
        }
    }

    /**
     * dump 系统日志缓冲区（不按 pid 过滤）。
     * @param dumpCrashBuffer 是否先 dump crash 缓冲区（debuggerd/tombstone）
     */
    private fun dumpRecent(dumpCrashBuffer: Boolean, lines: Int): String {
        val sb = StringBuilder()
        if (dumpCrashBuffer) {
            sb.appendLine("--- buffer: crash ---")
            sb.append(runLogcat(arrayOf("logcat", "-d", "-b", "crash", "-v", "threadtime")))
            sb.appendLine()
        }
        sb.appendLine("--- buffers: main, system, crash (last $lines lines, no pid filter) ---")
        sb.append(
            runLogcat(
                arrayOf(
                    "logcat", "-d", "-v", "threadtime",
                    "-b", "main", "-b", "system", "-b", "crash",
                    "-t", lines.toString()
                )
            )
        )
        return sb.toString()
    }

    private fun runLogcat(cmd: Array<String>): String {
        return try {
            val proc = ProcessBuilder(*cmd).redirectErrorStream(true).start()
            val text = proc.inputStream.bufferedReader().readText()
            proc.waitFor()
            text
        } catch (e: Exception) {
            "(logcat dump failed: ${e.message})"
        }
    }

    /**
     * 启动后台日志采集线程：周期性 dump 系统日志并追加到临时文件。
     * 使用周期性 dump 而非常驻 logcat 进程，避免进程被杀后留下孤儿进程。
     * 不按 pid 过滤，保留 debuggerd/system 侧日志。
     */
    private fun startLogcatCapture(context: Context) {
        val appContext = context.applicationContext
        val tempLogcat = File(appContext.filesDir, LOGCAT_TEMP_FILE)
        // 截断旧文件（避免上次残留无限增长）
        if (tempLogcat.exists() && tempLogcat.length() > MAX_LOGCAT_FILE_SIZE) {
            tempLogcat.delete()
        }
        if (collectorRunning) return
        collectorRunning = true
        collectorThread = Thread({
            while (collectorRunning) {
                try {
                    val text = dumpRecent(dumpCrashBuffer = false, lines = DUMP_LINES)
                    if (text.isNotBlank()) {
                        tempLogcat.appendText(text)
                        // 环形缓冲：超过上限时只保留尾部
                        if (tempLogcat.length() > MAX_LOGCAT_FILE_SIZE) {
                            val tail = readTail(tempLogcat, MAX_LOGCAT_FILE_SIZE.toInt())
                            tempLogcat.writeText(tail)
                        }
                    }
                } catch (e: Exception) {
                    Log.w(TAG, "logcat collect failed: ${e.message}")
                }
                try {
                    Thread.sleep(COLLECT_INTERVAL_MS)
                } catch (e: InterruptedException) {
                    break
                }
            }
        }, "native-crash-logcat").apply { isDaemon = true; start() }
        Log.i(TAG, "Logcat collector started (file=${tempLogcat.absolutePath})")
    }

    /**
     * 记录当前生效的 vo+hwdec 组合，供下次启动判断「哪条渲染/解码路径导致崩溃」。
     * 按频道切换 vo/hwdec 时也会更新，保证崩溃时记录的是真实生效值。
     * 保留已有的 playing 与 start 标记，避免切换时把「播放中」「会话开始时间」冲掉。
     */
    fun setActiveDecode(context: Context, vo: String, hwdec: String) {
        try {
            val appContext = context.applicationContext
            val file = File(appContext.filesDir, SESSION_FILE)
            var playing = "0"
            var start = 0L
            try {
                if (file.exists()) {
                    val content = file.readText()
                    if (content.startsWith("true")) {
                        playing = content.substringAfter("playing=", "0").substringBefore("|").trim()
                        start = content.substringAfter("start=", "0").substringBefore("|").trim().toLongOrNull() ?: 0L
                    }
                }
            } catch (_: Throwable) {
            }
            if (start <= 0L) start = System.currentTimeMillis()
            file.writeText(
                "true|vo=$vo|hwdec=$hwdec|playing=${playing.ifEmpty { "0" }}|start=$start"
            )
        } catch (e: Exception) {
            Log.w(TAG, "setActiveDecode failed: ${e.message}")
        }
    }

    /**
     * 标记当前是否处于「播放中」。
     *
     * 崩溃判定只认「播放中异常退出」：按 Home 后进程被系统回收时播放早已停止，
     * 不应被当成硬解崩溃而拉黑硬解。
     *
     * 反向也必须成立：已经标过正常退出（false）的会话，如果之后又起播（画中画、回到前台、
     * 退出播放页后又点了播放），要重新标成活着的会话并补齐 vo/hwdec，否则这次播放中的
     * 原生崩溃会被当成「上次正常退出」——报告留下了、硬解却不拉黑，下次继续崩。
     */
    fun setPlaybackActive(context: Context, active: Boolean) {
        try {
            val appContext = context.applicationContext
            val file = File(appContext.filesDir, SESSION_FILE)
            if (!file.exists()) return
            val content = file.readText()
            val sessionAlive = content.startsWith("true")
            // 已正常退出（false）后不再标记空闲，避免把干净会话重新标成 alive
            if (!sessionAlive && !active) return
            var hwdec = content.substringAfter("hwdec=", "").substringBefore("|").trim()
            var vo = content.substringAfter("vo=", "").substringBefore("|").trim()
            val start = content.substringAfter("start=", "0").substringBefore("|").trim()
                .toLongOrNull()?.takeIf { it > 0L } ?: System.currentTimeMillis()
            if (vo.isEmpty() || hwdec.isEmpty()) {
                // 从 "false" 复活（或旧格式缺字段）时补齐当前生效的解码组合
                val (prefVo, prefHwdec) = currentDecodePrefs(appContext)
                if (vo.isEmpty()) vo = prefVo
                if (hwdec.isEmpty()) hwdec = prefHwdec
            }
            file.writeText(
                "true|vo=${vo.ifEmpty { "unknown" }}|hwdec=${hwdec.ifEmpty { "unknown" }}" +
                    "|playing=${if (active) 1 else 0}|start=$start"
            )
        } catch (e: Exception) {
            Log.w(TAG, "setPlaybackActive failed: ${e.message}")
        }
    }

    /** 当前生效的 vo / hwdec 设置；启动早期 UserPrefs 门面尚未 init，直接读 SharedPreferences */
    private fun currentDecodePrefs(context: Context): Pair<String, String> {
        val hwdec = try {
            prefs(context)
                .getString(PlayerSettingsStore.KEY_HWDEC, null)
                ?.takeIf { it.isNotEmpty() } ?: "unknown"
        } catch (e: Exception) {
            "unknown"
        }
        val vo = try {
            prefs(context)
                .getString(PlayerSettingsStore.KEY_VO, null)
                ?.takeIf { it.isNotEmpty() } ?: "unknown"
        } catch (e: Exception) {
            "unknown"
        }
        return vo to hwdec
    }

    /**
     * 标记本次会话为 "alive"（未正常退出），并记录当前 hwdec 设置与会话开始时间。
     * 下次启动时若此标记仍以 "true" 开头，说明上次没走正常退出流程，
     * 是否属于原生崩溃再按证据判定（ANR / 系统回收不会走到黑名单）。
     */
    private fun markSessionAlive(context: Context) {
        try {
            val (vo, hwdec) = currentDecodePrefs(context)

            // start= 记录会话开始时间（epoch 毫秒）：下次启动判定崩溃文件是否属于本次会话
            File(context.filesDir, SESSION_FILE).writeText(
                "true|vo=$vo|hwdec=$hwdec|playing=0|start=${System.currentTimeMillis()}"
            )
        } catch (e: Exception) {
            Log.w(TAG, "markSessionAlive failed: ${e.message}")
        }
    }

    /** 启动早期使用（UserPrefs 门面尚未 init） */
    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(UserPrefs.PREFS_NAME, Context.MODE_PRIVATE)

    /**
     * 标记正常退出（仅在进程真正退出时调用）。
     * 写入 "false"，下次启动时不会误报崩溃。
     *
     * 注意：Activity 因配置变化（深浅色/语言/字体缩放/密度）销毁时进程仍然存活，
     * 此时不得调用本方法，否则同进程内后续的 native 崩溃会被永久漏报。
     */
    fun markCleanExit(context: Context) {
        try {
            File(context.filesDir, SESSION_FILE).writeText("false")
            // 正常退出也留一条：下次启动看到「未正常退出但没有本条」才能确定是异常终止
            TraceLog.event("session", "会话正常退出")
        } catch (e: Exception) {
            Log.w(TAG, "markCleanExit failed: ${e.message}")
        }
    }

    /**
     * 获取所有崩溃报告文件列表（按修改时间降序，最新的在前）。
     */
    fun getCrashReports(context: Context): List<File> {
        return crashDirs(context)
            .asSequence()
            .flatMap { it.listFiles()?.asSequence() ?: emptySequence() }
            .filter { it.isFile && it.name.startsWith("crash_") }
            .sortedByDescending { it.lastModified() }
            .toList()
    }

    /**
     * 读取指定崩溃报告的内容。
     */
    fun readCrashReport(file: File): String {
        return try {
            file.readText()
        } catch (e: IOException) {
            "读取失败: ${e.message}"
        }
    }

    /**
     * 删除指定崩溃报告。
     */
    fun deleteCrashReport(file: File): Boolean {
        return file.delete()
    }

    /**
     * 清除所有崩溃报告。
     */
    fun clearAllCrashReports(context: Context) {
        crashDirs(context).forEach { dir ->
            dir.listFiles()?.filter { it.isFile }?.forEach { it.delete() }
        }
    }

    /**
     * 清理过旧的崩溃报告，只保留最近的 MAX_CRASH_FILES 条。
     */
    private fun cleanupOldCrashReports(crashDir: File) {
        val files = crashDir.listFiles()
            ?.filter { it.isFile && it.name.startsWith("crash_") }
            ?.sortedByDescending { it.lastModified() }
            ?: return
        if (files.size > MAX_CRASH_FILES) {
            files.drop(MAX_CRASH_FILES).forEach { it.delete() }
        }
    }

    private fun getAppVersion(context: Context): String {
        return try {
            val pm = context.packageManager
            val info = pm.getPackageInfo(context.packageName, 0)
            // longVersionCode 是 API 28 才有的，Android 8.0/8.1 回退到旧的 int 字段
            val code = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                info.longVersionCode
            } else {
                @Suppress("DEPRECATION")
                info.versionCode.toLong()
            }
            "${info.versionName} ($code)"
        } catch (e: Exception) {
            "unknown"
        }
    }
}
