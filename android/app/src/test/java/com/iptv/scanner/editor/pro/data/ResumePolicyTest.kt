package com.iptv.scanner.editor.pro.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 续播判定测试：保存/恢复的门槛直接决定「下次打开能不能回到上次位置」，
 * 判反了要么从片头重播，要么把直播/回看 seek 到错误位置。
 */
class ResumePolicyTest {

    @Test
    fun `本地文件正常进度可以保存`() {
        assertTrue(ResumePolicy.shouldSave(true, 100.0, 3600.0))
        assertTrue(ResumePolicy.shouldSave(true, 1.0, 3600.0))
    }

    @Test
    fun `直播与回看网络流不保存`() {
        // isLocalFile=false：直播、回看/时移、网络点播都不写断点
        assertFalse(ResumePolicy.shouldSave(false, 100.0, 3600.0))
    }

    @Test
    fun `时长为零或超长的不保存`() {
        assertFalse(ResumePolicy.shouldSave(true, 100.0, 0.0))
        assertFalse(ResumePolicy.shouldSave(true, 100.0, -1.0))
        assertFalse(ResumePolicy.shouldSave(true, 100.0, ResumePolicy.MAX_DURATION_SEC + 1.0))
    }

    @Test
    fun `刚起播不足一秒不保存`() {
        assertFalse(ResumePolicy.shouldSave(true, 0.0, 3600.0))
        assertFalse(ResumePolicy.shouldSave(true, 0.9, 3600.0))
    }

    @Test
    fun `本地文件恢复到记录位置`() {
        assertEquals(100L, ResumePolicy.restorePositionSec(true, 100, 3600))
        assertEquals(5L, ResumePolicy.restorePositionSec(true, 5, 3600))
    }

    @Test
    fun `时长未知的本地文件也恢复`() {
        assertEquals(100L, ResumePolicy.restorePositionSec(true, 100, 0))
    }

    @Test
    fun `片头五秒内不恢复`() {
        assertNull(ResumePolicy.restorePositionSec(true, 4, 3600))
        assertNull(ResumePolicy.restorePositionSec(true, 0, 3600))
    }

    @Test
    fun `距结尾三秒内不恢复`() {
        assertNull(ResumePolicy.restorePositionSec(true, 3598, 3600))
        assertNull(ResumePolicy.restorePositionSec(true, 3597, 3600))
        assertEquals(3596L, ResumePolicy.restorePositionSec(true, 3596, 3600))
    }

    @Test
    fun `非本地内容不恢复`() {
        assertNull(ResumePolicy.restorePositionSec(false, 100, 3600))
    }
}
