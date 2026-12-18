package com.iptv.scanner.editor.pro.sync

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.chaquo.python.Python
import com.iptv.scanner.editor.pro.MainActivityCompose
import com.iptv.scanner.editor.pro.R
import com.iptv.scanner.editor.pro.diagnostics.TraceLog

/**
 * 局域网同步前台服务。
 *
 * 真正的同步逻辑（配对、UDP 发现、收藏与订阅源合并）全部在 Python 的
 * services/lan_sync 里，本服务只负责让进程在同步期间保持前台存活：
 * onCreate 起通知并调用 android_bridge.start_lan_sync()，
 * onDestroy 调用 stop_lan_sync() 并撤掉通知。
 *
 * dataSync 类型在 Android 15 有累计时长上限，因此清单里 stopWithTask=true：
 * 用户从最近任务划掉应用即停止同步，不做常驻后台服务。
 */
class SyncService : Service() {

    private var multicastLock: WifiManager.MulticastLock? = null

    override fun onCreate() {
        super.onCreate()
        ensureChannel()
        try {
            startForeground(NOTIFICATION_ID, buildNotification())
        } catch (e: Throwable) {
            // Android 14+ 在后台或权限不足时可能拒绝 dataSync 前台服务
            Log.e(TAG, "startForeground failed", e)
            TraceLog.error("lan_sync", "前台服务启动失败（系统拒绝 dataSync？）: ${e.javaClass.simpleName}: ${e.message?.take(200)}")
            stopSelf()
            return
        }
        // 部分 ROM 默认丢弃 UDP 广播，需要持有多播锁才能稳定收到设备发现
        try {
            val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
            multicastLock = wifi?.createMulticastLock("lan_sync_discovery")?.apply {
                setReferenceCounted(false)
                acquire()
            }
            if (multicastLock == null) {
                // 没有多播锁时设备发现会静默失效，表现为"搜不到对方"
                TraceLog.warn("lan_sync", "多播锁不可用（WifiManager 为空），局域网发现可能收不到广播")
            }
        } catch (e: Throwable) {
            Log.w(TAG, "acquire multicast lock failed", e)
            TraceLog.warn("lan_sync", "多播锁申请失败，局域网发现可能收不到广播: ${e.javaClass.simpleName}: ${e.message?.take(200)}")
        }
        // Chaquopy 调用是阻塞的，不能占用主线程
        Thread {
            try {
                Python.getInstance().getModule("android_bridge").callAttr("start_lan_sync")
                TraceLog.event("lan_sync", "局域网同步已启动")
            } catch (e: Throwable) {
                // 启动失败不能继续挂着“正在同步”的前台通知：停服务并撤通知。
                Log.e(TAG, "start_lan_sync failed, stopping service", e)
                TraceLog.error("lan_sync", "start_lan_sync 失败，已停止前台服务: ${e.javaClass.simpleName}: ${e.message?.take(300)}")
                stopSelf()
            }
        }.start()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        try {
            multicastLock?.release()
        } catch (e: Throwable) {
            Log.w(TAG, "release multicast lock failed", e)
        }
        multicastLock = null
        Thread {
            try {
                Python.getInstance().getModule("android_bridge").callAttr("stop_lan_sync")
            } catch (e: Throwable) {
                Log.e(TAG, "stop_lan_sync failed", e)
                TraceLog.warn("lan_sync", "stop_lan_sync 失败（进程可能残留监听端口）: ${e.javaClass.simpleName}: ${e.message?.take(200)}")
            }
        }.start()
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
        private const val TAG = "SyncService"
        private const val CHANNEL_ID = "lan_sync"
        private const val NOTIFICATION_ID = 2002

        /** 启动前台服务；捕获异常避免调用方崩溃（如系统限制后台启动前台服务） */
        fun start(context: Context) {
            try {
                ContextCompat.startForegroundService(
                    context,
                    Intent(context, SyncService::class.java)
                )
            } catch (e: Throwable) {
                Log.e(TAG, "start SyncService failed", e)
            }
        }

        /** 停止前台服务；onDestroy 里会调用 stop_lan_sync() 停掉 Python 侧同步 */
        fun stop(context: Context) {
            try {
                context.stopService(Intent(context, SyncService::class.java))
            } catch (e: Throwable) {
                Log.e(TAG, "stop SyncService failed", e)
            }
        }
    }
}
