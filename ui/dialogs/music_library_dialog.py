"""本地音乐库对话框 — 浏览 / 增量扫描 / 封面懒加载。

封面加载遵守一条硬规则：**渲染与滚动路径只读缓存**。
``MusicCoverService.get_cached`` 只做一次 ``os.path.isfile``；
缓存缺失的交给后台线程解码，完成后用 ``cover_ready`` 信号回填可见项。
"""

from typing import Optional

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from core.log_manager import global_logger as logger
from ui.floating_dialog import FloatingDialog
from ui.styles import AppStyles
from utils.delay_constants import DelayMs

COVER_ICON_SIZE = 96
GRID_ITEM_WIDTH = 150
GRID_ITEM_HEIGHT = 196
TRACK_LOAD_LIMIT = 5000


class MusicLibraryDialog(FloatingDialog):
    """本地音乐库：扫描进度 + 曲目网格 + 封面懒加载。"""

    def __init__(self, main_window, parent=None):
        super().__init__(parent or main_window, frameless=True, stay_on_top=False)
        self.window = main_window
        tr = main_window.language_manager.tr
        self.setWindowTitle(tr('music_library_title', '本地音乐库'))
        self.setMinimumSize(760, 620)

        self._library = getattr(main_window, 'music_library_service', None)
        self._cover_service = getattr(main_window, '_music_cover_service', None)
        self._items_by_path: dict = {}
        self._no_cover: set = set()
        self._pending_covers: set = set()
        self._suppress_search = False

        self._setup_ui()
        self._apply_theme()
        self._connect_services()
        from ui.theme_manager import safe_register_window
        safe_register_window(self)
        QTimer.singleShot(DelayMs.UI_REFRESH, self._reload)

    # ---------- 主题 ----------
    def reapply_styles(self):
        self._apply_theme()

    def _apply_theme(self):
        c = AppStyles._get_colors()
        r = AppStyles._get_style_border_radius()
        text_color = c.get('window_text')
        self.setStyleSheet(AppStyles.popup_dialog_style() + f"""
            QLabel {{ color: {text_color}; }}
            QGroupBox {{
                color: {text_color};
                border: 1px solid {c.get('mid')};
                border-radius: {r}px;
                margin-top: 12px; padding: 8px;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin; left: 10px; padding: 0 4px;
            }}
            QLineEdit, QComboBox {{
                background: {c.get('base')};
                color: {text_color};
                border: 1px solid {c.get('mid')};
                border-radius: {r}px;
                padding: 4px 6px;
            }}
            QListWidget {{
                background: {c.get('base')};
                color: {text_color};
                border: 1px solid {c.get('mid')};
                border-radius: {r}px;
                padding: 4px;
            }}
            QListWidget::item:selected {{
                background: {c.get('accent')};
                color: {c.get('highlighted_text')};
            }}
        """)

    # ---------- 界面 ----------
    def _setup_ui(self):
        tr = self.window.language_manager.tr
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self._info_label = QLabel(tr(
            'music_library_info',
            '选择音乐文件夹后会建立索引；再次扫描只重读改动过的文件。'))
        self._info_label.setWordWrap(True)
        layout.addWidget(self._info_label)

        root_group = QGroupBox(tr('music_library_roots', '音乐目录'))
        root_layout = QHBoxLayout(root_group)
        self._root_combo = QComboBox()
        self._root_combo.setMinimumWidth(280)
        root_layout.addWidget(self._root_combo, 1)

        self._add_root_btn = QPushButton(tr('music_library_add_folder', '添加文件夹...'))
        self._add_root_btn.clicked.connect(self._on_add_folder)
        root_layout.addWidget(self._add_root_btn)

        self._remove_root_btn = QPushButton(tr('music_library_remove_folder', '移除'))
        self._remove_root_btn.clicked.connect(self._on_remove_folder)
        root_layout.addWidget(self._remove_root_btn)

        self._scan_btn = QPushButton(tr('music_library_scan', '增量扫描'))
        self._scan_btn.clicked.connect(self._on_scan)
        root_layout.addWidget(self._scan_btn)

        self._stop_btn = QPushButton(tr('music_library_stop', '停止'))
        self._stop_btn.clicked.connect(self._on_stop_scan)
        self._stop_btn.setEnabled(False)
        root_layout.addWidget(self._stop_btn)
        layout.addWidget(root_group)

        self._progress_bar = QProgressBar()
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setVisible(False)
        layout.addWidget(self._progress_bar)

        self._status_label = QLabel('')
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText(
            tr('music_library_search_placeholder', '搜索标题 / 艺术家 / 专辑'))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._on_search_changed)
        layout.addWidget(self._search_edit)

        self._list_widget = QListWidget()
        self._list_widget.setViewMode(QListWidget.ViewMode.IconMode)
        self._list_widget.setIconSize(QSize(COVER_ICON_SIZE, COVER_ICON_SIZE))
        self._list_widget.setGridSize(QSize(GRID_ITEM_WIDTH, GRID_ITEM_HEIGHT))
        self._list_widget.setUniformItemSizes(True)
        self._list_widget.setMovement(QListWidget.Movement.Static)
        self._list_widget.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._list_widget.setWordWrap(True)
        self._list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._list_widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._list_widget.itemDoubleClicked.connect(lambda *_: self._play_selected())
        self._list_widget.verticalScrollBar().valueChanged.connect(self._schedule_visible_covers)
        layout.addWidget(self._list_widget, 1)

        btn_row = QHBoxLayout()
        self._play_btn = QPushButton(tr('music_library_play_selected', '播放选中'))
        self._play_btn.clicked.connect(self._play_selected)
        btn_row.addWidget(self._play_btn)

        self._play_all_btn = QPushButton(tr('music_library_play_all', '播放全部'))
        self._play_all_btn.clicked.connect(self._play_all)
        btn_row.addWidget(self._play_all_btn)

        self._enqueue_btn = QPushButton(tr('music_library_add_to_playlist', '加入播放列表'))
        self._enqueue_btn.clicked.connect(self._add_selected_to_playlist)
        btn_row.addWidget(self._enqueue_btn)

        btn_row.addStretch()

        self._refresh_btn = QPushButton(tr('ctx_refresh', '刷新'))
        self._refresh_btn.clicked.connect(self._reload)
        btn_row.addWidget(self._refresh_btn)

        close_btn = QPushButton(tr('playback_queue_close', '关闭'))
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._cover_timer = QTimer(self)
        self._cover_timer.setSingleShot(True)
        self._cover_timer.setInterval(80)
        self._cover_timer.timeout.connect(self._load_visible_covers)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(DelayMs.INPUT_DEBOUNCE)
        self._search_timer.timeout.connect(self._reload_tracks)

        self._library_timer = QTimer(self)
        self._library_timer.setSingleShot(True)
        self._library_timer.setInterval(600)
        self._library_timer.timeout.connect(self._reload_tracks)

    def _connect_services(self):
        library = self._library
        if library is not None:
            try:
                library.scan_started.connect(self._on_scan_started)
                library.scan_progress.connect(self._on_scan_progress)
                library.scan_finished.connect(self._on_scan_finished)
                library.library_changed.connect(self._on_library_changed)
                library.start_auto_recover()
            except Exception as e:
                logger.debug(f"连接音乐库信号失败: {e}")
        cover_service = self._cover_service
        if cover_service is not None:
            try:
                cover_service.cover_ready.connect(self._on_cover_ready)
            except Exception as e:
                logger.debug(f"连接封面信号失败: {e}")

    # ---------- 数据 ----------
    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(DelayMs.UI_REFRESH, self._reload)

    def _reload(self):
        self._reload_roots()
        self._reload_tracks()
        self._reload_stats()

    def _reload_roots(self):
        tr = self.window.language_manager.tr
        self._root_combo.clear()
        roots = []
        if self._library is not None:
            try:
                roots = [row['path'] for row in self._library.roots()]
            except Exception as e:
                logger.debug(f"读取音乐根目录失败: {e}")
        if not roots:
            self._root_combo.addItem(tr('music_library_no_root', '尚未添加音乐目录'), '')
        else:
            for path in roots:
                self._root_combo.addItem(path, path)
        has_root = bool(roots)
        self._scan_btn.setEnabled(has_root)
        self._remove_root_btn.setEnabled(has_root)

    def _reload_stats(self):
        if self._library is None:
            self._status_label.setText('')
            return
        try:
            stats = self._library.stats()
        except Exception as e:
            logger.debug(f"读取音乐库统计失败: {e}")
            return
        tr = self.window.language_manager.tr
        text = tr('music_library_stats', '曲目 {tracks} 首 · 挂起 {pending} 条').format(
            tracks=stats.get('tracks', 0), pending=stats.get('pending', 0))
        if stats.get('scanning'):
            text += tr('music_library_scanning_suffix', ' · 正在扫描')
        self._status_label.setText(text)

    def _on_search_changed(self, _text: str):
        if self._suppress_search:
            return
        self._search_timer.start()

    def _reload_tracks(self):
        tr = self.window.language_manager.tr
        self._list_widget.clear()
        self._items_by_path.clear()
        self._no_cover.clear()
        self._pending_covers.clear()
        if self._library is None:
            return
        search = self._search_edit.text().strip()
        try:
            tracks = self._library.query_tracks(search, limit=TRACK_LOAD_LIMIT)
            total = self._library.count_tracks(search)
        except Exception as e:
            logger.debug(f"查询音乐库失败: {e}")
            return
        if not tracks:
            empty = QListWidgetItem(tr('music_library_empty', '音乐库还是空的，先添加音乐文件夹并扫描'))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self._list_widget.addItem(empty)
            self._reload_stats()
            return
        for track in tracks:
            item = self._make_item(track)
            self._list_widget.addItem(item)
            self._items_by_path.setdefault(track['path'], []).append(item)
        if total > len(tracks):
            more = QListWidgetItem(
                tr('music_library_more', '还有 {count} 首未列出，用搜索缩小范围').format(
                    count=total - len(tracks)))
            more.setFlags(Qt.ItemFlag.NoItemFlags)
            self._list_widget.addItem(more)
        self._schedule_visible_covers()
        self._reload_stats()

    def _make_item(self, track: dict) -> QListWidgetItem:
        title = track.get('title') or track.get('path', '')
        artist = track.get('artist') or ''
        album = track.get('album') or ''
        subtitle = ' · '.join(part for part in (artist, album) if part)
        text = title if not subtitle else f"{title}\n{subtitle}"
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, track.get('path', ''))
        item.setToolTip(track.get('path', ''))
        item.setSizeHint(QSize(GRID_ITEM_WIDTH, GRID_ITEM_HEIGHT))
        return item

    # ---------- 封面（只读缓存） ----------
    def _schedule_visible_covers(self, *args):
        if not self._cover_timer.isActive():
            self._cover_timer.start()

    def _visible_items(self) -> list:
        widget = self._list_widget
        count = widget.count()
        if count <= 0:
            return []
        viewport = widget.viewport().rect()
        columns = max(1, viewport.width() // GRID_ITEM_WIDTH + 1)
        first = widget.indexAt(viewport.topLeft())
        last = widget.indexAt(viewport.bottomRight())
        first_row = first.row() if first.isValid() else 0
        last_row = last.row() if last.isValid() else min(count - 1, first_row + 8)
        start = max(0, first_row * columns - columns)
        end = min(count - 1, (last_row + 2) * columns + columns)
        return [widget.item(i) for i in range(start, end + 1)]

    def _load_visible_covers(self):
        service = self._cover_service
        if service is None:
            return
        for item in self._visible_items():
            if item is None:
                continue
            if not item.icon().isNull():
                continue
            path = item.data(Qt.ItemDataRole.UserRole)
            if not path or path in self._no_cover or path in self._pending_covers:
                continue
            cached = service.get_cached(path, COVER_ICON_SIZE)
            if cached:
                pixmap = QPixmap(cached)
                if not pixmap.isNull():
                    item.setIcon(QIcon(pixmap))
                continue
            if service.request(path, COVER_ICON_SIZE):
                self._pending_covers.add(path)

    def _on_cover_ready(self, track_path: str, size: int, cache_path: str):
        self._pending_covers.discard(track_path)
        if size != COVER_ICON_SIZE:
            return
        if not cache_path:
            self._no_cover.add(track_path)
            return
        if not self.isVisible():
            return
        pixmap = QPixmap(cache_path)
        if pixmap.isNull():
            self._no_cover.add(track_path)
            return
        icon = QIcon(pixmap)
        for item in self._items_by_path.get(track_path, []):
            item.setIcon(icon)

    # ---------- 扫描 ----------
    def _on_add_folder(self):
        tr = self.window.language_manager.tr
        directory = QFileDialog.getExistingDirectory(
            self, tr('music_library_add_folder', '添加文件夹...'), '')
        if not directory or self._library is None:
            return
        if not self._library.add_root(directory):
            self._status_label.setText(
                tr('music_library_add_failed', '无法添加该目录（可能不存在或已在列表中）'))
            return
        self._reload_roots()
        self._library.start_scan()

    def _on_remove_folder(self):
        path = self._root_combo.currentData()
        if not path or self._library is None:
            return
        removed = self._library.remove_root(path)
        tr = self.window.language_manager.tr
        self._status_label.setText(
            tr('music_library_removed_root', '已移除目录，同时清理 {count} 条索引').format(
                count=removed))
        self._reload()

    def _on_scan(self):
        if self._library is None:
            return
        if not self._library.start_scan():
            self._reload_stats()

    def _on_stop_scan(self):
        if self._library is not None:
            self._library.stop_scan()

    def _on_scan_started(self, root_count: int):
        tr = self.window.language_manager.tr
        self._progress_bar.setVisible(True)
        self._progress_bar.setRange(0, 0)
        self._stop_btn.setEnabled(True)
        self._scan_btn.setEnabled(False)
        self._status_label.setText(
            tr('music_library_scan_started', '开始扫描 {count} 个目录...').format(count=root_count))

    def _on_scan_progress(self, payload: dict):
        tr = self.window.language_manager.tr
        text = tr('music_library_scan_progress',
                  '已扫 {scanned} 项 · 新增 {added} · 更新 {updated} · 移除 {removed} · 挂起 {pending} · {elapsed}s'
                  ).format(
            scanned=payload.get('scanned', 0),
            added=payload.get('added', 0),
            updated=payload.get('updated', 0),
            removed=payload.get('removed', 0),
            pending=payload.get('pending', 0),
            elapsed=payload.get('elapsed', 0),
        )
        offline = payload.get('offline_roots') or []
        if offline:
            text += tr('music_library_offline_hint', ' · 离线目录已挂起 {count} 个').format(
                count=len(offline))
        self._status_label.setText(text)

    def _on_scan_finished(self, summary: dict):
        tr = self.window.language_manager.tr
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setVisible(False)
        self._stop_btn.setEnabled(False)
        self._scan_btn.setEnabled(self._root_combo.count() > 0)
        text = tr('music_library_scan_finished',
                  '扫描完成：重读 {changed} 项，跳过 {unchanged} 项，移除 {removed} 项，用时 {elapsed}s'
                  ).format(
            changed=summary.get('added', 0) + summary.get('updated', 0),
            unchanged=summary.get('unchanged', 0),
            removed=summary.get('removed', 0),
            elapsed=summary.get('elapsed', 0),
        )
        offline = summary.get('offline_roots') or []
        if offline:
            text += tr('music_library_offline_roots', '；离线挂起：{roots}').format(
                roots='、'.join(offline))
        if summary.get('stopped'):
            text += tr('music_library_scan_stopped', '（已手动停止）')
        self._status_label.setText(text)
        self._reload_tracks()
        self._reload_stats()

    def _on_library_changed(self):
        if not self.isVisible():
            return
        # 扫描过程中不重建列表（几千项重建会拖慢界面），等 scan_finished 统一刷新
        if self._library is not None and self._library.is_scanning():
            return
        if not self._library_timer.isActive():
            self._library_timer.start()

    # ---------- 播放 ----------
    @staticmethod
    def _path_of(item: Optional[QListWidgetItem]) -> str:
        if item is None:
            return ''
        return item.data(Qt.ItemDataRole.UserRole) or ''

    def _selected_paths(self) -> list:
        paths = []
        for item in self._list_widget.selectedItems():
            path = self._path_of(item)
            if path:
                paths.append(path)
        if not paths:
            path = self._path_of(self._list_widget.currentItem())
            if path:
                paths.append(path)
        return paths

    def _all_paths(self) -> list:
        paths = []
        for row in range(self._list_widget.count()):
            path = self._path_of(self._list_widget.item(row))
            if path:
                paths.append(path)
        return paths

    def _play_selected(self):
        self._play_paths(self._selected_paths())

    def _play_all(self):
        self._play_paths(self._all_paths())

    def _add_selected_to_playlist(self):
        self._enqueue_paths(self._selected_paths())

    def _to_channels(self, paths: list) -> list:
        maker = getattr(self.window, '_create_local_video_channel', None)
        channels = []
        for path in paths:
            if callable(maker):
                try:
                    channels.append(maker(path))
                    continue
                except Exception as e:
                    logger.debug(f"构造音乐频道失败: {e}")
            channels.append({'name': path, 'url': path, 'group': '', '_groups': []})
        return channels

    def _play_paths(self, paths: list):
        if not paths:
            return
        try:
            channels = self._to_channels(paths)
            add_batch = getattr(self.window, '_add_local_channels_batch', None)
            if callable(add_batch):
                add_batch(channels, play_first=True)
            else:
                self.window.play_channel(channels[0])
        except Exception as e:
            logger.error(f"从音乐库播放失败: {e}")

    def _enqueue_paths(self, paths: list):
        if not paths:
            return
        try:
            channels = self._to_channels(paths)
            add_batch = getattr(self.window, '_add_local_channels_batch', None)
            if callable(add_batch):
                add_batch(channels, play_first=False)
        except Exception as e:
            logger.error(f"加入播放列表失败: {e}")

    def closeEvent(self, event):
        from ui.theme_manager import safe_unregister_window
        self._cover_timer.stop()
        self._search_timer.stop()
        self._library_timer.stop()
        safe_unregister_window(self)
        super().closeEvent(event)
