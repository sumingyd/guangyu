"""启动主题解析（纯逻辑，不依赖 Qt）。

* `--theme classic` 只影响本次启动，不写回配置；
* 配置里的主题 id 非法时回退 classic，并由调用方记录日志/修正配置。
"""

THEME_FLAG = '--theme'


def parse_theme_argument(argv):
    """从命令行提取 `--theme <id>` 或 `--theme=<id>`，找不到返回空串。"""
    args = list(argv or [])
    for index, arg in enumerate(args):
        if arg == THEME_FLAG and index + 1 < len(args):
            return str(args[index + 1]).strip()
        if isinstance(arg, str) and arg.startswith(THEME_FLAG + '='):
            return arg.split('=', 1)[1].strip()
    return ''


def strip_theme_argument(argv):
    """去掉 `--theme` 及其值，避免它被当成待打开的文件路径。"""
    args = list(argv or [])
    result = []
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg == THEME_FLAG:
            skip = True
            continue
        if isinstance(arg, str) and arg.startswith(THEME_FLAG + '='):
            continue
        result.append(arg)
    return result


def resolve_startup_theme(saved_theme, override, valid_ids, default='classic'):
    """返回 (theme_id, reason)。

    reason: override / saved / invalid-override / invalid-saved / default
    """
    valid = set(valid_ids or ())
    if override:
        if override in valid:
            return override, 'override'
        return default, 'invalid-override'
    if saved_theme:
        if saved_theme in valid:
            return saved_theme, 'saved'
        return default, 'invalid-saved'
    return default, 'default'
