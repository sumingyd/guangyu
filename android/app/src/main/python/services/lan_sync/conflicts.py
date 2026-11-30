"""把同步冲突记录转成用户能看懂的一句话（桌面设置页与 Android 共用）。"""

ENTITY_LABELS = {
    'favorite': '收藏',
    'playlist_source': '订阅源',
}

FIELD_LABELS = {
    'present': '收藏状态',
    'name': '名称',
    'url': '地址',
    'logo': '台标',
    'group': '分组',
    'tvg_id': 'tvg-id',
    'enabled': '启用状态',
}


def describe_value(field, value):
    """字段值转文案；收藏/启用的布尔值不直接显示 True/False。"""
    if field == 'present':
        return '已取消收藏' if value is False else '已收藏'
    if field == 'enabled':
        return '启用' if value else '停用'
    text = str(value if value is not None else '').strip()
    return text or '空'


def format_conflict(entry) -> str:
    entity = ENTITY_LABELS.get(entry.get('entity'), str(entry.get('entity') or '记录'))
    field = FIELD_LABELS.get(entry.get('field'), str(entry.get('field') or ''))
    key = str(entry.get('key') or '')
    target = key if len(key) <= 36 else key[:33] + '...'
    local = describe_value(entry.get('field'), entry.get('local_value'))
    remote = describe_value(entry.get('field'), entry.get('remote_value'))
    if entry.get('winner') == 'local':
        result = f'保留本机（对方：{remote}）'
    else:
        result = f'采用对方（本机原值：{local}）'
    return f'{entity}「{target}」{field}：{result}'
