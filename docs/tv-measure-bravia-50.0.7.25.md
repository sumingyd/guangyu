> 说明：本轮为纯测量，未改代码、未改版本号、未动 release。测试后电视上的设置已按原值还原，应用已关闭。
>
> 测量对象：Sony BRAVIA（BRAVIA_4K_VH21，Android 12 / API 31，armeabi-v7a），无线 ADB `192.168.50.7:5555`，
> 已装调试包 `com.iptv.scanner.editor.pro` 50.0.7.25（versionCode 500000725，DEBUGGABLE，未重装正式包）。

## 一、测量方法（可复现，结论都来自日志或屏幕实测值）

| 项目 | 取值方式 |
| --- | --- |
| 实际出帧速率 | `dumpsys SurfaceFlinger --latency 'SurfaceView[...](BLAST)#0'`，统计 `actualPresentTime` 间隔；面板刷新周期实测 16666666ns（60Hz，`mRefreshRateChangeable: false`） |
| 容器帧率 / 分辨率 / 解码器 | 「工具 → 流质量检测」面板（应用自身每秒轮询 mpv 属性） |
| 丢帧 | 同一面板的「丢帧统计」（VO 丢帧 = `frame-drop-count`，解码器丢帧 = `decoder-frame-drop-count`） |
| 实际 vo / hwdec | 面板「硬件与渲染」+ logcat `MpvController: vo-current=` / `hwdec-current=` + mpv 自身日志 `VO: [...]`、`[vd:info] Using hardware decoding (mediacodec)` |
| 硬解落地情况 | logcat `ACodec` / `MediaCodec` / `MtkACodecPlugin`，关键失败点 `setPortMode on output to DynamicANWBuffer failed w/ err -1010` |
| CPU / 内存 | `/proc/<pid>/stat` 两个采样点差（CPU%≈核心数占比）+ `VmRSS` |
| 设置项切换 | 应用内不可选项（arm32 电视设置页不提供的组合）通过直接写入 `shared_prefs/iptv_user_prefs.xml` 后冷启动生效，每轮测完还原 |

**重要前提（影响所有对比）**：本轮 4K 是同一组播代理 URL 下的多节目 TS，同一条 URL 在不同次起播会落到不同节目
（实测同一条 URL 分别拿到 2.5Mbps / 10.9Mbps / 13.5Mbps / 21Mbps 的节目，容器帧率 25 与 50 都出现过）。
所以下表的 FPS/丢帧只在「同一档码率」的组内可比，跨组不可比，已在每行标注当轮实测码率。

## 二、4K 频道 FPS（当前配置：vo=gpu-next、hwdec=no、色彩兼容模式=开、HDR=直通）

每个频道起播后稳定播放 60s，下表是 60s 窗口首末两次采样。

| 频道（列表名） | 分辨率 / 容器帧率 | 当轮码率 | 实际呈现帧率（首→末） | VO 丢帧 / 解码器丢帧 | 实际 vo / hwdec | CPU | PSS/RSS |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CCTV-4K 超高清（065） | 3840x2160 / 25fps，HLG（arib-std-b67 + bt.2020） | 2.52 Mbps | 25.00 → 24.99 | 0 / 0 | gpu-next / no | 约 270% | 约 430MB |
| 东方卫视-4K（070） | 3840x2160 / 50fps，HLG | 13.45 Mbps | 3.09 → 2.78 | 181 / 253 | gpu-next / no | — | 约 606MB |
| 辽宁卫视-4K（076） | 3840x2160 / 50fps，SDR（bt.709/bt.1886） | 10.87 Mbps | 2.44 → 2.62 | 15 / 0 | gpu-next / no | — | 约 518MB |

结论：

- 低码率 4K25 频道在软解下能满帧（25fps 呈现 ≈ 容器帧率，零丢帧），但 CPU 已吃掉约 2.7 个核心。
- 高码率 4K50 频道在软解下直接崩到 2.5～3fps（容器 50fps），画面等于逐帧放；东方卫视还伴随大量解码丢帧（253）。
  辽宁卫视这一档丢帧计数很小但呈现只有 2.5fps —— 说明 mpv 是在**等解码**而不是丢帧，属解码吞吐不足。
- 高码率那两档实测到「带宽状态：带宽不足」与 `Buffer gate: degrade=continuous`（源端到达速率低于标称码率），
  所以高码率频道的卡顿是「解码吞吐不足 + 到货不足」叠加的结果，不全是解码器的问题。

## 三、vo × hwdec 组合矩阵

固定频道：辽宁卫视-4K 的同一 URL（当轮码率见列）。每组合冷启动起播、稳定播放 60s。

> arm32 电视的设置页只提供两组组合：`gpu/gpu-next + no（软解）`（`gpu/gpu-next` 下硬解项被隐藏）与
> `mediacodec_embed + mediacodec（固定）`。下表其余组合是**设置页不可选**的，通过直接写偏好强行测出来的，
> 目的就是验证这些路径在真机上到底会怎样。

| 请求 vo | 请求 hwdec | 实际 vo | 实际 hwdec-current | 当轮码率 | 呈现帧率 | CPU | RSS | 结果 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gpu-next | no | gpu-next | no | 2.5 Mbps | 25.0 | 58% | 552MB | 正常（基线） |
| gpu | no | gpu | no | 2.5 Mbps | 25.0 | 66% | 652MB | 正常；同为软解，与 gpu-next 基本持平（58% vs 66%，落在噪声区间） |
| mediacodec_embed | mediacodec | mediacodec_embed | mediacodec | 2.5 Mbps | 25.0 | 28% | 602MB | **可用**，零拷贝直写，CPU 最低 |
| gpu | mediacodec | mediacodec_embed | mediacodec | 2.5 Mbps | 25.0 | 30% | 637MB | 被应用强制改写成 embed（arm32 电视防 AImageReader 崩溃），**gpu×mediacodec 组合不可验证** |
| mediacodec_embed | no | gpu | no | 2.5 Mbps | 25.0 | 69% | 612MB | 被应用改写成软解（embed 需要硬解配套），**embed×软解 组合不存在** |
| gpu-next | mediacodec | gpu-next | mediacodec | 2.5 Mbps | 25.0 | 44% | 533MB | 能出画，但 ACodec 报 `setPortMode ... DynamicANWBuffer failed w/ err -1010`；这一轮中途还发生过一次换节目（另有一档 720x576 的 `VO:` 日志），丢帧数据本轮未取到 |
| gpu | mediacodec-copy | gpu | no（回落软解） | 21.02 Mbps | 2.61 → 2.46 | 436% | 951MB | **copy-back 起不来**：`[vd:warn] Error while decoding frame (hardware decoding)!` 连续刷，hwdec 实际回落 no；该轮码率高，2.5fps 主因是软解吞吐 |
| gpu-next | mediacodec-copy | gpu-next | no（回落软解） | 2.62 Mbps | 3.03 → 25.0 | 70% | 754MB | 同上，copy-back 失败回落软解，稳定后满帧 |
| mediacodec_embed | mediacodec-copy | gpu | no（应用自动回退） | 2.49 Mbps | 25.0 | 68% | 556MB | 直写+copy-back 不出画，应用检测无帧后 `reattachSurfaceWithVo: switching to vo=gpu` 自动回退 |
| — | — | — | — | — | — | — | — | 全程**未出现 crash / ANR**，所有组合 pid 存活 |

补充事实（都来自日志）：

- 崩溃黑名单会跨轮残留：`mediacodec_embed + mediacodec-copy` 失败后应用写入 `player_hwdec_crash_blacklist=true`，
  之后即使请求 `mediacodec_embed + mediacodec` 也会被强制降级成 `gpu + no`（下一轮 T4 首测就撞到了这个，清掉黑名单后才复现直写路径）。
  也就是说一次直写失败会让后续直写测试「静默变软解」，需要用户手动点「重试硬件解码」。
- 硬解落地的是 MTK 解码器：`OMX.MTK.VIDEO.DECODER.HEVC`、`MtkACodecPlugin`；`ACodec` 的 `P:/T:` 参数该机型没有输出，
  只有 `setPortMode on output to DynamicANWBuffer failed w/ err -1010` 这类错误行，因此 **P:/T: 参数本轮取不到**。

## 四、反交错

设置里实际只有两档：`关闭（no）`、`自动（auto）`（没有「强制」档）。频道选西藏卫视（`239.21.2.186`，
ffprobe：h264、field_order=tt，标清/高清节目交替），vo=gpu-next + hwdec=no，同一频道背靠背 A/B 各 25s。

| 档位 | 呈现帧率（两次采样） | CPU（两次采样） | 判定 |
| --- | --- | --- | --- |
| 关闭（no） | 25.0 / 25.0 | 112% / 120% | `setDeinterlace: value=no → mpv=no`，不插滤镜 |
| 自动（auto） | 5.8 / 7.4 | 334% / 348% | `setDeinterlace: value=auto → mpv=auto`，CPU 约 3 倍、帧率掉到 1/4 |

补充：

- 「去了没有」不看开关看代价：同一频道、同一 vo/hwdec，只切换反交错档，CPU 112%→334%、帧率 25→6fps，
  说明 auto 档确实插上了去隔行处理并被它吃满；这在 576/1080 这类隔行标清源上代价极高，基本不可用。
- 观感差异本轮**未取得可信对比图**：自动档那几次截图被 EPG 面板遮挡、或已切到另一档节目（动画片），
  与关闭档（电影）不是同一内容，无法凭截图判梳齿。这一项按「未验证」记，不给结论。
- 应用侧本身有门槛：直写 Surface 播放时滤镜类项是灰的，直写路径挂不了滤镜，这与实测一致。
- 「auto + 直写（mediacodec_embed）」这一组**不可验证**：请求 embed 时被上一轮的崩溃黑名单降级成 gpu+no，
  实际跑的是 GPU 路径（`vo-current=gpu`），没有测到直写路径下的反交错行为。

## 五、HDR / HLG 选项

测试内容：东方卫视-4K（`239.21.2.172`，HLG，`gamma=hlg / primaries=bt.2020 / sig_peak≈4.93`）。
为了能测到 HDR 分支，临时关闭了「色彩兼容模式」，测完还原为开。

| 场景 | vo / hwdec | 日志结论 | 呈现帧率 | 说明 |
| --- | --- | --- | --- | --- |
| 直通（passthrough）+ 直写 | mediacodec_embed / mediacodec | `HDR 检测：片源参数未就绪，700ms/1600ms/3200ms 后复查` → `HDR 配置：跳过，vo=mediacodec_embed 不支持 GPU 色调映射属性` | 48.8 | **正是已知问题**：直写路径整段跳过，HDR 参数没有下发；画面靠系统/解码器直出，应用侧不做任何 HDR 处理 |
| 色调映射（tonemap）+ GPU | gpu-next / no | `HDR 配置：tonemap → HDR 色调映射到 SDR (bt.709)` | 3.3～4.0 | 分支生效；该轮 13.45Mbps 4K50 软解跑不动，帧率低 |
| 直通（passthrough）+ GPU | gpu-next / no | `HDR 配置：passthrough → GPU 无 dataspace 交付，回退色调映射` | 50.1 | GPU 路径**没有真直通**，选「直通」实际是色调映射，日志与 OSD 都如实提示 |
| 强制 SDR（disable） | gpu-next / no | 本轮落到 SDR 节目：`HDR 检测：gamma=bt.1886 ... type=SDR` → `HDR 配置：非 HDR 视频 → 重置 SDR 默认值` | 50.0 | **该组合不可验证**：同一 URL 这次起播到了 SDR 节目，disable 分支没被触发 |
| 色彩兼容模式=开（本机原值）+ 直通 | gpu-next / no | `HDR 配置：色彩兼容模式 → 保守 SDR 参数（不做 HDR 直通）` | 50.1 | 当前配置下三个 HDR 档位**全部被短路**，等于都不生效 |
| HLG 自动推断 auto | gpu-next / no | 频道实际报 `gamma=bt.1886 / primaries=bt.2020 / sig_peak=0 → type=WCG, suspicious=true` → `HDR 配置：WCG 视频 → 收敛到 bt.709 + 感知映射` | 3.7～4.5 | **三档推断不可验证**：本机可取到的 4K 频道都没有「传递函数缺失」的样本，推断条件不成立（`iptvHlg=false`），auto/compat/never 表现无从区分 |

另外：`display-fps`、`mistimed-frame-count`、`estimated-vf-fps` 这些属性在该 Android 构建上取不到——
日志里是 `mpv_get_property(display-fps) ... was unavailable`、`mpv_get_property(mistimed-frame-count) ... was unavailable`，
面板也只展示 `container-fps`，所以「重复帧数」和 `estimated-vf-fps` 本轮**没有实测值**，
出帧速率一律以 SurfaceFlinger 的实际呈现帧率 + 容器帧率 + 丢帧计数三件套给结论。

## 六、不可验证项与原因（不拿代码推理顶替实测）

| 项目 | 原因 |
| --- | --- |
| `estimated-vf-fps`、`display-fps`、重复帧计数 | 该 Android 构建属性不可用（日志明确 `was unavailable`），应用面板也不展示 |
| `gpu × mediacodec` | 应用在 arm32 电视上强制改写成 `mediacodec_embed × mediacodec`，用户拿不到这一组 |
| `mediacodec_embed × 软解` | 应用改写为 `gpu × no`，该组合不成立 |
| `mediacodec-copy` 任一组合 | copy-back 在本机起不来，实际全部回落软解，测到的是「copy-back 失败」而不是「copy-back 表现」 |
| 反交错 auto × 直写 | 请求直写被崩溃黑名单降级成 GPU，实际没跑到直写路径 |
| 强制 SDR 档 | 当轮同 URL 落到了 SDR 节目，HDR 分支未触发 |
| HLG 推断三档 | 没有传递函数缺失的样本，三档行为无差异 |
| ACodec `P:/T:` 参数 | 该机型 ACodec 日志不输出，只有 MTK 插件与 `setPortMode` 报错行 |
| CCTV-16 4K | 用本轮可枚举的 4K 候选 URL（`history_urls` 全量 ffprobe）没定位到它，只确认到 CCTV-4K 超高清与多家 4K 卫视；未强行猜测映射 |
| 单条 URL 的节目一致性 | 同一 4K URL 每次起播可能落到不同节目（码率 2.5/10.9/13.5/21Mbps、25 与 50fps 都出现过），逐行已标注当轮码率 |

## 七、现场还原

- 偏好已整文件还原为测试前原样：`player_vo=gpu-next`、`player_hwdec=no`、`hdr_output_mode=passthrough`、
  `hlg_infer_mode=auto`、`player_color_compat_mode=true`、`auto_resume_on_start=true`、`deinterlace` 回到未设置（默认 no）。
  逐键回读核对一致；最后频道停留在测试前屏幕上的那一档（239.21.2.137），频道历史未被清空。
- 应用已 `force-stop` 关闭；每轮更早的分轮 logcat 采集进程均已结束，无后台采集残留。
- 未改动系统设置（屏幕常亮沿用原有 `stay_on_while_plugged_in=7`），未安装/卸载任何应用，版本号与 release 未动。

## 八、证据文件

原始证据在本机 `d:\github\guangyu\.tmp_check\runs\`（未入库）：

- `<轮次>.ctl.txt`：应用侧 + 系统侧 logcat（vo/hwdec 实际值、HDR 分支、ACodec 错误、崩溃/退避）
- `<轮次>.mpv.txt`：mpv 自身日志（`VO: [..]`、`Using hardware decoding`、解码错误），已剔除 ffmpeg 逐帧刷屏
- `<轮次>_t0/_t1.png`：面板首末两张整屏截图（丢帧、硬解、vo 的原始出处）
- `<轮次>.json`：呈现帧率、CPU、RSS、起播时间、实际 loadfile 列表
