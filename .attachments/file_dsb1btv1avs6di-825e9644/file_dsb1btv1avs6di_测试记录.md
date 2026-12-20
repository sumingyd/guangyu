# 915a38c 本轮实测记录

- 包：`D:\桌面\android-arm64-debug\GuangYu-Android-50.0.7.26-arm64-debug.apk`
  - 实际 **78,705,001 字节**，SHA256 `195623269b71…a2567`（与目录内 .sha256 一致），文件时间 12-20 16:11:30
  - `versionName=50.0.7.26`、`versionCode=500000726`、`lastUpdateTime=2026-12-21 00:49:07`
  - `[build] git=**915a38c**`、`[diag] git=915a38c`（native-lock-owner=unavailable）
- 环境：仅无线 adb，未关 WiFi；时间均为设备时间（00:49–00:54）

## 验收 1：`[fcc]` 计数读法（active / sourceActive）

### 1080P（CCTV-1，00:49:42.7 点击，00:49:52 起播，00:49:53.4 停止）

```
00:49:52 [fcc] FCC 会话开始 source=player active=2(全部来源) sourceActive=1 url=...239.21.1.120...
00:49:52 [fcc] FCC 会话结束 source=mediainfo active=1(全部来源) sourceActive=0 url=...239.21.2.137...
00:50:02 [fcc] FCC 会话结束 source=player reason=stop active=1(全部来源) url=...239.21.1.120...
00:50:02 [fcc] FCC 会话结束 source=player active=0(全部来源) sourceActive=0 url=...239.21.1.120...
```

- 新读法生效（`active=N(全部来源) sourceActive=N` 均出现）
- **起播不是 `active=1`**：`active=2(全部来源) sourceActive=1`，多出来的那条是同秒结束的扫描 `mediainfo` 会话
- 播放主区间无扫描会话；停止后扫描立刻恢复（00:50:03 mediainfo、00:50:05 latency）

### 4K（CCTV-4K，00:50:15.4 点击，00:50:24 起播，00:50:28 停止）

```
00:50:24 [scan] 后台扫描暂停 reason=playback remaining=-1 sid=2
00:50:24 [fcc] FCC 会话开始 source=mediainfo ... url=...239.21.2.179...   ← 暂停当秒仍在跑
00:50:24 [fcc] FCC 会话开始 source=player active=2(全部来源) sourceActive=1 url=...239.21.2.152...
00:50:26 [fcc] FCC 会话结束 source=mediainfo active=1(全部来源) sourceActive=0 url=...239.21.2.179...   ← 暂停后 2s 才结束
00:50:37 [scan] 后台扫描恢复 remaining=216 sid=2
```

结论：**部分达标**。读法对了；但 ① 起播仍是 `active=2`，不是 `active=1`；② 暂停当秒仍有一条 `mediainfo` 连接拖到 **2 秒后才结束**，正是本条要消灭的现象。

按 source 计数（4K 播放窗口 00:50:24–00:50:37）：

| source | 开始 | 结束 | 备注 |
| --- | --- | --- | --- |
| player | 1 | 2（一条 reason=stop，一条普通） | active 2 → 1 → 0 |
| mediainfo | 1 | 1 | 暂停当秒起来，2s 后才结束 |
| latency | 1 | 1 | 00:50:24 起、00:50:24 结束 |

## 验收 2：暂停/恢复行 remaining/sid 配对

| 会话 | 暂停行 | 恢复行 | sid 变化 |
| --- | --- | --- | --- |
| 1080P | `remaining=227 sid=1`（00:49:52） | `remaining=226 sid=1`（00:50:02） | 不变 |
| 4K | `remaining=-1 sid=2`（00:50:24） | `remaining=216 sid=2`（00:50:37） | 不变 |
| 后续 | `remaining=-1 sid=4`（00:53:26） | `remaining=196 sid=4`（00:53:27） | 不变 |

- **N 对不上**：两次暂停行是 `remaining=-1`，无法与恢复行的 216/196 配对；只有 1080P 那次 227→226 能对应（播放期间恰好完成 1 项）
- **sid 不是连接号**：暂停与恢复用的是同一个 sid，`sid` 递增 1→2→4 表示扫描任务批次，看不到「被掐断连接逐一消失」的证据；要验这条需要给每条 `MediaMetadataRetriever`/`HttpURLConnection` 单独的 id 并在 release/disconnect 时打一条「已处置 sid=?」
- 风险点：本轮 **未见 native 崩溃**——crash buffer 为空、主缓冲 `Fatal signal` 计数 0、进程 pid 24521 存活

## 验收 3：点击到 `stop()` 的 9 秒

| 检查 | 结果 |
| --- | --- |
| 点击前控制栏是否隐藏 | **否**。点击前 dump 已含 `停止 [88,1302][184,1398]` 与 `返回首页 [80,192][176,288]`，控制栏本来就可见 |
| 单击后 0.7s 截图 | 已是首页（`全部频道`），画面已消失 |
| 单击时间 → `[stop-request]` 落盘 | 00:53:12.538 → 00:53:22，**9.5s** |
| 同位置连点两下 | 仍只有一条停止请求在 00:53:22；00:53:27 出现 `[stop-request] mpv-io=idle stopInFlight=true` 与「上一次停止仍在 native 中执行，本次不再投递（1500ms 后按超时废弃）」 |

结论：**9 秒不是「首击只唤出控制栏」造成的**。控制栏在点击前就在，单击一次即生效（0.7s 内 UI 已回首页），而 `[stop-request]` 日志要到 9.5s 后才出现；连点两下也不会更快，第二下被 `stopInFlight` 丢弃。这与上一版日志里应用自测的「自点击 1501ms」互相印证：1500ms 阈值没问题，慢的是点击到请求进入播放器之间的这段排队（或日志落盘被延后）。

---

# 补测（第二场：USB 控制 + 人为断流，01:04–01:17）

- 包未重装，仍是 915a38c（`[build] git=915a38c`，进程 29834）
- 控制通道：USB `3EP7N18A23025342`；断流手段 `svc wifi disable`（无线 `192.168.50.14:5555` 保持在线，结束时已 `svc wifi enable` 恢复）
- 采样：`_raw/lc_run1.txt`（logcat 全量，含 `mpv` V 级 trace）、`_raw/app_now.log`（旧卡死现场日志）

## 0. 开场即抓到「废弃后无限轮台」（重点 4，10 分钟长跑）

上一场结束后应用并未退出，回来时已在轮台：`mpv-io` 线程阻塞 9 分钟、43 次 `起播失败`。

```
00:53:09 [playback-stall] 画面停止 6406ms 判定=解码/渲染停（time-pos 仍在推进） time-pos=127.1(4832ms 未变) 缓存=2.3s cache-time=129.7(4879ms 未变) cache-idle=false mpv-io=idle 自起播=132019ms gen=5
00:53:15 [playback-stall] 画面停止 12408ms 判定=解码停（时钟也不走了） ...
00:53:21 [playback-stall] 画面停止 18409ms 判定=解码停（时钟也不走了） ...
00:53:22 [stop-request] 收到停止请求 mpv-io=idle stopInFlight=false
00:53:23 [stop-timeout] 停止播放超时 1500ms 未返回（自点击 1501ms），判定 mpv 核心死锁，废弃当前播放会话
00:53:23 mpv-io 执行器重置 ok=true reason=stop-timeout（旧线程永久阻塞，最多重置一次）
00:53:23 [stop-timeout] 播放会话已废弃：核心标记不可用，后续起播将直接报错（native 锁无法从 Java 释放，需重开应用才能恢复）
00:53:23 [render] surfaceDestroyed 跳过 detachSurface：mpv 核心已废弃（避免 ANR）
00:53:26 [playback] 起播失败：mpv 核心已终止，拒绝 loadfile url=...239.21.2.152...
00:54:09 [mpv-io-stall] task=view-force-recreate 已阻塞=3783ms thread=mpv-io-watch
01:04:14 [mpv-io-stall] task=view-force-recreate 已阻塞=608952ms thread=mpv-io-watch   ← 最后一条
```

| 检查项 | 结果 |
| --- | --- |
| `[stop-timeout]` 落盘时延 | 点击后 **1501ms**（阈值 1500ms，符合预期） |
| 废弃后换台/起播 | **拒绝 loadfile**，报「mpv 核心已终止」——符合预期 |
| 是否停止轮台 | **没有**。`起播失败` 43 次、`打开超时（15000ms 未 fileLoaded）` 39 次，从 00:53:26 一直转到 01:04:14（**10 分 48 秒**），约 **15s 一台**，idx 127→170+ |
| 系统 ANR 弹窗 | **无**（`dumpsys window` 无 ANR 窗口；`/data/anr` 最新仍是 12-20 15:22） |
| `[main-anr]` | 一条都没有 |
| `[mpv-io-stall]` | 124 条，全部是 `task=view-force-recreate`，阻塞量级从 3.7s 一路涨到 608,952ms，无上限、无自愈 |
| 恢复方式 | 只能 `am force-stop` 重开 |

结论：**废弃路径只学会了「拒绝 loadfile」，没学会「停止轮台」**。核心一旦终止，应用会以 15s/台无限轮下去，且 `view-force-recreate` 永久挂在 mpv-io 上（10 分钟不返回），这是本场最严重的问题。

## 1. 断流定格 → 停止（重点 1/2）

频道 CCTV-4K 超高清（239.21.2.152）。`01:06:30.077` 执行 `svc wifi disable`，`watchfreeze.ps1` 帧哈希巡检。

| 时刻 | 事件 |
| --- | --- |
| 01:05:40.292 | adb 点击卡片；T0 keypress 01:05:40.807 |
| 01:05:42 | `文件就绪 video=3840x2160 format=hevc hwdec-current=mediacodec` 起播耗时 1549ms；`首帧已出` 1596ms |
| 01:06:30.077 | 关 WiFi |
| 01:06:31.9 起 | 画面哈希恒定，连续 33s 不变（01:07:05 判定 FROZEN） |
| 01:07:05 | 截图 `2-定格停止/01_断流定格33s.png`：画面冻结、进度条停在 00:28、**无缓冲圈、无错误提示** |
| 01:08:21.997 | 点「停止 ■」 |
| 01:08:22 | `[stop-request] 收到停止请求 mpv-io=idle stopInFlight=false`（**≤0.4s**，设备端 0.25s 轮询定位：01:08:21.947 计数 11 → 01:08:22.376 计数 12） |
| 01:08:22 | `END_FILE wasLoaded=true switching=false eof=true gen=2` + `[fcc] 会话结束 source=player reason=stop` + `[scan] 后台扫描恢复 reason=playback-ended remaining=199 sid=1` |
| 01:08:24（0.5s 后截图） | 已回频道列表，画面消失 |
| 01:08:27（1.6s 后截图） | 稳定在列表，无 ANR 弹窗 |

- **无 `[stop-timeout]`、无执行器重置、无会话废弃**
- 停止后 79s 内（到 01:09:41 手动换台）**没有任何自动轮台**
- 结论：**断流定格下，停止是干净的**：点击→停止请求 ≤0.4s，远优于 2s 要求

## 2. 两种定格的可观测性差异（重点 3）

| 判据 | 自然定格（解码停，00:53） | 断流定格（数据停，01:06/01:15） |
| --- | --- | --- |
| `[playback-stall]` | 6.4s / 12.4s / 18.4s 每 6s 递增一条 | **一条都没有**（定格 33s、70s、3 分钟均无输出） |
| 关键字段 | `time-pos`、`cache-time`、`缓存=2.3s`、`cache-idle=false`、`mpv-io=idle`、`自起播`、`gen` 齐全 | 无 |
| `stop()` 行为 | 1501ms 超时 → 废弃 → 核心终止 | 0.4s 正常返回 |
| 主线程 | 卡（点击到 onClick 之间被拖 9.5s） | 不卡（≤0.4s） |

- 能区分「解码停 vs 队列卡」：靠 `time-pos` 是否变 + `缓存/cache-time` 是否变 + `mpv-io` 是否 idle，判据本身够用
- 但 00:53:09 那条自相矛盾：判定写「解码/渲染停（time-pos 仍在推进）」，同一行 `time-pos=127.1(4832ms 未变)`——**判定文案与数值冲突**，建议改成依据实际比较结果输出
- **断流这种最常见的定格（网络断/丢包）完全没有观测**：无 `[playback-stall]`、无 `[mpv-io-stall]`、无 UI 提示，用户看到的就是永久静止画面。建议加「数据断流」判据（如 `cache-idle=true` 持续 N 秒 / 读包数不增长）

## 3. 定格后返回（重点 3 的另一半）

江苏卫视-4K，`01:15:54` 关 WiFi 造定格。

| 操作 | 结果 |
| --- | --- |
| 01:16:20 第一次返回 | **仍停在播放页**（定格画面不变），未关播放页；无 ANR，UI 正常响应 |
| 01:16:37 第二次返回 | 回到频道列表，顶部出现迷你播放条「江苏卫视-4K 精彩节目」，卡片标「播放中」 |
| 全程日志 | 01:10:32 之后**一条新日志都没有**（返回、断流、定格均不落盘） |
| 01:17:00 恢复 WiFi | 20s 后（01:17:35）仍无日志、迷你条仍「播放中」，**不自动重连、不报错、不轮台** |
| ANR / 崩溃 | 无 ANR 弹窗、`/data/anr` 最新仍是 12-20 15:22、无 Fatal |

- 结论：**定格后返回不会 ANR**（这一次）；「第一次返回只关面板/不退出播放页、需要按两次」的情况**确实存在**，本次记录为：第一次无效、第二次回列表
- 附带问题：网络恢复后画面并未恢复，会话进入「静默死亡」，既无日志也无重试

## 4. T4/T5 采样（4K 分组，三个台各一次）

| 频道 | T0 keypress | T1 fcc-join | T2 loadfile | T3 START_FILE | T4 FILE_LOADED | T5 first-frame |
| --- | --- | --- | --- | --- | --- | --- |
| CCTV-4K 超高清 | 01:05:40.807 | +11ms | +12ms | +49ms | +1417ms | +1609ms |
| 浙江卫视-4K | 01:09:41.719 | +3ms | +5ms | +18ms | +1136ms | **缺失（无 T5 行）** |
| 江苏卫视-4K | 01:10:31.094 | +4ms | +5ms | +61ms | +1462ms | +1529ms |

- 三台参数一致：`probesize=5M(5000000)`、`analyzeduration=5.0s`、`readahead=4s`、`fcc=true`、`hwdec=true`（logcat `TS/UDP/RTP options`；`setupProtocolOptions` 各属性耗时 0–1ms）
- 浙江这次走的是「首次起播」路径（日志为 `起播`，非 `换台起播`），**T5 未打**；同期还有一条 `abort end-file (no active switch request)`（01:08:22）
- `R2H-FCC-Status` 包里确实不存在，未查找

## 5. 花屏

- 江苏卫视-4K 播放期间 01:10:41–01:11:31 抓 10 帧（4s 间隔，`6-花屏/js4k_01..10.png`），10 个 SHA256 全不同（持续运动），逐帧目视**无花屏/绿屏/马赛克/撕裂**
- 另 210s（01:11:48–01:15:16）40 次哈希巡检全不同，**未出现定格**，因此没有「花屏瞬间」可抓
- 结论：本场未复现花屏

## 6. 上一场未过项复核

| 项 | 上轮 | 本场 |
| --- | --- | --- |
| 4K 起播 `active` | `active=2(全部来源) sourceActive=1` | **仍是 2**（01:05:40），多出的 mediainfo 会话 01:05:41 结束，拖 **~1s**（上轮 2s，略好但仍非 1） |
| 暂停行 `remaining` | `-1`（无法配对） | 本场 **`remaining=200 sid=1`**，恢复 `remaining=199 sid=1`，**可配对**（`-1` 未复现） |
| 点击→`stop-request` | 9.5s（自然定格） | 断流定格 **≤0.4s**；9s 只出现在主线程被拖住的自然定格场景 |

## 证据文件

- `_raw/app_now.log`：卡死+轮台现场原始日志（198,645B）
- `4-废弃后换台/app_废弃后轮台.log`、`4-废弃后换台/01_轮台中的画面01-03.png`：10 分钟轮台 + 黑屏
- `2-定格停止/`：`01_断流定格33s.png`、`02_点停止后0.5s.png`、`03_点停止后1.6s.png`
- `3-定格返回/`：`01_断流定格25s.png`、`02_返回一次后.png`（仍在播放页）、`03_返回两次后.png`、`04_恢复网络20s后.png`
- `5-T4采样/`：`02_浙江卫视-4K.png`、`03_江苏卫视-4K.png`、`logcat_switch.log`（T0–T5 过滤视图）
- `6-花屏/`：`js4k_01..10.png`（江苏卫视-4K 连拍）

## 待修（按严重度）

1. **废弃后必须停止轮台**：核心终止后 43 次 `拒绝 loadfile`、15s/台转 10 分 48 秒；应在「核心不可用」时停止自动换台，直接提示并给「重开应用」入口。
2. **`view-force-recreate` 永久挂死**：`[mpv-io-stall]` 阻塞爬到 608,952ms 不返回，需要超时中断/跳过，而不是无限等待（它同时让 `mpv-io 执行器重置 ok=false`）。
3. **断流定格零观测**：无 `[playback-stall]`、无 UI 提示、网络恢复后也不重连；建议加 `cache-idle` 持续时长判据 + 「数据中断」提示 + 恢复后自动 seek 到直播沿。
4. **`[playback-stall]` 判定文案与数值冲突**（「time-pos 仍在推进」但同行为未变 4832ms）。
5. 起播 `active` 仍为 2；暂停当秒的 mediainfo 会话仍拖 ~1s。
6. 浙江卫视-4K 首次起播缺 T5 埋点。
