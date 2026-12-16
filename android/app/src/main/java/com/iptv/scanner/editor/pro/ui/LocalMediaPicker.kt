package com.iptv.scanner.editor.pro.ui

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.Log
import androidx.activity.result.contract.ActivityResultContract

/**
 * 选择单个本地媒体文件，并申请「可持久化」的读权限。
 *
 * 与 [androidx.activity.result.contract.ActivityResultContracts.OpenDocument] 的差别只有一点：
 * Intent 里带上 [Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION]。
 * 只有带上这个标志，回调里才能对该 URI 调用
 * [android.content.ContentResolver.takePersistableUriPermission]，
 * 否则进程重启/设备重启后授权消失，频道里的 content:// 条目就变成死链。
 *
 * 注意：ActivityResultContracts.OpenDocument 无法把返回 Intent 的 flags 透出给调用方，
 * 所以这里必须自定义 contract，不能继续用系统自带的那份。
 */
internal class OpenDocumentPersistable :
    ActivityResultContract<Array<String>, Uri?>() {

    override fun createIntent(context: Context, input: Array<String>): Intent {
        return Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            putExtra(Intent.EXTRA_MIME_TYPES, input)
            addFlags(
                Intent.FLAG_GRANT_READ_URI_PERMISSION or
                    Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
            )
        }
    }

    override fun parseResult(resultCode: Int, intent: Intent?): Uri? {
        if (resultCode != Activity.RESULT_OK) return null
        return intent?.data
    }
}

/**
 * 为刚选中的 content:// 文件申请长期读权限。
 *
 * - 通过本应用的 [OpenDocumentPersistable] 选择时一定成功；
 * - 外部应用「用其他应用打开」送进来的 URI 没有 persistable 标志，
 *   这里会抛 SecurityException，属于预期情况（本次会话内仍可播）。
 *
 * Android 对每个应用的持久化授权有数量上限（约 128 条），选到上限后同样会抛异常；
 * 这里只记录日志，播放本身不受影响，但重启后该条目会被判为失效并提示重新选择。
 */
internal fun persistLocalMediaPermission(context: Context, uri: Uri): Boolean {
    if (uri.scheme != "content") return false
    val resolver = context.contentResolver
    val already = resolver.persistedUriPermissions.any {
        it.uri == uri && it.isReadPermission
    }
    if (already) return true
    return try {
        resolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        Log.i(AppViewModel.TAG, "takePersistableUriPermission OK: $uri")
        true
    } catch (e: Exception) {
        Log.w(AppViewModel.TAG, "takePersistableUriPermission failed: ${e.message}")
        false
    }
}
