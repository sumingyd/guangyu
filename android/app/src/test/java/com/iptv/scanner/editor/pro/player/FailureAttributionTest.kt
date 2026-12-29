package com.iptv.scanner.editor.pro.player

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * 失败归因的纯逻辑测试。
 *
 * 核心约束：只有 [FailureKind.DECODE] 允许写硬解黑名单，所以这里逐条钉住
 * 「传输类失败（只能走 UDP 的 RTSP 源在默认 TCP 下）一定不能归到 DECODE」。
 */
class FailureAttributionTest {

    private fun facts(
        hasVideoTrack: Boolean = true,
        sizeKnown: Boolean = false,
        everDecodedFrame: Boolean = false,
        audioAlive: Boolean = false,
        voConfigured: Boolean? = null,
        surfaceAttached: Boolean = true,
        demuxOutflow: Boolean = false,
        bufferingStuck: Boolean = false,
        idleActive: Boolean = false,
        hardwarePath: Boolean = true,
        hwdecRequested: String = "mediacodec",
        hwdecCurrent: String = "mediacodec",
        httpStatus: Int? = null,
    ) = FailureFacts(
        hasVideoTrack = hasVideoTrack,
        sizeKnown = sizeKnown,
        everDecodedFrame = everDecodedFrame,
        audioAlive = audioAlive,
        voConfigured = voConfigured,
        surfaceAttached = surfaceAttached,
        demuxOutflow = demuxOutflow,
        bufferingStuck = bufferingStuck,
        idleActive = idleActive,
        hardwarePath = hardwarePath,
        hwdecRequested = hwdecRequested,
        hwdecCurrent = hwdecCurrent,
        httpStatus = httpStatus,
    )

    @Test
    fun `解复用一点数据都没有算传输类`() {
        // TCP 下 RTSP 拿不到 RTP 的典型形态：有轨道、没缓存、没尺寸、没帧
        val result = FailureAttribution.attribute(facts(hasVideoTrack = true))
        assertEquals(FailureKind.TRANSPORT, result.kind)
        assertEquals("no-demux-output", result.reason)
    }

    @Test
    fun `解码器一点没报错但数据没到 仍然是传输类`() {
        // 旧版在这里会因为「有视频轨 + 音频活」判成硬解失败，现在必须归传输
        val result = FailureAttribution.attribute(
            facts(hasVideoTrack = true, audioAlive = true)
        )
        assertEquals(FailureKind.TRANSPORT, result.kind)
    }

    @Test
    fun `mpv 已回 idle 算传输类`() {
        val result = FailureAttribution.attribute(facts(idleActive = true))
        assertEquals(FailureKind.TRANSPORT, result.kind)
        assertEquals("idle-no-media", result.reason)
    }

    @Test
    fun `缓存喂不满算传输类`() {
        val result = FailureAttribution.attribute(
            facts(demuxOutflow = true, bufferingStuck = true)
        )
        assertEquals(FailureKind.TRANSPORT, result.kind)
        assertEquals("buffering-stuck", result.reason)
    }

    @Test
    fun `HTTP 鉴权失败算传输类`() {
        val result = FailureAttribution.attribute(facts(httpStatus = 403, demuxOutflow = true))
        assertEquals(FailureKind.TRANSPORT, result.kind)
        assertEquals("http-403", result.reason)
    }

    @Test
    fun `有数据但硬解掉回 no 才算解码类`() {
        val result = FailureAttribution.attribute(
            facts(hasVideoTrack = true, demuxOutflow = true, hwdecCurrent = "no")
        )
        assertEquals(FailureKind.DECODE, result.kind)
        assertEquals("hwdec-fell-back", result.reason)
    }

    @Test
    fun `有数据且硬解路径始终无输出算解码类`() {
        val result = FailureAttribution.attribute(
            facts(hasVideoTrack = true, demuxOutflow = true)
        )
        assertEquals(FailureKind.DECODE, result.kind)
        assertEquals("no-decode-output", result.reason)
    }

    @Test
    fun `软解路径无输出不归解码 因为拉黑硬解没有依据`() {
        val result = FailureAttribution.attribute(
            facts(
                demuxOutflow = true, hardwarePath = false,
                hwdecRequested = "no", hwdecCurrent = "no",
            )
        )
        assertEquals(FailureKind.UNKNOWN, result.kind)
    }

    @Test
    fun `Surface 未 attach 算渲染类`() {
        val result = FailureAttribution.attribute(
            facts(demuxOutflow = true, surfaceAttached = false)
        )
        assertEquals(FailureKind.RENDER, result.kind)
        assertEquals("surface-detached", result.reason)
    }

    @Test
    fun `vo 未配置但内容已知算渲染类`() {
        val result = FailureAttribution.attribute(
            facts(sizeKnown = true, demuxOutflow = true, voConfigured = false)
        )
        assertEquals(FailureKind.RENDER, result.kind)
        assertEquals("vo-not-configured", result.reason)
    }

    @Test
    fun `纯音频流算未知 不该惩罚任何组合`() {
        val result = FailureAttribution.attribute(
            facts(hasVideoTrack = false, demuxOutflow = true, audioAlive = true)
        )
        assertEquals(FailureKind.UNKNOWN, result.kind)
        assertEquals("audio-only", result.reason)
    }

    @Test
    fun `证据不足落未知`() {
        // 有解复用数据、尺寸也已知，但没有视频轨也没有明确失败证据
        val result = FailureAttribution.attribute(
            facts(hasVideoTrack = false, sizeKnown = true, demuxOutflow = true)
        )
        assertEquals(FailureKind.UNKNOWN, result.kind)
        assertEquals("insufficient-evidence", result.reason)
    }

    @Test
    fun `出过帧之后不再算传输类`() {
        // 出过帧说明传输是通的：即便现在没数据，也不该回退到「传输方式不对」
        val result = FailureAttribution.attribute(
            facts(everDecodedFrame = true, sizeKnown = true, demuxOutflow = true)
        )
        assertEquals(FailureKind.UNKNOWN, result.kind)
    }
}
