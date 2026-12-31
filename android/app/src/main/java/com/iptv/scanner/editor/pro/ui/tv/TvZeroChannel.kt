package com.iptv.scanner.editor.pro.ui.tv

/**
 * 零频道空态判定输入快照。
 *
 * 纯数据、无 Android 依赖：组合里用 `collectAsState` 出来的状态构造，
 * 按键路由与非组合路径用 ViewModel 里的 `.value` 构造，两边共用同一份判据，
 * 避免"画面按一套条件画、按键按另一套条件认"。
 *
 * 数据来源两处：后端状态（是否已初始化、频道总数、订阅源是否仍在加载）
 * 与 Kotlin 侧频道列表（[loadedChannels] 是分组/搜索过滤前的完整条目数）。
 */
data class TvZeroChannelInput(
    /** 后端状态是否已经回来：冷启动早期后端的 IptvStatus 还是 null */
    val statusKnown: Boolean = false,
    /** 后端是否完成初始化 */
    val inited: Boolean = false,
    /** 订阅源是否仍在加载 */
    val sourceLoading: Boolean = false,
    /** 后端频道总数 */
    val channelsTotal: Int = 0,
    /** 已加载的频道条目数（完整列表，不受分组/搜索过滤影响） */
    val loadedChannels: Int = 0
)

object TvZeroChannel {

    /**
     * 是否显示零频道首启引导卡片。
     *
     * 只在"后端确认确实没有频道"时成立：后端未初始化、或订阅源还在首次加载时都不弹，
     * 否则首次加载的几十秒里会先报"还没有频道"再突然变出频道列表。
     */
    fun shouldShowGuide(input: TvZeroChannelInput): Boolean =
        input.statusKnown && input.inited && !input.sourceLoading &&
            input.channelsTotal == 0 && input.loadedChannels == 0

    /**
     * 播放页底栏等玩家 chrome 是否要让位给空态。
     *
     * 比 [shouldShowGuide] 多覆盖"启动还没拿到任何频道"的那段时间：状态尚未回来、
     * 后端未初始化、订阅源正在首次加载，或后端确认 0 频道。这几段时间屏幕上是空的
     * （或只有引导卡片），底栏先被组合出来会在启动瞬间闪一下再随自动隐藏收起。
     *
     * 只要已经加载到频道条目（[TvZeroChannelInput.loadedChannels] 非 0）就立刻返回 false：
     * "有频道但当前分组/搜索结果为空"是列表自己的空态，不是零频道空态。
     */
    fun shouldHidePlayerChrome(input: TvZeroChannelInput): Boolean {
        if (input.loadedChannels > 0) return false
        return !input.statusKnown || !input.inited || input.sourceLoading || input.channelsTotal == 0
    }
}
