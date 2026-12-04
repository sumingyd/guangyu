import re
import unicodedata
from typing import Optional, List, Tuple, Callable, Union, Dict
from re import Pattern
from difflib import SequenceMatcher

from services.logo_index import get_index

LogoRule = Tuple[Pattern, Union[str, Callable[[re.Match], Optional[str]]]]


class LogoMatcher:
    """频道名 → 台标文件名匹配。

    台标清单来自 services/logo_index（仓库 img/ 自动生成，可远程更新），
    不再维护「频道名 → 文件名」的全量映射；这里只保留少量歧义/别名例外。
    """

    LOGO_BASE_URL = 'https://raw.githubusercontent.com/sumingyd/guangyu/main/img/'

    # ── 频道名中需要去除的画质后缀（长后缀在前，避免只去掉「高清」留下「超」）──
    _QUALITY_SUFFIXES: Tuple[str, ...] = (
        '超高清', '1080P', '1080I', '720P', 'H.265', 'H265', 'HEVC',
        '原画', '蓝光', '无台标', '纯净', '超清', '标清', '流畅',
        'FHD', 'UHD', '高清', 'HD', '4K', '8K',
    )

    # ── 频道名中需要去除的通用后缀（按长度降序排列）──
    _GENERIC_SUFFIXES: Tuple[str, ...] = (
        '广播电视台', '电视台', '卫视台', '频道', '电视', '卫视',
    )

    # 特殊字符（括号、标记等）
    _SPECIAL_CHARS_RE = re.compile(r'[()（）\[\]【】{}<>《》\*×]')

    # 分隔符（用于创建紧凑版本）
    _SEPARATOR_RE = re.compile(r'[\s\-_.·•‧・/\\|,，、]+')

    # ── 歧义 / 别名例外表 ──
    # 只处理无法靠索引名直接命中的情况（CCTV 子频道简称、教育台编号、澳门等）。
    # 键为归一化（去分隔符、小写）后的频道名，值为台标名（不含扩展名）。
    _EXCEPTION_RULES: Tuple[Tuple[Pattern, str], ...] = (
        (re.compile(r'^中国教育(?:电视台)?1(?:套|台|频道)?$'), 'CETV1'),
        (re.compile(r'^中国教育(?:电视台)?2(?:套|台|频道)?$'), 'CETV2'),
        (re.compile(r'^中国教育(?:电视台)?3(?:套|台|频道)?$'), 'CETV3'),
        (re.compile(r'^中国教育(?:电视台)?4(?:套|台|频道)?$'), 'CETV4'),
        (re.compile(r'^国防军事$'), 'CCTV7'),
        (re.compile(r'^农业农村$'), 'CCTV17'),
        (re.compile(r'^奥林匹克$'), 'CCTV16'),
        (re.compile(r'^五环$'), 'CCTV16五环'),
        (re.compile(r'^体育赛事$'), 'CCTV5+'),
        (re.compile(r'^风云音乐$'), 'CCTV风云音乐'),
        (re.compile(r'^风云足球$'), 'CCTV风云足球'),
        (re.compile(r'^风云剧场$'), 'CCTV风云剧场'),
        (re.compile(r'^兵器科技$'), 'CCTV兵器科技'),
        (re.compile(r'^怀旧剧场$'), 'CCTV怀旧剧场'),
        (re.compile(r'^女性时尚$'), 'CCTV女性时尚'),
        (re.compile(r'^世界地理$'), 'CCTV世界地理'),
        (re.compile(r'^卫生健康$'), 'CCTV卫生健康'),
        (re.compile(r'^央视台球$'), 'CCTV央视台球'),
        (re.compile(r'^央视文化精品$'), 'CCTV央视文化精品'),
        (re.compile(r'^高尔夫网球$'), 'CCTV高尔夫网球'),
        (re.compile(r'^中视购物$'), 'CCTV中视购物'),
        (re.compile(r'^戏曲频道$'), 'CCTV戏曲频道'),
        (re.compile(r'^娱乐频道$'), 'CCTV娱乐频道'),
        (re.compile(r'^澳门(?:电视台)?$'), '澳门电视台'),
        (re.compile(r'^澳视$'), '澳门电视台'),
        (re.compile(r'^澳亚$'), '澳门电视台'),
        (re.compile(r'^红色影院$'), '红色影视'),
        (re.compile(r'^chc$'), 'CHC高清电影'),
    )

    def __init__(self, base_url: Optional[str] = None, stems=None):
        self.base_url: str = base_url if base_url is not None else self.LOGO_BASE_URL
        self._auto_index = stems is None
        if stems is None:
            stems, version = get_index()
        else:
            version = 0
        self._index_version = version
        self._set_stems(stems)
        self.rules: List[LogoRule] = self._build_exception_rules()

    # ── 索引 ──

    def _set_stems(self, stems):
        clean = []
        seen = set()
        for stem in stems or ():
            if not isinstance(stem, str):
                continue
            stem = stem.strip()
            if not stem or stem == '已停用':
                continue
            key = stem.casefold()
            if key in seen:
                continue
            seen.add(key)
            clean.append(stem)

        # 按长度降序、名称升序，保证同分候选顺序稳定
        self._logo_stems_sorted: List[str] = sorted(clean, key=lambda s: (-len(s), s.casefold(), s))
        self._logo_map: Dict[str, Optional[str]] = {}
        for stem in clean:
            key = stem.casefold()
            self._logo_map[key] = None if key in self._logo_map else stem

        self._logo_compact_map: Dict[str, Optional[str]] = {}
        for stem in clean:
            compact = self._SEPARATOR_RE.sub('', stem.casefold())
            if not compact:
                continue
            self._logo_compact_map[compact] = (
                None if compact in self._logo_compact_map else stem
            )

    def _ensure_index(self):
        if not self._auto_index:
            return
        stems, version = get_index()
        if version != self._index_version:
            self._index_version = version
            self._set_stems(stems)

    def _build_exception_rules(self) -> List[LogoRule]:
        available = set(self._logo_stems_sorted)
        return [(pattern, target) for pattern, target in self._EXCEPTION_RULES
                if target in available]

    # ════════════════════════════════════════════════════════
    #  归一化
    # ════════════════════════════════════════════════════════

    @classmethod
    def _normalize(cls, name: str) -> str:
        """全角转半角、去括号与特殊标记、去空白。"""
        text = unicodedata.normalize('NFKC', str(name or ''))
        text = cls._SPECIAL_CHARS_RE.sub('', text)
        text = re.sub(r'\s+', '', text)
        return text.strip(' -_.·•‧・/\\|,，、')

    @staticmethod
    def _strip_suffix(text: str, suffixes: Tuple[str, ...]) -> str:
        """从文本末尾移除匹配的后缀（仅移除一个最长的匹配项）。"""
        low = text.casefold()
        for suffix in suffixes:
            if low.endswith(suffix.casefold()) and len(text) > len(suffix):
                return text[:-len(suffix)].strip(' -_.·•‧・/\\|,，、')
        return text

    def _get_variants(self, name: str) -> List[str]:
        """生成频道名的归一化变体（保守 → 激进）。"""
        cleaned = self._normalize(name)
        if not cleaned:
            return []

        variants: List[str] = [cleaned]

        def add(value: str):
            value = value.strip(' -_.·•‧・/\\|,，、')
            if value and value not in variants:
                variants.append(value)

        # 去画质后缀，最多两层（如「高清4K」）
        stripped = cleaned
        for _ in range(2):
            nxt = self._strip_suffix(stripped, self._QUALITY_SUFFIXES)
            if nxt == stripped:
                break
            stripped = nxt
            add(stripped)

        # 去通用后缀（对已去画质的版本与原始版本各试一次）
        for base in list(variants):
            generic = self._strip_suffix(base, self._GENERIC_SUFFIXES)
            if generic != base:
                add(generic)

        # 每个变体的紧凑形式（去分隔符）
        for base in list(variants):
            compact = self._SEPARATOR_RE.sub('', base)
            if compact != base:
                add(compact)

        return variants

    def _match_exception(self, variant: str) -> Optional[str]:
        compact = self._SEPARATOR_RE.sub('', variant.casefold())
        for pattern, target in self.rules:
            if pattern.match(compact):
                return target
        return None

    # ════════════════════════════════════════════════════════
    #  分层匹配
    # ════════════════════════════════════════════════════════

    def _match_variant(self, variant: str) -> Optional[Tuple[str, float]]:
        """对单个归一化变体做精确 / 紧凑 / 前缀 / 包含匹配。"""
        if not variant or len(variant) < 2:
            return None

        key = variant.casefold()

        # ── 精确匹配 ──
        if key in self._logo_map:
            stem = self._logo_map[key]
            return (stem, 1.0) if stem else None

        # 紧凑版本精确匹配
        compact = self._SEPARATOR_RE.sub('', key)
        if compact in self._logo_compact_map:
            stem = self._logo_compact_map[compact]
            return (stem, 1.0) if stem else None

        # ── 前缀 / 包含匹配 ──
        best_score: float = 0.0
        best_stems: List[str] = []

        for logo_stem in self._logo_stems_sorted:
            sk = logo_stem.casefold()
            score = 0.0

            if key.startswith(sk):
                # 频道名以台标名开头
                score = len(sk) / len(key)
            elif sk.startswith(key) and len(key) >= 3:
                # 台标名以频道名开头
                score = len(key) / len(sk) * 0.9
            elif sk in key:
                pos = key.find(sk)
                ratio = len(sk) / len(key)
                if 0 < pos <= 4 and len(sk) >= 3:
                    # 地区前缀：如「山东济南新闻综合」→「济南新闻」
                    score = 0.8 + 0.15 * ratio
                elif len(sk) >= 3:
                    score = ratio * 0.8
            elif len(sk) >= 3 and key in sk:
                score = len(key) / len(sk) * 0.75

            if score <= 0:
                continue
            if score > best_score + 1e-9:
                best_score = score
                best_stems = [logo_stem]
            elif abs(score - best_score) <= 1e-9:
                best_stems.append(logo_stem)

        if best_score >= 0.5 and len(best_stems) == 1:
            return best_stems[0], best_score
        return None

    def _fuzzy_match(self, name: str) -> Optional[str]:
        """序列相似度兜底；多个候选同分则不猜。"""
        key = (name or '').casefold()
        if len(key) < 2:
            return None

        scored: List[Tuple[float, str]] = []
        for logo_stem in self._logo_stems_sorted:
            sk = logo_stem.casefold()
            if len(key) >= 2:
                # 中文台名前两字通常代表来源/地区，只差一个字也极易串台
                if sk[:2] != key[:2]:
                    continue
            elif not sk or sk[0] != key[0]:
                continue
            max_len = max(len(key), len(sk))
            min_len = min(len(key), len(sk))
            if min_len < max_len * 0.4:
                continue
            ratio = SequenceMatcher(None, key, sk).ratio()
            if ratio >= 0.6:
                scored.append((ratio, logo_stem))

        if not scored:
            return None

        scored.sort(key=lambda item: (-item[0], -len(item[1]), item[1]))
        best_ratio = scored[0][0]
        second_ratio = scored[1][0] if len(scored) > 1 else 0.0
        if best_ratio >= 0.9 or (best_ratio - second_ratio) >= 0.08:
            return scored[0][1]
        return None

    def _match_priority_satellite(self, variants: List[str]) -> Optional[str]:
        """裸省名优先匹配「XX卫视」（如「湖南」→ 湖南卫视），避免误配地方台。"""
        for variant in variants:
            if not (2 <= len(variant) <= 4):
                continue
            stem = self._logo_map.get((variant + '卫视').casefold())
            if stem:
                return stem
        return None

    # ════════════════════════════════════════════════════════
    #  对外接口
    # ════════════════════════════════════════════════════════

    def match_stem_exact(self, name: str) -> Optional[str]:
        """只做例外、精确与紧凑匹配；不做前缀/包含/相似度兜底。

        本地台标目录按文件名查找时使用：宁可没有台标，也不要把相近频道的
        台标套到当前频道上。
        """
        if not name:
            return None
        self._ensure_index()

        variants = self._get_variants(name)
        for variant in variants:
            target = self._match_exception(variant)
            if target:
                return target
            result = self._match_variant(variant)
            if result and result[1] >= 1.0:
                return result[0]

        # 频道名常见「CCTV-1 综合」「CCTV-5 体育」：去掉末尾描述词后精确比对
        compact = self._SEPARATOR_RE.sub('', self._normalize(name)).casefold()
        for suffix in ('综合', '新闻', '体育', '财经', '电影', '综艺', '纪录',
                       '少儿', '音乐', '戏曲', '国际', '中文', '高清', '超高清'):
            if compact.endswith(suffix) and len(compact) > len(suffix):
                stem = self._logo_compact_map.get(compact[:-len(suffix)])
                if stem:
                    return stem
        return None

    def match(self, name: str) -> Optional[str]:
        if not name:
            return None
        self._ensure_index()

        variants = self._get_variants(name)
        if not variants:
            return None

        # ── 第一层：歧义 / 别名例外 ──
        for variant in variants:
            target = self._match_exception(variant)
            if target:
                return self.base_url + target + '.png'

        # ── 第二层：精确 / 紧凑 / 前缀 / 包含 ──
        best_logo: Optional[str] = None
        best_score: float = 0.0
        for variant in variants:
            result = self._match_variant(variant)
            if result:
                logo_stem, score = result
                if score > best_score:
                    best_score = score
                    best_logo = logo_stem
                if score >= 1.0:
                    break

        # ── 第三层：裸省名优先卫视（如「山东」→ 山东卫视）──
        if not best_logo:
            best_logo = self._match_priority_satellite(variants)

        if best_logo:
            return self.base_url + best_logo + '.png'

        # ── 第四层：序列相似度兜底 ──
        fuzzy_result = self._fuzzy_match(variants[0])
        if fuzzy_result:
            return self.base_url + fuzzy_result + '.png'

        return None

    def match_all(self, channels: list, overwrite: bool = False) -> list:
        results = []
        for i, ch in enumerate(channels):
            name = ch.get('name', '')
            current_logo = ch.get('logo', '')
            if not overwrite and current_logo:
                continue
            logo = self.match(name)
            if logo:
                results.append({
                    'index': i,
                    'name': name,
                    'logo': logo,
                    'old_logo': current_logo,
                })
        return results
