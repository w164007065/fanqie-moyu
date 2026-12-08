# 参与贡献

谢谢你有兴趣接手这个项目 🙌 本项目目前处于「维护者招募」状态，任何形式的帮助都很欢迎：
修 bug、提 Issue、补文档、适配新版本应用宝，或者直接 fork 继续维护。

---

## 🆘 当前最需要帮助：翻页稳定性

这是本项目唯一真正的硬伤，也是最适合作为第一个贡献的题目。

### 现象

- `Ctrl+E` 下一屏 → `Ctrl+Q` 上一屏，**不一定能回到刚才那段文字**；
- 上下滚动手感不对称，有时像「只能往下、回不到上面」。

### 已确认的事实（别重复踩）

1. 工具无法读写安卓阅读器的内部滚动位置，只能向宿主窗口投递 `WM_MOUSEWHEEL`。
2. **单条 ±120 的滚轮事件，上下能精确回滚**；一条大 `delta`（±1440）宿主处理不对称。
3. 因此 v4.1 把一屏拆成 24 个 ±120 小步、每 30ms 一条，改善但未根治。
4. 透明区域鼠标事件**穿透到桌面**，安卓滑动手势方案不可行。
5. `PrintWindow` 抓该 Qt 宿主窗口得到全黑图，视觉反馈只能用 `ImageGrab` 屏幕截图。

### 标准复现步骤

1. 在腾讯应用宝里打开「番茄免费小说」，进入阅读页，翻页模式设为**上下平移**，行数设为 5。
2. 启动本工具，等托盘图标出现。
3. 记住当前首行文字（截图保存）。
4. 按 `Ctrl+E` → 等 1 秒 → 按 `Ctrl+Q` → 等 1 秒 → 截图。
5. 对比两张截图首行是否一致，重复 5 次并记录偏移格数。
6. 对照组：用 `Ctrl+Alt+PgDn` / `Ctrl+Alt+PgUp` 各按 12 次往返，**应能精确回滚**。
7. 提交 Issue 时请附上：`fanqie_moyu.log` 里 `滚动 … -> N 小步` 的片段、
   两次截图、Windows 版本、应用宝版本、番茄 App 版本、缩放比例、阅读模式。

### 值得尝试的攻关方向

- **按内容闭环校准**：`Engine.detect()` 里已有纸色采样/行带检测，可以把当前首行做成像素指纹；
  滚动后与目标指纹比对，不匹配就继续小步微调，直到对上，而不是依赖滚轮计数。
- **换输入通道**：探索 UI Automation / MSAA / 无障碍接口，或应用宝自身能否提供
  「跳转百分比 / 上一章 / 下一章」的入口，彻底绕开滚轮不确定性。
- **自适应标定**：按 App 版本、DPI、行距自动测出「1 个 ±120 小步 ≈ 几像素」，据此决定步数。
- **节奏调优**：当前 30ms/步，可试 16ms、50ms，或每步后等 UI 稳定再发下一条。
- **去标题依赖**：目前用窗口标题 `番茄免费小说` 找窗口，可改为标题 + 进程路径 + 类名组合匹配。

---

## 🛠 开发环境

```bash
git clone https://github.com/<your-name>/fanqie-moyu.git
cd fanqie-moyu
pip install -r requirements-dev.txt
python -m py_compile fanqie_moyu.py      # CI 也会跑这一条
```

- Windows 10/11 + Python 3.9+，代码是单文件 `fanqie_moyu.py`（约 2000 行），
  全程 `ctypes` 调 Win32 API，无第三方框架。
- 源码运行会自动请求 UAC；想跳过提权调试可加 `--no-elevate`，
  但此时无法改动高完整性宿主窗口（错误码 5）。
- 日志在 `fanqie_moyu.log`，诊断信息足够详细，排查问题先看它。

### 代码导览

| 部分 | 关键位置 | 职责 |
| --- | --- | --- |
| `Config` | `DEFAULT_CFG` / `Config` | 配置读写、默认值、落盘 |
| `Engine` | `detect` / `reassert` / `region_box` | 窗口识别、去框、透明、裁剪、白边检测 |
| `Engine` | `scroll` / `scroll_tick` / `move_to` | 分段滚动、位置移动与边界夹取 |
| `App` | `_wndproc` / `run` | 消息循环、定时器分发、托盘菜单 |
| `App` | `_mouse_ll` / `_kbd_ll` | 低层鼠标/键盘钩子、拖动、点击吞掉 |
| `App` | `_start_key_move` / `_move_tick` | 方向键长按加速 |
| `App` | `open_capture` / `_cap_kbd` / `_apply_capture` | 图形化快捷键捕获与重注册 |
| 启动 | `main` / `kill_old_instances` / `elevate_and_exit` | 提权、清理旧实例、等待窗口、崩溃留痕 |

更细的原理和踩坑见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

### ⚠️ 修改前必读的三条经验

1. **不要在 LL 鼠标钩子里对 `WM_MOUSEMOVE` 返回 1**。那会全局冻结系统光标，
   拖动将完全不动（v3.7 的 bug）。移动事件一律 `CallNextHookEx` 放行。
2. **`_declare()` 必须被调用**，否则 `ctypes.argtypes` 不生效，64 位指针溢出，
   `DefWindowProcW` 抛 `OverflowError`。
3. **不要在钩子回调里跨进程 `SetWindowPos`**。钩子只记坐标 + `PostMessage`，
   实际移动放回消息循环里的定时器执行。

---

## 📝 提交 PR

- 一个 PR 只做一件事，标题说清「改了什么 + 为什么」。
- 涉及滚动行为的改动请附**来回截图对比数据**（像素差或首行文字对比），这是唯一可信的验证。
- 确保 `python -m py_compile fanqie_moyu.py` 通过。
- **不要提交** `fanqie_moyu.json`、`fanqie_moyu.log`、截图、exe 或任何含个人窗口坐标的文件。
- 使用 [PR 模板](.github/PULL_REQUEST_TEMPLATE.md)，在 Windows 上做至少一次实机验证并写明环境。

---

## 💬 交流

Bug 用 [Bug 反馈模板](.github/ISSUE_TEMPLATE/bug_report.md)，
想法用 [功能建议模板](.github/ISSUE_TEMPLATE/feature_request.md)。
问「为什么这样实现」之前可以先翻 [docs/FAQ.md](docs/FAQ.md) 和
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) —— 大部分坑都记在那里了。

请保持讨论友善、就事论事。这是个人学习项目，不是任何厂商的官方产品。
