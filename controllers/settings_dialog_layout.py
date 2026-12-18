"""SettingsFileOperations 的设置窗口骨架：初始/切换页签时的尺寸计算与记忆。

尺寸策略（手动尺寸优先、自动高度按内容量算、切页动画上限）全部搬到这里，
SettingsFileOperations 只保留入口方法。
"""

from PySide6 import QtCore
from PySide6.QtWidgets import QScrollArea

from core.log_manager import global_logger as logger
from ui.floating_dialog import FloatingDialog

# 设置窗口自动高度：页签栏 + 页脚 + 内容边距在 100% 下的固定开销
_SETTINGS_CHROME_HEIGHT = 92
_SETTINGS_AUTO_PAD = 8
_SETTINGS_AUTO_MIN_HEIGHT = 300
_SETTINGS_AUTO_MAX_HEIGHT = 560
_SETTINGS_AUTO_MAX_STEP = 260
_SETTINGS_AUTO_ANIM_MS = 160


class SettingsDialogLayoutMixin:
    """设置窗口尺寸计算与记忆，由 SettingsFileOperations 继承。"""

    def _settings_screen(self, dialog):
        """优先用主窗口所在屏幕，避免多显示器下按主屏尺寸计算。"""
        try:
            screen = self.window.screen() if hasattr(self.window, 'screen') else None
        except Exception:
            screen = None
        return screen or dialog.screen()

    def _load_saved_settings_size(self):
        """只在用户手动调整过尺寸时沿用旧值。

        旧版本每次关闭都会保存 1120x740 默认值，不能把它当成用户选择；
        没有手动标记、且正好等于旧默认值的记录直接忽略，交给自动高度。
        """
        cfg = self.window.config
        if not cfg:
            return None
        try:
            width = int(cfg.get_value('UI', 'settings_dialog_width') or 0)
            height = int(cfg.get_value('UI', 'settings_dialog_height') or 0)
        except (TypeError, ValueError):
            return None
        if width <= 0 or height <= 0:
            return None
        manual = str(cfg.get_value('UI', 'settings_dialog_manual_size') or '') == '1'
        if manual:
            return width, height
        from ui import typography
        # 旧版无手动标记的记录可能是自动保存的默认值。同时按当前缩放和
        # 100% 基准值判断，避免换了缩放比例后把旧的 1120x740 误当成手动尺寸。
        legacy_defaults = {(1120, 740), typography.scale_size(1120, 740)}
        if (width, height) in legacy_defaults:
            return None
        # 旧版本保存过的手动尺寸（不是旧默认值）继续沿用
        return width, height

    @staticmethod
    def _settings_page_content_height(page):
        """返回某设置页内容的布局高度；页未构建时返回 0。"""
        if page is None:
            return 0
        scroll = page.findChild(QScrollArea)
        if scroll is None:
            return 0
        content = scroll.widget()
        if content is None:
            return 0
        layout = content.layout()
        if layout is not None:
            layout.activate()
        return content.sizeHint().height()

    def _apply_initial_dialog_size(self, dialog, page=None):
        """初始尺寸：有手动尺寸就沿用，否则按当前页内容算一次合适高度。

        自动高度只决定打开瞬间和切页后的高度；宽度保持 1120 逻辑像素，
        避免窗口在页签之间横向跳动。
        """
        from ui import typography
        from utils.platform_utils import wayland_move

        min_w = max(320, dialog.minimumWidth())
        min_h = max(typography.scale_px(_SETTINGS_AUTO_MIN_HEIGHT),
                    dialog.minimumHeight())
        saved = self._load_saved_settings_size()
        auto = saved is None
        if saved:
            width, height = saved
            dialog._settings_auto_height = False
        else:
            width = typography.scale_px(1120)
            dialog._settings_auto_height = True
            height = 0

        screen = self._settings_screen(dialog)
        available = screen.availableGeometry() if screen is not None else None
        if available is not None:
            # 小屏幕 + 高缩放时最小尺寸也不能超过可用区域
            min_w = min(min_w, int(available.width() * 0.80))
            min_h = min(min_h, int(available.height() * 0.60))
            dialog.setMinimumSize(min_w, min_h)
            max_w = max(min_w, int(available.width() * 0.90))
            # 自动高度不按 80% 留白，按屏幕实际可用高度夹紧；
            # 535 左右的最高页在 544 高的小屏上也能完整放下。
            max_h = max(min_h, available.height() - typography.scale_px(4))
            if auto:
                max_h = min(max_h, max(min_h, typography.scale_px(
                    _SETTINGS_AUTO_MAX_HEIGHT)))
            width = min(max(width, min_w), max_w)
        else:
            width = max(width, min_w)
            max_h = max(min_h, typography.scale_px(_SETTINGS_AUTO_MAX_HEIGHT))

        if auto:
            # 先在目标宽度下摆一次再量内容：网络页的换行和列宽依赖真实宽度，
            # 用 680 的最小宽度量会得到偏小的高度。
            dialog.resize(width, max(min_h, typography.scale_px(740)))
            layout = dialog.layout()
            if layout is not None:
                layout.activate()
            content_h = self._settings_page_content_height(page)
            if content_h <= 0:
                content_h = typography.scale_px(440)
            height = (content_h
                      + typography.scale_px(_SETTINGS_CHROME_HEIGHT)
                      + typography.scale_px(_SETTINGS_AUTO_PAD))
            height = min(max(height, min_h), max_h)
        else:
            height = min(max(height, min_h), max_h)

        dialog.resize(width, height)
        dialog._settings_auto_target = (width, height) if auto else None
        # 阻止 FloatingDialog.showEvent 里的 adjustSize 把窗口缩回 sizeHint
        dialog._centered = True
        if available is not None:
            x = available.x() + (available.width() - width) // 2
            y = available.y() + (available.height() - height) // 2
            wayland_move(dialog, x, y)

    def _adapt_settings_dialog_height(self, dialog, page):
        """切页后把窗口平滑调整到当前页内容高度（仅自动高度模式）。"""
        if not getattr(dialog, '_settings_auto_height', False):
            return
        if not dialog.isVisible():
            return
        from ui import typography

        scroll = page.findChild(QScrollArea) if page is not None else None
        if scroll is None or scroll.widget() is None:
            return
        content_h = self._settings_page_content_height(page)
        if content_h <= 0:
            return

        anim = getattr(dialog, '_settings_height_anim', None)
        running = (anim is not None and
                   anim.state() == QtCore.QAbstractAnimation.State.Running)
        last_target = getattr(dialog, '_settings_auto_target', None)
        if not running and last_target:
            # 用户手动拖过边框后，不要再自动改他的尺寸
            if (abs(dialog.width() - last_target[0]) > 2
                    or abs(dialog.height() - last_target[1]) > 2):
                dialog._settings_auto_height = False
                return

        # 页签栏/页脚/外边距的实际开销，用当前页滚动区反推
        chrome = max(0, dialog.height() - scroll.viewport().height())
        target_h = content_h + chrome + typography.scale_px(_SETTINGS_AUTO_PAD)

        screen = self._settings_screen(dialog)
        available = screen.availableGeometry() if screen is not None else None
        max_h = typography.scale_px(_SETTINGS_AUTO_MAX_HEIGHT)
        if available is not None:
            max_h = min(max_h, max(dialog.minimumHeight(),
                                   available.height() - typography.scale_px(4)))
        target_h = min(max(target_h, dialog.minimumHeight()), max_h)
        # 单次切页的高度变化设上限；确实更高时先长到上限，剩余交给页内滚动
        if target_h > dialog.height():
            target_h = min(target_h, dialog.height()
                           + typography.scale_px(_SETTINGS_AUTO_MAX_STEP))

        if abs(target_h - dialog.height()) <= 2:
            dialog._settings_auto_target = (dialog.width(), dialog.height())
            return

        geo = dialog.geometry()
        x, y = geo.x(), geo.y()
        if available is not None:
            if y + target_h > available.bottom() + 1:
                y = available.bottom() + 1 - target_h
            y = max(y, available.top())
        end_geo = QtCore.QRect(x, y, dialog.width(), target_h)

        if anim is not None:
            anim.stop()
        new_anim = QtCore.QPropertyAnimation(dialog, b"geometry", dialog)
        new_anim.setDuration(_SETTINGS_AUTO_ANIM_MS)
        new_anim.setStartValue(dialog.geometry())
        new_anim.setEndValue(end_geo)
        new_anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)

        def _done(d=dialog, w=dialog.width(), h=target_h):
            d._settings_auto_target = (w, h)

        new_anim.finished.connect(_done)
        dialog._settings_height_anim = new_anim
        dialog._settings_auto_target = (dialog.width(), target_h)
        new_anim.start()

    def _save_settings_dialog_size(self, dialog):
        """只记住用户手动调整后的尺寸，自动高度不写入配置。"""
        cfg = self.window.config
        if not cfg:
            return
        try:
            auto = getattr(dialog, '_settings_auto_height', False)
            target = getattr(dialog, '_settings_auto_target', None)
            if auto:
                anim = getattr(dialog, '_settings_height_anim', None)
                if anim is not None:
                    was_running = (anim.state()
                                   == QtCore.QAbstractAnimation.State.Running)
                    anim.stop()
                    # 关闭时正好在动画中途：先落到目标高度，避免把中间值当成手动尺寸
                    if was_running and target:
                        dialog.resize(target[0], target[1])
                if target and (abs(dialog.width() - target[0]) <= 2
                               and abs(dialog.height() - target[1]) <= 2):
                    return
                # 自动模式下尺寸和目标不一致，说明用户手动改过
            width, height = dialog.width(), dialog.height()
            if width <= 0 or height <= 0:
                return
            flag = str(cfg.get_value('UI', 'settings_dialog_manual_size') or '')
            if (flag == '1'
                    and cfg.get_value('UI', 'settings_dialog_width') == str(width)
                    and cfg.get_value('UI', 'settings_dialog_height') == str(height)):
                return
            cfg.set_value('UI', 'settings_dialog_width', str(width))
            cfg.set_value('UI', 'settings_dialog_height', str(height))
            cfg.set_value('UI', 'settings_dialog_manual_size', '1')
            cfg.save_config()
        except Exception as e:
            logger.debug(f"保存设置窗口尺寸失败: {e}")

    def _create_settings_dialog(self):
        try:
            dialog = FloatingDialog(self.window, stay_on_top=False)
        except TypeError:
            dialog = FloatingDialog(self.window)
        dialog.setWindowTitle(self._tr("subscription_settings_title", "Subscription Settings"))
        from ui import typography
        # 只设一个小的保底最小尺寸；最终最小/初始尺寸在 player_settings 里
        # 按实际屏幕与上次关闭时的尺寸决定。
        min_w, min_h = typography.scale_size(680, 300)
        dialog.setMinimumSize(min_w, min_h)
        dialog.resize(min_w, min_h)
        return dialog
