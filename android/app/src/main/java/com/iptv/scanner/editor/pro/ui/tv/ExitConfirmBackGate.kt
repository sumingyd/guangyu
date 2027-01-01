package com.iptv.scanner.editor.pro.ui.tv

/**
 * 退出确认弹窗里「再按一次 BACK 直接退出」的判定结果。
 */
internal enum class ExitConfirmBack {
    /** 时间窗内的第二下：直接退出应用 */
    ExitNow,

    /**
     * 时间窗已过（或时间窗根本没在计时）：弹窗保持显示，
     * 从现在开始重新计时，绝不能因为"曾经弹过一次"就直接退出。
     */
    RestartWindow,

    /**
     * 同一次按键产生的第二个事件（ACTION_UP / 连发）：吞掉，不改任何状态。
     *
     * 一次 BACK 不会被系统当成一次：按下走 Activity 的 `onKeyDown`，
     * 抬起还会经 `onKeyUp → onBackPressedDispatcher` 再走一遍 Compose 的返回链。
     * 没有这一层，弹出弹窗的那一下按键的抬起就会被当成"第二下"。
     */
    Ignore
}

/**
 * 退出确认弹窗的「再按一次 BACK 即退出」计时器。
 *
 * 只记状态不记时间是错的：弹窗一出现就把「再按一次」永久解锁，
 * 用户隔多久再按都会被当成"紧接的第二次"，一按就退出。
 * 这里把时间窗绑定到「这一次弹窗的打开时刻」：
 * - [show] 记录起点（每次弹出都重新开始，旧时间戳不延续）；
 * - [dismiss] 清掉起点（取消 / 关闭弹窗后必须复位）；
 * - [onBack] 由输入方在按下 BACK 时调用，给出 [ExitConfirmBack] 结论。
 *
 * 纯 Kotlin、时间由构造参数注入，便于单测覆盖「窗口内 / 窗外 / 取消后」三种情形
 * （见 ExitConfirmBackGateTest）。
 */
internal class ExitConfirmBackGate(private val nowMs: () -> Long) {

    /** 本次弹窗的打开时刻；null 表示时间窗不在计时 */
    private var openedAtMs: Long? = null

    /** 弹窗弹出：从现在开始计时 */
    fun show() {
        openedAtMs = nowMs()
    }

    /** 弹窗关闭 / 取消：计时作废 */
    fun dismiss() {
        openedAtMs = null
    }

    /**
     * 时间窗内（且已过武装延时）：此刻按 BACK 会直接退出。
     * 供 BACK 策略快照使用，与 [onBack] 的 ExitNow 判据保持一致。
     */
    fun isInWindow(): Boolean {
        val openedAt = openedAtMs ?: return false
        return (nowMs() - openedAt) in ARM_DELAY_MS..EXIT_WINDOW_MS
    }

    /** 按下 BACK 时调用 */
    fun onBack(): ExitConfirmBack {
        val now = nowMs()
        val openedAt = openedAtMs
        if (openedAt == null) {
            // 弹窗在显示但计时丢了（异常路径）：退化成"重新开始计时"，不吞键也不要一按就退
            openedAtMs = now
            return ExitConfirmBack.RestartWindow
        }
        val elapsed = now - openedAt
        if (elapsed < ARM_DELAY_MS) return ExitConfirmBack.Ignore
        if (elapsed <= EXIT_WINDOW_MS) return ExitConfirmBack.ExitNow
        openedAtMs = now
        return ExitConfirmBack.RestartWindow
    }

    companion object {
        /**
         * 同一次按键「按下 → 抬起」的武装延时。
         *
         * 抬起的 ACTION_UP 会再走一遍返回链，必须在这段时间里被当成同一次按键吞掉。
         * 300ms 覆盖了包括慢速按到底再抬起在内的单次按键时长，
         * 又明显短于人工的两次按键间隔（正常连按也在 400ms 以上），
         * 不会把真正的"第二下"误判成重复事件。
         */
        const val ARM_DELAY_MS = 300L

        /**
         * 「再按一次即退出」的时间窗：2 秒。
         *
         * 取 2 秒的依据：看到弹窗后决定"确实要退"的人通常在半秒到一秒半内补上第二下，
         * 2 秒留出反应与挪手余量；再放宽就会把「想了想才又按一下」也算成连按，
         * 与用户要的「时间窗内才直退」不符。窗口外再按只是重新计时，代价只是多按一次。
         */
        const val EXIT_WINDOW_MS = 2000L
    }
}
