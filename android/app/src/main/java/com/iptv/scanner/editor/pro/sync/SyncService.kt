package com.iptv.scanner.editor.pro.sync

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import com.iptv.scanner.editor.pro.MainActivityCompose
import com.iptv.scanner.editor.pro.R

/**
 * 局域网同步前台服务。
 *
 * M0 只提供声明与最小骨架：Android 14+（targetSdk 35）要求 dataSync 类型的
 * 前台服务在清单中声明类型并持有 FOREGROUND_SERVICE_DATA_SYNC 权限，
 * 否则后续接入同步循环时会直接抛 SecurityException。
 *
 * 实际同步（mDNS 发现、日志交换、离线补课）在 M3 接入；在此之前没有任何
 * 代码启动本服务，进程内不会常驻。dataSync 在 Android 15 有累计时长上限，
 * 因此设计上只做「应用在前台/刚唤醒时」的短时同步，不做常驻后台。
 */
class SyncService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ensureChannel()
        startForeground(NOTIFICATION_ID, buildNotification())
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        stopForeground(Service.STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    private fun buildNotification() = NotificationCompat.Builder(this, CHANNEL_ID)
        .setSmallIcon(R.drawable.ic_launcher_foreground)
        .setContentTitle("局域网同步")
        .setContentText("正在与局域网设备同步收藏与订阅源")
        .setPriority(NotificationCompat.PRIORITY_LOW)
        .setOngoing(true)
        .setContentIntent(
            PendingIntent.getActivity(
                this,
                0,
                Intent(this, MainActivityCompose::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
                },
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
        )
        .build()

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
        if (manager.getNotificationChannel(CHANNEL_ID) != null) return
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "局域网同步", NotificationManager.IMPORTANCE_LOW).apply {
                description = "局域网内同步收藏与订阅源时的前台服务通知"
            }
        )
    }

    companion object {
        private const val CHANNEL_ID = "lan_sync"
        private const val NOTIFICATION_ID = 2002
    }
}
