package com.iptv.scanner.editor.pro.data.store

import android.app.UiModeManager
import android.content.Context
import android.content.res.Configuration
import android.content.SharedPreferences
import com.iptv.scanner.editor.pro.data.ChannelPlayerSettings
import com.iptv.scanner.editor.pro.data.SpeedConfig
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import org.json.JSONObject

/**
 * 播放器设置域存储：vo/hwdec/HDR/RTSP/反交错/播放器类型/超时换源/断线重连/画面锁定/倍速/频道级设置。
 *
 * 与 MPVView.DEFAULT_VO / DEFAULT_HWDEC 默认值对齐（字符串常量避免反向依赖 mpv 层）。
 */
class PlayerSettingsStore(
    private val prefs: SharedPreferences,
    private val appContext: Context? = null
) {

    // -----------------------------------------------------------------
    // vo / hwdec
    // -----------------------------------------------------------------

    /** 获取持久化的 video output，未持久化时按设备类型给默认值 */
    fun getVo(): String {
        migrateLegacyInitBlacklistIfNeeded()
        migrateRenderPathIfNeeded()
        migrateTvDirectWriteIfNeeded()
        migrateRemovedCopybackIfNeeded()
        val vo = requestedVo()
        // 软解（含崩溃黑名单）时 mediacodec_embed 没有解码器直渲，必须退回 gpu
        if (vo == VO_MEDIACODEC_EMBED && getHwdec() == HWDEC_SOFTWARE) return DEFAULT_VO_VALUE
        return vo
    }

    /** 未经软解兜底的 vo：只反映用户选择 / 设备默认 / 自动回退 */
    private fun requestedVo(): String {
        val saved = prefs.getString(KEY_VO, null)?.takeIf { it.isNotEmpty() }
        if (saved != null) {
            // arm32 电视上用户显式选了硬解（hwdec=mediacodec）时，gpu + mediacodec 的
            // AImageReader 路径会起播即崩，只能换成 mediacodec_embed 直写 Surface。
            // 默认 soft 不需要走这里；embed 本身仍由用户显式选择（设置页标注实验性）。
            if (isArm32Tv() && saved == DEFAULT_VO_VALUE && resolveRequestedHwdec() == HWDEC_MEDIACODEC) {
                return VO_MEDIACODEC_EMBED
            }
            return saved
        }
        // 自动回退过：本次（以及后续启动）固定 gpu，直到用户在设置页重新选择
        if (isVoAutoFallback()) return DEFAULT_VO_VALUE
        return defaultVo()
    }

    fun setVo(vo: String) {
        // 用户显式选择即重置自动回退标记（回退只是默认值的兜底，不能覆盖用户手选）
        prefs.edit().putString(KEY_VO, vo).putBoolean(KEY_VO_AUTO_FALLBACK, false).apply()
    }

    /** 用户是否在设置页/频道级设置里显式选择过 vo（未选择时走 ABI 默认值） */
    fun hasExplicitVo(): Boolean = prefs.contains(KEY_VO)

    /**
     * mediacodec_embed 默认路径是否已因起播失败自动回退到 gpu。
     * 回退后写盘，避免每次启动都重试同一条在部分设备上黑屏的渲染路径。
     */
    fun isVoAutoFallback(): Boolean = prefs.getBoolean(KEY_VO_AUTO_FALLBACK, false)

    fun setVoAutoFallback(fallback: Boolean) {
        prefs.edit().putBoolean(KEY_VO_AUTO_FALLBACK, fallback).apply()
    }

    /**
     * 获取持久化的 hwdec 模式，未持久化时按设备类型给默认值。
     *
     * 崩溃黑名单按 vo+hwdec 组合判定：只有上次真正崩溃的那一组组合才会被强制软解，
     * 旧的 gpu+auto-copy 崩溃不会继续挡住 mediacodec_embed+mediacodec 直写路径。
     */
    fun getHwdec(): String {
        migrateLegacyInitBlacklistIfNeeded()
        migrateRenderPathIfNeeded()
        migrateTvDirectWriteIfNeeded()
        migrateRemovedCopybackIfNeeded()
        val requested = resolveRequestedHwdec()
        if (isHwdecComboBlacklisted(requestedVo(), requested)) return HWDEC_SOFTWARE
        return requested
    }

    /** 用户请求的 hwdec（不含黑名单/软解兜底） */
    private fun resolveRequestedHwdec(): String {
        val saved = prefs.getString(KEY_HWDEC, null)?.takeIf { it.isNotEmpty() }
        if (saved == null) return defaultHwdec()
        return normalizeHwdecForDevice(migrateHandheldHwdec(saved))
    }

    /**
     * 老用户一次性迁移：手机/平板之前默认是 auto-copy（解码后回读 CPU），
     * 升级后沿用旧值就永远拿不到 mediacodec 直通。这里在第一次读取时改写一次，
     * 之后用户再手动选择就以用户选择为准（KEY_HWDEC_MIGRATED 只置位一次）。
     */
    private fun migrateHandheldHwdec(saved: String): String {
        if (!isArm64Handheld()) return saved
        if (prefs.getBoolean(KEY_HWDEC_MIGRATED, false)) return saved
        prefs.edit().putBoolean(KEY_HWDEC_MIGRATED, true).apply()
        if (saved == "auto-copy" || saved == "auto") {
            prefs.edit().putString(KEY_HWDEC, HWDEC_MEDIACODEC).apply()
            return HWDEC_MEDIACODEC
        }
        return saved
    }

    /**
     * 按设备纠正 hwdec。
     *
     * - 已移除的 mediacodec-copy：实测在 Android 电视上只会回落软解，按设备改成可用值
     *   （电视=直写 mediacodec，手机=AImageReader 直通 mediacodec，车机/平板=软解）。
     * - arm32 电视/盒子不再提供 copy-back（auto-copy / auto 会落到 AImageReader/copy-back，
     *   实测起播即 SIGSEGV），统一改成直写 Surface 的 mediacodec。
     *
     * 频道级设置绕过持久化偏好，也需要走这里纠正。
     */
    fun normalizeHwdecForDevice(hwdec: String): String {
        val value = hwdec.trim().lowercase()
        if (value == HWDEC_MEDIACODEC_COPY) {
            return when {
                isTvDevice() || isArm64Handheld() -> HWDEC_MEDIACODEC
                else -> HWDEC_SOFTWARE
            }
        }
        if (isArm32Tv() && (value == "auto-copy" || value == "auto")) return HWDEC_MEDIACODEC
        return hwdec
    }

    fun setHwdec(hwdec: String) {
        // 用户显式选择硬解即视为认可该设置，解除崩溃黑名单
        if (hwdec != HWDEC_SOFTWARE) setHwdecBlacklisted(false)
        val normalized = normalizeHwdecForDevice(hwdec)
        prefs.edit().putString(KEY_HWDEC, normalized).apply()
    }

    /**
     * 旧默认一次性迁移。
     *
     * 旧版本存在「用户没手动选过，也会被自动落盘 gpu + 软解」的链路
     * （直写 Surface 起播失败回退、运行中 3s 无帧收口）。升级后不能把这种
     * 旧默认当成用户显式选择，否则新默认永远不生效；但用户真选过就必须尊重。
     *
     * 判据：没有 [KEY_RENDER_USER_CHOSEN] 标记，且存的值等于旧默认才改写：
     * - arm32 TV：gpu + no → embed + mediacodec（实测直写 Surface 可用，软解 4K50 不可用）
     * - arm64 手机：auto-copy/auto → mediacodec
     * - arm64 车机/平板大屏：auto-copy/auto → 软解（该类设备硬解实测不可用）
     *
     * 同时清掉升级前留下的、没有崩溃证据的旧黑名单，让新默认真正跑一次；
     * 有证据的黑名单（真崩溃 / 硬解初始化失败）保留，真崩了启动检测也会重新拉黑。
     */
    @Synchronized
    private fun migrateRenderPathIfNeeded() {
        if (prefs.getBoolean(KEY_RENDER_MIGRATED, false)) return
        prefs.edit().putBoolean(KEY_RENDER_MIGRATED, true).apply()

        val savedVo = prefs.getString(KEY_VO, null)?.takeIf { it.isNotEmpty() }
        val savedHwdec = prefs.getString(KEY_HWDEC, null)?.takeIf { it.isNotEmpty() }
        val hasEvidence = hasBlacklistEvidence()

        if (prefs.getBoolean(KEY_RENDER_USER_CHOSEN, false)) {
            if (isTvDevice() && !hasEvidence) clearRenderBlacklist()
            return
        }

        val oldDefaultArm32 = isArm32Tv() &&
            (savedVo == null || savedVo == DEFAULT_VO_VALUE) && savedHwdec == HWDEC_SOFTWARE
        // 只有手机（arm64 手持）迁移到 mediacodec；车机/平板大屏硬解实测不可用，迁移到软解
        val oldDefaultArm64 = isArm64Handheld() && (savedHwdec == "auto-copy" || savedHwdec == "auto")
        val oldDefaultArm64Car = isArm64NonTv() && !isArm64Handheld() &&
            (savedHwdec == "auto-copy" || savedHwdec == "auto")
        val clearBlacklist = isArm64Handheld() || (isTvDevice() && !hasEvidence)

        if (!oldDefaultArm32 && !oldDefaultArm64 && !oldDefaultArm64Car) {
            if (clearBlacklist) clearRenderBlacklist()
            return
        }

        val targetVo = if (oldDefaultArm32) defaultVo() else savedVo
        val targetHwdec = when {
            oldDefaultArm32 || oldDefaultArm64Car -> defaultHwdec()
            else -> HWDEC_MEDIACODEC
        }
        prefs.edit().apply {
            if (!targetVo.isNullOrEmpty()) putString(KEY_VO, targetVo)
            if (!targetHwdec.isNullOrEmpty()) putString(KEY_HWDEC, targetHwdec)
            putBoolean(KEY_VO_AUTO_FALLBACK, false)
            if (clearBlacklist) {
                putBoolean(KEY_HWDEC_CRASH_BLACKLIST, false)
                remove(KEY_HWDEC_CRASH_COMBO)
                remove(KEY_HWDEC_CRASH_EVIDENCE)
            }
        }.apply()
        android.util.Log.i(
            "PlayerSettingsStore",
            "render path migrated: vo=$targetVo hwdec=$targetHwdec " +
                "(old: vo=$savedVo hwdec=$savedHwdec, arm32=$oldDefaultArm32, arm64=$oldDefaultArm64)"
        )
    }

    /**
     * 电视/盒子默认渲染路径迁移（一次性）。
     *
     * 旧版本在 Sony / MTK 的 arm32 电视上默认 gpu + 软解，依据是历史“直写会随机退出”的
     * 没有崩溃证据的记录。实测（Sony BRAVIA，Android 12 / armeabi-v7a）直写
     * mediacodec_embed + mediacodec 可用，而软解高码率 4K50 只有 2~3fps。
     *
     * 因此电视统一以直写硬解为默认，软解只在「有证据的黑名单」或「硬解初始化失败」时兜底：
     * - 清掉没有证据来源的旧黑名单（历史误判、被 copy-back 污染的组合）；
     * - 用户没有显式选过渲染方式时，把旧默认（软解 / 自动回退落盘的 gpu + no）改成直写；
     * - 有证据的黑名单不覆盖，避免真崩溃设备回到崩溃循环。
     *
     * 只对电视布局生效：手机（gpu-next / gpu）与车机、平板大屏的默认值保持不变。
     */
    @Synchronized
    private fun migrateTvDirectWriteIfNeeded() {
        if (prefs.getBoolean(KEY_TV_DIRECT_WRITE_MIGRATED, false)) return
        prefs.edit().putBoolean(KEY_TV_DIRECT_WRITE_MIGRATED, true).apply()
        if (!isTvDevice()) return

        if (!hasBlacklistEvidence()) clearRenderBlacklist()
        // 有证据的黑名单仍然有效：保持软解，等待用户「重试硬件解码」
        if (isHwdecComboBlacklisted(VO_MEDIACODEC_EMBED, HWDEC_MEDIACODEC)) return
        if (prefs.getBoolean(KEY_RENDER_USER_CHOSEN, false)) return

        val savedVo = prefs.getString(KEY_VO, null)?.takeIf { it.isNotEmpty() }
        val savedHwdec = prefs.getString(KEY_HWDEC, null)?.takeIf { it.isNotEmpty() }
        val oldSoftRenderPath = savedHwdec == null || savedHwdec == HWDEC_SOFTWARE
        val autoFellBack = isVoAutoFallback()
        if (!oldSoftRenderPath && !autoFellBack) return

        prefs.edit()
            .putString(KEY_VO, VO_MEDIACODEC_EMBED)
            .putString(KEY_HWDEC, HWDEC_MEDIACODEC)
            .putBoolean(KEY_VO_AUTO_FALLBACK, false)
            .apply()
        android.util.Log.i(
            "PlayerSettingsStore",
            "tv render path migrated to direct write: vo=$VO_MEDIACODEC_EMBED hwdec=$HWDEC_MEDIACODEC " +
                "(old: vo=$savedVo hwdec=$savedHwdec, autoFallback=$autoFellBack)"
        )
    }

    /**
     * 已移除组合 mediacodec-copy 的存量配置迁移（一次性）。
     *
     * 该组合在 Android 电视上实测只回落软解（ffmpeg 报
     * `Error while decoding frame (hardware decoding)!`），还会污染崩溃黑名单与 vo，
     * 因此不再作为可选项。迁移目标按设备换算成可用值，避免留下一个起播必失败的死值。
     */
    @Synchronized
    private fun migrateRemovedCopybackIfNeeded() {
        val saved = prefs.getString(KEY_HWDEC, null)?.trim()?.lowercase() ?: return
        if (saved != HWDEC_MEDIACODEC_COPY) return

        val targetHwdec = normalizeHwdecForDevice(saved)
        prefs.edit().apply {
            putString(KEY_HWDEC, targetHwdec)
            // 电视的直写路径要求 vo=mediacodec_embed；手机保持原 vo（AImageReader 直通）
            if (isTvDevice()) {
                putString(KEY_VO, VO_MEDIACODEC_EMBED)
                putBoolean(KEY_VO_AUTO_FALLBACK, false)
            }
            putBoolean(KEY_HWDEC_COPYBACK_NOTICE, true)
        }.apply()
        android.util.Log.i(
            "PlayerSettingsStore",
            "removed hwdec mediacodec-copy migrated to $targetHwdec (tv=${isTvDevice()})"
        )
    }

    /** 用户手动改过渲染方式：之后的默认值迁移不再覆盖 */
    fun markRenderPathUserChosen() {
        prefs.edit().putBoolean(KEY_RENDER_USER_CHOSEN, true).apply()
    }

    /** 一次性提示：存量 mediacodec-copy 已被迁移（UI 启动时展示后清除） */
    fun consumeHwdecCopybackNotice(): Boolean {
        if (!prefs.getBoolean(KEY_HWDEC_COPYBACK_NOTICE, false)) return false
        prefs.edit().putBoolean(KEY_HWDEC_COPYBACK_NOTICE, false).apply()
        return true
    }

    private fun clearRenderBlacklist() {
        if (!isHwdecBlacklisted() && !prefs.contains(KEY_HWDEC_CRASH_COMBO)) return
        prefs.edit()
            .putBoolean(KEY_HWDEC_CRASH_BLACKLIST, false)
            .remove(KEY_HWDEC_CRASH_COMBO)
            .remove(KEY_HWDEC_CRASH_EVIDENCE)
            .apply()
    }

    /**
     * 清理硬解黑名单（可编程恢复路径）。
     *
     * 用途：用户在设置里「重试硬件解码」、或归因迁移清理历史误拉黑。
     * 清理后下次起播重新按设备默认组合尝试。
     */
    fun clearHwdecBlacklist() = clearRenderBlacklist()

    /** 黑名单记录是否带崩溃证据（原生信号 / 硬解初始化失败），旧记录没有该标记 */
    private fun hasBlacklistEvidence(): Boolean =
        prefs.getString(KEY_HWDEC_CRASH_EVIDENCE, null)?.isNotEmpty() == true

    /** 是否处于「硬解导致崩溃」的设备黑名单（强制软解） */
    fun isHwdecBlacklisted(): Boolean = prefs.getBoolean(KEY_HWDEC_CRASH_BLACKLIST, false)

    fun setHwdecBlacklisted(blacklisted: Boolean) {
        prefs.edit().apply {
            putBoolean(KEY_HWDEC_CRASH_BLACKLIST, blacklisted)
            if (!blacklisted) {
                remove(KEY_HWDEC_CRASH_COMBO)
                remove(KEY_HWDEC_CRASH_EVIDENCE)
            }
        }.apply()
    }

    /**
     * 该 vo+hwdec 组合是否被崩溃黑名单挡住。
     *
     * 黑名单只记录上次真正崩溃的那一组组合；旧版本遗留（没有组合记录）只挡
     * gpu + auto-copy/auto，避免历史 auto-copy 崩溃一直挡住新的直写 Surface 方案。
     */
    fun isHwdecComboBlacklisted(vo: String, hwdec: String): Boolean {
        if (!isHwdecBlacklisted()) return false
        val combo = prefs.getString(KEY_HWDEC_CRASH_COMBO, null)
        if (combo != null) return combo == "$vo|$hwdec"
        return vo == DEFAULT_VO_VALUE && (hwdec == "auto-copy" || hwdec == "auto")
    }

    /** 记录导致崩溃的 vo+hwdec 组合（由 NativeCrashLogger 在下次启动时写入） */
    fun setHwdecCrashCombo(combo: String?) {
        prefs.edit().apply {
            if (combo == null) remove(KEY_HWDEC_CRASH_COMBO) else putString(KEY_HWDEC_CRASH_COMBO, combo)
        }.apply()
    }

    fun getHwdecCrashCombo(): String? = prefs.getString(KEY_HWDEC_CRASH_COMBO, null)

    /**
     * 黑名单证据来源：native=原生信号崩溃（NativeCrashLogger），init=硬解初始化失败
     * （首帧超时 / embed configure 失败）。没有该标记的黑名单属于旧版本记录，可被迁移清掉。
     */
    fun setHwdecCrashEvidence(evidence: String?) {
        prefs.edit().apply {
            if (evidence.isNullOrEmpty()) remove(KEY_HWDEC_CRASH_EVIDENCE)
            else putString(KEY_HWDEC_CRASH_EVIDENCE, evidence)
        }.apply()
    }

    fun getHwdecCrashEvidence(): String? = prefs.getString(KEY_HWDEC_CRASH_EVIDENCE, null)

    /**
     * 开发者自检：强制杜比视界 profile（字符串型偏好 dv_profile_override）。
     * 没有 p5 样本时用它验证「转换 / 基础层告警」分支，正式使用不设值。
     */
    fun getDvProfileOverride(): Int? =
        prefs.getString("dv_profile_override", null)?.trim()?.toIntOrNull()


    /** 是否已确认该设备需要 vo fallback（黑屏检测曾触发过） */
    fun isVoFallbackConfirmed(): Boolean = prefs.getBoolean(KEY_VO_FALLBACK, false)

    fun setVoFallbackConfirmed(confirmed: Boolean) {
        prefs.edit().putBoolean(KEY_VO_FALLBACK, confirmed).apply()
    }

    // -----------------------------------------------------------------
    // 直写 Surface 起播兜底（防止电视卡在崩溃循环）
    // -----------------------------------------------------------------

    /**
     * 用 mediacodec_embed 初始化前打标记；首帧稳定后清除。
     * 下次启动若标记还在，说明这台设备上该组合起播即崩，写入组合黑名单并回退 gpu+软解。
     */
    fun beginEmbedSession() {
        prefs.edit().putBoolean(KEY_EMBED_PENDING, true).apply()
    }

    fun endEmbedSession() {
        if (prefs.getBoolean(KEY_EMBED_PENDING, false)) {
            prefs.edit().putBoolean(KEY_EMBED_PENDING, false).apply()
        }
    }

    /** 启动时调用：清理上次遗留的 embed pending 标记，并判定该组合不可用 */
    fun recoverPendingEmbedSession() {
        if (!prefs.getBoolean(KEY_EMBED_PENDING, false)) return
        markEmbedComboUnusable(HWDEC_EVIDENCE_PENDING)
    }

    /**
     * 判定 mediacodec_embed + mediacodec 组合在本次设备上不可用：
     * 清 pending 标记、写入崩溃黑名单组合、落盘 gpu + 软解，并置自动回退标记
     * （下次以 gpu + 软解起播）。
     *
     * [evidence] 必须由调用方按归因给出，绝不默认成某个值：
     * - [HWDEC_EVIDENCE_DECODE]：归因确认是解码器没产出（唯一由解码失败写入的来源）；
     * - [HWDEC_EVIDENCE_PENDING]：上次 embed 起播没等到首帧进程就没了（可能是被杀/被回收，
     *   不是解码证据）；
     * - [HWDEC_EVIDENCE_INIT]：旧版本「3s 无帧 + 尺寸未知」写入，无法区分传输/解码，
     *   由 [migrateLegacyInitBlacklistIfNeeded] 一次性清掉。
     *
     * 传输类失败（只能走 UDP 的 RTSP 源在默认 TCP 下）不得调用本方法。
     *
     * 用 commit() 同步落盘：回退过程紧接着会做 VO 重组，若进程在此间退出，
     * apply() 的异步写可能丢失，导致下次启动又选中已失败的组合。
     */
    fun markEmbedComboUnusable(evidence: String): Boolean {
        val combo = "$VO_MEDIACODEC_EMBED|$HWDEC_MEDIACODEC"
        return prefs.edit()
            .putBoolean(KEY_EMBED_PENDING, false)
            .putBoolean(KEY_HWDEC_CRASH_BLACKLIST, true)
            .putString(KEY_HWDEC_CRASH_COMBO, combo)
            .putString(KEY_HWDEC_CRASH_EVIDENCE, evidence)
            .putBoolean(KEY_VO_AUTO_FALLBACK, true)
            .putString(KEY_HWDEC, HWDEC_SOFTWARE)
            .putString(KEY_VO, DEFAULT_VO_VALUE)
            .commit()
    }

    /**
     * 清理旧版「3s 无帧 + 尺寸未知」写下的误拉黑（一次性）。
     *
     * 那一版没有归因，网络/传输失败（典型是只能走 UDP 的 RTSP 源）也会被记成
     * 硬解初始化失败，把 mediacodec_embed|mediacodec 永久拉黑。证据为 init 的条目
     * 无法区分真假，升级后清一次，让默认组合重新跑一轮；原生崩溃（native）与
     * 新归因写入（decode）的记录保持不动。
     */
    @Synchronized
    private fun migrateLegacyInitBlacklistIfNeeded() {
        if (prefs.getBoolean(KEY_BLACKLIST_ATTRIBUTION_MIGRATED, false)) return
        prefs.edit().putBoolean(KEY_BLACKLIST_ATTRIBUTION_MIGRATED, true).apply()
        if (getHwdecCrashEvidence() != HWDEC_EVIDENCE_INIT) return
        android.util.Log.i(
            "PlayerSettingsStore",
            "legacy init hwdec blacklist cleared: 旧版无归因的拉黑无法区分传输/解码，恢复默认组合"
        )
        TraceLog.warn(
            "render",
            "已清理旧版无归因的硬解黑名单（历史 3s 无帧判据会把传输失败记成解码失败），默认组合恢复可用"
        )
        clearHwdecBlacklist()
        // 旧版拉黑的同时把 vo/hwdec 落成了 gpu + 软解。只清黑名单但不动这两个值，
        // 用户仍然跑在回退路径上，所以这里一并恢复设备默认组合（用户手选过则不动）。
        if (prefs.getBoolean(KEY_VO_AUTO_FALLBACK, false) &&
            !prefs.getBoolean(KEY_RENDER_USER_CHOSEN, false)
        ) {
            val restoredVo = defaultVo()
            val restoredHwdec = defaultHwdec()
            prefs.edit()
                .putString(KEY_VO, restoredVo)
                .putString(KEY_HWDEC, restoredHwdec)
                .putBoolean(KEY_VO_AUTO_FALLBACK, false)
                .apply()
            android.util.Log.i(
                "PlayerSettingsStore",
                "render path restored to device default: vo=$restoredVo hwdec=$restoredHwdec"
            )
            TraceLog.warn(
                "render",
                "已把渲染方式恢复为设备默认（vo=$restoredVo hwdec=$restoredHwdec），重新尝试默认硬解组合"
            )
        }
    }

    // -----------------------------------------------------------------
    // HDR 输出模式
    // -----------------------------------------------------------------

    fun getHdrMode(): String = prefs.getString(KEY_HDR_MODE, DEFAULT_HDR_MODE) ?: DEFAULT_HDR_MODE

    fun setHdrMode(mode: String) {
        prefs.edit().putString(KEY_HDR_MODE, mode).apply()
    }

    // -----------------------------------------------------------------
    // HLG 自动推断（默认自动）
    // 部分 IPTV 4K 组播流不声明传递函数，会被当成 SDR 解码导致整片发白；
    // 默认只在“传递函数缺失 + BT.2020 原色/矩阵 + 位深>8”时按 HLG 处理。
    // -----------------------------------------------------------------

    fun getHlgInferMode(): String {
        migrateHlgInferModeIfNeeded()
        return prefs.getString(KEY_HLG_INFER_MODE, DEFAULT_HLG_INFER_MODE)
            ?: DEFAULT_HLG_INFER_MODE
    }

    fun setHlgInferMode(mode: String) {
        prefs.edit().putString(KEY_HLG_INFER_MODE, mode).apply()
    }

    /**
     * 旧版默认是 off / strict，新口径默认“自动”。
     *
     * 只覆盖旧值，compat 与用户明确选的 never 保持不动；标记只置位一次，
     * 与桌面端 load_playback_settings 的迁移保持一致。
     */
    @Synchronized
    private fun migrateHlgInferModeIfNeeded() {
        if (prefs.getBoolean(KEY_HLG_INFER_MIGRATED, false)) return
        val legacy = prefs.getString(KEY_HLG_INFER_MODE, null)?.trim()?.lowercase()
        prefs.edit().putBoolean(KEY_HLG_INFER_MIGRATED, true).apply()
        if (legacy.isNullOrEmpty() || legacy in setOf(
                "off", "strict", "on", "1", "true", "yes"
            )
        ) {
            prefs.edit().putString(KEY_HLG_INFER_MODE, "auto").apply()
        }
    }

    /** “看着像 HLG 但没开”只提示一次，标记持久化避免每次换台都弹 */
    fun isHlgInferHintShown(): Boolean = prefs.getBoolean(KEY_HLG_INFER_HINT_SHOWN, false)

    fun setHlgInferHintShown(shown: Boolean) {
        prefs.edit().putBoolean(KEY_HLG_INFER_HINT_SHOWN, shown).apply()
    }

    // -----------------------------------------------------------------
    // 坏包后只解关键帧（默认关闭，与桌面端 packet_loss_skip_nonkey 对齐）
    // 该选项带 UPDATE_VD，切换一次就重建一次解码器，所以默认只统计不下发。
    // -----------------------------------------------------------------

    fun getPacketLossSkipNonkey(): Boolean =
        prefs.getBoolean(KEY_PACKET_LOSS_SKIP_NONKEY, false)

    fun setPacketLossSkipNonkey(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_PACKET_LOSS_SKIP_NONKEY, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 视频增强（运动补偿 / 分辨率提升 / 着色器）
    // 与 PC 端 VideoEQ 配置一致：面板重开、切台、重启后仍需保持
    // -----------------------------------------------------------------

    fun getVideoMcStrength(): String =
        prefs.getString(KEY_VIDEO_MC_STRENGTH, "off") ?: "off"

    fun setVideoMcStrength(value: String) {
        prefs.edit().putString(KEY_VIDEO_MC_STRENGTH, value).apply()
    }

    fun getVideoMcFps(): Int = prefs.getInt(KEY_VIDEO_MC_FPS, 60)

    fun setVideoMcFps(value: Int) {
        prefs.edit().putInt(KEY_VIDEO_MC_FPS, value).apply()
    }

    fun getVideoSrScale(): String =
        prefs.getString(KEY_VIDEO_SR_SCALE, "off") ?: "off"

    fun setVideoSrScale(value: String) {
        prefs.edit().putString(KEY_VIDEO_SR_SCALE, value).apply()
    }

    fun getVideoSrDetail(): Int = prefs.getInt(KEY_VIDEO_SR_DETAIL, 0)

    fun setVideoSrDetail(value: Int) {
        prefs.edit().putInt(KEY_VIDEO_SR_DETAIL, value).apply()
    }

    fun getVideoShaderPreset(): String =
        prefs.getString(KEY_VIDEO_SHADER_PRESET, "off") ?: "off"

    fun setVideoShaderPreset(value: String) {
        prefs.edit().putString(KEY_VIDEO_SHADER_PRESET, value).apply()
    }

    // -----------------------------------------------------------------
    // 颜色管线兼容模式
    // -----------------------------------------------------------------

    /**
     * 色彩兼容模式：强制保守的 SDR 输出参数（clip 色调映射、pt.709 目标色域、
     * 关闭 HDR 动态峰值/hint），用于个别设备过曝/发灰时排障。
     * 默认关闭 —— 不改变现有正常用户的画面。
     */
    fun isColorCompatMode(): Boolean = prefs.getBoolean(KEY_COLOR_COMPAT_MODE, false)

    fun setColorCompatMode(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_COLOR_COMPAT_MODE, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 自动帧率（直播 / 点播各自独立开关）
    // -----------------------------------------------------------------

    /**
     * 自动帧率：按内容帧率匹配屏幕刷新率（50Hz 内容在 50Hz 面板上不再 3:2 抖动）。
     *
     * 默认关闭：切换显示模式/帧率会让 HDMI 重新握手一次，个别设备会黑屏一下，
     * 只有用户明确需要时才打开。
     */
    fun isAutoFrameRateLive(): Boolean = prefs.getBoolean(KEY_AUTO_FPS_LIVE, false)

    fun setAutoFrameRateLive(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_AUTO_FPS_LIVE, enabled).apply()
    }

    /** 点播（回看/时移/本地文件）自动帧率，默认关闭，理由同上 */
    fun isAutoFrameRateVod(): Boolean = prefs.getBoolean(KEY_AUTO_FPS_VOD, false)

    fun setAutoFrameRateVod(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_AUTO_FPS_VOD, enabled).apply()
    }

    // -----------------------------------------------------------------
    // RTSP 传输协议
    // -----------------------------------------------------------------

    fun getRtspTransport(): String = prefs.getString(KEY_RTSP_TRANSPORT, DEFAULT_RTSP_TRANSPORT) ?: DEFAULT_RTSP_TRANSPORT

    fun setRtspTransport(transport: String) {
        prefs.edit().putString(KEY_RTSP_TRANSPORT, transport).apply()
    }

    // ExoPlayer 视频渲染视图（true=SurfaceView, false=TextureView）
    fun getExoSurfaceView(): Boolean = prefs.getBoolean(KEY_EXO_SURFACE_VIEW, true)

    fun setExoSurfaceView(useSurfaceView: Boolean) {
        prefs.edit().putBoolean(KEY_EXO_SURFACE_VIEW, useSurfaceView).apply()
    }

    // -----------------------------------------------------------------
    // 反交错
    // -----------------------------------------------------------------

    fun getDeinterlace(): String = prefs.getString(KEY_DEINTERLACE, DEFAULT_DEINTERLACE) ?: DEFAULT_DEINTERLACE

    fun setDeinterlace(value: String) {
        prefs.edit().putString(KEY_DEINTERLACE, value).apply()
    }

    // -----------------------------------------------------------------
    // 播放器类型（MPV / ExoPlayer）
    // -----------------------------------------------------------------

    fun getPlayerType(): String = prefs.getString(KEY_PLAYER_TYPE, DEFAULT_PLAYER_TYPE) ?: DEFAULT_PLAYER_TYPE

    fun setPlayerType(type: String) {
        prefs.edit().putString(KEY_PLAYER_TYPE, type).apply()
    }

    // -----------------------------------------------------------------
    // 超时换源（0=5s, 1=10s, 2=15s, 3=20s, 4=25s, 5=30s）
    // -----------------------------------------------------------------

    fun getTimeoutSwitchSource(): Int = prefs.getInt(KEY_TIMEOUT_SWITCH_SOURCE, DEFAULT_TIMEOUT_SWITCH_SOURCE)

    fun setTimeoutSwitchSource(value: Int) {
        prefs.edit().putInt(KEY_TIMEOUT_SWITCH_SOURCE, value).apply()
    }

    fun getTimeoutMs(): Long = when (getTimeoutSwitchSource()) {
        0 -> 5_000L
        1 -> 10_000L
        2 -> 15_000L
        3 -> 20_000L
        4 -> 25_000L
        5 -> 30_000L
        else -> 10_000L
    }

    // -----------------------------------------------------------------
    // 断线重连（0=关闭, 1=1s, 2=3s, 3=5s, 4=10s, 5=20s）
    // -----------------------------------------------------------------

    fun getReconnectIndex(): Int = prefs.getInt(KEY_RECONNECT_INDEX, DEFAULT_RECONNECT_INDEX)

    fun setReconnectIndex(value: Int) {
        prefs.edit().putInt(KEY_RECONNECT_INDEX, value).apply()
    }

    fun getReconnectDelayMs(): Long = when (getReconnectIndex()) {
        0 -> 0L
        1 -> 1_000L
        2 -> 3_000L
        3 -> 5_000L
        4 -> 10_000L
        5 -> 20_000L
        else -> 0L
    }

    // -----------------------------------------------------------------
    // 分操作超时：探测/中途读（0=自动，与桌面端 open/probe/read 口径一致）
    // -----------------------------------------------------------------

    fun getProbeTimeoutIndex(): Int = prefs.getInt(KEY_PROBE_TIMEOUT_INDEX, 0)

    fun setProbeTimeoutIndex(value: Int) {
        prefs.edit().putInt(KEY_PROBE_TIMEOUT_INDEX, value).apply()
    }

    /** 毫秒；0 表示自动（跟随首帧超时，并受 5 秒上限约束） */
    fun getProbeTimeoutMs(): Long = when (getProbeTimeoutIndex()) {
        1 -> 3_000L
        2 -> 5_000L
        3 -> 8_000L
        4 -> 10_000L
        5 -> 15_000L
        else -> 0L
    }

    fun getReadTimeoutIndex(): Int = prefs.getInt(KEY_READ_TIMEOUT_INDEX, 0)

    fun setReadTimeoutIndex(value: Int) {
        prefs.edit().putInt(KEY_READ_TIMEOUT_INDEX, value).apply()
    }

    /** 毫秒；0 表示自动（跟随首帧超时） */
    fun getReadTimeoutMs(): Long = when (getReadTimeoutIndex()) {
        1 -> 5_000L
        2 -> 8_000L
        3 -> 10_000L
        4 -> 15_000L
        5 -> 30_000L
        else -> 0L
    }

    // -----------------------------------------------------------------
    // 画面锁定（换源不黑屏）
    // -----------------------------------------------------------------

    fun getScreenLock(): Boolean = prefs.getBoolean(KEY_SCREEN_LOCK, true)

    fun setScreenLock(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_SCREEN_LOCK, enabled).apply()
    }

    fun getLiquidGlass(): Boolean = prefs.getBoolean(KEY_LIQUID_GLASS, true)

    fun setLiquidGlass(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_LIQUID_GLASS, enabled).apply()
    }

    /** 液态玻璃边缘折射（默认开启；设备不支持时自动走回流兜底） */
    fun getGlassRefraction(): Boolean = prefs.getBoolean(KEY_GLASS_REFRACTION, true)

    fun setGlassRefraction(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_GLASS_REFRACTION, enabled).apply()
    }

    // -----------------------------------------------------------------
    // 玻璃效果五项（设置 → 外观 → 玻璃效果，0~100 百分比）
    // 浅色 / 深色各存一套；旧版单一键的值作为两套的初始默认，升级用户不突变
    // -----------------------------------------------------------------

    /** 读取某主题下的值：优先新键，没有则回落到旧键/默认 */
    private fun readGlass(themeKey: String, legacyKey: String, default: Int): Int =
        if (prefs.contains(themeKey)) prefs.getInt(themeKey, default)
        else prefs.getInt(legacyKey, default)

    private fun writeGlass(themeKey: String, value: Int) {
        prefs.edit().putInt(themeKey, value).apply()
    }

    /** 整体透明度：35 = 调优基线，0 完全不透、100 全透 */
    fun getGlassOpacity(dark: Boolean): Int = readGlass(
        if (dark) KEY_GLASS_OPACITY_DARK else KEY_GLASS_OPACITY_LIGHT,
        KEY_GLASS_OPACITY,
        DEFAULT_GLASS_OPACITY
    )

    fun setGlassOpacity(dark: Boolean, value: Int) =
        writeGlass(if (dark) KEY_GLASS_OPACITY_DARK else KEY_GLASS_OPACITY_LIGHT, value)

    /** 霜层强度：100 = 现有霜层 alpha 的 100% */
    fun getGlassFrost(dark: Boolean): Int = readGlass(
        if (dark) KEY_GLASS_FROST_DARK else KEY_GLASS_FROST_LIGHT,
        KEY_GLASS_FROST,
        DEFAULT_GLASS_FROST
    )

    fun setGlassFrost(dark: Boolean, value: Int) =
        writeGlass(if (dark) KEY_GLASS_FROST_DARK else KEY_GLASS_FROST_LIGHT, value)

    /** 描边强度：50 = 原有 1dp 镜面外沿与内高光，100 = 线宽与 alpha 放大到 1.8 倍，0 = 不画 */
    fun getGlassBorder(dark: Boolean): Int = readGlass(
        if (dark) KEY_GLASS_BORDER_DARK else KEY_GLASS_BORDER_LIGHT,
        KEY_GLASS_BORDER,
        DEFAULT_GLASS_BORDER
    )

    fun setGlassBorder(dark: Boolean, value: Int) =
        writeGlass(if (dark) KEY_GLASS_BORDER_DARK else KEY_GLASS_BORDER_LIGHT, value)

    /** 模糊半径：100 = 现有高斯半径的 100%（仅 API31+ 有效） */
    fun getGlassBlur(dark: Boolean): Int = readGlass(
        if (dark) KEY_GLASS_BLUR_DARK else KEY_GLASS_BLUR_LIGHT,
        KEY_GLASS_BLUR,
        DEFAULT_GLASS_BLUR
    )

    fun setGlassBlur(dark: Boolean, value: Int) =
        writeGlass(if (dark) KEY_GLASS_BLUR_DARK else KEY_GLASS_BLUR_LIGHT, value)

    /** 折射强度：100 = 现有边缘弯折的 100%，0 关闭实时折射（仅 API33+ 有效） */
    fun getGlassRefractionStrength(dark: Boolean): Int = readGlass(
        if (dark) KEY_GLASS_REFRACTION_DARK else KEY_GLASS_REFRACTION_LIGHT,
        KEY_GLASS_REFRACTION_STRENGTH,
        // 旧版本只有「折射」开关：关着的用户按 0% 延续原观感
        if (getGlassRefraction()) DEFAULT_GLASS_REFRACTION else 0
    )

    fun setGlassRefractionStrength(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_REFRACTION_DARK else KEY_GLASS_REFRACTION_LIGHT,
        value
    )

    // 第二批参数都是新增项，没有旧键需要回落：没存过就直接给默认值

    /** 衬底遮罩强度：100 = 现有 scrim alpha 的 100%，0 = 完全不铺 */
    fun getGlassScrim(dark: Boolean): Int = prefs.getInt(
        if (dark) KEY_GLASS_SCRIM_DARK else KEY_GLASS_SCRIM_LIGHT, DEFAULT_GLASS_SCRIM
    )

    fun setGlassScrim(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_SCRIM_DARK else KEY_GLASS_SCRIM_LIGHT, value
    )

    /** 顶部高光强度：50 = 原有光泽 alpha，100 = 其两倍，0 = 一条都没有 */
    fun getGlassGloss(dark: Boolean): Int = prefs.getInt(
        if (dark) KEY_GLASS_GLOSS_DARK else KEY_GLASS_GLOSS_LIGHT, DEFAULT_GLASS_GLOSS
    )

    fun setGlassGloss(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_GLOSS_DARK else KEY_GLASS_GLOSS_LIGHT, value
    )

    /** 厚度与内圈暗边强度：0 = 完全不画（默认，与改动前一致），100 = 暗带与内暗边取满档 */
    fun getGlassDepth(dark: Boolean): Int = prefs.getInt(
        if (dark) KEY_GLASS_DEPTH_DARK else KEY_GLASS_DEPTH_LIGHT, DEFAULT_GLASS_DEPTH
    )

    fun setGlassDepth(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_DEPTH_DARK else KEY_GLASS_DEPTH_LIGHT, value
    )

    /** 折射边缘宽度：100 = 现有 40dp 基准，0 = 不做任何位移 */
    fun getGlassRimWidth(dark: Boolean): Int = prefs.getInt(
        if (dark) KEY_GLASS_RIM_WIDTH_DARK else KEY_GLASS_RIM_WIDTH_LIGHT,
        DEFAULT_GLASS_RIM_WIDTH
    )

    fun setGlassRimWidth(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_RIM_WIDTH_DARK else KEY_GLASS_RIM_WIDTH_LIGHT, value
    )

    /** 染色浓淡：100 = 现有染色 alpha 的 100%，0 = 不染色 */
    fun getGlassTint(dark: Boolean): Int = prefs.getInt(
        if (dark) KEY_GLASS_TINT_DARK else KEY_GLASS_TINT_LIGHT, DEFAULT_GLASS_TINT
    )

    fun setGlassTint(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_TINT_DARK else KEY_GLASS_TINT_LIGHT, value
    )

    /** 低清采样分辨率档：0 低 / 1 中（默认，384px）/ 2 高 */
    fun getGlassSampleTier(dark: Boolean): Int = prefs.getInt(
        if (dark) KEY_GLASS_SAMPLE_TIER_DARK else KEY_GLASS_SAMPLE_TIER_LIGHT,
        DEFAULT_GLASS_SAMPLE_TIER
    )

    fun setGlassSampleTier(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_SAMPLE_TIER_DARK else KEY_GLASS_SAMPLE_TIER_LIGHT, value
    )

    /** RGB 色散档：0 关 / 1 弱 / 2 标准（默认，±15%）/ 3 强 */
    fun getGlassDispersion(dark: Boolean): Int = prefs.getInt(
        if (dark) KEY_GLASS_DISPERSION_DARK else KEY_GLASS_DISPERSION_LIGHT,
        DEFAULT_GLASS_DISPERSION
    )

    fun setGlassDispersion(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_DISPERSION_DARK else KEY_GLASS_DISPERSION_LIGHT, value
    )

    /** 染色色值档：0 跟随材质（默认）/ 1 白 / 2 灰蓝 / 3 墨黑 */
    fun getGlassTintTone(dark: Boolean): Int = prefs.getInt(
        if (dark) KEY_GLASS_TINT_TONE_DARK else KEY_GLASS_TINT_TONE_LIGHT,
        DEFAULT_GLASS_TINT_TONE
    )

    fun setGlassTintTone(dark: Boolean, value: Int) = writeGlass(
        if (dark) KEY_GLASS_TINT_TONE_DARK else KEY_GLASS_TINT_TONE_LIGHT, value
    )

    // -----------------------------------------------------------------
    // 倍速双步进参数
    // -----------------------------------------------------------------

    fun getSpeedParams(): String = prefs.getString(KEY_SPEED_PARAMS, DEFAULT_SPEED_PARAMS) ?: DEFAULT_SPEED_PARAMS

    fun setSpeedParams(params: String) {
        prefs.edit().putString(KEY_SPEED_PARAMS, params).apply()
    }

    fun getSpeedConfig(): SpeedConfig {
        val parts = getSpeedParams().split(",")
        return try {
            SpeedConfig(
                min = parts.getOrNull(0)?.toDoubleOrNull() ?: 0.5,
                max = parts.getOrNull(1)?.toDoubleOrNull() ?: 3.0,
                slowStep = parts.getOrNull(2)?.toDoubleOrNull() ?: 0.25,
                fastStep = parts.getOrNull(3)?.toDoubleOrNull() ?: 0.5,
                fastStep2 = parts.getOrNull(4)?.toDoubleOrNull() ?: 1.0,
                fastStep2Threshold = parts.getOrNull(5)?.toDoubleOrNull() ?: 2.0
            )
        } catch (e: Exception) {
            SpeedConfig()
        }
    }

    // -----------------------------------------------------------------
    // 频道级播放器设置（per-channel override）
    // -----------------------------------------------------------------

    fun isPerChannelPlayerSettings(): Boolean =
        prefs.getBoolean(KEY_PER_CHANNEL_SETTINGS, false)

    fun setPerChannelPlayerSettings(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_PER_CHANNEL_SETTINGS, enabled).apply()
    }

    fun getChannelSettings(idx: Int): ChannelPlayerSettings? {
        val json = prefs.getString("$KEY_CHANNEL_SETTINGS_PREFIX$idx", null) ?: return null
        return try {
            val obj = JSONObject(json)
            ChannelPlayerSettings(
                playerType = obj.optString("player_type").takeIf { it.isNotEmpty() },
                vo = obj.optString("vo").takeIf { it.isNotEmpty() },
                // 频道级设置可能来自旧备份：已移除的 mediacodec-copy 同样按设备纠正
                hwdec = obj.optString("hwdec").takeIf { it.isNotEmpty() }
                    ?.let { normalizeHwdecForDevice(it) },
                hdrMode = obj.optString("hdr_mode").takeIf { it.isNotEmpty() },
                hlgInferMode = obj.optString("hlg_infer_mode").takeIf { it.isNotEmpty() }
            )
        } catch (e: Exception) {
            // 频道级设置解析失败会静默回落到全局设置，表现为"这个台的解码/HDR 设置自己变了"
            TraceLog.warnThrottled(
                "settings", "parse:channel_settings:$idx",
                "频道级播放器设置解析失败，已回退全局设置 idx=$idx: ${e.javaClass.simpleName}: ${e.message?.take(200)}"
            )
            null
        }
    }

    fun setChannelSettings(idx: Int, settings: ChannelPlayerSettings) {
        val obj = JSONObject().apply {
            settings.playerType?.let { put("player_type", it) }
            settings.vo?.let { put("vo", it) }
            settings.hwdec?.let { put("hwdec", normalizeHwdecForDevice(it)) }
            settings.hdrMode?.let { put("hdr_mode", it) }
            settings.hlgInferMode?.let { put("hlg_infer_mode", it) }
        }
        prefs.edit().putString("$KEY_CHANNEL_SETTINGS_PREFIX$idx", obj.toString()).apply()
    }

    fun removeChannelSettings(idx: Int) {
        prefs.edit().remove("$KEY_CHANNEL_SETTINGS_PREFIX$idx").apply()
    }

    // -----------------------------------------------------------------
    // 重置
    // -----------------------------------------------------------------

    fun resetPlayerSettings() {
        prefs.edit()
            .remove(KEY_VO)
            .remove(KEY_HWDEC)
            .remove(KEY_VO_FALLBACK)
            .remove(KEY_VO_AUTO_FALLBACK)
            .remove(KEY_HWDEC_CRASH_BLACKLIST)
            .remove(KEY_HWDEC_CRASH_COMBO)
            .remove(KEY_HWDEC_CRASH_EVIDENCE)
            .remove(KEY_EMBED_PENDING)
            .remove(KEY_HWDEC_COPYBACK_NOTICE)
            .remove(KEY_HWDEC_MIGRATED)
            .remove(KEY_RENDER_MIGRATED)
            .remove(KEY_TV_DIRECT_WRITE_MIGRATED)
            .remove(KEY_RENDER_USER_CHOSEN)
            .remove(KEY_PLAYER_TYPE)
            .remove(KEY_HDR_MODE)
            .remove(KEY_HLG_INFER_MODE)
            .remove(KEY_HLG_INFER_MIGRATED)
            .remove(KEY_VIDEO_MC_STRENGTH)
            .remove(KEY_VIDEO_MC_FPS)
            .remove(KEY_VIDEO_SR_SCALE)
            .remove(KEY_VIDEO_SR_DETAIL)
            .remove(KEY_VIDEO_SHADER_PRESET)
            .remove(KEY_RTSP_TRANSPORT)
            .remove(KEY_DEINTERLACE)
            .remove(KEY_TIMEOUT_SWITCH_SOURCE)
            .remove(KEY_RECONNECT_INDEX)
            .remove(KEY_SCREEN_LOCK)
            .remove(KEY_SPEED_PARAMS)
            .apply()
    }

    companion object {
        internal const val KEY_VO = "player_vo"
        private const val KEY_VO_FALLBACK = "player_vo_fallback_confirmed"

        /** 默认 vo（arm64 TV 的 mediacodec_embed）因起播失败已自动回退到 gpu */
        private const val KEY_VO_AUTO_FALLBACK = "player_vo_auto_fallback"

        /** mediacodec_embed 起播 pending 标记（首帧稳定后清除） */
        private const val KEY_EMBED_PENDING = "player_embed_pending"

        /** 色彩兼容模式（默认关闭） */
        private const val KEY_COLOR_COMPAT_MODE = "player_color_compat_mode"

        /** 自动帧率：直播 / 点播各一个开关（默认关闭，避免主动触发 HDMI 重新握手） */
        private const val KEY_AUTO_FPS_LIVE = "player_auto_fps_live"
        private const val KEY_AUTO_FPS_VOD = "player_auto_fps_vod"

        /**
         * hwdec 偏好键。internal 供启动早期的 NativeCrashLogger 直接读 SharedPreferences
         * （此时 UserPrefs 尚未 init，不能走门面）。
         */
        internal const val KEY_HWDEC = "player_hwdec"

        /** 硬解崩溃设备黑名单：置位后强制软解，用户手动切回硬解时解除 */
        internal const val KEY_HWDEC_CRASH_BLACKLIST = "player_hwdec_crash_blacklist"

        /** 黑名单证据来源（native=原生信号崩溃，decode=归因确认解码无产出，pending=上次未出帧，init=旧版无归因） */
        internal const val KEY_HWDEC_CRASH_EVIDENCE = "player_hwdec_crash_evidence"

        /** 归因确认是解码器没产出（唯一由解码失败写入的来源） */
        internal const val HWDEC_EVIDENCE_DECODE = "decode"

        /** 上次 embed 起播没等到首帧进程就没了：可能是被杀/被回收，不是解码证据 */
        internal const val HWDEC_EVIDENCE_PENDING = "pending"

        /** 旧版「3s 无帧 + 尺寸未知」写入，无法区分传输/解码，升级时一次性清掉 */
        internal const val HWDEC_EVIDENCE_INIT = "init"

        internal const val HWDEC_SOFTWARE = "no"

        /** 已从可选项移除的 copy-back 组合（实测 Android 电视上只会回落软解） */
        internal const val HWDEC_MEDIACODEC_COPY = "mediacodec-copy"

        /** 存量 mediacodec-copy 已迁移，待一次性提示 */
        private const val KEY_HWDEC_COPYBACK_NOTICE = "player_hwdec_copyback_migrated_notice"

        /** 电视默认渲染路径已按「直写硬解优先」迁移过一次 */
        private const val KEY_TV_DIRECT_WRITE_MIGRATED = "player_tv_direct_write_migrated"

        /** 旧版无归因（evidence=init）的硬解黑名单已清理过一次 */
        private const val KEY_BLACKLIST_ATTRIBUTION_MIGRATED = "player_hwdec_blacklist_attribution_migrated"
        private const val KEY_PLAYER_TYPE = "player_type"
        private const val DEFAULT_PLAYER_TYPE = "MPV"
        private const val KEY_HDR_MODE = "hdr_output_mode"
        private const val DEFAULT_HDR_MODE = "disable"

        // HLG 自动推断：auto（默认，>8bit）/ compat（8bit 近似）/ never（不推断）
        private const val KEY_HLG_INFER_MODE = "hlg_infer_mode"
        private const val DEFAULT_HLG_INFER_MODE = "auto"
        private const val KEY_HLG_INFER_MIGRATED = "hlg_infer_mode_migrated"
        private const val KEY_HLG_INFER_HINT_SHOWN = "hlg_infer_hint_shown"
        private const val KEY_PACKET_LOSS_SKIP_NONKEY = "packet_loss_skip_nonkey"

        // 视频增强持久化（与 PC 端 VideoEQ 键语义对齐）
        private const val KEY_VIDEO_MC_STRENGTH = "video_mc_strength"
        private const val KEY_VIDEO_MC_FPS = "video_mc_fps"
        private const val KEY_VIDEO_SR_SCALE = "video_sr_scale"
        private const val KEY_VIDEO_SR_DETAIL = "video_sr_detail"
        private const val KEY_VIDEO_SHADER_PRESET = "video_shader_preset"
        private const val KEY_TIMEOUT_SWITCH_SOURCE = "timeout_switch_source"
        private const val DEFAULT_TIMEOUT_SWITCH_SOURCE = 2
        private const val KEY_RECONNECT_INDEX = "reconnect_index"
        private const val DEFAULT_RECONNECT_INDEX = 0
        private const val KEY_PROBE_TIMEOUT_INDEX = "probe_timeout_index"
        private const val KEY_READ_TIMEOUT_INDEX = "read_timeout_index"
        private const val KEY_SCREEN_LOCK = "screen_lock"
        private const val KEY_LIQUID_GLASS = "liquid_glass"

        /** 液态玻璃边缘折射开关（默认开启） */
        private const val KEY_GLASS_REFRACTION = "glass_refraction"

        // 玻璃效果五项：默认值即本轮浅色玻璃调优后的最终取值，不改设置的人观感不变
        // 旧版单一键（glass_opacity 等）保留为升级回落来源
        private const val KEY_GLASS_OPACITY = "glass_opacity"
        private const val KEY_GLASS_FROST = "glass_frost"
        private const val KEY_GLASS_BORDER = "glass_border"
        private const val KEY_GLASS_BLUR = "glass_blur"
        private const val KEY_GLASS_REFRACTION_STRENGTH = "glass_refraction_strength"
        // 浅色 / 深色各一套
        private const val KEY_GLASS_OPACITY_LIGHT = "glass_light_opacity"
        private const val KEY_GLASS_OPACITY_DARK = "glass_dark_opacity"
        private const val KEY_GLASS_FROST_LIGHT = "glass_light_frost"
        private const val KEY_GLASS_FROST_DARK = "glass_dark_frost"
        private const val KEY_GLASS_BORDER_LIGHT = "glass_light_border"
        private const val KEY_GLASS_BORDER_DARK = "glass_dark_border"
        private const val KEY_GLASS_BLUR_LIGHT = "glass_light_blur"
        private const val KEY_GLASS_BLUR_DARK = "glass_dark_blur"
        private const val KEY_GLASS_REFRACTION_LIGHT = "glass_light_refraction"
        private const val KEY_GLASS_REFRACTION_DARK = "glass_dark_refraction"
        // 第二批：衬底遮罩 / 顶部高光 / 厚度与内圈暗边 / 折射边缘宽度 / 染色浓淡 / 三个档位
        private const val KEY_GLASS_SCRIM_LIGHT = "glass_light_scrim"
        private const val KEY_GLASS_SCRIM_DARK = "glass_dark_scrim"
        private const val KEY_GLASS_GLOSS_LIGHT = "glass_light_gloss"
        private const val KEY_GLASS_GLOSS_DARK = "glass_dark_gloss"
        private const val KEY_GLASS_DEPTH_LIGHT = "glass_light_depth"
        private const val KEY_GLASS_DEPTH_DARK = "glass_dark_depth"
        private const val KEY_GLASS_RIM_WIDTH_LIGHT = "glass_light_rim_width"
        private const val KEY_GLASS_RIM_WIDTH_DARK = "glass_dark_rim_width"
        private const val KEY_GLASS_TINT_LIGHT = "glass_light_tint"
        private const val KEY_GLASS_TINT_DARK = "glass_dark_tint"
        private const val KEY_GLASS_SAMPLE_TIER_LIGHT = "glass_light_sample_tier"
        private const val KEY_GLASS_SAMPLE_TIER_DARK = "glass_dark_sample_tier"
        private const val KEY_GLASS_DISPERSION_LIGHT = "glass_light_dispersion"
        private const val KEY_GLASS_DISPERSION_DARK = "glass_dark_dispersion"
        private const val KEY_GLASS_TINT_TONE_LIGHT = "glass_light_tint_tone"
        private const val KEY_GLASS_TINT_TONE_DARK = "glass_dark_tint_tone"
        private const val DEFAULT_GLASS_OPACITY = 35
        private const val DEFAULT_GLASS_FROST = 100
        // 描边与高光的调优档绝对值太低（1dp 细线、0.10~0.12 的白），100 留给「完全呈现」，
        // 默认取中点保持改动前的观感
        private const val DEFAULT_GLASS_BORDER = 50
        private const val DEFAULT_GLASS_BLUR = 100
        private const val DEFAULT_GLASS_REFRACTION = 100
        // 第二批默认值：全部是「保持改动前观感」的那一档；
        // 厚度层改动前对所有普通玻璃都不画，因此默认 0（100 才画出厚度）
        private const val DEFAULT_GLASS_SCRIM = 100
        private const val DEFAULT_GLASS_GLOSS = 50
        private const val DEFAULT_GLASS_DEPTH = 0
        private const val DEFAULT_GLASS_RIM_WIDTH = 100
        private const val DEFAULT_GLASS_TINT = 100
        private const val DEFAULT_GLASS_SAMPLE_TIER = 1      // 中：384px
        private const val DEFAULT_GLASS_DISPERSION = 2       // 标准：±15%
        private const val DEFAULT_GLASS_TINT_TONE = 0        // 跟随材质
        private const val KEY_SPEED_PARAMS = "speed_params"
        private const val DEFAULT_SPEED_PARAMS = "0.5,3,0.25,0.5,1,2"
        private const val KEY_RTSP_TRANSPORT = "rtsp_transport"

        /** 默认自动：先按 TCP 起播，取不到画面时自动换 UDP 再试一次（手选 tcp/udp 仍保留） */
        private const val DEFAULT_RTSP_TRANSPORT = "auto"
        private const val KEY_EXO_SURFACE_VIEW = "exo_surface_view"
        private const val KEY_DEINTERLACE = "deinterlace"
        private const val DEFAULT_DEINTERLACE = "no"
        private const val KEY_PER_CHANNEL_SETTINGS = "per_channel_player_settings"
        private const val KEY_CHANNEL_SETTINGS_PREFIX = "channel_settings_"

        // 与 MPVView.DEFAULT_VO / DEFAULT_HWDEC 保持一致（字符串常量避免反向依赖 mpv 层）
        private const val DEFAULT_VO_VALUE = "gpu"
        private const val DEFAULT_HWDEC_VALUE = "auto-copy"

        /** 电视/盒子默认零拷贝直渲路径（MediaCodec 直接写 Surface，不碰 AImageReader/copy-back） */
        private const val VO_MEDIACODEC_EMBED = "mediacodec_embed"
        private const val HWDEC_MEDIACODEC = "mediacodec"

        /** 手机（arm64 手持设备）默认渲染：gpu-next 配 mediacodec 直通，少一次 CPU 回读 */
        private const val VO_GPU_NEXT = "gpu-next"

        /** 崩溃黑名单记录的具体 vo+hwdec 组合（"vo|hwdec"），空=旧版本遗留 */
        internal const val KEY_HWDEC_CRASH_COMBO = "player_hwdec_crash_combo"

        /** 手机端 auto-copy → mediacodec 的一次性迁移标记 */
        private const val KEY_HWDEC_MIGRATED = "player_hwdec_handheld_migrated"

        /** 旧默认渲染路径（auto-copy / gpu+软解）已按新规则迁移过一次 */
        private const val KEY_RENDER_MIGRATED = "player_render_path_migrated"

        /** 用户在设置页/频道级设置里手动选过 vo 或 hwdec（迁移不得覆盖） */
        private const val KEY_RENDER_USER_CHOSEN = "player_render_path_user_chosen"
    }

    /** 是否为 arm32 TV 设备（仅 armeabi-v7a 主 ABI 的电视/盒子） */
    private fun isArm32Tv(): Boolean {
        val ctx = appContext ?: return false
        val uiMode = (ctx.getSystemService(Context.UI_MODE_SERVICE) as? UiModeManager)
            ?.currentModeType
        if (uiMode != Configuration.UI_MODE_TYPE_TELEVISION) return false
        return android.os.Build.SUPPORTED_ABIS.any { it.startsWith("armeabi") } &&
            android.os.Build.SUPPORTED_ABIS.none { it == "arm64-v8a" }
    }

    /** 是否为 arm32 TV 设备（UI 用它隐藏 copy-back 选项） */
    fun isArm32TvDevice(): Boolean = isArm32Tv()

    /** arm32 电视的硬解路径只能是 mediacodec_embed（gpu + mediacodec 的 AImageReader 起播必崩） */
    fun isTvEmbedRequired(): Boolean = isArm32Tv()

    /** 用户切换硬/软解时的目标 vo */
    fun voForHardwareDecode(enabled: Boolean, currentVo: String): String = when {
        !enabled -> if (currentVo == VO_MEDIACODEC_EMBED) DEFAULT_VO_VALUE else currentVo
        isTvEmbedRequired() -> VO_MEDIACODEC_EMBED
        else -> currentVo
    }

    /** 用户切换硬/软解时的目标 hwdec */
    fun hwdecForHardwareDecode(enabled: Boolean, currentHwdec: String): String = when {
        !enabled -> HWDEC_SOFTWARE
        isTvEmbedRequired() -> HWDEC_MEDIACODEC
        isArm64Handheld() -> HWDEC_MEDIACODEC
        currentHwdec == "auto" -> "auto"
        else -> DEFAULT_HWDEC_VALUE
    }

    /**
     * 是否为 arm64 电视/盒子。
     *
     * 这类设备默认走 vo=mediacodec_embed + hwdec=mediacodec（解码器直接写 Surface，
     * 零拷贝、少一次 GPU 上传）。出错时由 MpvController 自动回退 gpu + 软解一次。
     * 手机/平板/车机（非 TV 模式）不放开，避免非电视设备走未验证路径。
     */
    private fun isArm64Tv(): Boolean {
        val ctx = appContext ?: return false
        val uiMode = (ctx.getSystemService(Context.UI_MODE_SERVICE) as? UiModeManager)
            ?.currentModeType
        if (uiMode != Configuration.UI_MODE_TYPE_TELEVISION) return false
        return android.os.Build.SUPPORTED_ABIS.any { it == "arm64-v8a" }
    }

    /** 是否为 arm64 手机（有触屏、最短边 < 600dp） */
    fun isHandheldDevice(): Boolean = isArm64Handheld()

    /**
     * 是否为 arm64 手机（有触屏、最短边 < 600dp）。
     * 车机/平板屏幕最短边 ≥ 600dp 或没有触屏，不在此列，保持 gpu + auto-copy。
     */
    private fun isArm64Handheld(): Boolean {
        val ctx = appContext ?: return false
        if (android.os.Build.SUPPORTED_ABIS.none { it == "arm64-v8a" }) return false
        if (!ctx.packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_TOUCHSCREEN)) return false
        val config = ctx.resources.configuration
        return minOf(config.screenWidthDp, config.screenHeightDp) < 600
    }

    private fun defaultVo(): String = when {
        // 电视/盒子默认直写 Surface（实测 Sony BRAVIA 上 4K 换台稳定、CPU 最低）；
        // 软解只在真崩溃黑名单命中或硬解初始化失败时兜底（见 markEmbedComboUnusable）。
        isTvDevice() -> VO_MEDIACODEC_EMBED
        isArm64Handheld() -> VO_GPU_NEXT
        else -> DEFAULT_VO_VALUE
    }

    private fun defaultHwdec(): String = when {
        // 电视默认 vo 是 mediacodec_embed，hwdec 必须配对 mediacodec（零拷贝直渲）
        isTvDevice() -> HWDEC_MEDIACODEC
        // arm64 手机：硬解更省电更流畅，失败由崩溃黑名单回退 gpu + 软解。
        // 车机/平板大屏（非手持）实测硬解不可用：mediacodec_embed 起播 SIGSEGV、
        // gpu-next + mediacodec 进程退出，保持软解默认，不再每次启动崩一次。
        isArm64Handheld() -> HWDEC_MEDIACODEC
        isArm64NonTv() -> HWDEC_SOFTWARE
        else -> DEFAULT_HWDEC_VALUE
    }

    /** 电视/盒子布局（arm32 或 arm64 的 Android TV） */
    private fun isTvDevice(): Boolean = isArm32Tv() || isArm64Tv()

    /** arm64 且非 TV 布局（手机 / 平板 / 车机） */
    private fun isArm64NonTv(): Boolean {
        if (appContext == null) return false
        if (android.os.Build.SUPPORTED_ABIS.none { it == "arm64-v8a" }) return false
        return !isArm64Tv()
    }
}

/**
 * 扫描/媒体库阶段拿到的杜比视界 profile，按播放地址登记。
 *
 * Android 端没有 ffprobe，内核（直写路径）也读不到 DV 标记，profile 只能来自
 * 扫描结果；拿不到时返回 null，播放侧按未知走基础层安全路径。
 */
object DvProfileRegistry {
    private val profiles = java.util.concurrent.ConcurrentHashMap<String, Int>()

    fun put(url: String, profile: Int?) {
        if (url.isEmpty()) return
        if (profile == null) profiles.remove(url) else profiles[url] = profile
    }

    fun get(url: String): Int? = if (url.isEmpty()) null else profiles[url]
}
