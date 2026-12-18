package com.iptv.scanner.editor.pro.data.store

import android.content.SharedPreferences
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import org.json.JSONArray

/**
 * 收藏域存储：idx-based + URL-based 收藏管理。
 *
 * idx 版本：频道在当前订阅源中的序号（重载后可能失效）。
 * URL 版本：频道 URL（比 idx 更稳健，订阅源重载后仍可匹配）。
 *
 * isFavorite 使用 favoritesCache 实现 O(1) 查询，频道列表渲染频繁调用。
 */
class FavoriteStore(private val prefs: SharedPreferences) {

    @Volatile
    private var favoritesCache: MutableSet<Int>? = null

    fun initCache() {
        favoritesCache = parseIntArray(prefs.getString(KEY_FAVORITES, "[]") ?: "[]").toMutableSet()
    }

    private fun ensureFavoritesCache(): MutableSet<Int> {
        return favoritesCache ?: synchronized(this) {
            favoritesCache ?: parseIntArray(prefs.getString(KEY_FAVORITES, "[]") ?: "[]").toMutableSet().also { favoritesCache = it }
        }
    }

    // -----------------------------------------------------------------
    // idx-based 收藏
    // -----------------------------------------------------------------

    fun getFavorites(): Set<Int> {
        val arr = prefs.getString(KEY_FAVORITES, "[]") ?: "[]"
        return parseIntArray(arr).toSet()
    }

    fun isFavorite(idx: Int): Boolean = ensureFavoritesCache().contains(idx)

    // 批量恢复用 commit()（同步写入）保证一致性，避免恢复过程中崩溃丢失数据
    fun setFavorites(favorites: Set<Int>) {
        synchronized(this) {
            val ok = prefs.edit()
                .putString(KEY_FAVORITES, JSONArray(favorites.toList()).toString())
                .commit()
            if (!ok) {
                // commit 同步写失败：本次收藏会在重启后丢失，必须留痕
                TraceLog.error("store", "收藏写入失败 favorites: SharedPreferences.commit=false, size=${favorites.size}")
            }
            favoritesCache = favorites.toMutableSet()
        }
    }

    // -----------------------------------------------------------------
    // URL-based 收藏（更稳健）
    // -----------------------------------------------------------------

    fun getFavoriteUrls(): Set<String> {
        val arr = prefs.getString(KEY_FAVORITES_URLS, "[]") ?: "[]"
        return parseStringArray(arr).toSet()
    }

    fun isFavoriteUrl(url: String): Boolean = getFavoriteUrls().contains(url)

    fun setFavoriteUrls(urls: Set<String>) {
        prefs.edit().putString(KEY_FAVORITES_URLS, JSONArray(urls.toList()).toString()).apply()
    }

    /** 幂等设置单个 URL 的收藏状态（Python 真源写入成功后的本地缓存更新）。 */
    fun setFavoriteUrl(url: String, favorite: Boolean) {
        if (url.isEmpty()) return
        synchronized(this) {
            val cur = getFavoriteUrls().toMutableSet()
            val changed = if (favorite) cur.add(url) else cur.remove(url)
            if (changed) {
                prefs.edit().putString(KEY_FAVORITES_URLS, JSONArray(cur.toList()).toString()).apply()
            }
        }
    }

    /** 幂等设置单个下标的收藏状态（仅维护本地展示缓存）。 */
    fun setFavorite(idx: Int, favorite: Boolean) {
        if (idx < 0) return
        synchronized(this) {
            val cur = ensureFavoritesCache()
            val changed = if (favorite) cur.add(idx) else cur.remove(idx)
            if (changed) {
                prefs.edit().putString(KEY_FAVORITES, JSONArray(cur.toList()).toString()).apply()
            }
        }
    }

    // -----------------------------------------------------------------
    // 工具
    // -----------------------------------------------------------------

    private fun parseStringArray(json: String): List<String> {
        if (json.isEmpty()) return emptyList()
        return try {
            val arr = JSONArray(json)
            (0 until arr.length()).mapNotNull { idx ->
                arr.optString(idx, "").takeIf { it.isNotEmpty() }
            }
        } catch (e: Exception) {
            // 数据被写坏时原先静默返回空集：界面表现为"收藏全没了"却查不到原因
            TraceLog.warnThrottled(
                "store", "parse:favorites_urls",
                "收藏(URL)解析失败，按空集处理: ${e.javaClass.simpleName}: ${e.message?.take(200)}"
            )
            emptyList()
        }
    }

    private fun parseIntArray(json: String): List<Int> {
        if (json.isEmpty()) return emptyList()
        return try {
            val arr = JSONArray(json)
            (0 until arr.length()).mapNotNull { idx ->
                arr.optInt(idx, -1).takeIf { it >= 0 }
            }
        } catch (e: Exception) {
            TraceLog.warnThrottled(
                "store", "parse:favorites",
                "收藏(idx)解析失败，按空集处理: ${e.javaClass.simpleName}: ${e.message?.take(200)}"
            )
            emptyList()
        }
    }

    companion object {
        private const val KEY_FAVORITES = "favorites"
        private const val KEY_FAVORITES_URLS = "favorites_urls"
    }
}