package com.iptv.scanner.editor.pro.mpv

/**
 * 4K Surface 复用探测的取消/代次门闩。
 *
 * 探测线程会在一次轮询里连续调用多个同步 mpv 属性；取消时不能只移除
 * 下一个 Handler 回调，因为当前这次 JNI 调用返回后仍可能继续读属性。
 * 每次调用前通过 [isActive] 检查同一个 token，取消后即可保证不再发起
 * 新的 MPVLib.getProperty* 调用。
 */
internal class SurfaceReuseProbeGuard {

    internal class Token(val gen: Long) {
        @Volatile
        var cancelled: Boolean = false
    }

    private var current: Token? = null

    @Synchronized
    fun begin(gen: Long): Token {
        current?.cancelled = true
        return Token(gen).also { current = it }
    }

    /** 取消当前探测并返回被取消的 token；没有活动探测时返回 null。 */
    @Synchronized
    fun cancel(): Token? {
        val token = current
        token?.cancelled = true
        current = null
        return token
    }

    @Synchronized
    fun isActive(token: Token): Boolean = !token.cancelled && current === token

    /** 探测正常结束：只清理仍属于该 token 的当前状态。 */
    @Synchronized
    fun finish(token: Token) {
        token.cancelled = true
        if (current === token) current = null
    }
}
