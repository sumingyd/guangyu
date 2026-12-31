package com.iptv.scanner.editor.pro

import android.content.Context
import android.util.Log
import com.iptv.scanner.editor.pro.data.AppStorage
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import java.io.File

/**
 * 原生信号崩溃取证（SIGSEGV/SIGABRT/SIGBUS/SIGILL/SIGFPE/SIGTRAP）。
 *
 * 与 [NativeCrashLogger] 互补、不冲突：
 * - NativeCrashLogger 依赖后台 logcat + 系统 crash 缓冲区，崩溃后若 logcat 不可读或已被
 *   轮转就拿不到栈（盒子现场常见）；
 * - 这里在进程内直接装信号处理（libcrashhandler.so），崩溃瞬间把信号、fault 地址、
 *   寄存器与实时 backtrace 写到崩溃报告目录下的 crash_native_*.txt。
 *   目录与 app.log 同一个（[NativeCrashLogger.crashDir]），不再另往外部目录镜像第二份。
 *
 * handler 写完后会把信号交回系统默认处理，debuggerd/NativeCrashLogger 流程保持不变。
 * 文件以 crash_ 开头，可在「设置 > 崩溃日志」里直接看到。
 */
object NativeSignalHandler {
    private const val TAG = "NativeSignalHandler"

    @Volatile
    private var installed = false

    fun install(context: Context) {
        if (installed) return
        try {
            // 崩溃瞬间只能依赖 C 侧已保存好的绝对路径：目录必须在这里就备好，
            // 并挑一个「现在确实能写」的传下去，信号处理里不能再做任何 Kotlin 侧判断
            val dir = prepareCrashDir(context)
            System.loadLibrary("crashhandler")
            installed = nativeInstall(dir.absolutePath)
            Log.i(TAG, "native signal handler installed=$installed, dir=${dir.absolutePath}")
            TraceLog.event("native", "信号处理器安装结果 installed=$installed dir=${dir.absolutePath}")
        } catch (e: Throwable) {
            // 该 ABI 没有打进 libcrashhandler（如模拟器 x86）时静默跳过，不影响启动
            Log.w(TAG, "native signal handler unavailable: ${e.message}")
            // 容器里 so 加载失败很常见：必须让现场日志知道「native 崩溃没有取证能力」
            TraceLog.warn("native", "信号处理器不可用（native 崩溃将缺少 backtrace）: ${e.javaClass.simpleName}: ${e.message}")
        }
    }

    /**
     * 选一个当前就能写的崩溃报告目录：优先日志目录（与 app.log 同目录），
     * 不可写时回退到应用私有目录；两者都不可写时仍返回日志目录（C 侧 open 失败即放弃）。
     */
    private fun prepareCrashDir(context: Context): File {
        val candidates = NativeCrashLogger.crashDirs(context)
        for (dir in candidates) {
            if (AppStorage.isWritable(dir)) return dir
            TraceLog.warn("native", "崩溃报告目录不可写，改用下一个候选 dir=${dir.absolutePath}")
        }
        return candidates.first()
    }

    private external fun nativeInstall(dir: String): Boolean
}
