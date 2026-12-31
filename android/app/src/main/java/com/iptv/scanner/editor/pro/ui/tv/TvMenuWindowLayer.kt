package com.iptv.scanner.editor.pro.ui.tv

import com.iptv.scanner.editor.pro.ui.AppViewModel
import com.iptv.scanner.editor.pro.ui.toggleMenuPanel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 电视设置窗口的按键层级。
 *
 * 设置窗口是「左分组列 + 右条目列」两级结构，BACK 必须逐级退：
 * 右侧条目列 → 左侧分组列 → 关闭窗口 → 上一层（退出确认）。
 * 分组列的选中项、滚动位置这些纯界面状态留在 Composable 里；
 * 这里只保留 Activity 的 BACK 链需要读到的那一份「当前焦点在哪一列」，
 * 以及「从引导页直达某个分组」的一次性请求。
 *
 * 与 [com.iptv.scanner.editor.pro.ui.SettingsFullPageLayer] / OverlayLayerDepth 同一职责：
 * 只做跨层状态，不含界面逻辑。
 */
internal object TvMenuWindowLayer {

    /** 当前焦点是否在右侧条目列（false = 左侧分组列） */
    private val _columnOnEntries = MutableStateFlow(false)
    val columnOnEntries: StateFlow<Boolean> = _columnOnEntries.asStateFlow()

    /** 打开窗口时希望落在哪个分组（菜单分组 id），消费一次后清空 */
    private val _requestedSection = MutableStateFlow<String?>(null)

    fun enterEntries() {
        _columnOnEntries.value = true
    }

    fun backToGroups() {
        _columnOnEntries.value = false
    }

    /**
     * BACK 键：右侧条目列退回左侧分组列并消费这一下。
     * 已经在分组列时返回 false，交给上一层的「关闭窗口」处理。
     */
    fun popColumnOnBack(): Boolean {
        if (!_columnOnEntries.value) return false
        _columnOnEntries.value = false
        return true
    }

    /** 窗口关闭时复位，下次打开仍从左侧分组列开始 */
    fun reset() {
        _columnOnEntries.value = false
        _requestedSection.value = null
    }

    fun requestSection(sectionId: String?) {
        _requestedSection.value = sectionId
    }

    fun consumeRequestedSection(): String? {
        val id = _requestedSection.value
        _requestedSection.value = null
        return id
    }
}

/**
 * 电视端直达设置窗口：打开主菜单并落在指定分组。
 *
 * 空态引导里的「播放 / 网络 / 外观」这类常见项用它一步到位，
 * 不再先进设置再由用户自己上下找分组。[sectionId] 为 null 时只打开窗口（落在第一个分组）。
 */
internal fun AppViewModel.openTvSettings(sectionId: String? = null) {
    TvMenuWindowLayer.requestSection(sectionId)
    if (!menuPanelOpen.value) toggleMenuPanel()
}
