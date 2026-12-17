# 光屿 GuangYu 代码审查报告

- 审查对象：`guangyu`（光屿）IPTV 播放器，版本 `50.0.7.26`
- 审查日期：2026-12-18
- 审查方式：只读静态审查（未修改任何代码，未运行测试与构建）
- 覆盖范围：桌面端 `core/`、`ui/`、`controllers/`、`mixins/`、`models/`、`services/`、`utils/`、`server/`，Android 端 `android/`（Kotlin + Chaquopy），以及 `build.py`、`.github/workflows/`

---

## 一、规模画像

| 区域 | 规模 |
| --- | --- |
| 桌面端 Python（应用代码，不含测试） | 约 10.4 万行 |
| 桌面端测试 | 83 个文件、757 个用例、14,723 行 |
| Android Kotlin | 124 个文件、68,964 行 |
| Android 内嵌 Python 副本 | 47,760 行（与根目录逐字节相同，另含 7.3 万行 vendored 依赖） |
| 构建脚本 | `build.py` 1,572 行 + 9 个辅助脚本 |
| CI 工作流 | 8 个文件、5,306 行 YAML |
| 最大单文件 | `controllers/settings_file_ops.py` 4,824 行、`ui/dialogs/scan_channel_dialog.py` 4,151 行、`services/mpv_playback.py` 2,867 行 |

---

## 二、总体结论

这是一个**功能完成度很高、工程细节投入很大**的跨平台项目：播放器能力（硬件解码、HDR、FCC、字幕、EPG、投屏、多画面、局域网同步）覆盖度接近商业软件，发布流程也有真实可用的门禁。代码注释习惯尤其好，大量注释记录的是"为什么"和踩过的坑，而不是复述代码。

但项目已经明显超过"单人或小团队可持续维护"的体量，呈现出四类系统性风险：

1. **安全边界薄弱**：Web 管理端的 6 位 PIN、SSRF 防护只校验首跳、TLS 默认关闭、同步密钥明文落盘、Android 自更新无签名校验。
2. **并发与资源生命周期靠人工纪律**：mpv 句柄跨线程销毁、音频预解码无上限、UI 线程同步等待后台启停。
3. **巨型单体 + 隐式契约**：`IPTVPlayer` 组合 15 个 Mixin、约 500 个属性；`AppViewModel` 分散在 7 个文件中合计约 1 万行。
4. **双端靠复制而非生成**：同一份 Python 被逐字节复制进 APK 源码树，业务规则在 Kotlin 与 Python 中各写一遍。

### 分维度评级

| 维度 | 评级 | 说明 |
| --- | --- | --- |
| 功能完整度 | A | 能力覆盖广，平台适配细 |
| 可读性/注释 | A- | 注释解释根因，诊断信息丰富 |
| 架构与模块化 | C | 巨型类、双向依赖、状态三份真源 |
| 并发与资源管理 | C+ | 重连策略优秀，但句柄/进程生命周期有缺口 |
| 安全 | D+ | 默认配置与自更新链路是主要短板 |
| 测试 | B- | 桌面端用例数量可观，Android 端为零 |
| 工程化/发布 | B | 发布门禁扎实，PR 门禁缺失 |
| 双端一致性 | D | 复制 + 双实现，靠一条 pytest 兜底 |

---

## 三、值得保留的做法

这些设计在后续重构中应当保留，不要一起推倒：

- **重连预算与退避**：`core/stream_health.py` 的 1/2/4/8/15s 阶梯、3s 去重、120s/5 次窗口预算与成功后复位，避免了重连风暴。见 [stream_health.py:24](file:///workspace/guangyu-21upu1s5/core/stream_health.py#L24)、[stream_health.py:369](file:///workspace/guangyu-21upu1s5/core/stream_health.py#L369)。
- **校验器的句柄归属模型**：`services/mpv_validator_service.py` 为每个 URL 建独立轻量 mpv，按属主线程销毁，是播放主链路可以照搬的正确范式。
- **发布门禁**：tag 与 `core/version.py` 比对、外部二进制固定 SHA256、draft → 资产清单复核 → 公开，设计成熟。见 [build.yml:27](file:///workspace/guangyu-21upu1s5/.github/workflows/build.yml#L27) 附近的环境变量与校验。
- **路径穿越防护与原子写**：admin 静态目录与分享文件都做了 realpath 前缀校验（[routes.py:243](file:///workspace/guangyu-21upu1s5/server/routes.py#L243)、[routes.py:2317](file:///workspace/guangyu-21upu1s5/server/routes.py#L2317)）；配置与索引大量使用 `tmp + os.replace`。
- **加密原语本身没有问题**：AES-GCM 每条消息 `os.urandom(12)` nonce、AAD 绑定方法/路径/时间戳、重放窗口 120s、HLC 合并幂等，设计是对的。
- **故障可诊断性**：早期崩溃处理器、日志目录回显、`--smoke-test` 启动冒烟、渲染诊断开关，说明作者确实在真实用户环境里排过障。
- **贯穿式回归测试**：`tests/test_audit_*.py` 把此前修过的句柄归属、ffprobe 排空、更新重启顺序都固化成了回归用例。

---

## 四、P0：需要优先处理

### SEC-01 Web 管理端 6 位 PIN 可被暴力破解

- 证据：[routes.py:26](file:///workspace/guangyu-21upu1s5/server/routes.py#L26) 定义 `^\d{6}$`；[routes.py:596](file:///workspace/guangyu-21upu1s5/server/routes.py#L596) 的鉴权中间件无失败计数、无退避、无锁定；[routes.py:610](file:///workspace/guangyu-21upu1s5/server/routes.py#L610) 还接受 `?token=` 查询参数。
- 影响：同一局域网内 100 万种组合可秒级枚举；`?token=` 会把 PIN 写进浏览器历史、代理日志和 Referer。一旦进入，`/api/log/download`、频道写操作、播放控制全部暴露。
- 建议：改用 128 位随机 token；对失败来源做指数退避与短时封禁；只接受请求头传值；管理端首次访问用一次性配对码换取会话 Cookie。

### SEC-02 SSRF 防护只覆盖首跳，且校验与连接之间存在 TOCTOU

- 证据：[routes.py:2071](file:///workspace/guangyu-21upu1s5/server/routes.py#L2071) 在 `_is_safe_stream_url` 通过后直接 `session.get(stream_url)`，aiohttp 默认跟随重定向；解析缓存 60s（[routes.py:108](file:///workspace/guangyu-21upu1s5/server/routes.py#L108)）后 aiohttp 会再次解析；[subscription_manager.py:861](file:///workspace/guangyu-21upu1s5/core/subscription_manager.py#L861) 与 [subscription_controller.py:145](file:///workspace/guangyu-21upu1s5/controllers/subscription_controller.py#L145) 同样 `allow_redirects=True`。
- 影响：攻击者控制的公网 URL 302 到 `127.0.0.1` 或云元数据地址即可绕过；DNS rebinding 也可利用"校验时解析一次、连接时再解析一次"的窗口。订阅下载还有 `response.text` 全量入内存、无大小上限的问题。
- 建议：`allow_redirects=False` 并逐跳复检；连接时锁定已校验 IP（自定义 resolver）；订阅/EPG 下载统一设置最大字节数与流式截断。

### SEC-03 Android 自更新链路可被第三方代理投毒

- 证据：[AppViewModel.kt:1067](file:///workspace/guangyu-21upu1s5/android/app/src/main/java/com/iptv/scanner/editor/pro/ui/AppViewModel.kt#L1067) 加速代理默认开启；[ManageServerViewModel.kt:379](file:///workspace/guangyu-21upu1s5/android/app/src/main/java/com/iptv/scanner/editor/pro/ui/ManageServerViewModel.kt#L379) 把 GitHub 下载地址改写为 `gh-proxy.com` 等第三方域名；[ManageServerViewModel.kt:484](file:///workspace/guangyu-21upu1s5/android/app/src/main/java/com/iptv/scanner/editor/pro/ui/ManageServerViewModel.kt#L484) 下载完直接 FileProvider + 安装 Intent。全仓搜不到 `GET_SIGNATURES`/`signingInfo`/哈希校验。
- 影响：任一代理（或代理链路上的中间人）都能替换 APK；应用已申请 `REQUEST_INSTALL_PACKAGES`，安装引导会直接弹出。这是当前最现实的高危链路。
- 建议：下载后校验官方 SHA256 或签名证书指纹（与内置公钥比对）；代理只用于"检查更新"的元数据，APK 必须直连 GitHub 或经签名校验；默认关闭代理并在开关处说明风险。

### SEC-04 TLS 校验默认关闭

- 证据：[config_manager.py:29](file:///workspace/guangyu-21upu1s5/core/config_manager.py#L29) `tls_verify: False`；[network_context.py:58](file:///workspace/guangyu-21upu1s5/services/network_context.py#L58) 与 [network_context.py:142](file:///workspace/guangyu-21upu1s5/services/network_context.py#L142) 沿用同一默认；[mpv_playback.py:584](file:///workspace/guangyu-21upu1s5/services/mpv_playback.py#L584) 据此向 mpv 写 `tls-verify=no`；ffprobe 探测同理。
- 影响：订阅、EPG、流地址都可被中间人替换。对 IPTV 场景"兼容自签源"可以理解，但默认关闭并把开关藏在设置页深层，不符合风险默认值原则。
- 建议：默认 `True`；首次遇到证书错误时弹窗询问"本次允许/永久允许该主机"，按主机白名单持久化；日志中明确记录降级事件。

### SEC-05 同步长期密钥与传输密钥明文落盘

- 证据：[identity.py:69](file:///workspace/guangyu-21upu1s5/services/lan_sync/identity.py#L69) 把 X25519 私钥写入 `sync_identity.json`；[peers.py:41](file:///workspace/guangyu-21upu1s5/services/lan_sync/peers.py#L41) 把派生传输密钥写入 `sync_peers.json`；两者仅 `chmod 600`，Windows 上无效。
- 影响：本机任意进程（含低权限恶意软件）读到文件即可冒充该设备、解密同步内容、向对端推送订阅源。
- 建议：Windows 用 DPAPI、macOS 用 Keychain、Linux 用 Secret Service 封装；至少对密钥文件做应用级加密并绑定设备标识。

### SEC-06 日志会记录带凭据的订阅 URL，且现有脱敏函数覆盖不到 IPTV 常见形态

- 证据：[subscription_manager.py:144](file:///workspace/guangyu-21upu1s5/core/subscription_manager.py#L144) 与 [subscription_manager.py:857](file:///workspace/guangyu-21upu1s5/core/subscription_manager.py#L857) 直接打印完整 URL；[general_utils.py:566](file:///workspace/guangyu-21upu1s5/utils/general_utils.py#L566) 的 `redact_url` 只去掉 `user:pass@`，不处理 `?token=` 与 `/live/user/pass/id.ts` 这类路径凭证，全仓仅 16 处调用。
- 影响：结合 SEC-01，攻击者拿到 PIN 后可整包下载日志，直接获得订阅账号。
- 建议：`redact_url` 同时遮蔽 query 中的 token/password/key 与路径中的连续凭据段；在日志 Formatter 层统一脱敏，而不是依赖调用方记得调用。

### STAB-01 mpv 句柄存在"检查在锁内、调用在锁外"的销毁竞态

- 证据：[mpv_playback.py:217](file:///workspace/guangyu-21upu1s5/services/mpv_playback.py#L217) 缩略图线程在锁内确认 `mpv_handle is handle`，随后**出锁**调用 `send_command`；诊断线程同理；[mpv_playback.py:2822](file:///workspace/guangyu-21upu1s5/services/mpv_playback.py#L2822) 的 `terminate()` 先把 handle 置 None，再在锁外 `quit` + `terminate_destroy`。
- 影响：快速换台/退出时，工作线程可能在销毁后仍持有裸指针调用 mpv C API，表现为随机崩溃或退出时 SIGSEGV。校验器已经用"属主线程销毁 + 活跃表"解决了同类问题，主播放链路却没有。
- 建议：把 mpv 调用收敛到单一 facade 入口，锁内完成"身份校验 + 调用"；引入 `closing` 状态与在途调用计数，销毁前等待归零；或复用校验器的句柄归属表。

### STAB-02 音频可视化预解码无内存上限，停止时不回收子进程

- 证据：[audio_visual_service.py:184](file:///workspace/guangyu-21upu1s5/services/audio_visual_service.py#L184) 在 60s 墙钟内按 ffmpeg 解码速度累积 `chunks`，最后 `np.concatenate` 成 float32 左右声道；[audio_visual_service.py:121](file:///workspace/guangyu-21upu1s5/services/audio_visual_service.py#L121) 的 `stop()` 只清空数组，不 kill ffmpeg、不递增 generation。
- 影响：音频解码速度远超实时，60s 内可能解出数小时 PCM；长音频/高采样率下内存可达数百 MB 至 GB 级，切歌后旧 ffmpeg 变成孤儿进程继续解码。
- 建议：设置最大采样数或最大字节预算，边解边降采样到可视化所需的最小分辨率；保存 `Popen` 引用，在 `stop()`/`generation` 变化时 terminate；把 ffmpeg 纳入全局子进程登记表。

### STAB-03 局域网同步启停在 UI 线程同步等待

- 证据：[sync_service.py:132](file:///workspace/guangyu-21upu1s5/services/sync_service.py#L132) 在启动路径调用 `manager.start()`；[manager.py:97](file:///workspace/guangyu-21upu1s5/services/lan_sync/manager.py#L97) `wait(10)`；`stop()` 还有 `future.result(8)` + `join(8)`。
- 影响：端口被占用、防火墙拦截或对端无响应时，设置页保存/应用启动会冻结 10–18 秒，用户会认为程序卡死。
- 建议：UI 只负责发起，启停放到后台线程并以信号回传状态；等待时间拆成"绑定端口"和"首个同步周期"两段，只对前者做短超时。

---

## 五、P1：结构性问题的集中清单

### ARCH-01 `IPTVPlayer` 是事实上的 God Object

- 证据：[pyqt_player.py:271](file:///workspace/guangyu-21upu1s5/pyqt_player.py#L271) 组合 15 个 Mixin；`_init_controllers` 在 [pyqt_player.py:962](file:///workspace/guangyu-21upu1s5/pyqt_player.py#L962) 起串行创建 14 个控制器 + 8 个服务；类自身约 52 个方法、150 个类属性，加上 Mixin 约 500 个实例属性。
- 影响：任何跨模块改动都要理解整张属性网；构造函数失败会被 `_safe_init`（[pyqt_player.py:659](file:///workspace/guangyu-21upu1s5/pyqt_player.py#L659)）吞掉并置 None，后续 `getattr` 静默降级，功能"看起来启动了但不可用"。
- 建议：先按"播放会话 / 面板与布局 / 设置与持久化 / 服务与集成"拆成 4 个持状态对象，`IPTVPlayer` 只做装配；`_safe_init` 失败时必须让冒烟测试失败并弹出明确错误。

### ARCH-02 Mixin 是"把巨型类拆文件"，不是组合

- 证据：15 个 Mixin 都没有 `__init__`，依赖 `getattr/hasattr` 隐式契约（全仓 155 处 `getattr(self,...)`、79 处 `hasattr(self,...)`）；[window_mixin.py:15](file:///workspace/guangyu-21upu1s5/mixins/window_mixin.py#L15) 的 `eventFilter` 假定 `self.event_handler` 一定存在；[window_mixin.py:585](file:///workspace/guangyu-21upu1s5/mixins/window_mixin.py#L585) 的 `closeEvent` 用 `if hasattr` 分流而不是 `super()` 链。
- 影响：MRO 顺序变成隐式行为开关，调整基类顺序会静默改变关闭流程；单元测试必须构造完整窗口。
- 建议：改为持有 window 引用的普通协作者类，显式传依赖；短期至少给 Mixin 定义抽象属性并在装配时校验。

### ARCH-03 巨型文件仍在扩张

- 证据：[settings_file_ops.py](file:///workspace/guangyu-21upu1s5/controllers/settings_file_ops.py) 4,824 行/单类 104 方法，混合了表单拼装（`:928`、`:1204`、`:1845`、`:2257`）、保存（`:3164`、`:3248`）、即时应用（`:3722`）、Markdown 渲染（`:4142`）和两个 QThread（`:57`、`:78`）；[scan_channel_dialog.py](file:///workspace/guangyu-21upu1s5/ui/dialogs/scan_channel_dialog.py) 4,151 行把扫描编排、结果表、台标匹配、失败原因 UI 放在一个类里。
- 影响：修改一个设置项需要通读全文；合并冲突概率高；无法对业务部分做无 Qt 单测。
- 建议：按设置分区拆 section builder（appearance/network/server/sync/playback），扫描对话框拆"扫描编排服务 + 结果视图 + 台标匹配面板"。

### ARCH-04 频道状态有三份真源

- 证据：全局 [application_state.py:111](file:///workspace/guangyu-21upu1s5/core/application_state.py#L111) 的 `app_state`、`ChannelListModel`、[channel_mixin.py:113](file:///workspace/guangyu-21upu1s5/mixins/channel_mixin.py#L113) 的 `_local/_sub_channels` 各存一份；同步时直接写模型私有字段 `_name_cache`（[channel_mixin.py:96](file:///workspace/guangyu-21upu1s5/mixins/channel_mixin.py#L96)）。
- 影响：刷新/扫描/订阅重载并发时容易出现列表与全局状态不一致；测试只能靠 monkeypatch 全局单例。
- 建议：收敛为一个仓库对象（单一写入口 + 增量事件），模型只做投影；`app_state` 改为显式注入。

### ARCH-05 分层双向依赖，循环导入靠函数内 import 规避

- 证据：[channel_model.py:6](file:///workspace/guangyu-21upu1s5/models/channel_model.py#L6) 让 models 依赖 `ui.styles`；UI 对话框反向 import `UIController`（`ui/dialogs/stream_quality_dialog.py:21`、`media_properties_dialog.py:23`）；controllers 又 import UI；全仓约 222 处函数内 import，`controllers/__init__.py:54` 用 PEP 562 `__getattr__` 懒加载。
- 影响：导入错误被推迟到运行时且常被 `try/except` 吞掉；静态分析和打包工具的依赖图不可信。
- 建议：把配色/格式化下沉到 `utils/`；对话框只接收 DTO；共享类型放 `contracts.py` 并仅在 `TYPE_CHECKING` 下导入。

### BUILD-01 双份 Python 树是当前最大的工程风险

- 证据：根目录与 `android/app/src/main/python` 的 `core/models/server/services/utils` 逐字节相同（分别为 23/3/5/66/25 个文件），合计 47,760 行；唯一护栏是 [test_source_copy_parity.py:40](file:///workspace/guangyu-21upu1s5/tests/test_source_copy_parity.py#L40) 的内容哈希比对；Chaquopy 直接以副本为源（`android/app/build.gradle:267`）；CI 仅补拷 2 个数据文件。
- 影响：Windows 本地用 Junction 时"改根目录自动同步"，干净检出或 CI 才暴露漂移；忘了同步就发出旧逻辑 APK。副本里还包含桌面专用 PySide6 模块（`services/mpv_playback.py:8`、`audio_visual_service.py:10`），Android 用不到却随包分发。
- 建议：构建期由脚本生成副本（单一真源），副本加入 `.gitignore`；或抽成 `shared/` 包，由 Gradle task 与 PyInstaller 共同引用。短期至少把 parity 测试接入每次构建。

### AND-01 Android 开机自启在 Android 10+ 失效

- 证据：[BootReceiver.kt:48](file:///workspace/guangyu-21upu1s5/android/app/src/main/java/com/iptv/scanner/editor/pro/BootReceiver.kt#L48) 在广播接收器里直接 `startActivity`。
- 影响：后台启动 Activity 受限，TV 盒子开机不会自动拉起，与"开机自启"设置承诺不符。
- 建议：改为启动前台服务 + 全屏通知/PendingIntent；或申请 Launcher 角色（TV 场景更合适）。

### AND-02 备份排除项文件名写错，订阅凭据会进云备份

- 证据：[backup_rules.xml:3](file:///workspace/guangyu-21upu1s5/android/app/src/main/res/xml/backup_rules.xml#L3) 排除 `user_prefs.xml`，实际 `PREFS_NAME` 是 `iptv_user_prefs`（[UserPrefs.kt:613](file:///workspace/guangyu-21upu1s5/android/app/src/main/java/com/iptv/scanner/editor/pro/data/UserPrefs.kt#L613)），且 `allowBackup="true"`。
- 影响：订阅地址、令牌、设备密钥可能随 Google 云备份外流。
- 建议：修正排除名，或直接关闭 `allowBackup`，改用应用内导出。

### AND-03 三万余行 Kotlin 零自动化测试

- 证据：`android/` 下无 `src/test`、`src/androidTest`，Gradle 无 JUnit 依赖；只有 Python 侧 `tests/test_android_sync_bridge.py` 等桥接测试。
- 影响：播放器、同步、FCC、EPG 提醒的回归全靠手工，双端行为差异无法自动发现。
- 建议：先给纯逻辑（播放模式、进度计算、M3U 解析桥接、同步协议状态机）建 JVM 单测，再补关键 Compose 的截图/交互测试。

### CI-01 发布工作流权限过宽、action 未固定、缺少并发与 PR 门禁

- 证据：[build.yml:23](file:///workspace/guangyu-21upu1s5/.github/workflows/build.yml#L23) 工作流级 `contents: write`；全仓 62 处 `uses:` 均为 tag（如 `softprops/action-gh-release@v2`），未钉 SHA；`build.yml` 无 `concurrency:`；8 个 workflow 全部只支持 `workflow_dispatch`；Windows 产物无签名；macOS 回退路径 `brew install` 未锁版本（`build.yml:423`、`:434`）。
- 影响：上游 action 被劫持即可改写 Release；同一 tag 并发重跑会互相覆盖资产；PR 阶段的类型/测试/格式问题只能在发版日暴露。
- 建议：权限下沉到 job；action 钉 40 位 SHA；加 `concurrency: release-${{ inputs.release_tag }}`；新增 `pull_request` 触发的 pytest + pyright + ruff 门禁与 `paths` 过滤。

### I18N-01 翻译 key 存在缺口，Android 大量中文写死在代码里

- 证据：桌面端代码使用 1,418 个 `tr` key，`i18n/zh.json` 缺 101 个（如 `clear_logo_cache`、`channels_deleted`），另有 508 个 key 无人引用；`tr` 缺失时回落到中文默认值（[language_manager.py:95](file:///workspace/guangyu-21upu1s5/core/language_manager.py#L95)）。Android 的 `values/strings.xml` 只有 163 条，而 Kotlin 中含中文字面量的代码行约 2,292 行。
- 影响：英文界面大面积显示中文；key 拼写错误不会报错，只会静默回落。
- 建议：加 key 一致性单测（used ⊆ zh/en、无未使用 key）进 CI；Android 新代码强制 `stringResource`，存量按模块迁移。

---

## 六、P2：值得排期修复的细节

| 编号 | 问题 | 证据 | 建议 |
| --- | --- | --- | --- |
| STAB-04 | 换台缺少 load generation，旧 `FILE_LOADED` 会清掉 `_switching_channel`，旧 `END_FILE` 可能被计成新频道失败并触发重连 | [mpv_playback.py:915](file:///workspace/guangyu-21upu1s5/services/mpv_playback.py#L915)、[mpv_playback.py:973](file:///workspace/guangyu-21upu1s5/services/mpv_playback.py#L973) | loadfile 时记录 `load_id/url`，事件先比对再落状态 |
| STAB-05 | 无父对象的 1Hz 定时器构造即启动、从不 stop；`singleShot` 回调在 stop 后仍执行 | [playback_controller.py:69](file:///workspace/guangyu-21upu1s5/controllers/playback_controller.py#L69)、[mpv_playback.py:1183](file:///workspace/guangyu-21upu1s5/services/mpv_playback.py#L1183) | 定时器挂父对象并在 close 时 stop/deleteLater；回调先校验代数与 URL |
| STAB-06 | `terminate()` 关闭**模块级** FCC UDP socket，会误关多画面各格的 socket | [mpv_playback.py:2855](file:///workspace/guangyu-21upu1s5/services/mpv_playback.py#L2855) | socket 挂到实例，按实例关闭 |
| REL-01 | `THIRD-PARTY-NOTICES` 声明 AVS 库来自 `sggc/mpv-android-avs`，实际脚本从 `sumingyd/guangyu` 的 `libmpv-cavs-latest` 拉取；AV3A 解码器与模型文件上游无许可证 | [THIRD-PARTY-NOTICES:91](file:///workspace/guangyu-21upu1s5/THIRD-PARTY-NOTICES#L91)、[extract_mpv_native.py:40](file:///workspace/guangyu-21upu1s5/android/extract_mpv_native.py#L40) | 修正来源与版本；无授权组件要么移除，要么取得书面许可后再分发 |
| AND-04 | 明文 HTTP 全局放开，且 `usesCleartextTraffic="true"` | [network_security_config.xml:8](file:///workspace/guangyu-21upu1s5/android/app/src/main/res/xml/network_security_config.xml#L8) | 用 domain-config 仅对 IPTV 源放开；GitHub/更新域名强制 https |
| AND-05 | 权限未最小化（RECORD_AUDIO、READ_MEDIA_*、MANAGE_EXTERNAL_STORAGE 常驻） | [AndroidManifest.xml:10](file:///workspace/guangyu-21upu1s5/android/app/src/main/AndroidManifest.xml#L10) | 按功能运行时申请，文件访问优先 SAF |
| AND-06 | 媒体会话 Service `exported="true"`，外部应用可绑定控制 | [AndroidManifest.xml:142](file:///workspace/guangyu-21upu1s5/android/app/src/main/AndroidManifest.xml#L142) | 改为 `exported="false"`，只保留 MediaButtonReceiver |
| AND-07 | MP2 解码线程同步写诊断文件（每个输入缓冲、每帧一行） | [Mp2Decoder.kt:63](file:///workspace/guangyu-21upu1s5/android/app/src/main/java/com/iptv/scanner/editor/pro/player/Mp2Decoder.kt#L63) | 改内存环形缓冲，默认关闭，出问题再开 |
| AND-08 | 设置面板用 `remember { mutableStateOf(mpv.getProperty(...)) }`，换台后显示旧值并可能写回 | `PlayerSettingsPanels.kt:223`、`SubtitlePanels.kt:142` | `remember(key = playerType/url)` |
| AND-09 | `observeProperty` 每次 attach 都注册，从不 unobserve | [MpvController.kt:273](file:///workspace/guangyu-21upu1s5/android/app/src/main/java/com/iptv/scanner/editor/pro/mpv/MpvController.kt#L273) | attach/detach 成对管理监听 |
| AND-10 | Activity 销毁时统一 stop/detach MPV，与"后台/锁屏续播"的产品描述需对齐 | [MainActivityCompose.kt:1525](file:///workspace/guangyu-21upu1s5/android/app/src/main/java/com/iptv/scanner/editor/pro/MainActivityCompose.kt#L1525) | 明确视频是否允许后台播放；若允许，生命周期交给会话服务 |
| SEC-07 | 同步 HLC 接受任意远端时间戳，时钟快一年的设备会永久赢得 LWW | [engine.py:208](file:///workspace/guangyu-21upu1s5/services/lan_sync/engine.py#L208) | 限制 max skew，超限拒收并回退本地时钟 |
| SEC-08 | 已配对设备可推送订阅源 URL 并被自动启用 | [engine.py:275](file:///workspace/guangyu-21upu1s5/services/lan_sync/engine.py#L275) | 远端新增源需本机确认 |
| ARCH-06 | 614 处 `connect` 对 12 处 `disconnect`；菜单每次重建新建 QAction（parent=window），旧对象不销毁 | [ui_controller.py:1388](file:///workspace/guangyu-21upu1s5/controllers/ui_controller.py#L1388) | 重建前 deleteLater；长生命周期信号统一 subscribe/unsubscribe |
| ARCH-07 | 153 处紧邻 `pass` 的 `except Exception`，关键路径失败不可见 | 典型：[mpv_player_service.py:834](file:///workspace/guangyu-21upu1s5/services/mpv_player_service.py#L834)、[mpv_hdr.py:363](file:///workspace/guangyu-21upu1s5/services/mpv_hdr.py#L363) | 至少 `logger.warning` 并限频；区分"可预期缺失"与"真异常" |
| TOOL-01 | 无 ruff/black/pre-commit；`pyrightconfig.json` 关闭了 `reportGeneralTypeIssues` 等关键项 | [pyrightconfig.json:32](file:///workspace/guangyu-21upu1s5/pyrightconfig.json#L32) | 接 ruff + pre-commit；逐目录恢复 pyright 关键规则 |
| TOOL-02 | 原子写/缓存目录/HTTP session 各写多份 | [logo_index.py:56](file:///workspace/guangyu-21upu1s5/services/logo_index.py#L56)、[channel_rules.py:50](file:///workspace/guangyu-21upu1s5/services/channel_rules.py#L50) 硬编码 `~/.guangyu_cache` | 抽 `utils/atomic_io.py` 与统一缓存目录；统一 HTTP 工厂 |
| DOC-01 | README 称"27 个测试文件"（实际 83），项目结构漏列多个核心模块 | [README.md:864](file:///workspace/guangyu-21upu1s5/README.md#L864) | 测试数量改为自动生成或删掉具体数字 |
| BUILD-02 | macOS Bundle ID 为 `com.iptv-scanner-editor-pro.app`，与产品名 GuangYu 不一致 | [build.py:64](file:///workspace/guangyu-21upu1s5/build.py#L64) | 统一反向域名标识，避免公证/权限归属混乱 |
| BUILD-03 | `strip_elf.py` 无任何构建调用方，却会改写第三方 `.so` 的 section 表 | [strip_elf.py:236](file:///workspace/guangyu-21upu1s5/strip_elf.py#L236) | 标注为仅本地工具；若启用需对产物做启动冒烟 |

---

## 七、分主题改进建议

### 7.1 安全基线（建议作为第一阶段）

1. **认证**：管理端与同步端统一改为"高熵 token + 失败退避"；彻底移除 `?token=`。
2. **出站请求统一网关**：一个 `safe_fetch(url, max_bytes, allow_redirects=False, resolver=locked_ip)`，所有订阅、EPG、字幕、台标、更新都走它；禁止各模块自行 `requests.get`。
3. **TLS 默认安全**：默认校验，按主机白名单降级，降级必须可见（UI 提示 + 日志）。
4. **密钥存储**：接入系统凭据库；至少加应用级加密与文件权限校验。
5. **日志脱敏**：在 Formatter 层统一处理 URL、token、Cookie、Authorization。
6. **更新链路**：APK 签名指纹校验，桌面端校验发布清单中的 SHA256 且校验失败即中止。

### 7.2 播放器与并发

- 给 mpv 调用建立唯一入口（facade），锁内"校验 + 调用"，销毁前等待在途调用归零；把校验器的句柄归属表推广到主链路。
- 为每次 `loadfile` 分配 `load_id`，所有事件回调先比对 `load_id/url` 再改状态；把 `_switching_channel` 布尔量替换为代数。
- 子进程统一登记：ffmpeg/ffprobe/mpv 外部进程进入一个 registry，应用退出与切歌时统一 terminate + 等待。
- 定时器与延迟回调绑定生命周期：QTimer 挂父对象，close 时 stop；`singleShot` 回调先校验代数与 URL。
- 音频可视化改为"流式解码 + 固定大小环形缓冲 + 可配置上限"，停止时 kill 子进程。

### 7.3 桌面端架构演进

建议按"先止血、再拆分"推进：

1. **止血**：`_safe_init` 失败必须显式失败；把 `app_state` 的写入收敛到单一入口；给 Mixin 的隐式依赖加运行时断言。
2. **拆装配**：`IPTVPlayer` 只保留装配与窗口生命周期，播放会话、面板、设置、服务集成为 4 个显式对象。
3. **拆巨型文件**：`settings_file_ops.py` 按设置分区拆 builder；`scan_channel_dialog.py` 拆编排服务与视图。
4. **理依赖**：配色/格式化下沉 `utils/`；models 不再 import ui；用 `contracts.py` 替代函数内 import。

### 7.4 双端收敛与 Android

- **单一真源**：把共享 Python 移到 `shared/`，构建期生成 Android 副本（不入库），或让 Gradle 与 PyInstaller 共同引用同一目录。保留 parity 测试作为兜底。
- **裁剪副本**：Android 不打包 `mpv_gl_widget`、`audio_visual_service` 等 PySide6 模块，减小 APK 与启动导入开销。
- **补测试**：先覆盖纯逻辑（播放模式、进度、同步协议、M3U 解析），再谈 UI 测试。
- **权限与合规**：最小化权限、关闭不必要的 exported、修正备份规则、补齐第三方许可。

### 7.5 构建与发布

- 权限按 job 最小化，action 钉 SHA，加 `concurrency` 与 job 级 `timeout-minutes`。
- 增加 PR 门禁：`pytest` + `pyright`（关键规则）+ `ruff` + 双份 Python parity + Android `assembleDebug` 编译。
- 三个 `build-libmpv-*.yml` 共 3,061 行，存在大段逐字重复；用 matrix + composite action 收敛，`MPV_VERSION/FFMPEG_COMMIT` 只保留一处。
- Windows 补代码签名；macOS 回退路径的 brew 依赖锁版本或改为带校验的预编译包。
- `requirements.txt` 引入 `pip-compile --generate-hashes` 与 dependabot；避免 CI 里裸装 `pytest-forked`。

### 7.6 测试、i18n 与可观测性

- 测试结构：统一 `conftest.py` 的窗口/模型 stub，减少各文件自建 stub；对 `mpv_playback`、`server/routes`、`controllers` 增加行为级测试；引入覆盖率报告（先看趋势，不设硬阈值）。
- i18n：加 key 一致性单测；Android 逐步把写死中文迁到 `strings.xml`；CI 阻止新增未翻译字面量（可用简单脚本）。
- 可观测性：把 `except: pass` 收敛为分级日志；崩溃日志中附带当前频道 URL 的脱敏值、mpv 版本、渲染后端，便于用户回传。

---

## 八、建议的落地顺序

**阶段一：安全与稳定性止血**

SEC-01、SEC-03、SEC-04、SEC-05、SEC-06，STAB-01、STAB-02、STAB-03。这批改动局部、收益直接，且大多不触碰 UI 结构。

**阶段二：工程护栏**

BUILD-01（单一真源）、CI-01（权限/并发/PR 门禁）、TOOL-01（ruff/pre-commit/pyright）、I18N-01（key 校验）、AND-02、AND-03 的起步测试。

**阶段三：架构重构**

ARCH-01 至 ARCH-05 的拆分，配合 P2 中的生命周期与状态修复。重构必须以"阶段二"的测试与静态检查为安全网，否则风险大于收益。

---

## 九、审查方法与局限

- 本次为静态阅读与检索：逐文件阅读入口、控制器、播放服务、同步与安全边界、Android 播放/UI/构建、CI 与测试；对超长文件采用按职责分段阅读，未逐行通读全部 24 万行。
- 未运行 `pytest`、未构建、未在真机/真流环境验证；因此并发类问题（STAB-01、STAB-04）是依据锁范围与事件顺序推断的高概率缺陷，建议补一个"快速连续换台 + 退出"的压测用例确认。
- 版本号、依赖可安装性等外部事实仅做了文件内一致性核对，未联网核验。
