package com.iptv.scanner.editor.pro.mpv.controller

import com.iptv.scanner.editor.pro.mpv.MPVViewLike

/**
 * 子控制器访问门面资源的接口，避免循环依赖。
 *
 * MpvController 门面实现此接口，子控制器通过它访问：
 * - postOnUiThread：把命令 post 到 MPVView 线程（mpv 要求同线程访问）
 * - getMpvView：获取当前绑定的 MPVView 实例
 * - isFileLoaded：查询文件是否已加载（StateFlow 同步可读）
 * - getCurrentVolume：查询当前音量（StateFlow 同步可读）
 */
interface MpvControllerHost {
    fun postOnUiThread(block: () -> Unit)
    fun getMpvView(): MPVViewLike?
    fun isFileLoaded(): Boolean
    fun getCurrentVolume(): Int
    /** 当前生效的 hwdec（"no" 表示软解），用于按解码路径选择探测预算 */
    fun currentHwdec(): String
    /** mpv 核心是否已终止（进程内不可恢复），用于拒绝无效播放请求 */
    fun isCoreDead(): Boolean
    /** 向界面暴露「播放器核心不可用」错误（不再静默失败） */
    fun notifyPlaybackUnavailable()

    /** 新的换台入口先取消上一路 4K Surface 复用探测，避免旧探测继续读 mpv 属性 */
    fun cancelSurfaceReuse4kProbe(reason: String)

    /** 当前是否处于换台窗口；后台缓冲/状态采样在此期间跳过 mpv 属性读取 */
    fun isSwitchInProgress(): Boolean

    /** 记录一次因换台而跳过的后台采样，换台结束后合并成一条日志 */
    fun noteSwitchSamplingSkipped()

    /** 换台窗口结束，输出本窗口累计跳过的采样次数 */
    fun finishSwitchSamplingWindow()

    /** 滤镜挂载后回读 vf / hwdec-current 的结果，用于消除「面板显示已开启但实际没挂上」 */
    fun notifyFilterApplyChecked(check: FilterApplyCheck)

    /** 当前换台代次，仅用于把滤镜校验/loadfile 日志与具体换台关联 */
    fun currentSwitchGeneration(): Long

    /**
     * 停止播放超时（核心死锁）后的会话废弃回调。
     *
     * 调用时执行器已被重置、核心被标记不可用，门面需要立刻把播放状态
     * 收敛到「已停止」并通知 UI，避免界面继续等待一个永不返回的实例。
     */
    fun onPlaybackSessionAbandoned()
}