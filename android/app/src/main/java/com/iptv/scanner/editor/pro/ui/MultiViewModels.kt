package com.iptv.scanner.editor.pro.ui

/**
 * 多画面布局模式。
 *
 * - SINGLE：单画面（退出多画面）
 * - DUAL：双画面（左右分屏，主+副）
 * - QUAD：四画面（2x2 网格，主+3副）
 * - NINE：九画面（3x3 网格，主+8副）
 *
 * 主画面始终用 MPV（功能最全）。
 * 副画面用 ExoPlayer（SubPlayer），支持多实例同时播放。
 */
enum class MultiViewLayout(val count: Int, val displayName: String) {
    SINGLE(1, "单画面"),
    DUAL(2, "双画面"),
    QUAD(4, "四画面"),
    NINE(9, "九画面");

    companion object {
        fun fromCount(count: Int): MultiViewLayout =
            when (count) {
                2 -> DUAL
                4 -> QUAD
                9 -> NINE
                else -> SINGLE
            }
    }
}

/**
 * 多画面中的一个视口（viewport）。
 *
 * @param index 视口索引（0=主画面，1-3=副画面）
 * @param channelIdx 频道索引（-1=空画面，未播放）
 * @param isPrimary 是否主画面（主画面有音频，副画面默认静音）
 * @param channelName 频道名（用于 UI 显示，空画面为"未播放"）
 * @param isError 播放错误标志（如协议不支持）
 * @param errorMessage 错误信息
 * @param isMuted 是否静音（同一时刻只有音频归属视口不静音，见 [MultiViewState.audioOwnerIndex]）
 */
data class MultiViewport(
    val index: Int,
    val channelIdx: Int = -1,
    val isPrimary: Boolean = false,
    val channelName: String = "",
    val isError: Boolean = false,
    val errorMessage: String = "",
    val isMuted: Boolean = !isPrimary
) {
    /** 是否为空画面（未播放） */
    val isEmpty: Boolean get() = channelIdx < 0
}

/**
 * 多画面状态快照（UI 观察用）。
 *
 * @param layout 当前布局
 * @param viewports 视口列表（长度 = layout.count）
 * @param focusedIndex 焦点视口索引（TV 端 D-pad 切换焦点）
 * @param audioPinnedIndex 音频锁定视口索引（null=声音跟随焦点；非 null=声音固定在该视口）
 * @param active 是否激活多画面模式
 */
data class MultiViewState(
    val active: Boolean = false,
    val layout: MultiViewLayout = MultiViewLayout.DUAL,
    val viewports: List<MultiViewport> = emptyList(),
    val focusedIndex: Int = 0,
    val audioPinnedIndex: Int? = null
) {
    /** 主画面视口（index=0） */
    val primaryViewport: MultiViewport? get() = viewports.firstOrNull { it.isPrimary }

    /** 焦点视口 */
    val focusedViewport: MultiViewport? get() = viewports.getOrNull(focusedIndex)

    /**
     * 声音归属视口：锁定优先，否则跟随焦点。
     * 同一时刻只有这一格出声，其余格一律静音（只改音量，不停播）。
     * 焦点落在空画面时保持最近的有效归属（第一个有频道的视口），避免切换焦点把声音切没。
     */
    val audioOwnerIndex: Int
        get() {
            audioPinnedIndex?.let { p ->
                if (viewports.getOrNull(p)?.isEmpty == false) return p
            }
            if (viewports.getOrNull(focusedIndex)?.isEmpty == false) return focusedIndex
            viewports.firstOrNull { !it.isEmpty }?.let { return it.index }
            return focusedIndex
        }

    /** 第一个空闲视口（用于添加新频道） */
    val firstEmptyViewport: MultiViewport?
        get() = viewports.firstOrNull { it.isEmpty }

    companion object {
        /** 创建初始状态（指定布局） */
        fun create(layout: MultiViewLayout, primaryChannelIdx: Int, primaryChannelName: String): MultiViewState {
            val viewports = (0 until layout.count).map { i ->
                if (i == 0) {
                    MultiViewport(
                        index = 0,
                        channelIdx = primaryChannelIdx,
                        isPrimary = true,
                        channelName = primaryChannelName
                    )
                } else {
                    MultiViewport(index = i)
                }
            }
            return MultiViewState(
                active = true,
                layout = layout,
                viewports = viewports,
                focusedIndex = 0
            )
        }
    }
}
