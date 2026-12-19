package com.iptv.scanner.editor.pro.ui.tv

/**
 * 数字键选台的纯解析。
 *
 * 侧栏在 LOCAL 页签或按分组过滤后显示的是 [visibleIndices] 这个子集，
 * 用户按键时看到的"第 N 个"就是这个子集里的第 N 个 —— 因此必须按子集定位，
 * 不能拿全量频道表取第 N 个（否则序号与实际切到的频道会错位）。
 */
object ChannelNumberResolver {

    data class Resolution(
        /** 命中频道在全量频道表里的索引 */
        val channelIndex: Int,
        /** 参与编号的候选数量，用于日志与提示 */
        val candidateCount: Int
    )

    /**
     * @param number 用户输入的 1-based 编号
     * @param visibleIndices 当前可见列表（元素是全量频道表的下标，顺序即显示顺序）
     * @return 命中返回 [Resolution]；编号非法或越界返回 null
     */
    fun resolve(number: Int, visibleIndices: List<Int>): Resolution? {
        if (number <= 0 || visibleIndices.isEmpty()) return null
        val pos = number - 1
        if (pos !in visibleIndices.indices) return null
        return Resolution(visibleIndices[pos], visibleIndices.size)
    }
}
