"""录制落盘测试：命名清洗、任务表、旁挂元数据、索引与磁盘统计。"""

import json
import os

from services.recording_storage import (
    RecordingStore,
    build_output_path,
    default_recordings_dir,
    metadata_path_for,
    sanitize_component,
)


def test_sanitize_component_removes_invalid_chars():
    assert sanitize_component('CCTV-1 综合/高清') == 'CCTV-1 综合_高清'
    assert sanitize_component('a<b>c:d"e|f?g*h') == 'a_b_c_d_e_f_g_h'
    assert sanitize_component('   ') == '未命名'
    assert sanitize_component('', fallback='未知频道') == '未知频道'
    assert sanitize_component('x' * 80).__len__() <= 40


def test_build_output_path_layout_and_uniqueness(tmp_path):
    used = set()
    first = build_output_path(str(tmp_path), 'CCTV 1', '新闻联播', 1700000000000, used)
    assert os.path.dirname(first) == os.path.join(str(tmp_path), 'CCTV 1')
    assert os.path.basename(first).endswith('-新闻联播.ts')
    import re
    assert re.match(r'^\d{8}-\d{4}-新闻联播\.ts$', os.path.basename(first))

    used.add(first)
    second = build_output_path(str(tmp_path), 'CCTV 1', '新闻联播', 1700000000000, used)
    assert second != first and second.endswith('-2.ts')


def test_task_table_roundtrip(tmp_path):
    store = RecordingStore(recordings_dir=str(tmp_path / 'rec'), task_file=str(tmp_path / 'tasks.json'))
    assert store.load_tasks() == []
    tasks = [{'id': 'a', 'channel_name': 'CCTV1', 'url': 'http://x/1.ts'}]
    assert store.save_tasks(tasks)
    assert store.load_tasks() == tasks


def test_task_table_tolerates_broken_json(tmp_path):
    task_file = tmp_path / 'tasks.json'
    task_file.write_text('{broken', encoding='utf-8')
    store = RecordingStore(recordings_dir=str(tmp_path / 'rec'), task_file=str(task_file))
    assert store.load_tasks() == []


def test_metadata_and_index(tmp_path):
    store = RecordingStore(recordings_dir=str(tmp_path / 'rec'), task_file=str(tmp_path / 'tasks.json'))
    ts_path = str(tmp_path / 'rec' / 'CCTV1' / '20231114-2213-新闻联播.ts')
    os.makedirs(os.path.dirname(ts_path), exist_ok=True)
    with open(ts_path, 'wb') as f:
        f.write(b'x' * 1234)

    store.write_metadata(ts_path, {'channel': 'CCTV1', 'program': '新闻联播',
                                   'start_ms': 1700000000000, 'status': 'completed'})
    meta_path = metadata_path_for(ts_path)
    assert os.path.exists(meta_path)
    meta = json.loads(open(meta_path, encoding='utf-8').read())
    assert meta['channel'] == 'CCTV1'
    assert meta['file_path'] == ts_path

    store.upsert_index_entry({'file_path': ts_path, 'channel': 'CCTV1', 'start_ms': 1700000000000})
    index = store.load_index()
    assert len(index) == 1 and index[0]['file_path'] == ts_path

    # 同一路径重复写入是更新而不是追加
    store.upsert_index_entry({'file_path': ts_path, 'channel': 'CCTV1 HD', 'start_ms': 1700000000000})
    index = store.load_index()
    assert len(index) == 1 and index[0]['channel'] == 'CCTV1 HD'


def test_used_bytes_and_empty_file_cleanup(tmp_path):
    store = RecordingStore(recordings_dir=str(tmp_path / 'rec'), task_file=str(tmp_path / 'tasks.json'))
    store.ensure_dir()
    assert store.used_bytes() == 0
    file_path = str(tmp_path / 'rec' / 'a.ts')
    with open(file_path, 'wb') as f:
        f.write(b'x' * 2048)
    assert store.used_bytes() == 2048
    assert store.file_size(file_path) == 2048

    empty_path = str(tmp_path / 'rec' / 'empty.ts')
    open(empty_path, 'wb').close()
    assert store.remove_empty_file(empty_path)
    assert not os.path.exists(empty_path)
    # 非空文件不会被误删
    assert not store.remove_empty_file(file_path)


def test_default_recordings_dir_under_export_dir():
    assert default_recordings_dir().replace('\\', '/').endswith('/recordings')
