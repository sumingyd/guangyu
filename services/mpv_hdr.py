"""MpvHdr — 从 MpvPlayerController 提取的子控制器。

HDR 输出模式（与界面、右键菜单保持一致，只有三个）：
- passthrough: 直通。按片源元数据输出 HDR，需要系统 HDR 开启；
  PQ 片源（HDR10/HDR10+）由应用侧用 bt.2390 压到面板峰值，避免直通裁剪过曝；
  HLG 转 PQ，目标峰值默认取面板峰值，可在设置里手动覆盖。
- tonemap: 色调映射到 SDR。关闭 colorspace hint，让 target-prim/trc/peak
  真正决定输出（bt.709 + 系统对应的 SDR gamma + 100nit），高光做压缩。
- disable: 强制 SDR。同样关闭 colorspace hint，但用 clip 曲线不压缩高光，
  画面更亮、超过 SDR 的高光会被硬切。
- WCG（宽色域 SDR）：SDR 输出统一收敛到 bt.709 + perceptual 色域映射。
  sRGB Surface 装不下 BT.2020 三角，继续下发 bt.2020 会让高饱和区域过曝。

旧配置里的 auto / scrgb 会在读取时归一到 passthrough（历史上三者实现相同）。
"""

from PySide6.QtCore import QTimer

import os
import threading

from core.log_manager import global_logger as logger
from utils.color_tags import (
    HLG_INFER_AUTO,
    HLG_INFER_COMPAT,
    HLG_INFER_NEVER,
    IPTV_HLG,
    IPTV_HLG_ASSUMED_PEAK,
    IPTV_HLG_SDR_WHITE,
    TRANSFER_HLG,
    TRANSFER_PQ,
    TRANSFER_SDR,
    TRANSFER_UNKNOWN,
    analyze_color_tags,
    bit_depth_from_pixfmt,
    hlg_infer_applies,
    infer_hlg,
    mark_iptv_hlg,
    normalize_primaries,
    normalize_transfer,
    resolve_hlg_infer_mode,
    transfer_declared,
)
from utils.platform_utils import is_windows, is_macos, is_android, is_linux

HDR_MODE_PASSTHROUGH = 'passthrough'
HDR_MODE_TONEMAP = 'tonemap'
HDR_MODE_DISABLE = 'disable'
HDR_MODES = (HDR_MODE_PASSTHROUGH, HDR_MODE_TONEMAP, HDR_MODE_DISABLE)
_LEGACY_HDR_MODE_MAP = {'auto': HDR_MODE_PASSTHROUGH, 'scrgb': HDR_MODE_PASSTHROUGH}

# HLG 推断命中后下发给 mpv 的滤镜标签与命令：setparams 让 mpv 按 HLG 解码/渲染，
# 原来的 VUI 缺失不影响后续色彩管理。
HLG_INFER_FILTER_LABEL = '@iptv_hlg'
HLG_INFER_FILTER = (
    f'{HLG_INFER_FILTER_LABEL}:lavfi=[setparams=color_primaries=bt2020:'
    'colorspace=bt2020nc:color_trc=arib-std-b67]'
)
# “看着像 HLG 但功能没开”的提示只弹一次，标记落在配置里
HLG_INFER_HINT_KEY = 'hlg_infer_hint_shown'
# gpu-next 把 hdr-reference-white 当作 SDR 目标峰值，且优先级高于 target-peak
# （vo_gpu_next.c 里 use_ref_luma 的赋值在 target-peak 之后）。mpv 0.42 起
# auto 在 Windows 上改为跟随系统 SDR 白点，之前固定 203；这里显式钉住旧值，
# 避免同一份配置在不同 mpv 版本/机器上 SDR 亮度不一致。
SDR_REFERENCE_WHITE = '203'


def normalize_hdr_mode(mode) -> str:
    """把历史配置值归一到当前三种模式，未知值回退到 disable。"""
    value = str(mode or '').strip().lower()
    value = _LEGACY_HDR_MODE_MAP.get(value, value)
    return value if value in HDR_MODES else HDR_MODE_DISABLE


class MpvHdr:
    """MpvHdr — 通过 facade 访问 mpv 实例和播放器。"""

    # 网络流在 FILE_LOADED 时 video-params 可能还是空的，延时复查三次
    _RECHECK_DELAYS_MS = (700, 1600, 3200)
    # SDR/WCG 不干预时显式恢复的 mpv 默认值；hint 放最后，避免用旧 target 重建交换链。
    # 不含 d3d11-output-csp：该选项只在初始化时决定交换链格式，运行时改不动。
    _DEFAULT_PLAYBACK_PROPS = (
        ('target-colorspace-hint-mode', 'target'),
        ('target-prim', 'auto'),
        ('target-trc', 'auto'),
        ('hdr-reference-white', 'auto'),
        ('target-peak', 'auto'),
        ('tone-mapping', 'auto'),
        ('hdr-compute-peak', 'auto'),
        ('gamut-mapping-mode', 'auto'),
        ('target-colorspace-hint', 'auto'),
    )

    def __init__(self, facade):
        self._facade = facade

    # ==================== 对外入口 ====================

    def _apply_hdr_on_file_loaded(self):
        try:
            if not self._facade.mpv_handle or self._facade._terminated:
                return
            self._facade._last_color_verdict = None
            mode = self._current_mode()

            vp_prim = (self._facade._get_mpv_property_string('video-params/primaries') or '').lower()
            vp_gamma = (self._facade._get_mpv_property_string('video-params/gamma') or '').lower()
            vp_peak = self._facade._get_mpv_property_double('video-params/sig-peak') or 0
            vp_format = (self._facade._get_mpv_property_string('video-format') or '').lower()
            vp_cm = (self._facade._get_mpv_property_string('video-params/colormatrix') or '').lower()
            path = self._facade._get_mpv_property_string('path') or ''

            recovered = self._resolve_recovered_color_tags(
                path, vp_cm, vp_gamma, vp_peak, vp_prim)

            self._facade.logger.info(
                f"视频HDR参数: primaries={vp_prim}, gamma={vp_gamma}, "
                f"sig_peak={vp_peak}, format={vp_format}, colormatrix={vp_cm}, "
                f"sps={recovered or '无'}"
            )

            # gamma 是 HDR 判定的主依据。网络/直播流在 FILE_LOADED 时常常还没探测完，
            # 直接按 SDR 重置会让 HDR 片源整段显示错误，这里延时复查而不是立刻下结论。
            # 已经拿到扫描阶段 SPS 色彩描述时不等待，直接按 SPS 纠偏。
            if not vp_gamma and not recovered:
                if self._schedule_hdr_recheck():
                    self._facade.logger.info("视频色彩参数尚未就绪，延时复查HDR")
                    return
                self._facade.logger.warning("多次复查后仍无色彩参数，按SDR处理")

            verdict = analyze_color_tags(
                vp_cm, vp_gamma, vp_peak, vp_prim, recovered=recovered)
            # 传递函数缺失的 4K 组播流（BT.2020 原色 + BT.2020 NCL + >8bit）会被
            # 当成 SDR/WCG 解码，整片发白；开启推断后补一条 setparams 让 mpv 按 HLG 处理。
            verdict = self._apply_hlg_inference(verdict, vp_cm, vp_format)
            self._facade._last_color_verdict = verdict
            self._facade.logger.info(
                f"HDR类型判定: {verdict.hdr_type} "
                f"(transfer={verdict.transfer}, source={verdict.source}, "
                f"suspicious={verdict.suspicious}"
                + (f", 原因={verdict.reason_text}" if verdict.reason_text else "")
                + ")"
            )
            # SPS 补探把 WCG 升级成 HLG 后，界面要立刻换掉旧判定，
            # 否则底栏/属性面板会一直停在升级前的类型。
            self._emit_media_info()
            hdr_type = verdict.hdr_type
            # 渲染分支直接使用判定结果的基础层传输特性，避免出现
            # “显示 HLG、却按 SDR 渲染”这种判定与渲染不一致。
            is_pq = verdict.base_transfer == 'pq'
            is_hlg = verdict.base_transfer == 'hlg'

            system_hdr = self._check_system_hdr()

            if hdr_type == 'WCG':
                self._facade.logger.info("WCG视频（宽色域SDR），按 bt.709 收敛输出")
                self._facade._apply_wcg_config()
                return

            if not (is_pq or is_hlg):
                self._facade.logger.info("非HDR视频，重置HDR参数为默认值")
                self._facade._reset_hdr_params()
                return

            if hdr_type == 'DV':
                # 面板支持 DV 才尝试原样送屏；否则一律按基础层输出，绝不猜测
                dv_profile, dv_panel, dv_convert, dv_path = self._resolve_dv_path()
                self._facade.logger.info(
                    f"杜比视界: profile={dv_profile or '未知'} 面板直通={dv_panel} "
                    f"渲染转换={dv_convert} 路径={dv_path}")
                if dv_path == 'dv-passthrough':
                    self._facade._apply_passthrough_config(is_pq)
                    return
                if dv_path == 'base-warn':
                    # profile 5 且渲染器不能正确转换：按基础层输出避免黑屏，
                    # 但必须如实告知颜色可能异常，不能假装正常
                    self._show_osd("杜比视界 profile 5：当前设备无法正确转换，颜色可能异常")
                    self._facade.logger.warning(
                        "杜比视界 profile 5 且渲染器无转换能力，按基础层输出，颜色可能异常")

            if mode == HDR_MODE_PASSTHROUGH:
                if not system_hdr:
                    self._facade.logger.warning("系统未启用HDR，直通回退到色调映射")
                    self._show_osd("系统 HDR 未开启，已回退色调映射")
                    self._facade._apply_tonemap_config(
                        is_hlg=is_hlg, system_hdr=False, force_sdr=False)
                else:
                    self._facade._apply_passthrough_config(is_pq)
                return

            if mode == HDR_MODE_DISABLE:
                # 强制 SDR 也要保留推断滤镜：setparams 只负责让 mpv 按 HLG 解码，
                # 输出仍由这里固定成 bt.709/SDR；撤掉滤镜会退回错误的 SDR 解读。
                self._facade._apply_disable_config(system_hdr=system_hdr)
                return

            self._facade._apply_tonemap_config(
                is_hlg=is_hlg, system_hdr=system_hdr, force_sdr=True)

        except Exception as e:
            self._facade.logger.error(f"应用HDR设置失败: {e}")

    # ==================== 内部工具 ====================

    def _current_mode(self) -> str:
        return normalize_hdr_mode(
            self._facade._playback_settings.get('hdr_output_mode', HDR_MODE_DISABLE))

    def _emit_media_info(self):
        """判定变化后立即通知界面刷新，不等下一次静态信息轮询。"""
        try:
            facade = self._facade
            getter = getattr(facade, 'get_live_media_info', None)
            if not callable(getter):
                return
            info = getter()
            if info:
                facade._safe_emit(facade.live_media_info_updated, info)
        except Exception as _e:
            logger.debug(f"刷新媒体信息失败: {_e}")

    def _resolve_recovered_color_tags(self, path, colormatrix, gamma,
                                      sig_peak, primaries):
        """扫描阶段登记的 SPS 原始色彩描述；拿不到时后台补探一次。"""
        try:
            from utils.hdr_detect import get_color_tags, probe_color_tags
            for key in (path, self._facade.current_url):
                tags = get_color_tags(key)
                if tags:
                    return tags
            # 只有 BT.2020 + SDR/未知传递函数 + 峰值 0 这组可疑标签才值得
            # 额外跑一次 ffprobe。mpv 对正常 SDR 也报 sig_peak=0，所以这组
            # 标签本身不能区分 WCG 与“被 SEI 覆盖的 HLG”，必须看 SPS。
            cm = (colormatrix or '').lower()
            prim = normalize_primaries(primaries)
            transfer = normalize_transfer(gamma)
            is_bt2020 = ('bt.2020' in cm or 'bt2020' in cm or
                         'bt.2100' in cm or prim == 'bt2020')
            try:
                peak = float(sig_peak or 0)
            except (TypeError, ValueError):
                peak = 0.0
            if not (is_bt2020 and peak <= 0 and transfer in (
                    TRANSFER_SDR, TRANSFER_UNKNOWN)):
                return None
            if path and os.path.exists(path):
                return probe_color_tags(path)
            # 网络流：后台探测，避免阻塞起播；结果登记后由定时器重新应用。
            url = path or self._facade.current_url
            self._start_network_color_probe(url)
            self._schedule_color_probe_recheck()
        except Exception as _e:
            logger.debug(f"读取 SPS 色彩描述失败: {_e}")
        return None

    def _start_network_color_probe(self, url):
        """后台对网络流做一次 SPS 探测（同一路流只起一个线程）。"""
        if not url:
            return
        facade = self._facade
        pending = getattr(facade, '_color_probe_pending', None)
        if pending is None:
            pending = set()
            facade._color_probe_pending = pending
        key = str(url)
        if key in pending:
            return
        pending.add(key)

        def _worker():
            try:
                from utils.hdr_detect import probe_color_tags
                for candidate in (url, getattr(facade, 'current_url', '')):
                    if candidate and probe_color_tags(candidate, allow_network=True):
                        break
            except Exception as _e:
                logger.debug(f"网络色彩标签探测失败: {_e}")
            finally:
                pending.discard(key)

        threading.Thread(target=_worker, daemon=True, name='color-tag-probe').start()

    def _schedule_color_probe_recheck(self):
        """后台探测完成前，用定时器在主线程重试判定。"""
        facade = self._facade
        url = facade.current_url
        if getattr(facade, '_color_probe_url', None) != url:
            facade._color_probe_url = url
            facade._color_probe_attempts = 0
        attempts = int(getattr(facade, '_color_probe_attempts', 0))
        if attempts >= 8:
            return
        if getattr(facade, '_color_probe_recheck_pending', False):
            return
        facade._color_probe_attempts = attempts + 1
        facade._color_probe_recheck_pending = True

        def _retry():
            facade._color_probe_recheck_pending = False
            try:
                if getattr(facade, '_terminated', False) or not facade.mpv_handle:
                    return
                if facade.current_url != url:
                    return
                self._apply_hdr_on_file_loaded()
            except Exception as _e:
                facade.logger.debug(f"色彩标签复查失败: {_e}")

        QTimer.singleShot(1200, _retry)

    def _hdr_screen_name(self):
        """播放窗口所在显示器名；Qt 在 Windows 上返回显示器友好名。"""
        try:
            widget = getattr(self._facade, 'video_widget', None)
            screen = widget.screen() if widget is not None and hasattr(widget, 'screen') else None
            if screen is None:
                from PySide6.QtWidgets import QApplication
                app = QApplication.instance()
                screen = app.primaryScreen() if app is not None else None
            return screen.name() if screen is not None else None
        except Exception as _e:
            logger.debug(f"获取播放窗口显示器失败: {_e}")
            return None

    def _check_system_hdr(self) -> bool:
        """运行时检测系统 HDR 状态；Windows 按播放窗口所在显示器判断。"""
        try:
            if is_windows():
                from utils.hdr_detect import is_windows_hdr_enabled
                enabled = is_windows_hdr_enabled(self._hdr_screen_name())
                logger.info(f"系统HDR状态: {'已启用' if enabled else '未启用'}")
                return enabled
            elif is_macos():
                from utils.hdr_detect import is_macos_hdr_enabled
                return is_macos_hdr_enabled()
            elif is_android():
                from utils.hdr_detect import is_android_hdr_enabled
                return is_android_hdr_enabled()
            elif is_linux():
                from utils.hdr_detect import is_linux_hdr_enabled
                return is_linux_hdr_enabled()
        except Exception as _e:
            logger.debug(f"系统HDR检测失败: {_e}")
        return False

    def _dv_source_profile(self):
        """片源杜比视界 profile。

        优先级：开发者强制值 → 播放会话设置 → 扫描阶段按 URL 登记的 profile →
        本地文件的兜底探测。mpv 本身不暴露 profile，直写路径也读不到 DV 标记，
        所以必须靠这条链路，不能依赖内核报告。
        """
        env = (os.environ.get('GUANGYU_DV_PROFILE') or '').strip()
        if env.isdigit():
            return int(env)
        try:
            raw = self._facade._playback_settings.get('dv_profile')
            if raw not in (None, ''):
                return int(raw)
        except (TypeError, ValueError):
            pass
        try:
            from utils.hdr_detect import get_dv_profile, probe_dv_profile
            path = self._facade._get_mpv_property_string('path') or ''
            profile = get_dv_profile(path)
            if profile is None:
                profile = probe_dv_profile(path)
            return profile
        except Exception:
            return None

    def _resolve_dv_path(self):
        """按“片源 profile × 面板能力 × 渲染器转换能力”决定杜比视界路径。

        只有面板明确支持且走解码器直写通路时才尝试 DV 原样输出；
        未知与不支持走同一条基础层安全路径，绝不猜测。
        """
        from utils.hdr_detect import (
            get_dolby_vision_output_capability,
            get_renderer_dv_convert_capability,
            DV_STATE_SUPPORTED,
        )
        profile = self._dv_source_profile()
        panel = get_dolby_vision_output_capability(self._hdr_screen_name())
        try:
            vo = (self._facade._get_mpv_property_string('current-vo') or '').lower()
        except Exception:
            vo = ''
        convert = get_renderer_dv_convert_capability(vo)

        if panel == DV_STATE_SUPPORTED and vo == 'mediacodec_embed':
            path = 'dv-passthrough'
        elif profile == 5 and convert != DV_STATE_SUPPORTED:
            path = 'base-warn'
        else:
            path = 'base'
        # 诊断面板要能看到探测原始值与最终路径
        self._facade._last_dv_decision = (
            f"profile={profile or '未知'}, 面板={panel}, 转换={convert}, 路径={path}")
        return profile, panel, convert, path

    def _show_osd(self, text: str):
        try:
            show = getattr(self._facade, 'show_osd', None)
            if callable(show):
                show(text, 3000)
        except Exception as _e:
            logger.debug(f"显示HDR提示失败: {_e}")

    # ==================== HLG 自动推断 ====================

    def _apply_hlg_inference(self, verdict, colormatrix, video_format):
        """片源没声明传递函数时，按四个条件推断 HLG 并接管渲染。

        默认“自动”档；全局设置可被单频道覆盖。“不推断”档只用于排障，
        命中时最多提示一次，绝不静默改变画面。
        """
        try:
            # SPS 纠偏后只剩归一化桶名；标签路径保留原始文本，才能认出 BT.709 声明
            raw_transfer = (verdict.transfer if verdict.source == 'sps'
                            else verdict.raw_transfer)
            result = infer_hlg(
                verdict.primaries, colormatrix, raw_transfer,
                self._resolve_bit_depth(video_format),
                declared=self._transfer_is_declared(verdict, raw_transfer))
            mode = resolve_hlg_infer_mode(
                self._facade._playback_settings.get('hlg_infer_mode', HLG_INFER_AUTO),
                self._per_url_setting('hlg_infer_mode'))

            if not hlg_infer_applies(mode, result):
                self._disable_hlg_inference()
                if not result.hit:
                    return verdict
                if mode == HLG_INFER_NEVER:
                    self._hint_hlg_infer_once(result)
                else:
                    # 自动档遇到 8 位兼容流：不猜，只留日志说明为什么不生效
                    self._facade.logger.info(
                        f"HLG 推断未生效：位深 {result.bit_depth}bit，当前档位 {mode}；"
                        "8 位流的近似处理需要显式选“8 位近似”")
                return verdict

            if not self._enable_hlg_inference():
                return verdict
            self._show_osd('HLG（IPTV 推断）' if result.tier != HLG_INFER_COMPAT
                           else 'HLG（IPTV 推断·8bit 近似）')
            self._facade.logger.info(
                f"HLG 推断命中（{result.tier}, {result.bit_depth}bit）：{result.reason_text}")
            return mark_iptv_hlg(verdict, result)
        except Exception as e:
            logger.debug(f"HLG 推断失败: {e}")
            return verdict

    @staticmethod
    def _transfer_is_declared(verdict, raw_transfer) -> bool:
        """片源是否明确声明过传递函数；BT.2020-10/12 不算声明。"""
        if verdict.source == 'sps':
            return verdict.transfer in (TRANSFER_PQ, TRANSFER_HLG, TRANSFER_SDR)
        return transfer_declared(raw_transfer)


    def _resolve_bit_depth(self, video_format) -> int:
        """位深优先按解码后的像素格式判断，取不到再问 mpv 的 bits-per-component。"""
        depth = bit_depth_from_pixfmt(video_format)
        if depth:
            return depth
        try:
            return int(self._facade._get_mpv_property_int(
                'video-params/bits-per-component') or 0)
        except Exception:
            return 0

    def _per_url_setting(self, key, default=None):
        """读取当前频道的单频道覆盖值；没有配置时返回默认值。"""
        loader = getattr(self._facade, '_per_url_load', None)
        if not callable(loader):
            return default
        try:
            data = loader(self._facade.current_url or '') or {}
        except Exception as _e:
            logger.debug(f"读取频道级播放设置失败: {_e}")
            return default
        return data.get(key, default)

    def _ensure_copyback_hwdec(self) -> bool:
        """HLG 推断靠 lavfi 滤镜生效，原生硬解(auto)拿不到帧数据，需要 copy-back。"""
        facade = self._facade
        configured = str(facade._playback_settings.get('hwdec', 'auto-copy') or '')
        if configured.strip().lower() != 'auto':
            # 用户已经选了 copy-back / 软解，滤镜可以直接接入
            return True
        try:
            current = (facade._get_mpv_property_string('hwdec') or '').strip().lower()
        except Exception:
            current = ''
        if current == 'auto-copy':
            return True
        if facade._set_mpv_string('hwdec', 'auto-copy') < 0:
            return False
        facade.logger.info(
            "HLG 推断需要视频滤镜，硬解已由 auto 切换为 copy-back(auto-copy)")
        return True

    def _enable_hlg_inference(self) -> bool:
        facade = self._facade
        if getattr(facade, '_hlg_infer_active', False):
            return True
        if not self._ensure_copyback_hwdec():
            facade.logger.warning(
                "HLG 推断需要 copy-back 硬解，当前无法接入滤镜，已按原标签渲染")
            return False
        try:
            ret = facade._shader._add_lavfi_filter(HLG_INFER_FILTER)
        except Exception as _e:
            logger.debug(f"添加 HLG 推断滤镜失败: {_e}")
            ret = -1
        if ret != 0:
            facade.logger.warning(f"HLG 推断滤镜添加失败(ret={ret})，按原标签渲染")
            return False
        facade._hlg_infer_active = True
        return True

    def _disable_hlg_inference(self):
        """没命中/没开启时清掉残留滤镜，避免上一个频道的推断影响本频道。"""
        facade = self._facade
        if not getattr(facade, '_hlg_infer_active', False):
            return
        try:
            facade.send_command(['vf', 'remove', HLG_INFER_FILTER_LABEL])
        except Exception as _e:
            logger.debug(f"移除 HLG 推断滤镜失败: {_e}")
        facade._hlg_infer_active = False

    def _hint_hlg_infer_once(self, result):
        """检测到像 HLG 但功能没开：只提示一次，且不修改任何播放参数。"""
        try:
            from core.config_manager import ConfigManager
            config = ConfigManager()
            shown = str(config.get_value('Playback', HLG_INFER_HINT_KEY, '') or '')
            if shown.strip().lower() in ('1', 'true', 'yes'):
                return
            config.set_value('Playback', HLG_INFER_HINT_KEY, 'True')
            config.save_config()
        except Exception as _e:
            logger.debug(f"记录 HLG 推断提示失败: {_e}")
        self._facade.logger.info(
            f"该流像是 HLG（位深 {result.bit_depth}bit，无传递函数声明），"
            "可在设置或频道右键菜单里把“HLG 推断”改为自动")
        self._show_osd("该流可能缺少 HLG 色彩标识，可在设置里把 HLG 推断改为自动")

    def _schedule_hdr_recheck(self) -> bool:
        """video-params 未就绪时延时复查；返回 True 表示已排队（本次不处理）。"""
        facade = self._facade
        attempts = int(getattr(facade, '_hdr_recheck_attempts', 0))
        if attempts >= len(self._RECHECK_DELAYS_MS):
            return False
        if getattr(facade, '_hdr_recheck_pending', False):
            return True
        url = facade.current_url
        facade._hdr_recheck_attempts = attempts + 1
        facade._hdr_recheck_pending = True
        delay = self._RECHECK_DELAYS_MS[attempts]

        def _retry():
            facade._hdr_recheck_pending = False
            try:
                if getattr(facade, '_terminated', False) or not facade.mpv_handle:
                    return
                if facade.current_url != url:
                    return
                self._apply_hdr_on_file_loaded()
            except Exception as _e:
                facade.logger.debug(f"HDR延时复查失败: {_e}")

        QTimer.singleShot(delay, _retry)
        return True

    # ==================== 三种输出模式 ====================

    def _set_hdr_prop(self, name, value):
        """下发 HDR 参数并回读校验；已经是目标值时不再重复下发。

        mpv 对部分 VO/属性会静默忽略（或取整），只写不读会让“设置成功”的日志
        与真实输出脱节；这里把不一致写进日志，便于用户反馈时定位。

        重复下发会让 mpv 重新配置一次渲染管线（网络流起播的延时复查、SPS 复查、
        HLG 峰值刷新都会重复调用到这里），参数没变时必须跳过，否则播放中途会反复
        改渲染/换交换链状态。
        """
        facade = self._facade
        try:
            current = facade._get_mpv_property_string(name)
        except Exception:
            current = None
        if current is not None and current != '' and \
                str(current).strip().lower() == str(value).strip().lower():
            return
        facade._set_mpv_string(name, value)
        try:
            actual = facade._get_mpv_property_string(name)
        except Exception:
            return
        if actual is None or actual == '':
            return
        if str(actual).strip().lower() != str(value).strip().lower():
            facade.logger.warning(
                f"HDR参数回读不一致: {name} 期望={value}, 实际={actual}")

    def _apply_passthrough_config(self, is_pq=True):
        """按片源元数据直出 HDR。

        PQ（HDR10/HDR10+）：不再 clip 直通，由应用侧压缩到面板峰值：
        hint-mode=target + target-peak=面板峰值 + tone-mapping=bt.2390。
        取不到面板峰值时回退 1000nit 并记警告日志。
        HLG（含 IPTV 推断）：Windows 只有 PQ 容器，mpv 负责 HLG→PQ 转换；
        target-peak 是 HLG OOTF 的显示峰值，必须按面板/手动值下发，
        固定成 1000 会让低亮度面板整体偏亮并把高光裁掉。
        """
        self._set_hdr_prop('target-colorspace-hint', 'yes')
        self._set_hdr_prop('gamut-mapping-mode', 'relative')
        self._set_hdr_prop('target-prim', 'bt.2020')
        self._set_hdr_prop('target-trc', 'pq')
        panel_peak = self._panel_peak()
        if is_pq:
            # 面板只有 358nit 时，1000nit 的 PQ 直通会把超出部分裁掉（过曝），
            # 必须压到面板峰值；bt.2390 做软拐点，避免硬裁。
            if panel_peak and panel_peak > 0:
                target_peak = str(int(round(panel_peak)))
            else:
                target_peak = '1000'
                self._facade.logger.warning(
                    "HDR10 面板峰值取不到，回退 target-peak=1000")
            self._set_hdr_prop('target-colorspace-hint-mode', 'target')
            self._set_hdr_prop('tone-mapping', 'bt.2390')
            self._set_hdr_prop('hdr-compute-peak', 'no')
            self._set_hdr_prop('target-peak', target_peak)
            self._facade.logger.info(
                f"HDR配置: 直通 → PQ压缩到面板 (bt.2020/pq, target-peak={target_peak}, "
                f"tone-mapping=bt.2390, 面板峰值={panel_peak or '未知'})")
        else:
            self._set_hdr_prop('target-colorspace-hint-mode', 'target')
            self._set_hdr_prop('tone-mapping', 'auto')
            self._set_hdr_prop('hdr-compute-peak', 'no')
            target, peak_source, panel = self._resolve_hlg_peak()
            target_peak = str(target)
            self._set_hdr_prop('target-peak', target_peak)
            self._facade.logger.info(
                f"HDR配置: 直通 → HLG转PQ (bt.2020/pq, target-peak={target_peak}, "
                f"来源={peak_source}, 面板峰值={panel or '未知'})")

    def _resolve_hlg_peak(self):
        """返回 (target_peak, 来源, 面板峰值)：手动优先，否则自动取面板，最后回退 1000。

        面板峰值以 EDID 声明为准（DXGI 的 MaxLuminance 常高于面板能力，只作兜底），
        手动值超过 EDID 峰值时按 EDID 峰值下发并记一条日志：超出面板的部分显示器
        还要再压一次，等于多压一遍，高饱和区域会显得发闷发重。
        """
        panel = self._panel_peak()
        limit = self._panel_peak_limit()
        manual = 0
        try:
            manual = int(self._facade._playback_settings.get('hlg_target_peak', 0) or 0)
        except (TypeError, ValueError):
            manual = 0
        if manual > 0:
            # 比的是实际下发的整数值：EDID 常是 358.9 这类小数，换个 359 就要钳制
            # 只会制造一条没有意义、每次起播都出现的钳制日志。
            limit_int = int(round(limit)) if limit and limit > 0 else 0
            if limit_int and manual > limit_int:
                self._facade.logger.info(
                    f"HLG 峰值被钳制: 手动 {manual}nit 超过面板 EDID 峰值 "
                    f"{limit:.0f}nit，按 {limit_int}nit 下发")
                return limit_int, '手动(限EDID)', panel
            return manual, '手动', panel
        if panel and panel > 0:
            return int(round(panel)), '自动(面板)', panel
        # 面板峰值取不到时的安全回退，不猜具体面板值
        return IPTV_HLG_ASSUMED_PEAK, '回退', panel

    def refresh_hlg_target_peak(self) -> bool:
        """当前正在按 HLG 直通输出时，按最新设置即时下发 target-peak。

        只有“系统 HDR 开启 + 直通模式”才存在 HLG→PQ 通路；系统 HDR 关闭时会
        回退到 SDR 色调映射（target-peak=100），此时不能再把峰值改成 1000，
        否则 SDR 亮度会被一起改掉。判定来源优先用统一结论，兼容 SPS 已纠正
        但 mpv 仍报 bt.1886 的流。
        """
        try:
            verdict = getattr(self._facade, '_last_color_verdict', None)
            hdr_type = (getattr(verdict, 'hdr_type', '') or '').upper() if verdict else ''
            gamma = (self._facade._get_mpv_property_string('video-params/gamma') or '').lower()
        except Exception:
            return False
        is_hlg = (hdr_type in ('HLG', IPTV_HLG) or 'hlg' in gamma
                  or 'arib-std-b67' in gamma)
        if not is_hlg:
            return False
        if self._current_mode() != HDR_MODE_PASSTHROUGH or not self._check_system_hdr():
            return False
        target, source, panel = self._resolve_hlg_peak()
        try:
            self._set_hdr_prop('target-peak', str(target))
            self._facade.logger.info(
                f"HLG 峰值即时更新: target-peak={target} "
                f"(来源={source}, 面板峰值={panel or '未知'})")
            return True
        except Exception as e:
            self._facade.logger.debug(f"即时更新 HLG 峰值失败: {e}")
            return False

    def _panel_peak(self):
        """播放窗口所在显示器的峰值亮度（EDID 优先，DXGI 兜底）；取不到返回 None。"""
        if not is_windows():
            return None
        try:
            from utils.hdr_detect import get_windows_display_peak_luminance
            return get_windows_display_peak_luminance(self._hdr_screen_name())
        except Exception as e:
            self._facade.logger.debug(f"读取面板峰值失败: {e}")
            return None

    def _panel_peak_limit(self):
        """手动值可以采信的上限：面板 EDID 声明的峰值；取不到返回 None。

        单独取这个值而不是用 _panel_peak()，是因为 DXGI 上报的 MaxLuminance
        常高于面板实际能力（实测同一台面板 EDID 358.9nit、DXGI 570nit），
        拿它当上限等于不设上限。
        """
        if not is_windows():
            return None
        try:
            from utils.hdr_detect import get_windows_display_peak_sources
            sources = get_windows_display_peak_sources(self._hdr_screen_name())
            edid = sources.get('edid')
            return float(edid) if edid and edid > 0 else None
        except Exception as e:
            self._facade.logger.debug(f"读取 EDID 峰值失败: {e}")
            return None

    def _apply_tonemap_config(self, is_hlg=False, system_hdr=None, force_sdr=True):
        """HDR→SDR 色调映射。

        force_sdr=True 时关闭 colorspace hint，target-prim/trc/peak 才真正生效；
        passthrough 模式下因系统 HDR 关闭而回退时 force_sdr=False，沿用系统 SDR 目标。
        HLG（含 IPTV 推断）用 auto + 动态峰值：HLG 没有 maxCLL，必须按场景峰值
        自适应，固定曲线会把中间调和暗部压死。
        """
        sdr_trc = self._sdr_target_trc(system_hdr)
        self._set_hdr_prop(
            'target-colorspace-hint', 'no' if force_sdr else 'yes')
        self._set_hdr_prop('tone-mapping', 'auto')
        self._set_hdr_prop(
            'hdr-compute-peak', 'yes' if is_hlg else 'no')
        self._set_hdr_prop('target-prim', 'bt.709')
        self._set_hdr_prop('target-trc', sdr_trc)
        self._set_hdr_prop('target-peak', str(IPTV_HLG_SDR_WHITE))
        self._set_hdr_prop('hdr-reference-white', SDR_REFERENCE_WHITE)
        self._set_hdr_prop('gamut-mapping-mode', 'perceptual')
        self._facade.logger.info(
            f"HDR配置: 色调映射 → SDR (bt.709/{sdr_trc}, "
            f"target-peak={IPTV_HLG_SDR_WHITE}, "
            f"ref-white={SDR_REFERENCE_WHITE}, gamut=perceptual, "
            f"hint={'no' if force_sdr else 'yes'})")

    def _apply_disable_config(self, system_hdr=None):
        """强制 SDR：关闭 colorspace hint 并固定 bt.709/SDR 目标，用 clip 曲线。"""
        sdr_trc = self._sdr_target_trc(system_hdr)
        self._set_hdr_prop('target-colorspace-hint', 'no')
        self._set_hdr_prop('tone-mapping', 'clip')
        self._set_hdr_prop('hdr-compute-peak', 'no')
        self._set_hdr_prop('target-prim', 'bt.709')
        self._set_hdr_prop('target-trc', sdr_trc)
        self._set_hdr_prop('target-peak', str(IPTV_HLG_SDR_WHITE))
        self._set_hdr_prop('hdr-reference-white', SDR_REFERENCE_WHITE)
        self._set_hdr_prop('gamut-mapping-mode', 'clip')
        self._facade.logger.info(
            f"HDR配置: 强制SDR (bt.709/{sdr_trc}, target-peak={IPTV_HLG_SDR_WHITE}, "
            f"ref-white={SDR_REFERENCE_WHITE}, clip, hint=no)")

    def _apply_wcg_config(self):
        """WCG 视频：SDR 输出统一收敛到 bt.709 + perceptual。

        sRGB Surface 装不下 BT.2020 三角；继续下发 bt.2020 会让 mpv 把广色域
        内容原样塞进 sRGB，高饱和区域过曝或偏色。统一压到 bt.709，颜色可预期。
        """
        self._set_hdr_prop('target-colorspace-hint', 'no')
        self._set_hdr_prop('target-colorspace-hint-mode', 'target')
        self._set_hdr_prop('tone-mapping', 'auto')
        self._set_hdr_prop('hdr-compute-peak', 'no')
        self._set_hdr_prop('target-prim', 'bt.709')
        self._set_hdr_prop('target-trc', 'bt.1886')
        self._set_hdr_prop('target-peak', str(IPTV_HLG_SDR_WHITE))
        self._set_hdr_prop('hdr-reference-white', SDR_REFERENCE_WHITE)
        self._set_hdr_prop('gamut-mapping-mode', 'perceptual')
        self._facade.logger.info(
            f"HDR配置: WCG → bt.709 收敛 (bt.709/bt.1886, "
            f"target-peak={IPTV_HLG_SDR_WHITE}, "
            f"ref-white={SDR_REFERENCE_WHITE}, gamut=perceptual, hint=no)")

    def _restore_mpv_defaults(self):
        """把之前改过的 HDR 相关属性恢复到 mpv 默认值（已经是默认值的不重复写）。"""
        for key, value in self._DEFAULT_PLAYBACK_PROPS:
            self._set_hdr_prop(key, value)

    def _sdr_target_trc(self, system_hdr=None) -> str:
        """SDR 输出的 target-trc。

        Windows HDR 模式下桌面运行在 sRGB 线性空间，SDR 内容需用 srgb gamma；
        SDR 桌面则用 bt.1886。
        """
        try:
            if is_windows():
                if system_hdr is None:
                    from utils.hdr_detect import is_windows_hdr_enabled
                    system_hdr = is_windows_hdr_enabled(self._hdr_screen_name())
                return 'srgb' if system_hdr else 'bt.1886'
        except Exception as _e:
            logger.debug(f"获取SDR目标gamma失败: {_e}")
        return 'bt.1886'

    def _get_sdr_target_trc(self):
        return self._sdr_target_trc(None)

    def _reset_hdr_params(self):
        """非 HDR 视频：恢复 mpv 默认输出，不再设置任何 HDR 参数。"""
        self._restore_mpv_defaults()
        self._facade.logger.info("HDR配置: 已恢复 mpv 默认输出")

    @staticmethod
    def detect_hdr_info(colormatrix: str, gamma: str, sig_peak: float,
                        video_format: str = '', primaries: str = '',
                        recovered: dict | None = None):
        """统一色彩判定（PC/Android 同一套规则）。

        检测优先级：杜比视界 → PQ(HDR10) → HLG → WCG → SDR。
        - BT.2020 原色 + SDR/未知传递函数 + 峰值为 0：视为可疑标签，不判 WCG。
        - BT.2020 原色 + 峰值 > 1 且传递函数缺失：按 HLG 兜底，渲染也走 HLG。
        - recovered 为扫描阶段解析的 HEVC SPS 原始 VUI，用于纠正被无效 SEI
          覆盖成 reserved / SDR 的传递函数。
        """
        return analyze_color_tags(
            colormatrix, gamma, sig_peak, primaries, recovered=recovered)

    @staticmethod
    def detect_hdr_type(colormatrix: str, gamma: str, sig_peak: float,
                        video_format: str = '', primaries: str = '') -> str:
        """兼容入口：只返回 HDR 类型字符串。"""
        return MpvHdr.detect_hdr_info(
            colormatrix, gamma, sig_peak, video_format, primaries).hdr_type
