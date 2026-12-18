package com.iptv.scanner.editor.pro.mpv.controller

import `is`.xyz.mpv.MPVLib
import java.util.concurrent.Executors

/**
 * 截图子控制器：screenshot-to-file 命令封装。
 *
 * MPVLib.command 是同步 JNI 调用，要等 mpv 把整帧编码落盘才返回。4K 帧编 PNG 在
 * mpv worker 线程上要数秒，原先放在主线程会卡在 mp_waiter_wait，触发
 * Input dispatching timed out（ANR），因此命令一律投递到后台单线程执行。
 */
class MpvScreenshotController(private val host: MpvControllerHost) {

    private val worker = Executors.newSingleThreadExecutor { r ->
        Thread(r, "mpv-screenshot").apply { isDaemon = true }
    }

    fun screenshotToFile(path: String, mode: String): Boolean {
        worker.execute { MPVLib.command(arrayOf("screenshot-to-file", path, mode)) }
        return true
    }
}
