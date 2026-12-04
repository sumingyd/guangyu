import re
import threading
from typing import List, Tuple, Optional

from services import channel_rules


def _flag_value(name: str) -> int:
    return re.IGNORECASE if str(name).upper() == 'IGNORECASE' else 0


def _words_pattern(words) -> Optional[re.Pattern]:
    items = [str(word) for word in (words or []) if word]
    if not items:
        return None
    return re.compile(r'(?:' + '|'.join(re.escape(word) for word in items) + r')$')


def _build_compiled(data: dict) -> dict:
    """编译清洗正则；步骤顺序与语义仍由 clean() 控制。"""
    cleaner = data.get('cleaner') or {}
    patterns = cleaner.get('patterns') or {}
    flags = cleaner.get('flags') or {}
    words = cleaner.get('suffix_words') or {}
    tokens = cleaner.get('tokens') or {}

    def compile_one(name: str) -> Optional[re.Pattern]:
        pattern = patterns.get(name)
        if not pattern:
            return None
        return re.compile(pattern, _flag_value(flags.get(name, '')))

    latin_words = words.get('latin_quality') or []
    cjk_words = words.get('cjk_quality') or []
    latin_pattern = None
    cjk_pattern = None
    if latin_words:
        latin_pattern = re.compile(
            r'\s*(?:' + '|'.join(re.escape(str(w)) for w in latin_words if w) + r')\s*$')
    if cjk_words:
        cjk_pattern = re.compile(
            r'\s*(?:' + '|'.join(re.escape(str(w)) for w in cjk_words if w) + r')\s*$')

    return {
        'cctv': compile_one('cctv'),
        'cctv_spaces': compile_one('cctv_spaces'),
        'cctv_4k_rest': compile_one('cctv_4k_rest'),
        'brackets': compile_one('brackets'),
        'brackets_keep': compile_one('brackets_keep'),
        'spaces': compile_one('spaces'),
        'hd_latin': latin_pattern,
        'hd_cjk': cjk_pattern,
        'hd_trailing': _words_pattern(words.get('trailing_single')),
        'channel_suffix': _words_pattern(words.get('channel')),
        'tokens': tokens,
    }


_compile_lock = threading.RLock()
_compiled = {
    'signature': None,
    'cctv': None,
    'cctv_spaces': None,
    'cctv_4k_rest': None,
    'brackets': None,
    'brackets_keep': None,
    'spaces': None,
    'hd_latin': None,
    'hd_cjk': None,
    'hd_trailing': None,
    'channel_suffix': None,
    'tokens': {},
}


def _get_compiled() -> dict:
    """按规则包签名缓存编译结果，规则版本变化时自动重建。"""
    data, signature = channel_rules.get_snapshot()
    with _compile_lock:
        if _compiled['signature'] != signature:
            _compiled.update(_build_compiled(data))
            _compiled['signature'] = signature
        return _compiled


class ChannelCleaner:

    def __init__(self):
        self.rules = {
            'remove_hd': True,
            'remove_brackets': True,
            'remove_channel_suffix': True,
            'normalize_cctv': True,
            'remove_spaces': True,
        }
        self._compiled = _get_compiled()

    def clean(self, name: str, rules: Optional[dict] = None) -> str:
        if not name:
            return name

        active = rules or self.rules
        cleaned = name

        if active.get('normalize_cctv', True):
            cleaned = self._clean_cctv(cleaned)

        if active.get('remove_brackets', True):
            cleaned = self._clean_brackets(cleaned)

        if active.get('remove_hd', True):
            cleaned = self._clean_hd(cleaned)

        if active.get('remove_channel_suffix', True) and self._compiled['channel_suffix'] is not None:
            cleaned = str(self._compiled['channel_suffix'].sub('', cleaned))

        if active.get('remove_spaces', True) and self._compiled['spaces'] is not None:
            cleaned = str(self._compiled['spaces'].sub('', cleaned)).strip()

        return cleaned

    def _clean_cctv(self, name: str) -> str:
        pattern = self._compiled['cctv']
        if pattern is None:
            return name
        m = pattern.match(name)
        if m:
            tokens = self._compiled['tokens']
            num = m.group(1)
            spaces = self._compiled['cctv_spaces']
            rest = (spaces.sub('', m.group(2)) if spaces is not None else m.group(2)).strip()
            if num == '5' and rest.startswith('+'):
                return tokens.get('cctv_5_plus', 'CCTV5+')
            elif num == '4' and tokens.get('europe', '欧洲') in rest:
                return tokens.get('cctv_4_europe', 'CCTV4欧洲')
            elif num == '4' and tokens.get('america', '美洲') in rest:
                return tokens.get('cctv_4_america', 'CCTV4美洲')
            elif self._compiled['cctv_4k_rest'] is not None and self._compiled['cctv_4k_rest'].match(rest):
                return tokens.get('cctv_4k', 'CCTV4K')
            else:
                return tokens.get('cctv_prefix', 'CCTV') + num
        return name

    def _clean_brackets(self, name: str) -> str:
        pattern = self._compiled['brackets']
        if pattern is None:
            return name
        keep = self._compiled['brackets_keep']
        keep_value = self._compiled['tokens'].get('brackets_keep_value', '4K')

        def replace_bracket(match):
            inner = match.group(1)
            if keep is not None and keep.search(inner):
                return keep_value
            return ''

        return str(pattern.sub(replace_bracket, name))

    def _clean_hd(self, name: str) -> str:
        cleaned = name
        for pattern in (self._compiled['hd_latin'],
                        self._compiled['hd_cjk'],
                        self._compiled['hd_trailing']):
            if pattern is not None:
                cleaned = str(pattern.sub('', cleaned))
        return cleaned

    def preview(self, channels: list, rules: Optional[dict] = None, indices: Optional[list] = None) -> List[dict]:
        results = []
        target_indices = indices if indices is not None else list(range(len(channels)))
        for i in target_indices:
            idx = int(i)
            if idx >= len(channels):
                continue
            ch = channels[idx]
            name = str(ch.get('name', ''))
            cleaned = self.clean(name, rules)
            if cleaned != name and cleaned:
                results.append({
                    'index': idx,
                    'name': name,
                    'cleaned': cleaned,
                })
        return results

    def get_rule_descriptions(self) -> List[Tuple[str, str]]:
        return [
            ('remove_hd', '去除"高清/HD/超高清"后缀'),
            ('remove_brackets', '去除括号内容(保留4K)'),
            ('remove_channel_suffix', '去除"频道"后缀'),
            ('normalize_cctv', 'CCTV名称规范化'),
            ('remove_spaces', '去除多余空格/连字符'),
        ]
