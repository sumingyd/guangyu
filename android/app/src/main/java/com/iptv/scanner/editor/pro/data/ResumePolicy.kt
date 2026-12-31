package com.iptv.scanner.editor.pro.data

/**
 * 续播位置的保存/恢复判定（纯逻辑，无 Android 依赖，单测覆盖）。
 *
 * 只续播「本地文件」这类时长有限、可精确定位的内容：
 * 直播流没有固定总时长，回看/时移与网络点播的定位依赖服务端时间窗，
 * 恢复位置容易 seek 到错误的地方，因此一律不保存也不恢复
 * （与桌面端仅处理本地文件播放位置的做法一致）。
 */
object ResumePolicy {

    /** 小于该位置（秒）不保存也不恢复：片头几秒没有续播价值 */
    const val MIN_RESUME_SEC = 5L

    /** 距结尾小于该秒数视为已看完，不恢复并清除记录 */
    const val END_MARGIN_SEC = 3L

    /** 超过该时长（秒）视为直播类长流，不作为可续播内容 */
    const val MAX_DURATION_SEC = 86_400L

    /**
     * 该次播放位置是否值得保存。
     *
     * @param isLocalFile 是否为本地文件（直播/回看/网络点播均为 false）
     * @param positionSec 当前播放位置（秒）
     * @param durationSec 总时长（秒），未知为 0
     */
    fun shouldSave(isLocalFile: Boolean, positionSec: Double, durationSec: Double): Boolean {
        if (!isLocalFile) return false
        if (durationSec <= 0 || durationSec > MAX_DURATION_SEC) return false
        return positionSec >= 1.0
    }

    /**
     * 恢复到该位置；返回 null 表示这次加载不恢复。
     *
     * @param positionSec 记录的位置（秒）
     * @param durationSec 记录的总时长（秒），未知为 0
     */
    fun restorePositionSec(isLocalFile: Boolean, positionSec: Long, durationSec: Long): Long? {
        if (!isLocalFile) return null
        if (positionSec < MIN_RESUME_SEC) return null
        if (durationSec > 0 && positionSec + END_MARGIN_SEC >= durationSec) return null
        return positionSec
    }
}
