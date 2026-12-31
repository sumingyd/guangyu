package com.iptv.scanner.editor.pro

import android.util.Log
import coil.EventListener
import coil.ImageLoader
import coil.ImageLoaderFactory
import coil.disk.DiskCache
import coil.imageLoader
import coil.intercept.Interceptor
import coil.memory.MemoryCache
import coil.request.CachePolicy
import coil.request.ErrorResult
import coil.request.ImageRequest
import coil.request.ImageResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import com.chaquo.python.android.PyApplication
import com.iptv.scanner.editor.pro.data.GithubProxy
import com.iptv.scanner.editor.pro.data.GithubProxyRuntime
import com.iptv.scanner.editor.pro.data.LogoFailureReporter
import com.iptv.scanner.editor.pro.diagnostics.DeviceProfile
import com.iptv.scanner.editor.pro.diagnostics.MainThreadWatchdog
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import org.acra.ACRA
import org.acra.config.CoreConfigurationBuilder
import org.acra.data.StringFormat
import java.io.File

/**
 * 自定义 Application 类，继承 Chaquopy 的 [PyApplication]。
 *
 * 职责：
 * 1. 调用 super.onCreate() 完成 Chaquopy Python 初始化
 * 2. 初始化 ACRA（Java 异常崩溃捕获）
 * 3. 初始化 NativeCrashLogger（native SIGSEGV 崩溃捕获）
 * 4. 配置 Coil ImageLoader（台标缓存上限 50MB + 磁盘缓存 100MB）
 * 5. 内存压力处理：onTrimMemory 回调低内存时清理缓存
 * 6. 崩溃报告检测：启动时检查上次崩溃报告并提示用户
 *
 * 崩溃报告路径：
 * - Java 异常：getFilesDir()/ACRA/（ACRA 管理）
 * - Native 崩溃：日志目录（与 app.log 同目录，由 NativeCrashLogger 管理）
 */
class IptvApplication : PyApplication(), ImageLoaderFactory {

    companion object {
        private const val TAG = "IptvApplication"

        /** Coil 内存缓存上限（bytes），约 50MB */
        private const val COIL_MEMORY_CACHE_BYTES = 50L * 1024 * 1024

        /** Coil 磁盘缓存上限（bytes），约 100MB */
        private const val COIL_DISK_CACHE_BYTES = 100L * 1024 * 1024

        /** Coil 请求参数键：记录被加速代理改写前的原始台标 URL */
        private const val GITHUB_PROXY_ORIGINAL_URL_PARAM = "github_proxy_original_url"

        /** app.log 轮转备份份数：与 core/log_manager.py 的 backup_count 一致（app.log.1~.5） */
        private const val LOG_ROTATION_BACKUPS = 5

        /** volatile 标记：上次崩溃报告路径，供 UI 检测并提示用户 */
        @Volatile
        var lastCrashReportPath: String? = null
            private set
    }

    /**
     * app.log 头部补一行构建标识：现场只有日志文件时，必须先能确认是哪个提交的包。
     * 设备/ABI/硬解能力由 DeviceProfile 单独记一行（[device] 标签）。
     */
    private fun logBuildInfo() {
        try {
            val info = packageManager.getPackageInfo(packageName, 0)
            val code = if (android.os.Build.VERSION.SDK_INT >= 28) {
                info.longVersionCode
            } else {
                @Suppress("DEPRECATION")
                info.versionCode.toLong()
            }
            TraceLog.event(
                "build",
                "versionName=${info.versionName} versionCode=$code " +
                    "git=${BuildConfig.GIT_HASH} applicationId=$packageName " +
                    "device=${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL} " +
                    "android=${android.os.Build.VERSION.RELEASE}(API ${android.os.Build.VERSION.SDK_INT}) " +
                    "abis=${android.os.Build.SUPPORTED_ABIS.joinToString(",")}"
            )
        } catch (t: Throwable) {
            Log.w(TAG, "logBuildInfo failed: ${t.message}")
        }
    }

    override fun onCreate() {
        super.onCreate()

        // 关键事件落盘（app.log）：必须在其他初始化之前，后续任何一步失败都能留下记录
        TraceLog.init(this)
        logBuildInfo()
        // 主线程卡顿看门狗：现场没有 adb，卡顿必须自己落到 app.log
        MainThreadWatchdog.install()

        // 本地 content:// 媒体以 fd 直接交给 mpv（零拷贝），需要进程级 Context
        com.iptv.scanner.editor.pro.player.LocalMediaStreams.init(this)

        // 探针取帧的设备级策略：记住「这台设备的 ImageReader 拿不到可读画面」，
        // 下次直接走 MMR 回退（现场 c2.qti 上私有格式缓冲会让 getPlanes 直接 abort 进程）
        com.iptv.scanner.editor.pro.player.probe.ProbeFramePolicy.init(this)

        // 拷贝 AV3A(Audio Vivid) 解码器运行时模型到 filesDir
        // libavs3a_decoder 初始化时会 fopen("model.bin")，找不到会初始化失败，
        // 其 C 层回退路径固定为 /data/data/<pkg>/files/model.bin
        copyAv3aModelIfNeeded()

        // 初始化 ACRA（Java 异常崩溃捕获）
        try {
            val config = CoreConfigurationBuilder()
                .withBuildConfigClass(BuildConfig::class.java)
                .withReportFormat(StringFormat.JSON)
            ACRA.init(this, config)
            Log.i(TAG, "ACRA initialized")
        } catch (e: Exception) {
            Log.e(TAG, "ACRA initialization failed", e)
            TraceLog.warn("startup", "ACRA 初始化失败: ${e.javaClass.simpleName}: ${e.message}")
        }

        // Java 未捕获异常也要进 app.log：ACRA 只写自己的报告目录，用户导出的日志里看不到
        installUncaughtExceptionTracer()

        // 初始化原生崩溃日志收集（SIGSEGV 等）
        try {
            NativeCrashLogger.init(this)
            Log.i(TAG, "NativeCrashLogger initialized")
        } catch (e: Exception) {
            Log.e(TAG, "NativeCrashLogger initialization failed", e)
        }

        // 直写 Surface 起播兜底：上次用 mediacodec_embed 起播没撑到首帧就没了，
        // 判定该组合在这台设备不可用，拉黑组合并回退 gpu+软解，避免崩溃循环。
        try {
            // recoverPendingEmbedSession 依赖 lateinit 的 playerSettingsStore；
            // AppViewModel 的 UserPrefs.init 晚于 Application.onCreate，这里必须先初始化，
            // 否则异常被吞、直写 Surface 崩溃兜底永远不生效。
            val prefs = com.iptv.scanner.editor.pro.data.UserPrefs.getInstance()
            prefs.init(this)
            prefs.recoverPendingEmbedSession()
        } catch (e: Exception) {
            Log.w(TAG, "recoverPendingEmbedSession failed: ${e.message}")
        }

        // 原生信号 handler：崩溃瞬间把 backtrace 直接写到崩溃报告目录（与 app.log 同目录，不依赖 logcat）
        try {
            NativeSignalHandler.install(this)
        } catch (e: Exception) {
            Log.e(TAG, "NativeSignalHandler initialization failed", e)
        }

        // 检查上次崩溃报告
        checkLastCrashReport()

        // 设备能力快照（异步、每次进程一次）：机型/ABI/GLES/硬解能力，用于判断
        // 「容器或转译层缺能力」与「代码问题」，避免现场日志里没有设备信息
        DeviceProfile.logOnce(this)

        // 本次启用的诊断项清单：现场只拿到 app.log 时，先确认这一版到底采了什么
        TraceLog.event(
            "diag",
            "诊断项 diagnostics=${BuildConfig.DIAG_ENABLED} debug=${BuildConfig.DEBUG} " +
                "git=${BuildConfig.GIT_HASH} " +
                (if (BuildConfig.DIAG_ENABLED) {
                    "mpv-main-violation=on mpv-io-stall=on playback-stall=on probe-slow-read=on " +
                        "hlg-badge-trace=on(tv|split|touch) hlg-raw-value=on hlg-cache-hit=on " +
                        "filter-verify=on loadfile-cost=on thumb-capture=on end-file=on"
                } else {
                    "mpv-main-violation=off mpv-io-stall=off playback-stall=off " +
                        "probe-slow-read=on hlg-badge-trace=on hlg-raw-value=on hlg-cache-hit=on " +
                        "filter-verify=on loadfile-cost=on thumb-capture=on end-file=on"
                }) + " native-lock-owner=unavailable"
        )
    }

    /**
     * 包装默认未捕获异常处理器：先同步写一条 app.log，再交给原处理器（ACRA）。
     * 用同步写，保证进程被杀前日志已经落盘。
     */
    private fun installUncaughtExceptionTracer() {
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            try {
                TraceLog.errorBlocking(
                    "crash",
                    "Java 未捕获异常 thread=${thread.name}",
                    throwable
                )
            } catch (_: Throwable) {
            }
            previous?.uncaughtException(thread, throwable)
        }
    }

    // -----------------------------------------------------------------
    // AV3A 解码模型：assets/model.bin → filesDir/model.bin
    //
    // mpv-android-avs 的 libavs3a_decoder.so 在 Avs3AllocDecoder() 内部
    // 通过 fopen("model.bin") 读取模型，其 C 层回退目录固定为
    // /data/data/<pkg>/files。应用启动时从 assets 拷贝一份过去，
    // 文件已存在且大小一致时跳过（升级 APK 后大小变化会自动覆盖）。
    // -----------------------------------------------------------------
    private fun copyAv3aModelIfNeeded() {
        try {
            val model = File(filesDir, "model.bin")
            val tmp = File(filesDir, "model.bin.tmp")
            assets.open("model.bin").use { input ->
                tmp.outputStream().use { output -> input.copyTo(output) }
            }
            if (model.exists() && model.length() == tmp.length()) {
                tmp.delete()
                Log.d(TAG, "AV3A model.bin already up to date")
                return
            }
            if (model.exists() && !model.delete()) {
                throw java.io.IOException("cannot replace stale model.bin")
            }
            if (!tmp.renameTo(model)) {
                throw java.io.IOException("rename model.bin.tmp failed")
            }
            Log.i(TAG, "AV3A model.bin copied to filesDir (${model.length()} bytes)")
            TraceLog.event("dependency", "AV3A model.bin 就绪 bytes=${model.length()}")
        } catch (e: Exception) {
            // assets 中无 model.bin（旧版构建流程）或拷贝失败：
            // 仅影响 AV3A 音频解码，不阻塞应用启动
            Log.w(TAG, "copyAv3aModelIfNeeded failed (AV3A audio unavailable)", e)
            TraceLog.warn("dependency", "AV3A model.bin 不可用: ${e.javaClass.simpleName}: ${e.message}")
        }
    }

    // -----------------------------------------------------------------
    // Coil ImageLoader 工厂：自定义内存/磁盘缓存上限 + 台标预加载策略
    //
    // 默认 Coil 内存缓存为可用内存的 25%，对于台标密集的频道列表可能不够。
    // 这里设置固定 50MB 内存缓存 + 100MB 磁盘缓存，并启用内存和磁盘缓存。
    //
    // 台标预加载策略：通过 Coil 的 crossfade + 磁盘缓存实现。
    // 频道列表滚动时 AsyncImage 自动使用缓存，首次加载后后续命中缓存。
    // -----------------------------------------------------------------
    @OptIn(ExperimentalCoroutinesApi::class)
    override fun newImageLoader(): ImageLoader {
        return ImageLoader.Builder(this)
            .crossfade(true)
            .crossfade(200)
            // 图片下载/解码各用独立且限流的池，避免台标把订阅刷新、EPG 解析的 IO 挤满
            .fetcherDispatcher(Dispatchers.IO.limitedParallelism(4))
            .decoderDispatcher(Dispatchers.IO.limitedParallelism(2))
            // 台标等 GitHub 图片同样按用户选择的加速代理加载
            .components {
                add(object : Interceptor {
                    override suspend fun intercept(chain: Interceptor.Chain): ImageResult {
                        val data = chain.request.data
                        if (GithubProxyRuntime.enabled && data is String &&
                            GithubProxy.isGithubUrl(data)) {
                            val rewritten = GithubProxy.rewrite(
                                data,
                                GithubProxyRuntime.enabled,
                                GithubProxyRuntime.proxy
                            )
                            if (rewritten != data) {
                                // 原始 URL 随请求带上：加载失败时按原始地址上报，
                                // 才能命中 Python 端以原始台标地址为键的失败缓存
                                return chain.proceed(
                                    chain.request.newBuilder()
                                        .data(rewritten)
                                        .setParameter(GITHUB_PROXY_ORIGINAL_URL_PARAM, data)
                                        .build()
                                )
                            }
                        }
                        return chain.proceed(chain.request)
                    }
                })
            }
            // 台标图片加载失败（404/空/解码失败）回传 Python，按来源优先级切下一级
            .eventListener(object : EventListener {
                override fun onError(request: ImageRequest, result: ErrorResult) {
                    // 优先上报改写前的原始 URL（代理开启时 request.data 已是加速地址），
                    // 与 PC 端 logo_cache_service 的行为保持一致
                    val original = request.parameters.value<String>(
                        GITHUB_PROXY_ORIGINAL_URL_PARAM
                    )
                    if (original != null) {
                        // 走代理时失败无法区分“代理故障”和“台标本身失效”：
                        // 若按原始 URL 记为失败，Python 侧会缓存 24 小时，代理恢复后
                        // 台标仍长期空白。这里只记录日志，不写失败缓存。
                        Log.d(TAG, "logo load failed via github proxy, skip failure cache: $original")
                    } else {
                        (request.data as? String)?.let { LogoFailureReporter.report(it) }
                    }
                }
            })
            // 内存缓存：50MB 上限
            .memoryCache {
                MemoryCache.Builder(this)
                    .maxSizeBytes(COIL_MEMORY_CACHE_BYTES.toInt())
                    .build()
            }
            // 磁盘缓存：100MB 上限，存放在 cacheDir/coil 目录
            .diskCache {
                DiskCache.Builder()
                    .directory(File(cacheDir, "coil_cache"))
                    .maxSizeBytes(COIL_DISK_CACHE_BYTES)
                    .build()
            }
            // 允许内存和磁盘缓存
            .memoryCachePolicy(CachePolicy.ENABLED)
            .diskCachePolicy(CachePolicy.ENABLED)
            .respectCacheHeaders(false)
            .build()
    }

    // -----------------------------------------------------------------
    // 内存压力处理：onTrimMemory 回调
    //
    // Android 系统在内存不足时调用 onTrimMemory，应用应释放非关键资源。
    //
    // 处理策略：
    // - TRIM_MEMORY_RUNNING_LOW：清空 Coil 内存缓存
    // - TRIM_MEMORY_RUNNING_CRITICAL：清空 Coil 内存缓存 + 缩略图缓存
    // - TRIM_MEMORY_MODERATE / TRIM_MEMORY_COMPLETE：清空所有缓存 + 释放副播放器
    //
    // 通过单例 ViewModel 的 onTrimMemoryRequested 回调通知 ViewModel 释放资源。
    // -----------------------------------------------------------------
    private var trimMemoryCallback: ((Int) -> Unit)? = null

    fun setTrimMemoryCallback(callback: (Int) -> Unit) {
        trimMemoryCallback = callback
    }

    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        Log.i(TAG, "onTrimMemory: level=$level")

        when (level) {
            TRIM_MEMORY_RUNNING_LOW -> {
                // 系统内存低：清空 Coil 内存缓存
                val loader = applicationContext.imageLoader
                loader.memoryCache?.clear()
                Log.i(TAG, "onTrimMemory: cleared Coil memory cache (RUNNING_LOW)")
            }
            TRIM_MEMORY_RUNNING_CRITICAL -> {
                // 系统内存严重不足：清空所有内存缓存
                val loader = applicationContext.imageLoader
                loader.memoryCache?.clear()
                Log.w(TAG, "onTrimMemory: cleared Coil memory cache (RUNNING_CRITICAL)")
                TraceLog.warn("memory", "系统内存紧张（RUNNING_CRITICAL），已清空内存缓存")
            }
            TRIM_MEMORY_MODERATE, TRIM_MEMORY_COMPLETE -> {
                // 应用在后台且系统需要回收内存：只清内存缓存。清磁盘缓存会导致
                // 回到前台后首页台标全量重下，低内存设备反而更慢。
                val loader = applicationContext.imageLoader
                loader.memoryCache?.clear()
                Log.w(TAG, "onTrimMemory: cleared memory cache (level=$level)")
                // 后台低内存回收不是硬解崩溃：把播放标记清掉，
                // 避免下次启动把系统回收误判成 MediaCodec 崩溃而拉黑硬解。
                // 但只在「没有播放会话」时清：画中画/后台继续出声时播放还在跑，
                // 这里清掉会让随后真正的硬解崩溃被当成空闲崩溃，报告留下了却不拉黑。
                if (com.iptv.scanner.editor.pro.ui.PlaybackScanGate.isPaused()) {
                    Log.i(TAG, "onTrimMemory: level=$level playback session active, keep playing flag")
                    TraceLog.warn("memory", "后台内存回收回调 level=$level（仍在播放会话中，保留播放标记）")
                } else {
                    NativeCrashLogger.setPlaybackActive(this, false)
                    // 容器/低内存设备上进程常在这里被回收：留一条记录区分「被杀」与「崩溃」
                    TraceLog.warn("memory", "后台内存回收回调 level=$level（播放标记已置为未播放）")
                }
            }
        }

        // 通知 ViewModel 释放副播放器等资源
        trimMemoryCallback?.invoke(level)
    }

    // -----------------------------------------------------------------
    // 崩溃报告检测：启动时检查上次是否有崩溃报告
    //
    // 检查路径：
    // - ACRA 报告目录：getFilesDir()/ACRA/
    // - Native 崩溃报告：日志目录（与 app.log 同目录），另含写入失败时的私有回退目录
    //
    // 如果找到崩溃报告，保存路径到 lastCrashReportPath，
    // AppViewModel 初始化后检测此字段并提示用户。
    // -----------------------------------------------------------------
    private fun checkLastCrashReport() {
        try {
            // 检查 ACRA 报告
            val acraDir = File(filesDir, "ACRA")
            if (acraDir.exists()) {
                val reports = acraDir.listFiles { f ->
                    f.isFile && (f.name.endsWith(".json") || f.name.endsWith(".stacktrace"))
                }
                if (reports != null && reports.isNotEmpty()) {
                    // 按最后修改时间排序，取最新的
                    val latest = reports.maxByOrNull { it.lastModified() }
                    if (latest != null) {
                        lastCrashReportPath = latest.absolutePath
                        Log.w(TAG, "Last crash report found: ${latest.name}")
                    }
                }
            }

            // 检查 Native 崩溃报告（日志目录 + 写入失败时的私有回退目录）
            if (lastCrashReportPath == null) {
                val latest = NativeCrashLogger.crashDirs(this)
                    .asSequence()
                    .flatMap { dir -> dir.listFiles()?.asSequence() ?: emptySequence() }
                    .filter { it.isFile && it.name.endsWith(".txt") }
                    .maxByOrNull { it.lastModified() }
                if (latest != null) {
                    lastCrashReportPath = latest.absolutePath
                    Log.w(TAG, "Last native crash report found: ${latest.name}")
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "checkLastCrashReport failed", e)
        }
    }

    /** 标记崩溃报告为已处理（用户查看或忽略后调用） */
    fun markCrashReportHandled() {
        lastCrashReportPath = null
    }

    /** 导出崩溃报告到指定目录（用户分享日志时调用） */
    fun exportCrashReports(destDir: File): Int {
        var count = 0
        try {
            // 复制 ACRA 报告
            val acraDir = File(filesDir, "ACRA")
            if (acraDir.exists()) {
                acraDir.listFiles()?.forEach { f ->
                    if (f.isFile) {
                        f.copyTo(File(destDir, "acra_${f.name}"), overwrite = true)
                        count++
                    }
                }
            }
            // 复制 Native 崩溃报告（日志目录 + 写入失败时的私有回退目录）
            NativeCrashLogger.crashDirs(this).forEach { nativeDir ->
                nativeDir.listFiles()?.forEach { f ->
                    if (f.isFile) {
                        f.copyTo(File(destDir, "native_${f.name}"), overwrite = true)
                        count++
                    }
                }
            }
            // 复制 app.log 与轮转文件：只拷 app.log 会丢掉更早一段，
            // 现场最常见的就是「刚轮转过，崩溃前的那段在 app.log.1 里」
            val appLogCandidates = listOf(
                com.iptv.scanner.editor.pro.data.AppStorage.logFile(this),
                File(filesDir, "ISEP/app.log")
            )
            val appLog = appLogCandidates.firstOrNull { it.exists() }
            if (appLog != null) {
                copyLogWithRotation(appLog, destDir)
                count++
            }
        } catch (e: Exception) {
            Log.e(TAG, "exportCrashReports failed", e)
        }
        return count
    }

    /**
     * 复制 app.log 及其轮转文件（app.log.1~app.log.5），并写说明标注轮转关系。
     *
     * 单文件超过 5MB 时轮转：app.log 是最新一段，app.log.1 是紧邻的上一段，
     * 序号越大时间越早。只拷 app.log 会在「刚轮转过」的现场丢掉崩溃前那段。
     */
    private fun copyLogWithRotation(appLog: File, destDir: File) {
        val copied = mutableListOf<String>()
        try {
            appLog.copyTo(File(destDir, "app.log"), overwrite = true)
            copied.add("app.log")
        } catch (e: Exception) {
            Log.w(TAG, "export app.log failed: ${e.message}")
        }
        val srcDir = appLog.parentFile
        if (srcDir != null) {
            for (i in 1..LOG_ROTATION_BACKUPS) {
                val rotated = File(srcDir, "app.log.$i")
                if (!rotated.exists()) continue
                try {
                    rotated.copyTo(File(destDir, "app.log.$i"), overwrite = true)
                    copied.add("app.log.$i")
                } catch (e: Exception) {
                    Log.w(TAG, "export ${rotated.name} failed: ${e.message}")
                }
            }
        }
        if (copied.size <= 1) return
        val stamp = java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss", java.util.Locale.US)
            .format(java.util.Date())
        val note = buildString {
            appendLine("日志文件说明（导出时间 $stamp）")
            appendLine("来源目录：${srcDir?.absolutePath ?: ""}")
            appendLine()
            appendLine("app.log    最新一段（导出时正在写入）")
            if ("app.log.1" in copied) appendLine("app.log.1  紧邻的上一段")
            val older = (2..LOG_ROTATION_BACKUPS).filter { "app.log.$it" in copied }
            if (older.isNotEmpty()) {
                appendLine("app.log.${older.first()}" +
                    (if (older.size > 1) "~app.log.${older.last()}" else "") +
                    "  更早的段（序号越大时间越早）")
            }
            appendLine()
            appendLine("轮转规则：单文件超过 5MB 时轮转，最多保留 $LOG_ROTATION_BACKUPS 份备份。")
            appendLine("查看顺序：先看 app.log，不够再按 app.log.1、app.log.2 往前翻。")
        }
        try {
            File(destDir, "日志文件说明.txt").writeText(note)
        } catch (e: Exception) {
            Log.w(TAG, "export log note failed: ${e.message}")
        }
    }
}
