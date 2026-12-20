# 3744d77 停止/定格修复第二轮实测记录（重点验收四项）

- 测试时间：2026-12-20 20:40–21:03（主机与设备时间一致）
- 设备：HUAWEI LYA-AL00（P20 Pro），Android 10，arm64-v8a，1440×3120
- 通道：**仅无线 adb** `192.168.50.14:5555`（USB 未插）。因此本轮**不做**关 WiFi 造断流，定格一律走自然断流（原因见「限制」）
- 安装包：`D:\桌面\android-arm64-debug\GuangYu-Android-50.0.7.26-arm64-debug.apk`
  - 实际大小 **78,705,001 字节**（与你给的 38,894,182 不符，请确认是否同一份包）
  - SHA256 `2b39a4bd…e148`，文件时间 2026-12-20 12:20:54
  - `versionName=50.0.7.26`，`versionCode=500000726`，安装后 `lastUpdateTime=2026-12-20 20:40:24`
  - 包内 `[build] git=3744d77`、`[diag] git=3744d77 diagnostics=true debug=false`
  - diag 开关：`mpv-io-stall=on playback-stall=on probe-slow-read=on hlg-badge-trace=on(tv|split|touch)`
- 限制
  - 关 WiFi 会直接切断无线 adb（本轮无 USB），故定格全部依赖频道自然断流；`svc wifi disable` 只在 20:43 试过一次，随即掉线，之后未再用。
  - 设备无 screenrecord（`inaccessible or not found`），录屏以连续截图/帧替代。
  - 抓帧 `screencap` 单张约 4–5s，2 秒内的瞬时提示（toast）存在漏拍风险。

## 一、重点 1：定格后停止 → `[stop-timeout]`/执行器重置 的落盘延迟

两次定格停止，全部按**点击时刻（主机毫秒）→ 日志秒级时间戳**计算：

| 次序 | 定格方式 | 点击时刻 | `[stop-timeout]` 落盘 | 延迟 |
| --- | --- | --- | --- | --- |
| 第 1 次 | 北京卫视-4K（画面停 16s） | 20:50:10.8 | 20:50:22 | **11.2s** |
| 第 2 次 | 北京卫视-4K（画面停 16s） | 20:54:35.3 | 20:54:46 | **10.7s** |

原文（20:50:22）：

```
[playback] [stop-timeout] 停止播放超时 1500ms 未返回，判定 mpv 核心死锁，废弃当前播放会话
[playback] mpv-io 执行器重置 ok=true reason=stop-timeout（旧线程永久阻塞，最多重置一次）
[playback] [stop-timeout] 播放会话已废弃：核心标记不可用，后续起播将直接报错（native 锁无法从 Java 释放，需重开应用才能恢复）
[playback] [mpv-io-stall] task=view-stop 已阻塞=3706ms thread=mpv-io-watch
[main-anr] 主线程消息超过 2114ms 未结束 seq=15244 target=D0.z@ccbb1b2 thread=main
[main-anr] 主线程消息超过 5116ms 未结束 seq=15244 target=D0.z@ccbb1b2 全线程栈 threads=57
```

判定：**不通过（预期 ≤2s，实测 10.7–11.2s）**。
原因看得很清楚：`1500ms` 阈值本身生效，但停止任务真正进入 mpv-io 队列之前就被卡了约 9s（`view-stop` 从 3.7s 起持续阻塞到 138s+，主线程同时被堵 5.1s），所以「点击 → 落盘」仍是 11s 量级。同步落盘与「先取消缩略图任务」这两项改动没有改变这段排队时间。

## 二、重点 2：会话废弃瞬间的表现

- 画面消失：**通过**。停止后回到首页，播放 surface 销毁（截图 `05_停止后3s.png`、`04_停止后2s.png` 均为首页 + 顶部迷你条「北京卫视-4K」）。
- 「播放器无响应」提示：**未证实**。包内确实有该文案（dex 命中 offset 9187880），但 0.5s / 1.5s / 3s 三张连拍里都没抓到（单帧耗时 4–5s，可能整段错过）。
- 不再等 12 秒、不再自动轮台：**通过**。废弃后停留首页 20s 以上，`gen` 一直是 4，没有换台；`[playback-stall]` 每 6s 报一次直到 199797ms。
- **但出现系统 ANR 弹窗**：`mCurrentFocus=Window{666c105 u0 Application Not Responding: com.iptv.scanner.editor.pro}`，弹窗截图 `4-废弃后换台/07_系统ANR弹窗.png`；20:52:07 也出现过一次「光屿 无响应，是否将其关闭？」（`04_换台0.8s.png`）。配合 `[main-anr]` 5116ms 全线程栈，说明主线程确实被堵。

判定：**部分通过**——「立即消失 + 不轮台」达到了，「无响应提示」没抓到证据，且实际弹的是系统 ANR 对话框。

## 三、重点 3：定格 32 秒的 `[playback-stall]` 与 mpv-io 状态

有日志，且带 `mpv-io` 字段：

```
20:43:04 [playback-stall] 帧事件停止 37708ms（心跳判定，未读 mpv 属性） mpv-io=idle gen=2
20:43:10 [playback-stall] 帧事件停止 43709ms（心跳判定，未读 mpv 属性） mpv-io=idle gen=2
21:01:59 [playback-stall] 帧事件停止 199797ms（心跳判定，未读 mpv 属性） mpv-io=idle gen=4
```

判定：**部分通过**。32s 以上确实触发（37.7s 那条），但字段只有 `mpv-io=idle`，且括号里明确写「心跳判定，未读 mpv 属性」——**无法据此区分「解码停」还是「队列被卡」**，这正是你要它承担的判断职责。

## 四、重点 4：`[fcc]` 各 source 计数与 active（4K 播放中）

窗口一（20:56:20–20:57:10，CCTV-4K/浙江/江苏 连续播放）：

| source | 会话开始 | 会话结束 | active 取值 |
| --- | --- | --- | --- |
| mediainfo | 66 | 66 | 0,1,2 |
| latency | 66 | 66 | 0,1,2 |
| player | 3 | 2 | 2,3 |

窗口二（20:49–20:54，北京卫视-4K 定格/停止）：

| source | 开始 | 结束 | active 取值 |
| --- | --- | --- | --- |
| mediainfo | 190 | 190 | 0,1,2 |
| latency | 188 | 188 | 0,1,2 |
| player | 4 | 2 | 0,1,2,3 |

判定：**不通过**。预期「只有 `source=player active=1`」，实际三路 source 并发，`player` 的 active 是 2–3（说明同时存在 2–3 个 player 会话），`mediainfo`/`latency` 以每秒数十次的速度创建销毁（1080P 起播时也一样出现）。FCC 并发修复在这台设备上没有体现出「单 source 单会话」。

## 五、其余场景回归

| 场景 | 过程 | 结果 |
| --- | --- | --- |
| 1 正常停止基线 | 20:41:26 播 CCTV-1 1080P，20:41:37 点停止 | 2018ms 检出首页，无 `[stop-timeout]`、无 ANR，仅 20:41:43 有一条停止后的 `[playback-stall]`（帧事件停止 7808ms）→ **通过** |
| 3 定格后返回 | 20:58:44 播北京卫视-4K，定格 17s 后按返回 | 第一次返回只关掉了频道面板（仍在播放页），第二次返回 2.2s 回首页，无 ANR → **通过**（注意需按两次） |
| 4 废弃后换台 | 核心废弃状态下回首页再点频道 | 未出现 12s 等待与自动轮台；但出现系统 ANR 弹窗 → **部分失败** |
| 5 T4 采样 | 三频道各播一次 | CCTV-4K：T1+4 / T2+5 / T3+16 / T4**+1401** / T5**+1612**ms，首帧 1607ms；浙江：T4**+1089**ms，首帧 1279ms；江苏：T4**+1655**ms，首帧 1867ms；`probesize=5M analyzeduration=5s readahead=4s fcc=true`；`R2H-FCC-Status` 仍不存在（dex 检索 -1）→ **通过（除 R2H）** |
| 6 花屏 | 江苏卫视-4K 连拍 12 帧（约 2s 一张） | 画面干净、HLG 徽章正常，未复现花屏 → **未复现** |

## 六、结论

1. **四项修复验收结果：1 未达标、2 部分、3 部分、4 未达标。**
2. 重点 1 的根因不是「落盘慢」，而是**停止任务进入 mpv-io 队列前就被卡了约 9s**：`view-stop` 从 3.7s 阻塞到 138s，主线程 `[main-anr]` 5116ms。只把 1500ms 之后的落盘改成同步，改变不了「点击 → 落盘」的 11s。建议在点击这一刻就把「取消缩略图 + 组帧/播放任务原子标记」做完，并把 stop 从被阻塞的执行器里剥离（或直接走独立线程 + 立即废弃会话），才能压进 2s。
3. 重点 2 的「系统 ANR 弹窗」是新回归：上一版（f86a588）同路径没有弹窗，这一版 `[main-anr]` 已经抓到 5.1s 主线程阻塞，说明主线程上有同步等待（很可能就是 stop 前的取消/等待动作）。
4. 重点 3 要真正可诊断，`[playback-stall]` 必须去读 mpv 属性（`demuxer-cache-state`/`decoder-frame-drop-count`/`time-pos`），只报心跳和 `mpv-io=idle` 区分不了解码停与队列卡。
5. 重点 4 的 FCC 仍是多 source 并发（player active 2–3），需要排查是谁在并发建会话：本轮日志显示 `mediainfo`/`latency` 在后台按数十次/分钟扫描频道，`player` 同时存在 2–3 个。
6. 建议下一版优先修「stop 排队 9s + 主线程 ANR」这一条，它同时决定重点 1 与重点 2 的成败；其次补 `[playback-stall]` 的 mpv 属性；FCC 并发单独立项。
