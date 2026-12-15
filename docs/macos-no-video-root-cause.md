# macOS「有声音无画面」根因记录

## 结论

`MpvGLWidget`（QOpenGLWidget）在 macOS 上单独调用 `setFormat(QSurfaceFormat 3.2 Core)`
而窗口使用默认格式时，Qt 创建共享 `NSOpenGLContext` 会失败：

```
Could not create NSOpenGLContext with shared context, falling back to unshared context.
```

共享上下文失败后，`QOpenGLWidget` 的 GL 表面不会被 Qt/系统合成到窗口上：mpv 正常出帧、
`paintGL` 正常执行、FBO 里也有真实像素，但屏幕上一直是窗口的旧内容（表现为上下颠倒的
旧窗口画面）。声音走的是另一条链路，所以「有声音、无画面」。

**修复**：macOS 上窗口与控件统一使用 `QSurfaceFormat.setDefaultFormat()` 的格式，
控件不再单独 `setFormat`。`QSurfaceFormat` 必须在 `QApplication` 构造前设置。

- 默认行为：统一格式（4.1 Core / DoubleBuffer / samples=0 / swapInterval=0）
- 对照开关：`GUANGYU_GL_LEGACY_FMT=1` 回到旧的「控件单独 3.2 Core」行为
- 旧开关 `GUANGYU_GL_FMT` 已无作用（统一格式已是默认）

## 修复前后逐项对比

会话：修复前 06:00（默认行为）、修复后 06:02（`GUANGYU_GL_FMT=1`），同一台 iMac20,1 /
macOS 26.7.3。

| 项目 | 修复前 | 修复后 |
| --- | --- | --- |
| `shared context` 警告 | 每次启动 1 次 | **0 次** |
| `vo-configured` / `current-vo` | yes / libmpv | yes / libmpv |
| `video-params` | 1920x1080 | 1920x1080 |
| 抓帧 | 非黑 576/576，最大亮度 254 | 非黑 576/576，最大亮度 254 |
| paint 尺寸 | 渲染 2560x1442 = 控件 1280x721 × dpr 2.0 | 同左 |
| 中心/左上像素 | 有真实值，但屏幕不显示 | 有真实值，且屏幕显示 |
| 屏幕现象 | 倒着的旧窗口内容 | 正常画面 |
| `Back buffer dpr ... contents scale` | 启动时 2 条 | 启动时 2 条（无害，Qt 自校正） |

## 两个失败的实验（避免重走）

1. **红屏模式不消费 mpv 重绘标志 → paintGL 只跑一次**
   红屏分支在 `paintGL` 里直接 `return`，不调用 `mpv_render_context_render()` /
   `report_swap()`，mpv 的「需要重绘」标志一直不被消费，重绘链路自锁：`paintGL` 只在
   控件首次创建时执行一次（那一刻还 `visible=False`），屏幕上不可能变红。
   修复方式：红屏模式用 30fps `QTimer` 自驱 `self.update()`，不依赖 mpv 回调；
   `paint#N` 每 30 帧打一条并带 `visible`。

2. **`GUANGYU_GL_LAYER` 在 Tahoe 上是空操作**
   Qt 明确打印 `Layer-backing is always enabled. QT_MAC_WANTS_LAYER/_q_mac_wantsLayer
   has no effect.`，该开关不能作为「视图不是 layer-backed」的验证手段，已从验证项中划掉。

## 诊断开关（仅 macOS，默认关，下个版本可移除）

| 开关 | 作用 |
| --- | --- |
| `GUANGYU_RENDER_DIAG` | 渲染诊断总开关，默认开 |
| `GUANGYU_GL_LEGACY_FMT=1` | 回到旧的控件单独 3.2 Core 格式（对照用） |
| `GUANGYU_GL_RED_TEST=1` | 红屏切分实验（只 `glClear(红)`，30fps 自驱重绘） |
| `GUANGYU_GL_NO_NATIVE=1` | 不让控件成为独立原生表面（对照用） |
| `GUANGYU_GL_NO_PARTIAL=1` | `QOpenGLWidget.NoPartialUpdate`（对照用） |

双击启动拿不到环境变量，可改在配置目录写 `gl_switches.txt`：
`~/Library/Application Support/GuangYu/gl_switches.txt`，每行 `KEY=1`。

## 判读要点

- `[render-diag] vo 状态: vo-configured=yes current-vo=libmpv …` → 解码/VO 正常
- `[render-diag] 抓帧成功 … 帧有内容` → mpv 帧本身没问题，问题在 GL 上屏
- `[render-diag] paint#N … 中心像素=(r,g,b,a) gl_err=0` → FBO 里确实有画面
- `[Qt Warning] Could not create NSOpenGLContext with shared context` → 出现即说明
  格式不统一，会复现有声音无画面

## 退出崩溃（同批修复）

- `closeEvent` 清理完成后在 macOS 上直接 `os._exit(0)`，跳过 Qt 关窗与控件销毁阶段；
  在线更新重启走另一条路径（`_shutdown_before_restart`），不受影响。
- `global_logger` 是 `LogManager` 包装类，没有 `.handlers`，必须取内部 Logger，
  否则 flush 抛异常被吞、快速退出静默回退（曾导致「事件循环已退出」与
  「退出清理完成」两行同时出现）。
- 验收：连关 5 次，`crash.log` 里 `Fatal Python error` 不再增长。
