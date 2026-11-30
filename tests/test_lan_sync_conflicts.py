"""同步冲突记录测试：远端胜出、本地胜出、同设备更新与去重。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.lan_sync.conflicts import format_conflict
from services.lan_sync.store import SyncStore

DEV_A = 'aaaaaaa1'
DEV_B = 'bbbbbbb2'
DEV_C = 'ccccccc3'


def _record(name, hlc, entity='favorite', key='http://live/1.m3u8', field='name'):
    return {'entity': entity, 'key': key, 'field': field, 'value': name, 'hlc': hlc}


def test_remote_wins_records_conflict(tmp_path):
    store = SyncStore(str(tmp_path / 'sync.db'))
    store.merge_records([_record('本机名', f'0000000001000-0000-{DEV_A}')])

    remote = _record('对方名', f'0000000002000-0000-{DEV_B}')
    assert store.merge_records([remote], detect_conflicts=True) == 1
    assert store.get_record('favorite', 'http://live/1.m3u8', 'name')['value'] == '对方名'

    conflicts = store.conflicts()
    assert len(conflicts) == 1
    assert conflicts[0]['winner'] == 'remote'
    assert conflicts[0]['local_value'] == '本机名'
    assert conflicts[0]['remote_value'] == '对方名'
    assert '采用对方' in format_conflict(conflicts[0])
    assert '收藏' in format_conflict(conflicts[0])

    # 同样的对端记录再次合并：值相同，不再重复记冲突
    store.merge_records([remote], detect_conflicts=True)
    assert len(store.conflicts()) == 1
    assert store.count_conflicts() == 1


def test_local_wins_keeps_value_and_records_conflict(tmp_path):
    store = SyncStore(str(tmp_path / 'sync.db'))
    store.merge_records([_record('本机新名', f'0000000002000-0000-{DEV_A}')])

    older_remote = _record('对方旧名', f'0000000001000-0000-{DEV_B}')
    assert store.merge_records([older_remote], detect_conflicts=True) == 0
    assert store.get_record('favorite', 'http://live/1.m3u8', 'name')['value'] == '本机新名'

    conflicts = store.conflicts()
    assert len(conflicts) == 1
    assert conflicts[0]['winner'] == 'local'
    assert '保留本机' in format_conflict(conflicts[0])

    # 反复收到同一条旧记录也只提示一次
    store.merge_records([older_remote], detect_conflicts=True)
    assert store.count_conflicts() == 1


def test_same_device_update_is_not_conflict(tmp_path):
    store = SyncStore(str(tmp_path / 'sync.db'))
    store.merge_records([_record('第一版', f'0000000001000-0000-{DEV_A}')])
    store.merge_records([_record('第二版', f'0000000002000-0000-{DEV_A}')],
                        detect_conflicts=True)
    assert store.count_conflicts() == 0
    assert store.get_record('favorite', 'http://live/1.m3u8', 'name')['value'] == '第二版'


def test_conflict_values_are_human_readable(tmp_path):
    store = SyncStore(str(tmp_path / 'sync.db'))
    store.merge_records([{
        'entity': 'playlist_source', 'key': 'src-1', 'field': 'enabled',
        'value': True, 'hlc': f'0000000001000-0000-{DEV_A}',
    }])
    store.merge_records([{
        'entity': 'playlist_source', 'key': 'src-1', 'field': 'enabled',
        'value': False, 'hlc': f'0000000002000-0000-{DEV_C}',
    }], detect_conflicts=True)

    entry = store.conflicts()[0]
    text = format_conflict(entry)
    assert '订阅源' in text and '启用状态' in text
    assert '采用对方' in text and '本机原值：启用' in text
