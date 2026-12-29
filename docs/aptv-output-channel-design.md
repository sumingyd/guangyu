# APTV 输出通道自动选择与降级机制（只读分析）与光屿对照

> 分析对象：`.tmp/aptv/src/sources`（jadx 反编译，未入库）。
> 对照对象：`android/app/src/main/java/com/iptv/scanner/editor/pro/**`（光屿 Android 端）。
> 本文只做对照，不改代码。所有结论都标了出处类/方法；native 层（`libaptvcore.so` 一侧）未反编译，凡涉及 native 内部的地方都明确标注「native 内部，无法从 Java 侧证实」。

---

## 0. 结论速览

| 问题 | APTV 的做法 | 光屿现状 |
| --- | --- | --- |
| 用户能选 vo/hwdec 吗 | 主界面不能。只有隐藏诊断卡（`fr4.java:848` 附近的「硬解」开关）和 Intent extra（`MainActivity.ol()`），持久化成 `PlayerBackendConfig(doubleRateDeinterlace, preferHardwareDecode)` | 设置页/频道级都能选 vo（gpu / gpu-next / mediacodec_embed）+ hwdec（no / mediacodec / auto-copy） |
| 默认走哪条输出 | 电视/盒子 `mediacodec_embed` + `mediacodec`（直写 Surface）；arm64 手机 `gpu-next` + `mediacodec`；其余 `gpu` + `auto-copy`（光屿自己的默认表） | 见 `PlayerSettingsStore.defaultVo()/defaultHwdec()` |
| 什么时候切纹理输出 | **运行时热切换**：`p5.lll()` 算出「要 OES」→ `nativeSetOesBridgeRequested(true)`，不重建播放器 | 只能换 vo 后重建/重挂 |
| 切换触发条件 | `SDK_INT < 33 && !已经在 EGL 通道上 && (scaleMode==FILL || |zoom|>1.001)` | 无自动判定，靠用户选 |
| 解码器怎么选 | Java 用 `MediaCodecList(REGULAR_CODECS)` 枚举，把 `mime\|name\|hw\|secure` 清单串交给 native，native 内部决定与回退 | mpv 自己选（`hwdec-codecs=all` + `hwdec` 值） |
| 有没有解码黑名单 | **没有持久化黑名单**。只有「绑定结果复用」（`u64` 枚举）和「同窗口复用解码器」 | 有：`KEY_HWDEC_CRASH_BLACKLIST` / `KEY_HWDEC_CRASH_COMBO` / `KEY_HWDEC_CRASH_EVIDENCE`，按 `vo\|hwdec` 组合持久化 |
| 怎么发现「画面没出来」 | 不用首帧超时。用「帧阶段状态机」`gh7`（DETACHED→ATTACHED→COMMITTED→RENDERED→CLEARED）+ 120ms 帧确认重挂；黑屏是**结构性避免**（不轻易重建、切通道前先把暂停帧种进去） | `PlaybackWatchdogLadder`（1.5s/2s/3s/4s/6s/8s 阶梯）+ `GpuBlackWatchdog`（PixelCopy 像素判定） |

一句话：**APTV 把「输出通道」做成了一个由缩放几何决定的运行时状态，而不是用户选项；把「解码器」交给 native，在 Java 侧只传一份设备解码器清单和两个布尔开关。** 光屿把两者都做成了用户选项 + 事后兜底，所以组合爆炸和黑屏概率都更高。

---

## 1. 输出通道的选择规则

### 1.1 三条通道

| 通道 | 谁在画 | Java 侧可观测标志（`so4` 快照字段） | 出处 |
| --- | --- | --- | --- |
| A. 解码器直写 Surface（零拷贝） | MediaCodec 直接把帧送 SurfaceView 的 Surface | `isHardwareDecode=true`、`usesEglRenderer=false`、`usesOesBridge=false` | `so4.toString()` 字段名：`II1/Il0/Il1` |
| B. OES 纹理桥（`SurfaceTexture` → GL → SurfaceView） | native 渲染进 `SurfaceTexture`，`OesSurfaceBridge` 做帧同步 | `usesOesBridge=true`、`usesEglRenderer=true` | `com/aptv/player/internal/OesSurfaceBridge.java`、`NativePlayerBridge.nativeIsUsingOesBridge` |
| C. 软解 + EGL（自带渲染） | 软解帧走 EGL 上屏 | `decoderName="AptvCore"` 或 `usesEglRenderer=true`（不在 OES 桥时） | `n5.onVideoSizeChanged(...)` 写入 `so4.IlI/Il0`；`yg7.EGL_SW` |

`so4→toString()` 已经把字段名暴露出来了：

```
so4.II1 = isHardwareDecode        so4.III = doubleRateDeinterlace
so4.IIl = isDeinterlacing         so4.Il0 = usesEglRenderer
so4.Il1 = usesOesBridge           so4.IlI = decoderName
so4.IIo = deinterlaceTier         so4.Ill = sourceBitDepth
```

（`.tmp/aptv/src/sources/o/so4.java` 第 216-229 行）

### 1.2 唯一的判定函数：`p5.lll(boolean)`

`o/p5.java:1848`

```java
public final boolean lll(boolean z) {          // z = 当前是否已经在 OES 通道上
    so4 s = (so4) this.l0.getValue();          // PlaybackSnapshot
    boolean alreadyEgl = s.IIl                 // isDeinterlacing
        || "AptvCore".equals(s.IlI)            // decoderName == 内置软解
        || (s.Il0 && !z);                      // usesEglRenderer && 当前不在 OES
    qh7 mode = (this.II1 == p8.FILL_SCREEN) ? qh7.STRETCH : this.II0;
    float zoom = (this.IIo != null) ? this.IIo.floatValue() : this.III;
    return Build.VERSION.SDK_INT < 33
        && !alreadyEgl
        && (mode == qh7.FILL || Math.abs(zoom) > 1.001f);
}
```

逐条含义：

1. **`SDK_INT < 33` 是硬闸门**。Android 13 及以上永远走直写/EGL，不会再进 OES 桥。
2. **`alreadyEgl` 是「已经在 EGL 上画了，别再套一层」**：
   - 正在反交错（`isDeinterlacing`）——反交错本来就要 EGL 重采样；
   - 内置软解 `AptvCore`——软解帧只能走 EGL；
   - `usesEglRenderer && !z`——native 已经自己在用 EGL 上屏，但当前不在 OES 桥通道。
3. **几何条件**：`scaleMode == FILL`（裁剪填充）或 `|zoomScale| > 1.001`。
   - `qh7` 只有三值：`FIT(0) / FILL(1) / STRETCH(2)`（`o/qh7.java`）。
   - 反过来：`FIT`（完整显示）和 `STRETCH`（全屏拉伸）都不需要 OES——因为这两种情况 SurfaceView 本身按目标矩形布局、native 只需 `nativeSetViewportConfig` 拉伸，**不需要在像素层面裁剪**。

### 1.3 为什么 FILL/zoom 在 <33 必须换 OES，在 ≥33 不用

关键在容器 `mc0`（`o/mc0.java`）——它是 Compose 里那个 `FrameLayout`，负责把 `SurfaceView` 摆到正确矩形并裁剪：

- **API ≥ 33**：`mc0.Il(surfaceView, rect, z)` 直接对 SurfaceView 自己的 `SurfaceControl` 下 `Transaction.setCrop(surfaceControl, rect)`（`mc0.java:122`、`:159`），`mc0.I1()` 再用 `setOutlineProvider(lc0)` 做圆角。裁剪发生在合成器层，解码器仍然**零拷贝直写那块 Surface**，所以不需要纹理通道。
- **API < 33**：`setCrop` 分支被 `i >= 33` 挡掉，只能靠 `setClipBounds` + `setClipToOutline`（对 SurfaceView 无效/不可靠）。这时「放大裁剪」只能由 GL 在 SurfaceTexture 内部完成，于是必须切到通道 B。

也就是说：**OES 桥不是「兼容性兜底」，而是「老系统上做数字变焦/裁剪的唯一办法」**。这解释了为什么 APTV 用户看不到 vo 选项却很少遇到黑屏——它在需要时才切，且切换不重建解码器。

### 1.4 切换是运行时热切换，不是启动时决定

命令与回执：

| 方向 | 接口 | 出处 |
| --- | --- | --- |
| Java → native | `NativePlayerBridge.nativeSetOesBridgeRequested(long, boolean)` | `NativePlayerBridge.java:156` |
| Java → native（绑定时顺便带一次） | `nativeBindSurface(player, surface, revision, prevRevision, boolean wantOes)` 的第 5 个参数 | `IIl0.java:108`、`p5.java:889` |
| native → Java | `NativeCallbackListener.onOesBridgeChanged(boolean)` → `n5.onOesBridgeChanged` 更新 `so4.Il1/Il0` | `n5.java:103` |
| 查询 | `nativeIsUsingOesBridge(long)` | `IIl0.java:131`、`p5.java:897` |

驱动入口是 `p5.III(long j, boolean z)`（`p5.java:631`），逻辑如下（已按语义重写）：

```
III(player, force):
  if closed or player==0 or SDK>=33 or 没有绑定: return
  want = lll(当前是否在 OES)
  if want == 当前状态 && 缓存一致:
      若 want 为 true  → 已在 OES，直接返回
      否则            → 取消挂起的 l5 任务
  if !want:
      若 (暂停/结束) 且 当前在 OES → 保留（不要拆掉，暂停画面还要显示）
      否则 I11=false; nativeSetOesBridgeRequested(false); return
  if !force && 状态是 IDLE/FAILED → 直接返回（失败/空闲时不折腾通道）
  if !(暂停或结束) 或 Surface 无效 或 当前没有任何已渲染帧:
      I11=true; nativeSetOesBridgeRequested(true); return       ← 直播中直接切
  否则:
      起协程 l5(...) → 抓当前 Surface 的一帧 → nativeSeedPausedOesFallbackRgba(...)  ← 暂停时先种静态帧
```

`l5`（`o/l5.java`）做的是：`llIl.I1(surface, player, 250L, true, ...)` 抓 Surface 当前内容成 Bitmap，`copyPixelsToBuffer` 成 RGBA，再 `nativeSeedPausedOesFallbackRgba(player, buf, w, h, revision)`。**这一步就是「切纹理输出不黑屏」的正面答案**：暂停态切通道会先丢掉旧 Surface 内容，如果不把最后一帧种进新通道，用户看到的就是黑屏。

`III(...)` 的调用点：`p5.I1l()`（视口/缩放变化后）、`n5.onOesBridgeChanged`（native 主动翻转后复核）、`n5.onVideoSizeChanged`（`isDeinterlacing || decoderName=="AptvCore"` 时）、`m5` 协程（去抖后重算）。

### 1.5 设备/ABI/GPU 能力参与决策了吗

- **ABI 不参与**输出通道决策，只参与默认值（`PlayerSettingsStore.defaultVo()/defaultHwdec()` 用 `isArm32Tv / isArm64Handheld / isArm64NonTv`）。
- **GPU 能力不参与**：`p5.lll()` 里没有任何 GPU 型号/vendor 判断。
- **解码器名字参与**（`"AptvCore"`），**反交错状态参与**，**缩放几何参与**，**系统版本参与**。
- **失败次数不参与**：APTV 的通道选择里没有计数器。

---

## 2. 解码方式的决策链

### 2.1 Java 侧只做三件事

`p5` 构造与重建时调用（`p5.java:187`、`:792`）：

```java
NativePlayerBridge.nativeCreate(
    n5Var,                 // NativeCallbackListener
    androidEncodedTrack,   // 音频输出（AudioTrack 封装），与视频解码无关
    cacheDir,
    ep4.I1,                // doubleRateDeinterlace
    ep4.II,                // preferHardwareDecode
    lo1I.Il.getValue()     // 设备解码器清单（String[]）
);
```

1. **两个布尔开关**：`ep4`（`o/ep4.java`，`toString()` 就是 `PlayerBackendConfig(doubleRateDeinterlace=..., preferHardwareDecode=...)`）。来源：
   - 持久化偏好 `vt4.l1 / vt4.Io`（用户设置）；
   - 隐藏诊断卡的「硬解」开关：`fr4.java:869/878` → `p5.IIl(new ep4(...), true)`；
   - 外部 Intent：`MainActivity.ol(...)`（`MainActivity.java:240-252`）读取 `preferHardwareDecode` / `doubleRateDeinterlace` extra。
   - 改这个开关会走 `p5.IIl(ep4, boolean)` → **销毁并重建 native 实例**（`nativePrepareRelease` + `nativeDestroy` + `nativeCreate`），属于「启动时一次性」范畴。
2. **解码器清单**：`lo1I`（`o/lo1I.java`）+ `ll0I`（`o/ll0I.java`）：
   - `ll0I` case 3：`new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()`；
   - case 4：过滤 + 拼成 `mime|name|1/0(hw)|1/0(secure)` 数组；
   - `lo1I.l0(String[])`：聚合成紧凑串 `avc=OMX.xxx(hw),c2.android.avc.decoder(sw) hevc=... vp9=... avs=... av1=... dv=...`，**每个 codec 最多保留 4 个**，按 `avc, hevc?, vp9?, avs, av1, dv` 的顺序输出。
3. **不再做别的**。Java 侧没有「先试 A 再试 B」的循环，也没有把失败写回清单。

### 2.2 native 回报什么

`NativeCallbackListener.onVideoSizeChanged(int i, int i2, int i3, int i4, int i5, int i6, boolean z, boolean z2, boolean z3, boolean z4, int i7, String decoderName)`（`NativePlayerBridge.java:34`）在 `n5.onVideoSizeChanged`（`n5.java:428`）落到 `so4`：

| 参数 | 落到 | 含义 |
| --- | --- | --- |
| `z` | `so4.II1` | `isHardwareDecode` |
| `z3` | `so4.III` | `doubleRateDeinterlace`（实际生效） |
| `z2` | `so4.IIl` | `isDeinterlacing` |
| `z4` | `so4.Il0` | `usesEglRenderer` |
| `i7` | `so4.IIo` | `deinterlaceTier`（`wd2.II1(i7)` 转字符串） |
| `str` | `so4.IlI` | `decoderName`（软解时是 `"AptvCore"`） |

逐帧回调 `onVideoFrameEvent(i, i2, ...)`（`n5.java:366`）：

- `i2 == 1` → `yg7.MEDIA_CODEC_HW`；`i2 == 2` → `yg7.EGL_SW`；其他 → `yg7.UNKNOWN`（`yg7.java` 枚举值 `unknown / mediacodec_hw / egl_sw`）。
- `i == 3` → 「首帧已上屏」信号：清空占位视频尺寸、把 `renderedVideoRevision` 提交为当前 revision（`n5.java:375-392`）。
- `i == 1/2` → 该 revision 的帧到达，见 §3。

**结论**：解码器选择 / 硬解失败回退（例如 MediaCodec configure 失败后回落软解）都在 native 内部，Java 只能**事后知道结果**（`decoderName` + `isHardwareDecode` + 每帧 backend）。Java 侧唯一的「策略」是把候选清单和偏好布尔传下去。这一点必须明确，不要照抄成「APTV 在 Java 侧做了解码回退」。

### 2.3 回退顺序（可证实的部分）

```
nativeCreate(preferHardwareDecode=true, 清单=hw 优先)
   ├─ 通道 A：MediaCodec → SurfaceView Surface（零拷贝，yg7=MEDIACODEC_HW，usesEglRenderer=false）
   ├─ 通道 B：需要裁剪/变焦且 SDK<33 → OES 桥（usesOesBridge=true）
   └─ 通道 C：MediaCodec 不可用 → 内置软解 AptvCore → EGL 上屏（yg7=EGL_SW, decoderName=AptvCore）
```

回退触发条件里，**只有「需要裁剪」这条是 Java 侧决定的**（§1.2）；A→C 的回落条件在 native 内部。

### 2.4 「怎么避免反复试同一个坏组合」

APTV **没有持久化黑名单**（全仓 grep `blacklist|blocklist|denylist` 无命中）。它用另外三种机制：

1. **不重建、只重绑**：`nativeBindSurface` 返回 `u64` 枚举（`o/u64.java`）：

   | 值 | 字符串 | 语义 |
   | --- | --- | --- |
   | `u64.oo` | `ignored_stale_or_closed` | 过期/已关闭，直接放弃这次绑定 |
   | `u64.I00` | `reused_same_window` | **同一个窗口复用**，解码器没动 |
   | `u64.I01` | `switched_reused_decoder` | 换了渲染目标但**复用解码器** |
   | `u64.I0I` | `attached` | 新挂上 |

   `IIl0.java:108-136` 就是这套：拿到 `REUSED_SAME_WINDOW` 时 `j6 = 旧 revision`，不触发重新解码；`ATTACHED_NEEDS_KEYFRAME` 才需要等关键帧。绑定结果写进 `jh7.bindOutcome`（`jh7.toString()`：`bindOutcome=`、`reusedDecoder=`），只在内存里。

2. **SurfaceView 与 View 只创建一次**：Compose `AndroidView` 的 factory（`ok2.java:11375-11385`）里 `new l13(context)` + `new k46(...)` + `addCallback(a6)`，update 回调只更新 `mc0.oo`（`n46` 视口规格）并 `requestLayout`，**从不重建 SurfaceView**。这与光屿「换 vo 就重挂/reload」形成直接对比。

3. **同一失败不重复触发**：`p5.I0I` 的 `I11` 缓存（最近一次实际 OES 状态）用来短路；`l5.I0l(...)` 在校验 revision/窗口/通道都没变时直接放弃种帧；`III()` 在 `IDLE/FAILED` 时不做切换。

作用域：**全部是进程内**，没有落盘。

---

## 3. 失败信号的来源

### 3.1 结论先说

APTV **没有「首帧 3s 超时」这类看门狗**。在播放器相关类里能搜到的时间常量只有：`fh7.II = 120L`（帧确认）、`w3` 探针 `loI.I1o(90L, ...)`、`iv0` 的 ASR 采帧 pacer。没有 3s/8s 级别的首帧预算。

它判断「画面到底出来了没有」用的是**帧阶段状态机**，而不是计时器。

### 3.2 状态机：`to4`（播放状态）

`o/to4.java`：`IDLE(0) / CONNECTING(1) / BUFFERING(2) / PLAYING(3) / ENDED(4) / FAILED(5) / PAUSED(6)`。

失败时 `onStateChanged(state, i2=domain, i3=code, message, revision)`（`n5.java:173`）会把 `domain/code` 写进 `so4.Ilo/so4.Io0`（`errorDomain/errorCode`），文案缺省为 `"播放失败 (domain=%d, code=%d)"`。**domain 是区分「传输失败」和「解码失败」的唯一入口**（native 定义，Java 只透传）。

### 3.3 帧阶段：`gh7` + `hh7` + `l7`

`o/gh7.java`：`DETACHED(0) / ATTACHED(1) / COMMITTED(2) / RENDERED(3) / CLEARED(4)`。

`o/l7.java:17` 的阶段推导（核心判定式）：

```java
static gh7 lo(boolean attached, long channelRevision,
              Long renderedRevision, Long committedRevision,
              long clearRevision, rh7 videoSize) {
    boolean hasSize = videoSize.I1 > 0 && videoSize.II > 0;
    if (hasSize && renderedRevision != null
        && renderedRevision == channelRevision && renderedRevision > clearRevision)
        return RENDERED;                       // 帧真的上屏了
    if (hasSize && committedRevision != null
        && committedRevision == channelRevision && committedRevision > clearRevision)
        return COMMITTED;                      // 解码出来了，但没确认上屏
    return (!attached || clearRevision <= 0
            || (renderedRevision != null && renderedRevision > clearRevision))
           ? ATTACHED : CLEARED;
}
```

**`COMMITTED 但长期不到 RENDERED` 就是「解码正常、输出通道坏了」的可观测形态**——这正是黑屏。APTV 不把它当错误处理（不弹窗、不换解码器），而是用它来决定「能不能安全种子暂停帧 / 能不能保留旧 Surface」（`p5.I0I()` 读的就是 `hh7.Io > hh7.l1`）。

`hh7` 字段（`hh7.toString()` 已暴露）：`renderedVideoRevision / committedVideoRevision / surfaceClearRevision / videoSize / stage / renderBackend / confirmationSource / committedAtElapsedMs / renderedAtElapsedMs`。

### 3.4 120ms 帧确认重挂（`fh7.l1` + `ch7`）

`fh7.l1(i, backend, rev, windowRev, size, z, ts)`（`fh7.java:358`）：

- `i == 1`（硬解直写）：帧到达即 `l7.l0(...)` 提交；若 `z`（native 标记「已在渲染回调里」）为真则走「挂起确认」分支，否则立即确认。
- `i == 2`（EGL 通道）：`l7.l1(..., confirmationSource = bh7.EGL_FRAME_TIMESTAMP, ...)`；若还没确认，走 `II(eh7, hx1)` 挂一个 `handler.postDelayed(..., 120ms)`。
- 超时回调 `ch7`：若挂起目标仍是同一个 `eh7`，就再挂 120ms 重新检查（`ch7.java:31-33`），直到真实确认到来或对象被换掉。

`bh7`（`o/bh7.java`）：`NONE / NATIVE_RENDER_CALLBACK / EGL_FRAME_TIMESTAMP / COMPAT_VSYNC`——即「这次上屏是靠 native 回调、EGL 时间戳，还是兼容性 vsync 兜底确认的」。

### 3.5 OES 通道的失败信号

- `onOesBridgeChanged(boolean)`：native 说「我现在在/不在 OES 桥」。`n5.onOesBridgeChanged` 会同步 `so4.Il1`，并在状态不一致时**再调一次 `p5.III()` 复核**（`n5.java:155-158`）。这是「通道翻转」的唯一权威来源。
- `nativeIsUsingOesBridge`：绑定后立刻查询，结果写进 `jh7.l0`（`IIl0.java:131`）。
- `nativeSeedPausedOesFallbackRgba`：切通道时把静态帧种进去，避免「切换瞬间一帧都没有」。

### 3.6 其它信号

- `onEglSurfaceSizeRendered(w,h,rev,windowRev)` → `p5.l11`，UI 侧用来确认「EGL 真的按这个尺寸渲染过」。
- `onWarning(String)` → `so4.Io`（`warningMessage`）。
- `onDiagnostics(...)` 29 个参数（`n5.java:31`）：帧计数、丢帧、缓冲原因、音频解码器名、时间戳等，全部只进状态/日志，**不参与任何自动降级**。
- 探针 `w3`（`o/w3.java`）：每 90ms 轮询 `nativeGetState` + `nativeGetProbeSample`，用于频道信息展示（分辨率/编码/SAR/声道），不用于输出决策。

---

## 4. 与光屿的差异清单

### 4.1 逐项对照

| 维度 | APTV | 光屿 | 黑屏风险方向 |
| --- | --- | --- | --- |
| 输出通道 | `p5.lll()` 按几何/系统版本自动决定，运行时热切（`nativeSetOesBridgeRequested`） | 用户选 vo；切换走 `reattachSurfaceWithVo` / `rebuildWithVo` / `applyVoSwitch`，先 `vo=null` 再 attach | 光屿切换路径要重建 VO，任何一步失败就是黑屏 |
| 解码器 | Java 只传 `MediaCodecList` 清单 + `preferHardwareDecode`；native 内部回退 | `hwdec` 值直接给 mpv，`hwdec-codecs=all`；失败靠事后黑名单 | 光屿把 mpv 的隐式行为当成了可控行为 |
| 默认组合 | 设备默认是「能直写就直写」（`mediacodec_embed`+`mediacodec`） | 同名默认（`defaultVo()/defaultHwdec()`），也有 arm32/arm64/车机分支 | 基本对齐，但光屿允许用户改坏 |
| 黑名单 | 无。靠「不重建 + 复用解码器」（`u64`）+ 进程内缓存 | 有，持久化，按 `vo\|hwdec` 组合；证据字段区分 `native`（崩溃）/`init`（初始化失败） | 光屿的黑名单能救第二次，但**可能第一次就把好组合拉黑** |
| 首帧判定 | 帧阶段状态机（`gh7`），无超时 | `PlaybackWatchdogLadder`：`VO_HEALTH 1.5s`、`NO_VIDEO_TRACK 2s`、`FIRST_FRAME 3s`、`WEAK_VO 4s`、`SURFACE_REUSE_4K 6s`、`TERMINAL 8s`，共 8s 预算 | 光屿的 3s 首帧超时会**误伤慢启动/网络抖动**，进而触发 `DEGRADE_HWDEC` 或 `triggerEmbedHwdecFailure` |
| 黑屏判定 | 无（不判黑，只防黑） | `GpuBlackWatchdog`：PixelCopy 采样 96×54，500ms/次，连续 6 次（3s）非黑 <5% 且 colorful <2% 且 meanLuma <12 才判黑；判黑后 `gpu-dumb-mode` 或重挂 VO | 光屿是**事后**发现，APTV 是**事前**避免 |
| 暂停态切通道 | 先把当前帧抓成 RGBA 种进新通道（`l5` → `nativeSeedPausedOesFallbackRgba`） | 没有等价物；`reattachSurfaceWithVo` 先 `vo=null`，暂停时切换必然丢画面 | 这是光屿「暂停时切 vo 黑屏」的直接原因 |
| 通道翻转回执 | `onOesBridgeChanged` + `nativeIsUsingOesBridge` 双向确认 | 只有 `vo-configured` 属性回读（`MPVView` 的 `createVoNow` / `voHealthDetail`） | 光屿只能确认「VO 配置成功」，不能确认「帧真的上屏」 |
| 帧级可观测 | `gh7` 五阶段 + `renderedVideoRevision` | `estimated-frame-number` + `GpuBlackWatchdog` 像素采样 | 光屿缺少「committed 但未 rendered」这一层，只能靠像素兜底 |

### 4.2 为什么 APTV 不黑屏，光屿会

1. **APTV 的通道切换不改解码器，光屿的改。** APTV 只翻转一个布尔（`nativeSetOesBridgeRequested`），MediaCodec 一直绑在同一块 Surface 上；光屿换 vo 要 `vo=null` → detach → attach → `vo=新值`，解码链被拆掉重建，中间任何时序问题（尺寸未知、WinID=0、arm32 preinit 断言）都是黑屏或崩溃。光屿代码里 `MPVView.reattachSurfaceWithVo` 的注释（第 501-560 行）已经踩过这些坑。
2. **APTV 切通道时手上有「最后一帧」。** 它随时能从当前 Surface 抓 RGBA 种进新通道（`l5`）；光屿 `vo=null` 之后旧画面直接丢。
3. **APTV 从不因为「画面没出来」去惩罚解码器。** 它没有黑名单，也没有首帧超时，因此网络慢、起播慢都不会被记成解码问题；光屿 3s 首帧超时 + `triggerEmbedHwdecFailure()` 会把 `mediacodec_embed|mediacodec` **原子落盘拉黑**（`PlayerSettingsStore.markEmbedComboUnusable()`），网络问题会永久污染解码黑名单。
4. **APTV 把「需要 GPU 才能做的显示变换」交给系统合成器（≥33 `SurfaceControl.setCrop`）或 OES（<33），而不是交给 vo。** 光屿把 `FILL`/数字变焦都压在 `vo=gpu/gpu-next` 上，等于把显示几何和硬件解码绑死在一条路径。

### 4.3 光屿比 APTV 强的地方（不要丢）

- **持久化黑名单 + 证据字段**（`KEY_HWDEC_CRASH_COMBO` / `KEY_HWDEC_CRASH_EVIDENCE`）能挡住真正的 native 崩溃组合；APTV 完全没有这层。
- **`GpuBlackWatchdog` 的像素判据**是 APTV 没有的：APTV 假设通道正确就一定有画面，没有检测「VO 配置成功但全黑」。
- **`RecoveryPolicy`** 区分 401/403/404/410 → `REFRESH` 而不是消耗换线预算，这一条 APTV 没有。
- **`PlaybackWatchdogLadder`** 把五个独立定时器收敛成一条阶梯，比 APTV 完全无预算更可控——问题只在阈值和「归因」上。

---

## 5. 可落地改造建议

目标：**保留用户手动 vo/hwdec，同时把「默认组合 + 自动降级」做可靠，并且不把传输失败算进解码黑名单。**

### 5.1 引入等价于 `p5.lll()` 的通道解析器（纯函数）

新增 `mpv/RenderPathResolver.kt`（纯逻辑、可用单测覆盖），签名对齐 APTV：

```kotlin
data class OutputGeometry(
    val scaleMode: String,      // "fit" / "fill" / "stretch"
    val zoomScale: Float,
    val aspectPreset: String,   // "original" / "fill_screen" / ...
)
data class DecoderFacts(
    val isDeinterlacing: Boolean,
    val decoderName: String,     // mpv: hwdec-current
    val usesEglRenderer: Boolean // vo=gpu-next + hwdec=mediacodec 视为已 EGL
)
fun resolveWantGpuLayer(geometry: OutputGeometry, facts: DecoderFacts,
                        sdkInt: Int, currentVo: String): Boolean
```

判定照抄 APTV 的三段式，但把 mpv 的语义映射进去：

1. `vo == mediacodec_embed`（直写 Surface）且 `geometry.scaleMode == "fill" || zoom > 1.001` → **必须**升到 `gpu`/`gpu-next`（此处不能像 APTV 那样用 OES，mpv 没有等价 API）。
2. `sdkInt >= 33` 且能在 `SurfaceView` 上做 `SurfaceControl.setCrop`（照 `mc0.Il()` 那套）→ 保持直写，只裁合成层。
3. `vo == gpu` 且 `zoom > 1.001` → 允许，但要在 pixel 兜底里记录「这是缩放态」。

调用点只有三个：视口参数变化、`videoSize` 变化、用户改 vo。**不要**在帧循环里每次算。

### 5.2 把「归因」做成一等公民，先分类再降级

在 `PlaybackWatchdogLadder.Progress` 里加两个字段：

```kotlin
val everDecodedFrame: Boolean = false, // 曾经出过帧（estimated-frame-number>0 或 video-params/w>0）
val transportSuspect: Boolean = false, // 见 5.3
```

并修改 `evaluate(Stage.FIRST_FRAME)`：`DEGRADE_HWDEC` 的前置条件从「embed + 无尺寸 + 有视频轨 + 音频活」改为

```
p.embedPath && !p.sizeKnown && p.hasVideoTrack && !p.everDecodedFrame && !p.transportSuspect
```

理由：APTV 从来不会在「没拿到 SPS/PPS」时判定解码器坏（它连这个判定都没有）。`!everDecodedFrame` 保证同一路流在本次会话里从未解出过一帧，`!transportSuspect` 见下。

### 5.3 用「传输层证据」把网络失败挡在解码黑名单外

新增 `player/FailureAttribution.kt`，输入只能是**可观测事实**，输出 `DECODE / TRANSPORT / UNKNOWN`：

| 事实 | 权重 |
| --- | --- |
| mpv `end-file` 的 `file_error` 且 `http-status` ∈ {401,403,404,410,5xx} | TRANSPORT（强） |
| `demuxer-cache-state` 长时间 `underrun=true` / `cache-buffering-state` < 100 且 `time-pos` 不前进 | TRANSPORT |
| `video-params/w` 曾 >0（解出过 SPS/PPS） | 不是 DECODE |
| `hwdec-current` 由 `mediacodec` 变 `no`（mpv 主动回落） | DECODE（强） |
| `vo-configured=false` 且 `idle-active=false` 且 `pause=false` | RENDER（通道问题，不是解码） |
| 以上都没有，3s 无帧无尺寸 | UNKNOWN（**默认不拉黑**，只重载一次） |

规则：**只有 `DECODE` 允许写黑名单**；`TRANSPORT` 走 `RecoveryPolicy` 的 `RELOAD / LIVE_EDGE / SWITCH`；`RENDER` 走 `GpuBlackWatchdog`/`rebuildWithVo`；`UNKNOWN` 只重载，不进黑名单。

对应改造：
- `MpvController.triggerEmbedHwdecFailure(reason)` 增加一个 `attribution: Attribution` 参数，`TRANSPORT/UNKNOWN` 直接 return（打日志即可）。
- `PlayerSettingsStore.markEmbedComboUnusable()` 增加第二参数 `evidence`，只有 `DECODE` 才写 `KEY_HWDEC_CRASH_EVIDENCE = "init"`；`TRANSPORT` 绝不调用。
- `PlaybackWatchdogLadder` 的 `Stage.TERMINAL` 也带上归因，`NOTIFY_USER` 的文案随之区分「网络问题」和「解码问题」。

### 5.4 补上「committed 但未 rendered」这一层（APTV 的 `gh7` 等价物）

新增极小的状态跟踪（不用改渲染链路）：

```kotlin
enum class FrameStage { DETACHED, ATTACHED, COMMITTED, RENDERED, CLEARED }
```

- `COMMITTED`： mpv 报 `video-params/w>0` 或 `estimated-frame-number` 增加；
- `RENDERED`： `GpuBlackWatchdog` 一次采样非黑（现有 `healthyStreak >= 1` 即算）；
- 判据：**`COMMITTED` 持续 > 4s 而 `RENDERED` 未达成 → 判为通道问题**，直接走 `vo` 重挂/`gpu-dumb-mode`，**不动 hwdec、不写黑名单**。

这一条能精确复现 APTV 的「黑屏归通道、不归解码」，同时保留光屿的像素判据（比 APTV 的假设更强）。

### 5.5 暂停态切 vo 先种静态帧

APTV 的 `l5` + `nativeSeedPausedOesFallbackRgba` 在 mpv 下的等价做法：

1. 切 vo 前，若 `pause == true`，先 `screenshot-raw`（或 `screenshot-to-file` 到 cache）拿一张图；
2. `reattachSurfaceWithVo(newVo)`；
3. 用 `overlay-add`/`video-overlay`（或临时 `--image-display-duration` 的 `loadfile` 图片）把该帧铺上去，直到新 VO 出帧。

不做这一步，「暂停时手动换 vo 必然黑一下」；这也是 `GpuBlackWatchdog` 里 `VERIFY_SETTLE_MS = 2000` 的校验在此之前几乎必失败的原因。

### 5.6 保留手动选项的正确姿势

- **选项不改**，但把「组合的合法性」做成校验而不是事后黑名单：
  - `mediacodec_embed` + `hwdec=no` → 直接判为非法组合（现有逻辑在 `PlayerSettingsStore.getVo()` 第 33 行已经处理，保持）；
  - `gpu`/`gpu-next` + `hwdec=mediacodec` 在 arm32 TV → 强制改 `mediacodec_embed`（现有 `requestedVo()` 已处理）；
  - 新增：`gpu-next` + `mediacodec` 在 `isDeinterlacing` 场景给出提示（APTV 的这一路径本身就是「已 EGL，不再叠 OES」）。
- **自动降级只允许改「这一次会话」的运行时值，不改用户持久化选择**：`sessionHwdecOverride` 已经是这个语义，继续保持；只有 `DECODE` 类证据才写持久化黑名单。
- **给用户一个「本次已自动降级」的可见提示**：`_renderPathReason` / `onVoAutoFallback` 已有，把它接到 `### 修复` 类文案即可（不要静默）。

### 5.7 验收口径（照 APTV 的可观测项对齐）

| 期望 | 观测点 |
| --- | --- |
| 换 vo 不重建解码器 | 日志里 `hwdec-current` 不变；`u64.REUSED_SAME_WINDOW` 类似物 = 不出现 `loadfile` |
| 切通道不黑 | 暂停态切 vo 后首帧 < 500ms，且 `GpuBlackWatchdog` 不触发 |
| 网络问题不污染黑名单 | 断网/超时后 `player_hwdec_crash_*` 三个键都不变 |
| 通道问题不归因解码 | `COMMITTED 但未 RENDERED` 场景下 `hwdec` 保持不变，只有 `vo` 变化 |

---

## 附：关键类速查

| 类/文件 | 作用 |
| --- | --- |
| `o/p5.java` | 播放器门面。`lll()` 通道判定、`III()` 切换执行、`IIl()` 重建、`I0I()` 是否有已渲染帧 |
| `o/n5.java` | `NativeCallbackListener` 实现，native → Kotlin 的唯一入口 |
| `o/IIl0.java` case 1 | Compose `AndroidView` update 回调：`nativeBindSurface` + `nativeIsUsingOesBridge` |
| `o/l13.java` / `o/mc0.java` | `SurfaceView` 子类 / 容器：布局、裁剪、`SurfaceControl.setCrop` |
| `o/k46.java` | Surface 绑定协调：`I1()` 绑定、`II()` 解绑、revision 递增 |
| `o/a6.java` | `SurfaceHolder.Callback` → `k46` |
| `o/r5.java` | `nativeNotifySurfaceSizeChanged` / `nativeUnbindSurface` |
| `o/fh7.java` / `o/l7.java` / `o/hh7.java` | 帧阶段状态机（`gh7`）与 120ms 确认重挂 |
| `o/l5.java` | 暂停态抓帧 → `nativeSeedPausedOesFallbackRgba` |
| `com/aptv/player/internal/OesSurfaceBridge.java` | `SurfaceTexture` 帧同步（`awaitAndLatchAtLeast`，最多补 8 帧） |
| `o/lo1I.java` / `o/ll0I.java` | `MediaCodecList` 枚举 → `mime\|name\|hw\|secure` → 解码器清单串 |
| `o/ep4.java` | `PlayerBackendConfig(doubleRateDeinterlace, preferHardwareDecode)` |
| `o/u64.java` | 绑定结果枚举（复用/新挂/过期） |
| `o/yg7.java` / `o/bh7.java` / `o/gh7.java` | 渲染后端 / 上屏确认来源 / 帧阶段 |

光屿侧对应：[MpvController.kt](file:///d:/github/guangyu/android/app/src/main/java/com/iptv/scanner/editor/pro/mpv/MpvController.kt)、[MPVView.kt](file:///d:/github/guangyu/android/app/src/main/java/com/iptv/scanner/editor/pro/mpv/MPVView.kt)、[GpuBlackWatchdog.kt](file:///d:/github/guangyu/android/app/src/main/java/com/iptv/scanner/editor/pro/mpv/GpuBlackWatchdog.kt)、[PlaybackWatchdogLadder.kt](file:///d:/github/guangyu/android/app/src/main/java/com/iptv/scanner/editor/pro/player/PlaybackWatchdogLadder.kt)、[RecoveryPolicy.kt](file:///d:/github/guangyu/android/app/src/main/java/com/iptv/scanner/editor/pro/player/RecoveryPolicy.kt)、[PlayerSettingsStore.kt](file:///d:/github/guangyu/android/app/src/main/java/com/iptv/scanner/editor/pro/data/store/PlayerSettingsStore.kt)。
