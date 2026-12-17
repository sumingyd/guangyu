"""撤销/重做栈 - Command 模式实现

设计：
- Command 基类定义 execute/undo/redo/description 接口
- UndoStack 管理命令历史，支持 undo/redo/clear
- 提供 AddChannel/RemoveChannel/UpdateChannel/MoveChannel 等常用命令子类
- 通过 PySide6 信号通知 UI 更新菜单状态

使用方式：
    stack = UndoStack()
    cmd = AddChannelCommand(model, channel_info)
    stack.push(cmd)  # 执行并压栈
    stack.undo()     # 撤销
    stack.redo()     # 重做
"""
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, Signal

from core.log_manager import global_logger as logger


class Command:
    """命令基类"""
    def __init__(self, description: str = ''):
        self._description = description

    def execute(self) -> bool:
        """执行命令，返回是否成功"""
        return True

    def undo(self) -> bool:
        """撤销命令，返回是否成功"""
        return True

    def redo(self) -> bool:
        """重做命令（默认调用 execute）"""
        return self.execute()

    @property
    def description(self) -> str:
        return self._description or self.__class__.__name__


# 最大栈深度（避免无限增长）
_MAX_STACK_SIZE = 200


class UndoStack(QObject):
    """撤销/重做栈"""
    can_undo_changed = Signal(bool)
    can_redo_changed = Signal(bool)
    undo_text_changed = Signal(str)
    redo_text_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._undo_stack: List[Command] = []
        self._redo_stack: List[Command] = []

    def push(self, cmd: Command) -> bool:
        """执行命令并压入撤销栈，清空重做栈"""
        try:
            ok = cmd.execute()
            if not ok:
                return False
        except Exception as e:
            logger.error(f"执行命令失败: {e}")
            return False
        self._undo_stack.append(cmd)
        # 限制栈深度
        if len(self._undo_stack) > _MAX_STACK_SIZE:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._emit_signals()
        return True

    def push_applied(self, cmd: Command) -> None:
        """登记一个界面上已经执行完成的命令（不会再次 execute）。

        界面删除涉及确认框、文件删除与持久化，通常先完成操作再登记撤销；
        此时只能用本方法，否则 push() 会重复执行。
        """
        self._undo_stack.append(cmd)
        if len(self._undo_stack) > _MAX_STACK_SIZE:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._emit_signals()

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        cmd = self._undo_stack.pop()
        try:
            ok = cmd.undo()
        except Exception as e:
            logger.error(f"撤销命令失败: {e}")
            # 撤销失败时把命令放回栈
            self._undo_stack.append(cmd)
            return False
        if ok:
            self._redo_stack.append(cmd)
        else:
            # 撤销失败，把命令放回栈
            self._undo_stack.append(cmd)
        self._emit_signals()
        return ok

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        cmd = self._redo_stack.pop()
        try:
            ok = cmd.redo()
        except Exception as e:
            logger.error(f"重做命令失败: {e}")
            self._redo_stack.append(cmd)
            return False
        if ok:
            self._undo_stack.append(cmd)
        else:
            self._redo_stack.append(cmd)
        self._emit_signals()
        return ok

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo_text(self) -> str:
        return self._undo_stack[-1].description if self._undo_stack else ''

    def redo_text(self) -> str:
        return self._redo_stack[-1].description if self._redo_stack else ''

    def clear(self):
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._emit_signals()

    def _emit_signals(self):
        self.can_undo_changed.emit(self.can_undo())
        self.can_redo_changed.emit(self.can_redo())
        self.undo_text_changed.emit(self.undo_text())
        self.redo_text_changed.emit(self.redo_text())


# ===================== 频道相关命令 =====================

class AddChannelCommand(Command):
    """添加频道命令"""

    def __init__(self, model, channel_info: Dict[str, Any], description: str = ''):
        super().__init__(description or f"添加频道: {channel_info.get('name', '')}")
        self._model = model
        self._channel = dict(channel_info)
        self._row = -1

    def execute(self) -> bool:
        try:
            before_count = len(self._model.channels)
            self._model.add_channel(self._channel, is_from_file=False)
            after_count = len(self._model.channels)
            if after_count > before_count:
                # 新增成功，记录新增位置
                self._row = after_count - 1
                return True
            # 已存在相同URL，未新增
            return False
        except Exception as e:
            logger.error(f"AddChannelCommand execute 失败: {e}")
            return False

    def undo(self) -> bool:
        try:
            if self._row < 0 or self._row >= len(self._model.channels):
                return False
            return self._model.remove_channel(self._row)
        except Exception as e:
            logger.error(f"AddChannelCommand undo 失败: {e}")
            return False


class RemoveChannelCommand(Command):
    """删除频道命令"""

    def __init__(self, model, row: int, description: str = ''):
        self._model = model
        self._row = row
        self._channel: Optional[Dict[str, Any]] = None
        name = ''
        try:
            if 0 <= row < len(model.channels):
                name = model.channels[row].get('name', '')
        except Exception as e:
            logger.debug(f"__init__: {e}")
        super().__init__(description or f"删除频道: {name}")

    def execute(self) -> bool:
        try:
            if not (0 <= self._row < len(self._model.channels)):
                return False
            self._channel = dict(self._model.channels[self._row])
            return self._model.remove_channel(self._row)
        except Exception as e:
            logger.error(f"RemoveChannelCommand execute 失败: {e}")
            return False

    def undo(self) -> bool:
        try:
            if not self._channel:
                return False
            before_count = len(self._model.channels)
            self._model.add_channel(self._channel, is_from_file=False)
            after_count = len(self._model.channels)
            if after_count > before_count:
                # 重新插入到原位置（如果可能）
                new_row = after_count - 1
                if new_row != self._row and 0 <= self._row <= after_count - 1:
                    # 这里操作的是模型内部列表，必须用 Qt 的整表重置通知；
                    # 之前调用不存在的 beginResetRows/endResetRows，异常被吞后
                    # 频道停在了末尾，看起来像“撤销无效”。
                    begin = getattr(self._model, 'beginResetModel', None)
                    end = getattr(self._model, 'endResetModel', None)
                    if callable(begin):
                        begin()
                    try:
                        ch = self._model.channels.pop(new_row)
                        self._model.channels.insert(self._row, ch)
                    finally:
                        if callable(end):
                            end()
                return True
            return False
        except Exception as e:
            logger.error(f"RemoveChannelCommand undo 失败: {e}")
            return False


class RemoveLocalChannelsCommand(Command):
    """删除本地频道块中的一条或多条频道，可撤销。

    界面删除直接作用在 window.channel_store 的本地块，而不是聚合后的
    channel_model 行号；聚合表会按 URL 去重，两者的下标并不等价。
    """

    def __init__(self, window, removed, on_changed=None, description: str = ''):
        self._window = window
        self._removed = [
            (int(idx), dict(channel)) for idx, channel in removed
        ]
        self._on_changed = on_changed
        names = [ch.get('name', '') for _idx, ch in self._removed if ch.get('name')]
        if description:
            text = description
        elif len(names) == 1:
            text = f"删除频道: {names[0]}"
        else:
            text = f"删除频道 ({len(self._removed)} 项)"
        super().__init__(text)

    def _channels(self):
        return self._window.channel_store.local_channels

    @staticmethod
    def _find_position(channels, channel, preferred: int):
        """优先命中原下标；列表已变化时按播放地址查找。"""
        url = channel.get('url', '')
        if 0 <= preferred < len(channels) and channels[preferred].get('url') == url:
            return preferred
        for i, item in enumerate(channels):
            if item.get('url') == url:
                return i
        return None

    def execute(self) -> bool:
        store = self._window.channel_store
        channels = store.local_channels
        for idx, channel in sorted(self._removed, key=lambda x: x[0], reverse=True):
            pos = self._find_position(channels, channel, idx)
            if pos is not None:
                store.remove_at('local', pos)
                channels = store.local_channels
        self._notify()
        return True

    def undo(self) -> bool:
        store = self._window.channel_store
        channels = store.local_channels
        for idx, channel in sorted(self._removed, key=lambda x: x[0]):
            if any(item.get('url') == channel.get('url') for item in channels):
                continue
            store.insert('local', max(0, min(idx, len(channels))), dict(channel))
            channels = store.local_channels
        self._notify()
        return True

    def _notify(self):
        if not callable(self._on_changed):
            return
        try:
            self._on_changed()
        except Exception as e:
            logger.debug(f"RemoveLocalChannelsCommand 刷新失败: {e}")


class UpdateChannelCommand(Command):
    """更新频道命令"""

    def __init__(self, model, index: int, new_channel: Dict[str, Any], description: str = ''):
        self._model = model
        self._index = index
        self._new_channel = dict(new_channel)
        self._old_channel: Optional[Dict[str, Any]] = None
        name = new_channel.get('name', '')
        super().__init__(description or f"更新频道: {name}")

    def execute(self) -> bool:
        try:
            if not (0 <= self._index < len(self._model.channels)):
                return False
            # 保存旧值（深拷贝）
            self._old_channel = dict(self._model.channels[self._index])
            return self._model.update_channel(self._index, self._new_channel)
        except Exception as e:
            logger.error(f"UpdateChannelCommand execute 失败: {e}")
            return False

    def undo(self) -> bool:
        try:
            if not self._old_channel:
                return False
            return self._model.update_channel(self._index, self._old_channel)
        except Exception as e:
            logger.error(f"UpdateChannelCommand undo 失败: {e}")
            return False


class BatchCommand(Command):
    """批量命令组合（原子操作）"""

    def __init__(self, commands: List[Command], description: str = ''):
        super().__init__(description or f"批量操作 ({len(commands)} 项)")
        self._commands = list(commands)

    def execute(self) -> bool:
        executed = []
        for cmd in self._commands:
            try:
                if cmd.execute():
                    executed.append(cmd)
                else:
                    # 失败则回滚已执行的
                    for done in reversed(executed):
                        try:
                            done.undo()
                        except Exception as e:
                            logger.debug(f"execute: {e}")
                    return False
            except Exception as e:
                logger.error(f"BatchCommand execute 失败: {e}")
                for done in reversed(executed):
                    try:
                        done.undo()
                    except Exception as e:
                        logger.debug(f"execute: {e}")
                return False
        return True

    def undo(self) -> bool:
        all_ok = True
        for cmd in reversed(self._commands):
            try:
                cmd.undo()
            except Exception as e:
                all_ok = False
                logger.error(f"BatchCommand undo 失败: {e}")
        return all_ok

    def redo(self) -> bool:
        all_ok = True
        for cmd in self._commands:
            try:
                cmd.redo()
            except Exception as e:
                all_ok = False
                logger.error(f"BatchCommand redo 失败: {e}")
        return all_ok
