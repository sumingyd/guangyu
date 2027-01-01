package com.iptv.scanner.editor.pro.data

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings
import android.util.Log
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import java.io.File

/**
 * Android 数据目录解析：共享存储 /sdcard/GuangYu 优先，不可用时回退应用私有目录。
 *
 * 目录结构（根目录下固定五类）：
 * ```
 * GuangYu/
 * ├── config/   配置（config.ini、订阅、断点、书签、映射）
 * ├── logs/     日志（app.log、迁移记录）
 * ├── cache/    缓存（台标、缩略图、截图、字幕、EPG）
 * ├── data/     长期数据（收藏、播放历史）
 * └── exports/  导出（M3U、EPG、备份、切片）
 * ```
 *
 * 共享目录需要 Android 11+ 的「所有文件访问」权限（MANAGE_EXTERNAL_STORAGE），
 * Android 10 及以下需要 WRITE_EXTERNAL_STORAGE 运行时权限；未授权时自动回退到
 * getExternalFilesDir()/GuangYu，覆盖安装不丢失，但文件管理器看不到。
 *
 * 注意：Python 端（utils/app_paths.py）以同一套规则解析路径，本对象只负责
 * 权限判定、候选路径与界面入口，实际生效路径以 Python 回报的 get_storage_info 为准。
 */
object AppStorage {
    private const val TAG = "AppStorage"

    const val DIR_NAME = "GuangYu"
    const val SUB_CONFIG = "config"
    const val SUB_LOGS = "logs"
    const val SUB_CACHE = "cache"
    const val SUB_DATA = "data"
    const val SUB_EXPORTS = "exports"

    val SUB_DIRS = listOf(SUB_CONFIG, SUB_LOGS, SUB_CACHE, SUB_DATA, SUB_EXPORTS)

    /** 共享存储根目录 /sdcard/GuangYu */
    @Suppress("DEPRECATION")
    fun publicRoot(): File =
        File(Environment.getExternalStorageDirectory(), DIR_NAME)

    /** 应用私有根目录 Android/data/<包名>/files/GuangYu */
    fun privateRoot(context: Context): File {
        val base = context.getExternalFilesDir(null) ?: context.filesDir
        return File(base, DIR_NAME)
    }

    /** 所有文件访问权限（Android 11+）或旧版写外部存储权限是否已授予 */
    fun hasStoragePermission(context: Context): Boolean {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Environment.isExternalStorageManager()
            } else {
                context.checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE) ==
                    android.content.pm.PackageManager.PERMISSION_GRANTED
            }
        } catch (e: Exception) {
            Log.w(TAG, "hasStoragePermission failed: ${e.message}")
            false
        }
    }

    /** 目录是否真实可写（权限声明与实际挂载可能不一致，必须写探针验证） */
    fun isWritable(dir: File): Boolean {
        return try {
            if (!dir.exists() && !dir.mkdirs()) {
                TraceLog.warnThrottled(
                    "storage", "mkdir:${dir.absolutePath}",
                    "创建目录失败（权限/只读挂载？）: ${dir.absolutePath}"
                )
                return false
            }
            val probe = File(dir, ".write_probe")
            probe.writeText("")
            probe.delete()
            true
        } catch (e: Exception) {
            TraceLog.warnThrottled(
                "storage", "writable:${dir.absolutePath}",
                "写探针失败 ${dir.absolutePath}: ${e.javaClass.simpleName}: ${e.message?.take(200)}"
            )
            false
        }
    }

    /** 当前实际使用的根目录：共享目录可写则用共享，否则用私有目录 */
    fun activeRoot(context: Context): File {
        val public = publicRoot()
        val granted = hasStoragePermission(context)
        if (granted && isWritable(public)) return public
        // 数据目录回退是"设置写到哪"的根因：不记录就只能看到"配置没保存"
        if (!granted) {
            TraceLog.warnThrottled(
                "storage", "permission",
                "未授予共享存储权限，数据目录回退到应用私有目录: ${privateRoot(context).absolutePath}"
            )
        } else {
            TraceLog.warnThrottled(
                "storage", "fallback:${public.absolutePath}",
                "共享目录不可写，数据目录回退到应用私有目录: ${privateRoot(context).absolutePath}"
            )
        }
        return privateRoot(context)
    }

    /**
     * 轻量根目录判定：只看权限状态，不做写探针。
     *
     * 供「每次写日志前校验目标是否还指向同一个根」使用：写探针要先 stat + 建文件 + 删除，
     * 每写一行都做一次会把日志变成 IO 抖动源。权限状态变化（用户刚授权/被回收）在这里
     * 一定能看出来，真正的可写探测留给 [activeRoot] 重新解析时做一次。
     */
    fun rootHint(context: Context): File =
        if (hasStoragePermission(context)) publicRoot() else privateRoot(context)

    /** 当前是否使用共享目录（文件管理器可见） */
    fun isUsingShared(context: Context): Boolean =
        activeRoot(context).absolutePath == publicRoot().absolutePath

    fun configDir(context: Context) = File(activeRoot(context), SUB_CONFIG)
    fun logsDir(context: Context) = File(activeRoot(context), SUB_LOGS)
    fun cacheDir(context: Context) = File(activeRoot(context), SUB_CACHE)
    fun dataDir(context: Context) = File(activeRoot(context), SUB_DATA)
    fun exportDir(context: Context) = File(activeRoot(context), SUB_EXPORTS)

    /** 日志文件路径（Python 与 Kotlin 共用同一位置） */
    fun logFile(context: Context) = File(logsDir(context), "app.log")

    /**
     * 导出文件目标：共享目录可用时返回 GuangYu/exports 下的 File；
     * 不可用时返回 null，调用方继续走 MediaStore Downloads（保证用户仍能拿到文件）。
     */
    fun exportFile(context: Context, filename: String): File? {
        if (!isUsingShared(context)) return null
        val dir = exportDir(context)
        if (!dir.exists() && !dir.mkdirs()) return null
        return File(dir, filename)
    }

    /** 把所有子目录建好（幂等） */
    fun ensureLayout(context: Context): File {
        val root = activeRoot(context)
        SUB_DIRS.forEach { File(root, it).mkdirs() }
        return root
    }

    /** 共享存储权限设置页的跳转级别：从最贴合的页面到最通用的页面依次尝试 */
    enum class StorageSettingsTarget {
        /** 「所有文件访问」应用专属页（手机 Android 11+ 的正常落点） */
        ALL_FILES_APP,

        /** 应用详情页：Android TV 的设置应用通常只认这一页 */
        APP_DETAILS,

        /** 「所有文件访问」列表页 */
        ALL_FILES_LIST,

        /** 存储设置页 */
        STORAGE,

        /** 系统设置首页 */
        SETTINGS_HOME,

        /** 一级都打不开，只能给手动指引 */
        NONE
    }

    // Settings 里没有公开常量，这里直接写系统 action（TV/手机上都是同一个字符串）
    private const val ACTION_INTERNAL_STORAGE_SETTINGS = "android.settings.INTERNAL_STORAGE_SETTINGS"

    /**
     * 打开共享存储权限设置页：按候选链逐级探测可解析再跳。
     *
     * 电视设置应用（Sony BRAVIA 的 com.android.tv.settings）不实现
     * MANAGE_APP_ALL_FILES_ACCESS_PERMISSION 与 MANAGE_ALL_FILES_ACCESS_PERMISSION，
     * 直接 startActivity 只会抛 ActivityNotFoundException（logcat 里是
     * "No Activity found to handle Intent"）。先探测再跳，才有机会落到应用详情页
     * 或设置首页；一级都探测不到时返回 [StorageSettingsTarget.NONE]，由调用方给手动指引。
     */
    fun openStoragePermissionSettings(context: Context): StorageSettingsTarget {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return StorageSettingsTarget.NONE
        val pkgUri = Uri.parse("package:${context.packageName}")
        val candidates = listOf(
            StorageSettingsTarget.ALL_FILES_APP to
                Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, pkgUri),
            StorageSettingsTarget.APP_DETAILS to
                Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, pkgUri),
            StorageSettingsTarget.ALL_FILES_LIST to
                Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION),
            StorageSettingsTarget.STORAGE to
                Intent(ACTION_INTERNAL_STORAGE_SETTINGS),
            StorageSettingsTarget.SETTINGS_HOME to
                Intent(Settings.ACTION_SETTINGS)
        )
        for ((target, intent) in candidates) {
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            val resolved = resolveSettingsTarget(context, intent)
            if (resolved == null) {
                // Android 11+ 的包可见性可能让探测看不到设置应用（探测为空不等于页面不存在），
                // 所以探测为空时仍试一次；只有真的抛异常才进入下一级。
                Log.i(TAG, "探测不到设置页 $target，仍尝试一次")
            }
            try {
                context.startActivity(intent)
                Log.i(TAG, "权限设置页已跳转: $target -> ${resolved ?: "未探测到"}")
                return target
            } catch (e: Exception) {
                Log.w(TAG, "权限设置页启动失败 $target -> ${resolved ?: "未探测到"}: ${e.javaClass.simpleName}: ${e.message}")
            }
        }
        Log.w(TAG, "权限设置页全部不可用，改为手动指引")
        return StorageSettingsTarget.NONE
    }

    /** 探测设置页是否真有 activity 可接；frameworkpackagestubs 的桩页面点了等于打不开 */
    private fun resolveSettingsTarget(context: Context, intent: Intent): String? {
        val info = try {
            context.packageManager.resolveActivity(intent, 0)?.activityInfo
        } catch (e: Exception) {
            Log.w(TAG, "resolveActivity 失败: ${e.message}")
            null
        } ?: return null
        if (info.packageName.contains("frameworkpackagestubs", ignoreCase = true) ||
            info.name.contains("Stub", ignoreCase = true)
        ) {
            Log.i(TAG, "跳过系统桩设置页: ${info.packageName}/${info.name}")
            return null
        }
        return "${info.packageName}/${info.name}"
    }

    /**
     * 一级设置页都打不开时的手动指引（标题 + 说明）。
     *
     * 电视上确实没有「所有文件访问」页面，必须告诉用户去哪个菜单找，
     * 或者干脆换一条不需要该权限的导入路径。
     */
    fun storagePermissionManualHint(context: Context): Pair<String, String> {
        val appName = try {
            context.applicationInfo.loadLabel(context.packageManager).toString()
        } catch (e: Exception) {
            "本应用"
        }
        val detail = "打开系统设置 → 应用 → 找到「$appName」→ 权限，允许存储访问。" +
            "设备上没有这一项时，改用「添加订阅源」粘贴 M3U 地址导入，不需要文件权限。"
        return "请手动授予权限" to detail
    }

    /** 用系统文件管理器打开目录；设备无可用文件管理器时返回 false */
    fun openDirectory(context: Context, dir: File): Boolean {
        if (!dir.exists() && !dir.mkdirs()) return false
        // DocumentsUI 的 primary 卷路径格式：document/primary%3AGuangYu
        val relative = dir.absolutePath
            .removePrefix(Environment.getExternalStorageDirectory().absolutePath)
            .trimStart('/')
        val uri = Uri.parse(
            "content://com.android.externalstorage.documents/document/primary%3A" +
                Uri.encode(relative)
        )
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "vnd.android.document/directory")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        return try {
            context.startActivity(intent)
            true
        } catch (e: Exception) {
            Log.w(TAG, "openDirectory failed: ${e.message}")
            false
        }
    }

    /** 重启应用（切换数据目录后需要重新初始化 Python 侧路径常量） */
    fun restartApp(context: Context) {
        try {
            val intent = context.packageManager.getLaunchIntentForPackage(context.packageName)
                ?: return
            intent.addFlags(
                Intent.FLAG_ACTIVITY_NEW_TASK or
                    Intent.FLAG_ACTIVITY_CLEAR_TOP or
                    Intent.FLAG_ACTIVITY_CLEAR_TASK
            )
            context.startActivity(intent)
            Runtime.getRuntime().exit(0)
        } catch (e: Exception) {
            Log.e(TAG, "restartApp failed", e)
        }
    }
}
