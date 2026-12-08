# 技术实现说明

## 目标与边界

把 **腾讯应用宝 PC 版（内置 Android 运行时）** 为「番茄免费小说」APK 创建的 Windows 宿主窗口
改造成文字条。工具只操作这个 **Windows 顶层窗口**：

- 不修改 APK、不注入安卓进程、不读/写 App 数据；
- 屏幕截图（Pillow `ImageGrab`）只用于本机像素分析：取纸色、找行带、检测白边，用完即弃；
- 翻页靠向宿主窗口投递 `WM_MOUSEWHEEL` —— 这是本方案的根本局限，见 [已知问题](../README.md#-已知问题)。

---

## 启动流程

```
main()
 ├─ 崩溃捕获：sys.excepthook + faulthandler -> 日志
 ├─ DPI awareness
 ├─ rotate_log()        # >512KB 转 .old
 ├─ kill_old_instances()# 提权后清理旧实例，释放全局热键
 ├─ 非管理员 -> elevate_and_exit()  # ShellExecuteW(runas) 提权重启
 ├─ ensure_icon()       # 缺 ico 时自绘一个
 ├─ App()
 │   ├─ 注册宿主窗口类 + 创建隐藏消息窗口
 │   ├─ 添加托盘图标（NOTIFYICONDATAW）
 │   ├─ RegisterHotKey（白名单 KNOWN_ACTIONS）
 │   ├─ 安装 WH_MOUSE_LL / WH_KEYBOARD_LL
 │   └─ SetTimer：1=重申, 2=白边, 3=拖动, 4=按键加速, 6=滚动, 7=等窗口
 └─ 找不到番茄窗口 -> 每 2 秒重试，出现即 enable()
```

---

## 模块地图

| 模块 | 主要函数 | 说明 |
| --- | --- | --- |
| 平台层 | `_declare()` | 集中声明所有 Win32 API 的 `argtypes/restype`，**必须调用** |
| 平台层 | `window_rect` / `find_window` / `capture` | 矩形读取、按标题找窗口、屏幕取图 |
| 识别 | `detect_geometry` / `Engine.detect` | 纸色采样、行带/行距检测、首行位置 |
| 窗口改造 | `_strip_frame` / `reassert` / `live_edge_check` | 去框、颜色键、裁剪、白边实况检测、定时重申 |
| 输入 | `_mouse_ll` / `_kbd_ll` / `_apply_drag_move` | 低层钩子、点击吞掉、拖动位移 |
| 输入 | `_start_key_move` / `_move_tick` | 方向键长按加速（16ms 定时器 + `GetAsyncKeyState` 轮询） |
| 输入 | `open_capture` / `_cap_kbd` / `_reregister_hotkeys` | 图形化快捷键设置与热键重注册 |
| 滚动 | `Engine.scroll` / `scroll_tick` | 把滚量拆成 ±120 小步，由定时器逐条投递 |
| 应用 | `App._wndproc` / `run` / `quit` | 消息循环、定时器/热键分发、托盘菜单、退出还原 |

---

## 关键 Win32 API

| API | 用途 |
| --- | --- |
| `SetWindowLongW(GWL_STYLE/GWL_EXSTYLE)` | 去标题栏、加 `WS_EX_LAYERED` / `WS_EX_TOOLWINDOW` |
| `SetLayeredWindowAttributes(LWA_COLORKEY)` | 把纸色背景抠成透明 |
| `SetWindowRgn` | 裁剪出 N 行正文区域 |
| `GetWindowRect` / `SetWindowPos` / `MoveWindow` | 读取位置、移动窗口（移动后读回校验） |
| `RegisterHotKey` / `UnregisterHotKey` | 全局热键（`MOD_NOREPEAT`） |
| `SetWindowsHookExW(WH_MOUSE_LL / WH_KEYBOARD_LL)` | 拖动、点击拦截、快捷键捕获 |
| `PostMessageW(WM_MOUSEWHEEL)` | 向宿主转发滚轮，实现翻页 |
| `Shell_NotifyIconW` | 托盘图标与气泡提示 |
| `SetWindowsHookExW` + `PostMessageW` | 钩子只记状态，实际动作回消息循环做 |
| `EnumProcesses` + `QueryFullProcessImageNameW` | 按镜像路径清理旧 exe 实例（不误伤其它 python） |
| `ShellExecuteW(runas)` | UIPI 场景下的自提权 |

### 为什么需要管理员权限

应用宝宿主是**高完整性（High IL）**进程，普通权限进程受 UIPI 限制，
`SetWindowLong` / `SetWindowPos` 会失败并返回 `ERROR_ACCESS_DENIED (5)`。
因此源码版自行请求一次 UAC，exe 版由 `--uac-admin` 清单声明。

---

## 窗口改造细节

1. **去框**：去掉标题栏/边框，加 `WS_EX_LAYERED` + `WS_EX_TOOLWINDOW`。
   后者让窗口既不出现在任务栏，也不进 Alt+Tab —— 托盘图标是唯一入口。
2. **透明**：以采样得到的纸色（默认 `#F6F6F6`）为 color key，
   `LWA_COLORKEY` 使该颜色像素全透明。纸色容差不能太大，
   否则会把 `#FFFFFF` 之类的颜色误判为纸色（曾造成白边问题）。
3. **裁剪**：按行距 `pitch`（实测约 28px）× 行数算出高度，`SetWindowRgn` 只留正文带。
4. **定时重申**：宿主（Qt）会自行改回 `exstyle`，所以每 300ms 重新声明一次样式。
5. **白边**：左右白边是**裁剪之后**宿主才画出来的，静态分析窗口截图看不到；
   改为每 0.8s 用 `ImageGrab` 抓屏幕实况逐列检测，累计裁掉最多 20px，
   拖动时暂停截图以免阻塞消息循环。
6. **启动位置**：`original.rect` 记录番茄「原本的家」，默认每次启动归位到这里；
   上次拖到的位置仅作为 `start_at_original=false` 时的备选，且出屏会自动拉回。

---

## 输入系统

- **全局热键**：`RegisterHotKey(..., MOD_NOREPEAT)`。因为不会自动重复，
  方向键「长按加速」改为自建 16ms 定时器 + `GetAsyncKeyState` 轮询
  （判定跟随用户自定义键位），点按先走一步，按住 0.22s 后按速度曲线加速，松手即停并落盘。
- **拖动**：右键托盘切换拖动模式。钩子只记录坐标与偏移并 `PostMessage(WM_DRAGMOVE)`，
  实际 `SetWindowPos` 放在消息循环里做，移动后读回矩形校验，必要时 `MoveWindow` 兜底。
  「吸附模式」下点一下粘住光标、再点一下放下。
- **点击吞掉**：锁定模式下命中文字条的 `WM_LBUTTONDOWN` 直接返回 1，
  防止点击穿透进番茄被当成翻页手势；退出摸鱼模式后不再吞，否则点不了书。
- **快捷键捕获**：设置小窗口弹出后安装独立 LL 键盘钩子，按下/抬起都自己记账修饰键，
  不依赖 `GetAsyncKeyState` 的调用时机（合成/排队按键时它读不到）；
  捕获到主键后 `PostMessage(WM_CAPDONE)` 回主循环写配置并重注册所有热键。

### 三条血泪教训

| 现象 | 原因 | 结论 |
| --- | --- | --- |
| 拖动完全不动，连抖都不抖 | 钩子里对 `WM_MOUSEMOVE` 返回 1 **会全局冻结系统光标**，每帧读到同一坐标 | 移动事件一律放行，只记录 |
| `DefWindowProcW` 抛 `OverflowError` | `_declare()` 未调用 → `argtypes` 未生效 → 64 位指针截断 | 所有 API 集中声明并调用 |
| 拖动抖动 / 事件丢失 | 白边检测的日志格式串占位符不足，每 800ms 抛异常 → 定时器不退出 → 全屏截图阻塞消息循环 | 加 `try/finally` 保证定时器递减与 `KillTimer` |

---

## 滚动机制（重点）

当前实现（`Engine.scroll` + `Engine.scroll_tick` + `SCROLL_TIMER`）：

```
scroll(notches, down)
   steps = notches * 2          # 每格拆 2 小步
   delta = -120 (下) / +120 (上)
   -> 定时器(6) 每 30ms 调 scroll_tick()，每步 PostMessageW(WM_MOUSEWHEEL)
```

**为什么拆小步**：来回截图实验证明单条 ±120 上下对称，一条大 delta（±1440）不对称，
上滚回不到下滚前位置。小步化改善明显，但不同 App 版本/缩放下仍可能偏移 —— 详见
[CONTRIBUTING.md](../CONTRIBUTING.md)。

**已否决的方案**：

- 模拟安卓滑动手势：颜色键透明区域鼠标事件穿透到桌面，手势落不到窗口。
- `PrintWindow` 截图做视觉反馈：对该 Qt 窗口只能抓到全黑图。
- 直接设置滚动位置：无法访问安卓阅读器内部状态。

---

## 打包注意事项

`PyInstaller --onefile --windowed --uac-admin`：

- `FROZEN` 为真时，`BASE_DIR = exe 所在目录`（配置/日志可写），
  `RES_DIR = sys._MEIPASS`（只读资源，如 ico）。
- `elevate_and_exit()` 在 exe 模式下用 `ShellExecuteW(runas, sys.executable, ...)`，
  不能再把脚本路径当参数传。
- `windowed` 模式下异常不会显示，必须装 `sys.excepthook` + `faulthandler` 写日志，
  否则表现为「静默消失」。
- `--add-data "fanqie_moyu.ico;."` 把图标带进包；分发时不要带上个人 `fanqie_moyu.json`。
