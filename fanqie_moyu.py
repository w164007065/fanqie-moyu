#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
番茄摸鱼条 (fanqie-moyu)  ——  v4.2
=====================================
把 Windows 端「腾讯应用宝」里运行的「番茄免费小说」APK 窗口，
改造成只剩几行正文的无边框透明悬浮条，只在系统托盘留一个图标。

原理: 纯 Win32 API (ctypes) 作用于应用宝的宿主窗口 ——
      去标题栏 + 颜色键抠底 + SetWindowRgn 裁剪 + 定时重申样式，
      配合番茄 App 内的「上下平移」阅读模式逐行滚动。
      不修改 APK、不注入安卓进程、不读取小说正文内容。

默认热键 (全部可在托盘菜单「自定义快捷键…」里改):
  ` (Esc 下面)             老板键: 隐藏 / 显示
  Ctrl+E / Ctrl+Q          后面 / 前面内容 (滚 N 格, N 可调)
  Ctrl+Alt+PageDown/Up     微滚: 下 / 上 1 格
  Ctrl+Alt+方向键          移动悬浮条 (点按走一步, 长按逐渐加速)
  Ctrl+Alt+Shift+↑/↓       行数 +1 / -1
  Ctrl+Alt+M               退出 / 进入摸鱼模式 (退出后可在番茄里选书)
  Ctrl+Alt+D               重新识别文字区域
  Ctrl+Alt+Q               还原原始窗口并退出

热键写法: "ctrl+alt+shift+e" / "`" / "ctrl+pagedown" 等;
          mods 支持 ctrl/alt/shift/win, 键名支持 a-z 0-9 f1-f12
          up/down/left/right pageup/pagedown home/end esc/space/tab
          和常见标点。

托盘菜单: 隐藏、开关、行数、滚动步长、拖动模式、自定义快捷键、
          启动位置、重新识别、还原、退出。

注意: 宿主进程为高完整性级别，需管理员权限；程序会自行请求 UAC。
      已知问题: 翻页在应用宝安卓宿主里不够稳定，详见 README「已知问题」。
"""
import os
import sys
import json
import time
import ctypes
from ctypes import wintypes
from collections import Counter

APP_NAME = '番茄摸鱼条'
FROZEN = bool(getattr(sys, 'frozen', False))
if FROZEN:
    # 打包成 exe: 配置/日志放 exe 同目录(可写), 内置资源在解包目录
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RES_DIR = getattr(sys, '_MEIPASS', BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = BASE_DIR
CFG_FILE = os.path.join(BASE_DIR, 'fanqie_moyu.json')
LOG_FILE = os.path.join(BASE_DIR, 'fanqie_moyu.log')
ICO_FILE = os.path.join(RES_DIR, 'fanqie_moyu.ico')
if not os.path.exists(ICO_FILE):
    ICO_FILE = os.path.join(BASE_DIR, 'fanqie_moyu.ico')

TARGET_TITLE = '番茄免费小说'

u32 = ctypes.WinDLL('user32', use_last_error=True)
k32 = ctypes.WinDLL('kernel32', use_last_error=True)
g32 = ctypes.WinDLL('gdi32', use_last_error=True)
shell32 = ctypes.WinDLL('shell32', use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class RECT(ctypes.Structure):
    _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                ('right', ctypes.c_long), ('bottom', ctypes.c_long)]


class POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('pt', POINT), ('mouseData', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD),
                ('dwExtraInfo', ctypes.c_size_t)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', wintypes.DWORD), ('scanCode', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD),
                ('dwExtraInfo', ctypes.c_size_t)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND), ('uID', wintypes.UINT),
        ('uFlags', wintypes.UINT), ('uCallbackMessage', wintypes.UINT),
        ('hIcon', wintypes.HICON), ('szTip', wintypes.WCHAR * 128),
        ('dwState', wintypes.DWORD), ('dwStateMask', wintypes.DWORD),
        ('szInfo', wintypes.WCHAR * 256), ('uVersion', wintypes.UINT),
        ('szInfoTitle', wintypes.WCHAR * 64), ('dwInfoFlags', wintypes.DWORD),
    ]


def _declare():
    LPVOID = ctypes.c_void_p
    u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.DefWindowProcW.restype = LRESULT
    u32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    u32.EnumWindows.restype = wintypes.BOOL
    u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.GetWindowTextW.restype = ctypes.c_int
    u32.IsWindow.argtypes = [wintypes.HWND]
    u32.IsWindow.restype = wintypes.BOOL
    u32.IsIconic.argtypes = [wintypes.HWND]
    u32.IsIconic.restype = wintypes.BOOL
    u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.ShowWindow.restype = wintypes.BOOL
    u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    u32.GetWindowRect.restype = wintypes.BOOL
    u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u32.SetWindowPos.restype = wintypes.BOOL
    u32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, wintypes.BOOL]
    u32.MoveWindow.restype = wintypes.BOOL
    u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.GetClassNameW.restype = ctypes.c_int
    u32.SetWindowRgn.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
    u32.SetWindowRgn.restype = ctypes.c_int
    u32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD,
                                               ctypes.c_ubyte, wintypes.DWORD]
    u32.SetLayeredWindowAttributes.restype = wintypes.BOOL
    u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.PostMessageW.restype = wintypes.BOOL
    u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    u32.RegisterHotKey.restype = wintypes.BOOL
    u32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.UnregisterHotKey.restype = wintypes.BOOL
    u32.SetTimer.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
    u32.SetTimer.restype = ctypes.c_size_t
    u32.KillTimer.argtypes = [wintypes.HWND, wintypes.UINT]
    u32.KillTimer.restype = wintypes.BOOL
    u32.CreatePopupMenu.restype = wintypes.HMENU
    u32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    u32.AppendMenuW.restype = wintypes.BOOL
    u32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
    u32.TrackPopupMenu.restype = ctypes.c_int
    u32.DestroyMenu.argtypes = [wintypes.HMENU]
    u32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    u32.SetForegroundWindow.argtypes = [wintypes.HWND]
    u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                               ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u32.LoadImageW.restype = wintypes.HANDLE
    u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                    wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                    wintypes.HINSTANCE, LPVOID]
    u32.CreateWindowExW.restype = wintypes.HWND
    u32.RegisterClassExW.argtypes = [ctypes.c_void_p]
    u32.RegisterClassExW.restype = wintypes.WORD
    u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    u32.GetMessageW.restype = ctypes.c_int
    u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u32.DispatchMessageW.restype = LRESULT
    u32.PostQuitMessage.argtypes = [ctypes.c_int]
    u32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    u32.SystemParametersInfoW.restype = wintypes.BOOL
    u32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.HINSTANCE, wintypes.DWORD]
    u32.SetWindowsHookExW.restype = wintypes.HANDLE
    u32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
    u32.UnhookWindowsHookEx.restype = wintypes.BOOL
    u32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    u32.CallNextHookEx.restype = LRESULT
    g32.CreateRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    g32.CreateRectRgn.restype = ctypes.c_void_p
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    shell32.IsUserAnAdmin.restype = wintypes.BOOL
    k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k32.GetModuleHandleW.restype = wintypes.HMODULE
    u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    u32.GetAsyncKeyState.restype = ctypes.c_short
    u32.GetSystemMetrics.argtypes = [ctypes.c_int]
    u32.GetSystemMetrics.restype = ctypes.c_int
    # 快捷键设置小窗口(自绘)
    u32.DestroyWindow.argtypes = [wintypes.HWND]
    u32.DestroyWindow.restype = wintypes.BOOL
    u32.GetDC.argtypes = [wintypes.HWND]
    u32.GetDC.restype = ctypes.c_void_p
    u32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u32.ReleaseDC.restype = ctypes.c_int
    u32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    u32.GetClientRect.restype = wintypes.BOOL
    u32.ValidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u32.ValidateRect.restype = wintypes.BOOL
    g32.CreateSolidBrush.argtypes = [wintypes.DWORD]
    g32.CreateSolidBrush.restype = ctypes.c_void_p
    u32.FillRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(RECT), ctypes.c_void_p]
    u32.FillRect.restype = ctypes.c_int
    g32.CreateFontW.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                wintypes.DWORD, wintypes.LPCWSTR]
    g32.CreateFontW.restype = ctypes.c_void_p
    g32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    g32.SelectObject.restype = ctypes.c_void_p
    g32.DeleteObject.argtypes = [ctypes.c_void_p]
    g32.DeleteObject.restype = wintypes.BOOL
    g32.SetBkMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    g32.SetBkMode.restype = ctypes.c_int
    g32.SetTextColor.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    g32.SetTextColor.restype = wintypes.DWORD
    u32.DrawTextW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int,
                              ctypes.POINTER(RECT), wintypes.UINT]
    u32.DrawTextW.restype = ctypes.c_int


_declare()  # 立即应用全部签名声明(必须, 否则64位指针参数会溢出)


# ---- 样式/消息常量 ----
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_BORDER = 0x00800000
WS_DLGFRAME = 0x00400000
REMOVE_STYLE = (WS_CAPTION | WS_THICKFRAME | WS_SYSMENU |
                WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_BORDER | WS_DLGFRAME)
WS_EX_WINDOWEDGE = 0x00000100
WS_EX_APPWINDOW = 0x00040000
WS_EX_LAYERED = 0x00080000
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
LWA_COLORKEY = 0x00000001

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_ASYNCWINDOWPOS = 0x4000  # 异步移动, 防止钩子回调被目标窗口阻塞后被系统移除钩子
SWP_NOSENDCHANGING = 0x0400  # 不发给窗口 WM_WINDOWPOSCHANGING, 绕过宿主对位置的拦截
HWND_TOPMOST = -1

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SW_RESTORE = 9

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_DESTROY, WM_CLOSE, WM_COMMAND, WM_TIMER, WM_HOTKEY = 2, 0x10, 0x111, 0x113, 0x312
WM_APP = 0x8000
WM_TRAY = WM_APP + 1
WM_DRAGMOVE = WM_APP + 2   # 钩子→主循环: 应用拖动位置
WM_CAPDONE = WM_APP + 3    # 按键钩子→主循环: 快捷键已捕获

WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202
WM_MOUSEWHEEL = 0x020A
MK_LBUTTON = 0x0001

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO = 0x1
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x10, 0x40
TPM_RETURNCMD, TPM_RIGHTBUTTON = 0x0100, 0x0002
MF_STRING, MF_SEPARATOR, MF_CHECKED = 0x0, 0x800, 0x8
MF_POPUP = 0x00000010
SPI_GETWORKAREA = 0x0030

# ---- 键名 -> VK 码 ----
VK_NAMES = {
    'space': 0x20, 'tab': 0x09, 'esc': 0x1B, 'enter': 0x0D, 'backspace': 0x08,
    'up': 0x26, 'down': 0x28, 'left': 0x25, 'right': 0x27,
    'pageup': 0x21, 'pagedown': 0x22, 'home': 0x24, 'end': 0x23,
    'insert': 0x2D, 'delete': 0x2E,
    '`': 0xC0, '·': 0xC0, 'oem3': 0xC0, 'minus': 0xBD, '-': 0xBD, 'equal': 0xBB,
    '=': 0xBB, ',': 0xBC, '.': 0xBE, '/': 0xBF, ';': 0xBA, "'": 0xDE,
    '[': 0xDB, ']': 0xDD, '\\': 0xDC,
}
for _i in range(1, 13):
    VK_NAMES['f%d' % _i] = 0x70 + _i - 1
for _c in 'abcdefghijklmnopqrstuvwxyz0123456789':
    VK_NAMES[_c] = ord(_c.upper())


VK_TO_NAME = {
    0x20: 'space', 0x09: 'tab', 0x0D: 'enter', 0x08: 'backspace',
    0x26: 'up', 0x28: 'down', 0x25: 'left', 0x27: 'right',
    0x21: 'pageup', 0x22: 'pagedown', 0x24: 'home', 0x23: 'end',
    0x2D: 'insert', 0x2E: 'delete',
    0xC0: '`', 0xBD: '-', 0xBB: '=', 0xBC: ',', 0xBE: '.', 0xBF: '/',
    0xBA: ';', 0xDE: "'", 0xDB: '[', 0xDD: ']', 0xDC: '\\',
}
for _i in range(1, 13):
    VK_TO_NAME[0x6F + _i] = 'f%d' % _i
for _c in 'abcdefghijklmnopqrstuvwxyz0123456789':
    VK_TO_NAME[ord(_c.upper())] = _c

_PRETTY = {'up': '↑', 'down': '↓', 'left': '←', 'right': '→', 'pageup': 'PgUp',
           'pagedown': 'PgDn', 'space': '空格', 'esc': 'Esc', 'enter': 'Enter',
           'tab': 'Tab', 'backspace': '退格', 'delete': 'Delete', 'insert': 'Insert',
           'home': 'Home', 'end': 'End', '`': '·', 'ctrl': 'Ctrl', 'alt': 'Alt',
           'shift': 'Shift', 'win': 'Win'}


def pretty_hotkey(spec):
    if not spec:
        return '(未设置)'
    out = []
    for p in spec.replace(' ', '').split('+'):
        k = p.strip().lower()
        if not k:
            continue
        out.append(_PRETTY.get(k) or k.upper())
    return '+'.join(out)


def spec_from_key(vk, mods):
    """vk + 修饰位 -> 'ctrl+alt+x' 形式的字符串(用于写回配置)"""
    name = VK_TO_NAME.get(vk)
    if not name:
        return None
    parts = []
    if mods & MOD_CONTROL:
        parts.append('ctrl')
    if mods & MOD_ALT:
        parts.append('alt')
    if mods & MOD_SHIFT:
        parts.append('shift')
    if mods & MOD_WIN:
        parts.append('win')
    parts.append(name)
    return '+'.join(parts)


def parse_hotkey(s):
    """'ctrl+alt+shift+e' -> (mods, vk)"""
    parts = [p.strip().lower() for p in s.replace(' ', '').split('+') if p.strip()]
    mods = 0
    key = None
    for p in parts:
        if p in ('ctrl', 'control'):
            mods |= MOD_CONTROL
        elif p == 'alt':
            mods |= MOD_ALT
        elif p == 'shift':
            mods |= MOD_SHIFT
        elif p == 'win':
            mods |= MOD_WIN
        else:
            key = p
    if key is None:
        raise ValueError('缺少主键: %r' % s)
    if key not in VK_NAMES:
        raise ValueError('未知键名 %r' % key)
    return mods, VK_NAMES[key]


def log(msg):
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write('%s %s\n' % (time.strftime('%m-%d %H:%M:%S'), msg))
    except Exception:
        pass


# ---------------- Win32 帮助 ----------------

def is_admin():
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate_and_exit():
    params = ' '.join('"%s"' % a for a in sys.argv[1:] if a != '--no-elevate')
    if FROZEN:
        # exe 模式: sys.executable 就是自己, 不能再把脚本路径当参数传
        ret = shell32.ShellExecuteW(None, 'runas', sys.executable, params,
                                    BASE_DIR, 1)
    else:
        ret = shell32.ShellExecuteW(None, 'runas', sys.executable,
                                    '"%s" %s' % (os.path.abspath(__file__), params),
                                    None, 1)
    if ret <= 32:
        print('提权被取消, 无法操作番茄窗口。')
        try:
            input('按回车退出...')
        except Exception:
            pass
    sys.exit(0)


def dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            u32.SetProcessDPIAware()
        except Exception:
            pass


def get_long(hwnd, index):
    fn = u32.GetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else u32.GetWindowLongW
    fn.restype = ctypes.c_void_p
    fn.argtypes = [wintypes.HWND, ctypes.c_int]
    v = fn(hwnd, index)
    return 0 if v is None else int(v) & 0xFFFFFFFF


def set_long(hwnd, index, value):
    fn = u32.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else u32.SetWindowLongW
    fn.restype = ctypes.c_void_p
    fn.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    fn(hwnd, index, ctypes.c_long(value))


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def window_rect(hwnd):
    r = RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def find_window():
    found = []

    def cb(h, l):
        b = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(h, b, 256)
        if TARGET_TITLE in b.value:
            found.append(h)
        return True

    u32.EnumWindows(WNDENUMPROC(cb), 0)
    return found[0] if found else None


def capture(hwnd):
    from PIL import ImageGrab
    l, t, r, b = window_rect(hwnd)
    if r - l < 50 or b - t < 50:
        return None
    return ImageGrab.grab(bbox=(l, t, r, b), all_screens=True).convert('RGB')


def detect_geometry(img):
    """返回 (纸色, 正文首行y, 行距, 左侧白边px, 右侧白边px)"""
    w, h = img.size
    px = img.load()
    cnt = Counter(img.crop((0, int(h * 0.15), w, int(h * 0.9))).getdata())
    paper = cnt.most_common(1)[0][0]

    def diff(c):
        return abs(c[0] - paper[0]) + abs(c[1] - paper[1]) + abs(c[2] - paper[2])

    rows = [sum(1 for x in range(w) if diff(px[x, y]) > 30) for y in range(h)]
    bands, start = [], None
    for y, n in enumerate(rows):
        if n > 2 and start is None:
            start = y
        elif n <= 2 and start is not None:
            bands.append((start, y - 1))
            start = None
    if start is not None:
        bands.append((start, h - 1))

    body = [b for b in bands
            if b[1] - b[0] + 1 <= 26 and b[0] > h * 0.10 and b[0] < h * 0.88]
    if len(body) < 2:
        body = [b for b in bands if b[1] - b[0] + 1 <= 26]
    if len(body) < 2:
        return paper, int(h * 0.17), 28, 0, 0

    tops = [b[0] for b in body]
    gaps = sorted(tops[i + 1] - tops[i] for i in range(len(tops) - 1))
    pitch = gaps[len(gaps) // 2] if gaps else 28
    if not (16 <= pitch <= 80):
        pitch = 28

    # 横向白边检测: 统计每列"纸色像素占比"(紧容差, 白色#FFF与纸色#F6F6F6
    # 只差27, 必须用小容差才能识别出来), 左右两端占比过低的列 = 白条, 裁掉
    y_from, y_to = int(h * 0.12), max(int(h * 0.12) + 1, int(h * 0.95))
    ylen = y_to - y_from
    need = ylen * 0.5
    col_ok = []
    for x in range(w):
        n = 0
        for y in range(y_from, y_to):
            if diff(px[x, y]) <= 10:
                n += 1
        col_ok.append(n >= need)
    x0 = 0
    while x0 < w and not col_ok[x0]:
        x0 += 1
    x1 = w - 1
    while x1 > x0 and not col_ok[x1]:
        x1 -= 1
    if x1 - x0 < 40:  # 检测异常, 不裁横向
        x0, x1 = 0, w - 1
    return paper, tops[0], pitch, x0, w - 1 - x1


# ---------------- 配置 ----------------

DEFAULT_CFG = {
    'pos': None,
    'lines': 5,
    'scroll_notches': 3,     # Ctrl+E/Q 每次滚几格滚轮
    'move_step': 20,
    'paper': None,
    'text_top': None,
    'pitch': None,
    'edge_l': 0,             # 左右白边检测: 左侧裁掉像素数
    'edge_r': 0,
    'original': None,
    'start_at_original': True,   # 启动时回到"原始番茄窗口"位置(而不是上次拖动的位置)
    'hotkeys': {
        'boss': '`',                       # 老板键: 隐藏/显示
        'next': 'ctrl+e',                  # 后面内容
        'prev': 'ctrl+q',                  # 前面内容
        'micro_next': 'ctrl+alt+pagedown', # 微调: 下滚 1 格
        'micro_prev': 'ctrl+alt+pageup',
        'move_up': 'ctrl+alt+up',
        'move_down': 'ctrl+alt+down',
        'move_left': 'ctrl+alt+left',
        'move_right': 'ctrl+alt+right',
        'lines_up': 'ctrl+alt+shift+up',
        'lines_down': 'ctrl+alt+shift+down',
        'detect': 'ctrl+alt+d',
        'toggle_moyu': 'ctrl+alt+m',       # 退出/进入摸鱼模式(退出后番茄还原成完整窗口, 方便选书)
        'exit': 'ctrl+alt+q',
    },
}


class Config:
    def __init__(self):
        self.data = json.loads(json.dumps(DEFAULT_CFG))  # 深拷贝
        try:
            with open(CFG_FILE, 'r', encoding='utf-8') as f:
                saved = json.load(f)
            for k, v in saved.items():
                if k == 'hotkeys':
                    self.data['hotkeys'].update(v)
                else:
                    self.data[k] = v
        except Exception:
            pass

    def save(self):
        try:
            with open(CFG_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
        except Exception:
            pass


# ---------------- 引擎 ----------------

class Engine:
    REASSERT_MS = 300

    def __init__(self, cfg):
        self.cfg = cfg
        self.hwnd = None
        self.enabled = False
        self.hidden = False
        self.dragging = False
        self._drag_off = (0, 0)
        self._drag_target = None
        self._drag_evt = None      # 钩子带回的指针坐标 (x, y, 时间)
        self._drag_press_t = 0
        self._drag_press_pos = (0, 0)
        self._drag_moves = 0
        self._drag_injected = 0
        self._mv_fail = 0
        self.on_notify = lambda msg: None
    def notify(self, msg):
        log('[提示] ' + msg)
        try:
            self.on_notify(msg)
        except Exception:
            pass

    # ---- 窗口 ----
    def target(self):
        if self.hwnd and u32.IsWindow(self.hwnd):
            b = ctypes.create_unicode_buffer(256)
            u32.GetWindowTextW(self.hwnd, b, 256)
            if TARGET_TITLE in b.value:
                return self.hwnd
        self.hwnd = find_window()
        return self.hwnd

    # ---- 识别 ----
    def detect(self, quiet=False):
        hwnd = self.target()
        if not hwnd:
            self.notify('未找到番茄窗口')
            return False
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.5)

        # 识别前先暂时撤掉颜色键和裁剪区域, 否则截到的是透明/被裁的画面
        was_on = self.enabled
        if was_on:
            u32.SetWindowRgn(hwnd, None, True)
            ex = get_long(hwnd, GWL_EXSTYLE)
            set_long(hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
            u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED)
            time.sleep(0.35)

        u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        time.sleep(0.2)
        img = capture(hwnd)

        if was_on:
            ex = get_long(hwnd, GWL_EXSTYLE)
            set_long(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)

        if img is None:
            self.notify('截图失败, 无法识别')
            return False
        paper, top, pitch, edge_l, edge_r = detect_geometry(img)
        self.cfg.data['paper'] = list(paper)
        self.cfg.data['text_top'] = top
        self.cfg.data['pitch'] = pitch
        self.cfg.data['edge_l'] = edge_l
        self.cfg.data['edge_r'] = edge_r
        self.cfg.save()
        log('识别: 纸色 #%02X%02X%02X 首行y=%d 行距=%d 白边L=%d R=%d 窗口=%s'
            % (paper[0], paper[1], paper[2], top, pitch, edge_l, edge_r,
               window_rect(hwnd)))
        if was_on:
            self.reassert(force=True)
        if not quiet:
            self.notify('已重新识别: 首行 y=%d, 行距 %dpx' % (top, pitch))
        return True

    # ---- 裁剪区域 ----
    def region_box(self):
        d = self.cfg.data
        top = d['text_top'] or 0
        pitch = d['pitch'] or 28
        edge_l = d.get('edge_l') or 0
        edge_r = d.get('edge_r') or 0
        l, t, r, b = window_rect(self.hwnd)
        w = r - l
        y0 = max(0, top - 2)
        y1 = min(b - t, y0 + d['lines'] * pitch + 6)
        x0 = max(0, min(edge_l, w - 40))
        x1 = max(x0 + 40, w - max(0, edge_r))
        return (x0, y0, x1, y1)

    def region_screen_rect(self):
        """悬浮条在屏幕上的实际矩形"""
        hwnd = self.target()
        if not hwnd:
            return None
        l, t, r, b = window_rect(hwnd)
        x0, y0, x1, y1 = self.region_box()
        return (l + x0, t + y0, l + x1, t + y1)

    # ---- 开关 ----
    def _strip_frame(self, hwnd):
        st = get_long(hwnd, GWL_STYLE)
        ex = get_long(hwnd, GWL_EXSTYLE)
        new_st = st & ~REMOVE_STYLE
        new_ex = (ex | WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW) \
            & ~WS_EX_WINDOWEDGE & ~WS_EX_APPWINDOW
        if new_st != st:
            set_long(hwnd, GWL_STYLE, new_st)
        if new_ex != ex:
            set_long(hwnd, GWL_EXSTYLE, new_ex)
        u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED)

    def enable(self):
        hwnd = self.target()
        if not hwnd:
            self.notify('没找到番茄窗口, 请先打开番茄免费小说')
            return False
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.4)
        elif not u32.IsWindowVisible(hwnd):
            # 上次在老板键隐藏状态下被强杀/关机: 窗口还藏着, 这里显示回来
            u32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            log('窗口原本是隐藏状态, 已恢复显示')
            time.sleep(0.2)
        # 每次开启都重新记录"原始状态": 番茄窗口此刻所在的位置就是"原位",
        # 这样下次启动回到的位置永远和番茄窗口实际所在一致, 不会漂移。
        # (必须先还原最小化再记, 否则 rect 是 -32000)
        l, t, r, b = window_rect(hwnd)
        if l < -3000:  # 仍异常则不记位置, 只记样式
            l, t, r, b = 100, 100, 398, 528
        self.cfg.data['original'] = {
            'hwnd': hwnd,
            'style': get_long(hwnd, GWL_STYLE),
            'exstyle': get_long(hwnd, GWL_EXSTYLE),
            'rect': [l, t, r, b],
        }
        self.cfg.save()
        if not self.cfg.data.get('pos'):
            wa = RECT()
            u32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(wa), 0)
            l, t, r, b = window_rect(hwnd)
            self.cfg.data['pos'] = [wa.right - (r - l) - 24, wa.top + 40]
            self.cfg.save()

        self.enabled = True
        self.hidden = False
        self._strip_frame(hwnd)      # 1) 先去框
        time.sleep(0.45)
        self.snap_start_pos(hwnd)    # 2) 归位: 以番茄窗口实际位置为准
        self.detect(quiet=True)      # 3) 每次启动都重新量文字位置(失败则沿用上次)
        self.reassert(force=True)    # 4) 上颜色键 + 裁剪
        px, py = self.cfg.data.get('pos') or (0, 0)
        self.notify('摸鱼模式开启: %d 行 @(%d,%d), 老板键 ` 一键隐藏'
                    % (self.cfg.data['lines'], px, py))
        return True

    def snap_start_pos(self, hwnd):
        """启动归位: 悬浮条就是番茄窗口本身, 所以"该出现在哪"以窗口当前实际位置为准。
        只有保存位置和实际位置基本重合时才沿用保存值(此时两者本来一样);
        相差过大或保存位置已在屏幕外(例如上次被别人/测试挪过)时, 直接把位置
        改成窗口当前所在处, 避免条子出现在找不到的地方。"""
        d = self.cfg.data
        l, t, r, b = window_rect(hwnd)
        if l < -3000:      # 最小化等异常矩形, 不动
            return
        pos = d.get('pos')
        vx = u32.GetSystemMetrics(76)
        vy = u32.GetSystemMetrics(77)
        vw = u32.GetSystemMetrics(78)
        vh = u32.GetSystemMetrics(79)
        if not pos:
            d['pos'] = [l, t]
            self.cfg.save()
            return
        px, py = pos
        visible = (vw <= 0 or vh <= 0 or
                   (px + 60 > vx and px < vx + vw - 60 and
                    py + 40 > vy and py < vy + vh - 40))
        # 启动位置: 默认回"原始番茄窗口"所在位置(最熟悉、一定找得到);
        # 关掉这个开关后沿用上次位置, 但位置必须仍在屏幕内。
        home = None
        if d.get('start_at_original', True):
            orig = d.get('original') or {}
            r = orig.get('rect')
            if r and r[0] > -3000:
                home = (r[0], r[1])
        if home:
            if abs(px - home[0]) > 2 or abs(py - home[1]) > 2:
                log('启动归位: 上次位置(%d,%d) -> 番茄原位(%d,%d)' % (px, py, home[0], home[1]))
            d['pos'] = [home[0], home[1]]
            self.cfg.save()
            return
        if not visible:
            log('启动归位: 保存位置(%d,%d) 不在屏幕内 -> 跟随窗口(%d,%d)'
                % (px, py, l, t))
            d['pos'] = [l, t]
            self.cfg.save()

    def disable(self, restore=False):
        hwnd = self.target()
        self.enabled = False
        if not hwnd:
            return
        u32.SetWindowRgn(hwnd, None, True)
        orig = self.cfg.data.get('original')
        if orig:
            set_long(hwnd, GWL_STYLE, orig['style'])
            set_long(hwnd, GWL_EXSTYLE, orig['exstyle'])
            l, t, r, b = orig['rect']
            if l > -3000:  # 最小化时记下的 -32000 不能用
                u32.SetWindowPos(hwnd, 0, l, t, r - l, b - t,
                                 SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
        if restore:
            self.cfg.data['original'] = None
            self.cfg.data['pos'] = None
            self.cfg.save()
        self.hidden = False
        log('关闭 (restore=%s)' % restore)

    def set_hidden(self, hidden):
        hwnd = self.target()
        if not hwnd:
            return
        self.hidden = hidden
        if hidden:
            u32.ShowWindow(hwnd, SW_HIDE)
            self.notify('已隐藏, 按 ` 唤回')
        else:
            u32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            self.reassert(force=True)
        log('隐藏=%s' % hidden)

    # ---- 白边实况检测(白条是裁剪+透明生效后宿主才画的, 识别时抓不到) ----
    def live_edge_check(self):
        """从屏幕实况抓悬浮条区域, 检测左右白色竖条, 有则加大裁剪"""
        hwnd = self.target()
        if not hwnd or self.hidden or not self.enabled:
            return False
        try:
            rect = self.region_screen_rect()
            if not rect or rect[2] - rect[0] < 60 or rect[3] - rect[1] < 20:
                return False
            from PIL import ImageGrab
            img = ImageGrab.grab(bbox=rect, all_screens=True).convert('RGB')
        except Exception as e:
            log('白边实况截图失败: %r' % e)
            return False
        w, h = img.size
        px = img.load()

        def white_col(x):
            vals = [px[x, y][0] for y in range(0, h, 2)]
            return (max(vals) - min(vals) <= 10) and sum(vals) / len(vals) >= 232

        lim = min(16, w // 4)
        dl = 0
        while dl < lim and white_col(dl):
            dl += 1
        dr = 0
        while dr < lim and white_col(w - 1 - dr):
            dr += 1
        # 两侧同时顶满 = 大概率背景本身是白的(误判), 放弃
        if (dl >= lim and dr >= lim) or (dl == 0 and dr == 0):
            return False
        d = self.cfg.data
        # 累计上限 30px/侧, 防止白条不断内主把悬浮条吃光
        d['edge_l'] = min(20, (d.get('edge_l') or 0) + dl)
        d['edge_r'] = min(20, (d.get('edge_r') or 0) + dr)
        self.cfg.save()
        log('白边实况检测: +%d/+%d → L=%d R=%d'
            % (dl, dr, d['edge_l'], d['edge_r']))
        self.reassert(force=True)
        return True

    # ---- 持续锁定 ----
    def reassert(self, force=False):
        if not self.enabled or self.hidden or self.dragging:
            return
        hwnd = self.target()
        if not hwnd or not u32.IsWindow(hwnd):
            return
        d = self.cfg.data
        st = get_long(hwnd, GWL_STYLE)
        ex = get_long(hwnd, GWL_EXSTYLE)
        new_st = st & ~REMOVE_STYLE
        new_ex = (ex | WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW) \
            & ~WS_EX_WINDOWEDGE & ~WS_EX_APPWINDOW
        if new_st != st:
            set_long(hwnd, GWL_STYLE, new_st)
        if new_ex != ex:
            set_long(hwnd, GWL_EXSTYLE, new_ex)

        paper = d['paper']
        if paper:
            keyref = (paper[2] << 16) | (paper[1] << 8) | paper[0]
            u32.SetLayeredWindowAttributes(hwnd, keyref, 0, LWA_COLORKEY)

        x1, y1, x2, y2 = self.region_box()
        hrgn = g32.CreateRectRgn(x1, y1, x2, y2)
        u32.SetWindowRgn(hwnd, hrgn, True)

        if d.get('pos'):
            px, py = d['pos']
            l, t, r, b = window_rect(hwnd)
            if abs(l - px) > 1 or abs(t - py) > 1:
                u32.SetWindowPos(hwnd, HWND_TOPMOST, px, py, 0, 0,
                                 SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOSENDCHANGING)
        if force:
            u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    # ---- 滚动 / 移动 / 调整 ----
    def scroll(self, notches, down=True):
        """把滚量拆成一串 ±120 的小步, 由 App 的定时器逐条发送(SCROLL_TIMER)。
        实测(来回截图对比): 单条 ±120 的滚轮来回能精确回到原内容;
        一条大 delta(如 -1440)宿主处理不对称, 上滚回不到下滚前的位置 --
        这就是"只能向下, 回不到上面的内容"的根源。每格仍发 2 小步,
        总滚量与旧版一致。"""
        steps = max(1, int(abs(notches))) * 2
        self._sc_steps = steps
        self._sc_delta = -120 if down else 120
        log('滚动 %s %d 格 -> %d 小步' % ('下' if down else '上', abs(notches), steps))

    def scroll_tick(self):
        """发送一小步滚动; 返回剩余步数(0=完成)"""
        n = getattr(self, '_sc_steps', 0)
        if n <= 0:
            return 0
        hwnd = self.target()
        if hwnd:
            rect = self.region_screen_rect() or window_rect(hwnd)
            cx = (rect[0] + rect[2]) // 2
            cy = (rect[1] + rect[3]) // 2
            wp = (self._sc_delta & 0xFFFF) << 16
            lp = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
            u32.PostMessageW(hwnd, WM_MOUSEWHEEL, wp, lp)
        self._sc_steps = n - 1
        return self._sc_steps

    def move(self, dx, dy):
        self.move_by(dx, dy, save=True)

    def move_by(self, dx, dy, save=True):
        """按像素位移移动悬浮条; save=False 用于长按加速时的每帧位移(不写盘)"""
        hwnd = self.target()
        if not hwnd or self.hidden:
            return
        l, t, r, b = window_rect(hwnd)
        nx, ny = l + dx, t + dy
        # 夹在屏幕内, 防止长按加速把悬浮条甩出屏幕找不回来(至少留 60x40 可见)
        vx = u32.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
        vy = u32.GetSystemMetrics(77)
        vw = u32.GetSystemMetrics(78)
        vh = u32.GetSystemMetrics(79)
        if vw > 0 and vh > 0:
            nx = max(vx - (r - l) + 60, min(nx, vx + vw - 60))
            ny = max(vy - (b - t) + 40, min(ny, vy + vh - 40))
        self.cfg.data['pos'] = [nx, ny]
        u32.SetWindowPos(hwnd, HWND_TOPMOST, nx, ny, 0, 0,
                         SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOSENDCHANGING)
        if save:
            self.cfg.save()

    def move_to(self, x, y, save=False):
        """移动窗口(只在消息循环里调用, 与方向键同路径); 位置始终写内存,
        save=True 才落盘。移动后立刻读回实际坐标校验: 宿主(Qt/Androws)
        可能会拦下或回拉位置, 被拒时改用 MoveWindow 再试一次。"""
        hwnd = self.target()
        if not hwnd:
            return False
        self.cfg.data['pos'] = [x, y]
        flags = SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOSENDCHANGING
        ok = u32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, 0, 0, flags)
        err1 = ctypes.get_last_error()
        l, t, r, b = window_rect(hwnd)
        if abs(l - x) > 2 or abs(t - y) > 2:
            # MoveWindow 是备用手段, 限制频率, 避免每帧重建窗口卡住消息循环
            now = time.time()
            if now - getattr(self, '_mw_t', 0) > 0.3:
                self._mw_t = now
                u32.MoveWindow(hwnd, x, y, r - l, b - t, True)
            l2, t2, _, _ = window_rect(hwnd)
            self._mv_fail = getattr(self, '_mv_fail', 0) + 1
            if now - getattr(self, '_mvlog_t', 0) > 1.0:
                self._mvlog_t = now
                log('移动被拒: hwnd=0x%X 期望(%d,%d) 实际(%d,%d) ok=%s err=%d 失败%d次; '
                    'MoveWindow后(%d,%d)'
                    % (hwnd, x, y, l, t, ok, err1, self._mv_fail, l2, t2))
            if abs(l2 - x) > 2 or abs(t2 - y) > 2:
                if self._mv_fail == 30 and not getattr(self, '_mv_warned', False):
                    self._mv_warned = True
                    self.notify('宿主窗口拒绝了移动, 已记录日志')
                return False
        else:
            self._mv_fail = 0
        if save:
            self.cfg.save()
        return True

    def set_lines(self, n):
        n = max(1, min(20, n))
        self.cfg.data['lines'] = n
        self.cfg.save()
        self.reassert(force=True)
        self.notify('显示 %d 行' % n)


# ---------------- 应用(托盘/热键/钩子) ----------------

class App:
    def __init__(self):
        self.cfg = Config()
        self.engine = Engine(self.cfg)
        self.engine.on_notify = self.balloon
        self.hwnd = None
        self.hicon = None
        self.hk_ids = {}          # hotkey_id -> 动作名
        self.hk_next_id = 1
        self.drag_mode = False
        self.mouse_hook = None
        self.kbd_hook = None
        self.stuck = False   # 吸附模式: 点一下粘到鼠标上, 再点一下放下
        self._dragmove_pending = False
        self._mv_dir = None      # 方向键移动方向
        self._mv_t0 = 0.0
        self._mv_last = 0.0
        self._mv_acc = [0.0, 0.0]
        self._mv_timer = False
        self._mv_vk = 0
        self._mv_mods = MOD_CONTROL | MOD_ALT
        self.hk_specs = {}   # 动作名 -> (vk, mods)
        self.cap_win = None      # 快捷键设置小窗口
        self.cap_action = None
        self.cap_hook = None
        self.cap_pending = None
        self._cap_mods = 0
        self._cap_proc = HOOKPROC(self._cap_kbd)
        self._cap_proc_wnd = WNDPROC(self._cap_wndproc)
        self._proc = WNDPROC(self._wndproc)
        self._mouse_proc = HOOKPROC(self._mouse_ll)
        self._kbd_proc = HOOKPROC(self._kbd_ll)
        self._register_class()
        self._create_window()
        self._load_icon()
        self._add_tray()

    # ---- 窗口类/托盘 ----
    def _register_class(self):
        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ('cbSize', wintypes.UINT), ('style', wintypes.UINT),
                ('lpfnWndProc', WNDPROC), ('cbClsExtra', ctypes.c_int),
                ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE),
                ('hIcon', wintypes.HICON), ('hCursor', wintypes.HANDLE),
                ('hbrBackground', wintypes.HBRUSH), ('lpszMenuName', wintypes.LPCWSTR),
                ('lpszClassName', wintypes.LPCWSTR), ('hIconSm', wintypes.HICON),
            ]
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = k32.GetModuleHandleW(None)
        wc.lpszClassName = 'FanqieMoyuHost'
        self._wc = wc
        u32.RegisterClassExW(ctypes.byref(wc))

    def _create_window(self):
        self.hwnd = u32.CreateWindowExW(
            WS_EX_TOOLWINDOW, 'FanqieMoyuHost', APP_NAME, 0,
            0, 0, 0, 0, None, None, k32.GetModuleHandleW(None), None)

    def _load_icon(self):
        ensure_icon()
        self.hicon = u32.LoadImageW(None, ICO_FILE, IMAGE_ICON, 0, 0,
                                    LR_LOADFROMFILE | LR_DEFAULTSIZE)

    def _add_tray(self):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = APP_NAME
        self.nid = nid
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

    def balloon(self, text, title=None):
        try:
            nid = self.nid
            nid.uFlags = NIF_INFO
            nid.szInfo = text[:200]
            nid.szInfoTitle = (title or APP_NAME)[:60]
            nid.dwInfoFlags = NIIF_INFO
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        except Exception:
            pass

    def _refresh_tip(self):
        e = self.engine
        d = self.cfg.data
        if e.enabled and not e.hidden:
            self.nid.szTip = '%s - %d行 · `隐藏 · Ctrl+E/Q滚动' % (APP_NAME, d['lines'])
        else:
            self.nid.szTip = APP_NAME
        self.nid.uFlags = NIF_TIP
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.nid))
        self.nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP

    # ---- 菜单 ----
    def _menu(self):
        d = self.cfg.data
        e = self.engine
        hmenu = u32.CreatePopupMenu()
        items = [
            (1, ('隐藏 (` 键)' if not e.hidden else '显示 (` 键)')),
            (2, ('关闭摸鱼模式 (退出后可选书)' if e.enabled
                 else '开启摸鱼模式')),
            (0, None),
            (3, '行数 +1   (当前 %d 行)' % d['lines']),
            (4, '行数 -1'),
            (0, None),
            (7, '滚动步长 +1 格   (当前 %d 格/次)' % d['scroll_notches']),
            (8, '滚动步长 -1 格'),
            (10, '下一屏 (Ctrl+E)'),
            (11, '上一屏 (Ctrl+Q)'),
            (12, '微滚: 下 1 格'),
            (13, '微滚: 上 1 格'),
            (0, None),
            (14, ('开启拖动模式 (按住拖 / 点一下吸住再点放下)' if not self.drag_mode
                  else '关闭拖动模式')),
            (17, '启动时回到番茄原位'),
            (15, '重新识别文字区域'),
            (16, '还原原始窗口并退出'),
        ]
        for mid, text in items:
            if text is None:
                u32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            else:
                checked = ((mid == 14 and self.drag_mode) or
                           (mid == 17 and d.get('start_at_original', True)))
                flag = MF_STRING | (MF_CHECKED if checked else 0)
                u32.AppendMenuW(hmenu, flag, mid, text)
        # 自定义快捷键子菜单: 每项右边显示当前键
        sub = u32.CreatePopupMenu()
        hk = d['hotkeys'] or {}
        for i, (name, label) in enumerate(self.CAP_ACTIONS):
            u32.AppendMenuW(sub, MF_STRING, 100 + i,
                            '%s\t%s' % (label, pretty_hotkey(hk.get(name))))
        u32.AppendMenuW(hmenu, MF_POPUP | MF_STRING, sub, '自定义快捷键…')
        return hmenu

    def _action(self, mid):
        e = self.engine
        d = self.cfg.data
        if 100 <= mid < 100 + len(self.CAP_ACTIONS):
            self.open_capture(self.CAP_ACTIONS[mid - 100][0])
            return
        try:
            if mid == 1:
                e.set_hidden(not e.hidden)
            elif mid == 2:
                if e.enabled:
                    e.disable()
                    e.notify('摸鱼模式已关闭')
                else:
                    e.enable()
            elif mid == 3:
                e.set_lines(d['lines'] + 1)
            elif mid == 4:
                e.set_lines(d['lines'] - 1)
            elif mid == 7:
                d['scroll_notches'] = min(20, d['scroll_notches'] + 1)
                self.cfg.save()
                e.notify('每次滚动 %d 格' % d['scroll_notches'])
            elif mid == 8:
                d['scroll_notches'] = max(1, d['scroll_notches'] - 1)
                self.cfg.save()
                e.notify('每次滚动 %d 格' % d['scroll_notches'])
            elif mid in (10, 11, 12, 13):
                if mid in (10, 12):
                    e.scroll(d['scroll_notches'] if mid == 10 else 1, down=True)
                else:
                    e.scroll(d['scroll_notches'] if mid == 11 else 1, down=False)
                self._start_scroll()
            elif mid == 14:
                self.toggle_drag_mode()
            elif mid == 17:
                d['start_at_original'] = not d.get('start_at_original', True)
                self.cfg.save()
                e.notify('启动位置: %s' % ('回到番茄原位' if d['start_at_original']
                                          else '沿用上次位置'))
            elif mid == 15:
                e.detect()
                e.reassert(force=True)
                self._start_edge_watch()
            elif mid == 16:
                e.disable(restore=True)
                self.quit()
            self._refresh_tip()
        except Exception as ex:
            log('菜单动作出错: %r' % ex)

    # ---- 拖动模式 ----
    def toggle_drag_mode(self):
        self.drag_mode = not self.drag_mode
        if self.drag_mode:
            self.mouse_hook = u32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc,
                                                    k32.GetModuleHandleW(None), 0)
            self.kbd_hook = u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kbd_proc,
                                                  k32.GetModuleHandleW(None), 0)
            log('拖动钩子安装: mouse=%s kbd=%s err=%d'
                % (self.mouse_hook, self.kbd_hook, ctypes.get_last_error()))
            if not self.mouse_hook or not self.kbd_hook:
                self.engine.notify('钩子安装失败(err=%d), 拖动可能不可用'
                                   % ctypes.get_last_error())
            else:
                self.engine.notify('拖动模式: 按住悬浮条直接拖; 或点一下吸住, 再点一下放下; Esc 退出')
        else:
            self._unhook_drag()
            self.engine.notify('拖动模式已关闭')
        log('拖动模式=%s' % self.drag_mode)

    def _unhook_drag(self):
        was_dragging = self.engine.dragging or self.stuck
        self.drag_mode = False
        self.stuck = False
        self.engine.dragging = False
        self.engine._drag_target = None
        self._drag_stop_timer()
        if self.mouse_hook:
            u32.UnhookWindowsHookEx(self.mouse_hook)
            self.mouse_hook = None
        if self.kbd_hook:
            u32.UnhookWindowsHookEx(self.kbd_hook)
            self.kbd_hook = None
        # 退出拖动模式时把当前位置落盘, 防止回弹到旧位置
        if was_dragging:
            hwnd = self.engine.target()
            if hwnd:
                l, t, r, b = window_rect(hwnd)
                self.engine.cfg.data['pos'] = [l, t]
        self.engine.cfg.save()
        self.engine.reassert(force=True)

    def _mouse_ll(self, ncode, wparam, lparam):
        if ncode >= 0:
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            x, y = info.pt.x, info.pt.y
            eng = self.engine
            # 锁定(非拖动)模式: 命中文字条的点击一律吞掉。
            # 文字条是不透明区域, 点击会真的打进番茄窗口 --
            # 番茄把点击当作翻页手势(左半屏=上一页), 造成"锁定状态还能翻页"。
            if (wparam == WM_LBUTTONDOWN and not eng.hidden
                    and eng.enabled and not self.drag_mode):
                rect = eng.region_screen_rect()
                if (rect and rect[0] <= x < rect[2]
                        and rect[1] <= y < rect[3]):
                    log('锁定模式: 吞掉文字条点击(%d,%d), 防止番茄翻页' % (x, y))
                    return 1
        if ncode >= 0 and self.drag_mode:
            if wparam == WM_LBUTTONDOWN:
                # 吸附模式下的第二次点击 = 放下
                if self.stuck:
                    self.stuck = False
                    eng.dragging = False
                    eng._drag_target = None
                    self._drag_stop_timer()
                    hwnd = eng.target()
                    if hwnd:
                        l, t, r, b = window_rect(hwnd)
                        eng.cfg.data['pos'] = [l, t]
                        eng.cfg.save()
                    eng.reassert(force=True)
                    eng.notify('已放下')
                    log('吸附放下')
                    return 1
                rect = eng.region_screen_rect()
                hit = bool(rect and rect[0] <= x < rect[2] and rect[1] <= y < rect[3])
                log('拖动诊断: 按下(%d,%d) 悬浮区=%s 命中=%s flags=0x%X extra=0x%X'
                    % (x, y, rect, hit, info.flags, info.dwExtraInfo))
                if hit:
                    hwnd = eng.target()
                    if hwnd:
                        l, t, r, b = window_rect(hwnd)
                        eng.dragging = True
                        eng._drag_off = (x - l, y - t)
                        eng._drag_evt = (x, y, time.time())
                        eng._drag_press_t = time.time()
                        eng._drag_press_pos = (x, y)
                        eng._drag_moves = 0
                        eng._drag_injected = 0
                        eng._mv_fail = 0
                        cn = ctypes.create_unicode_buffer(128)
                        u32.GetClassNameW(hwnd, cn, 128)
                        log('拖动开始: hwnd=0x%X class=%s 窗口(%d,%d) 偏移(%d,%d)'
                            % (hwnd, cn.value, l, t, x - l, y - t))
                        self._drag_start_timer()
                        return 1
            elif wparam == WM_MOUSEMOVE and (eng.dragging or self.stuck):
                # 关键(实测): 这里绝对不能 return 1 吞掉移动事件。低层鼠标钩子
                # 丢弃 WM_MOUSEMOVE 会让系统光标整体冻结(位移恒为 0), 于是每帧
                # GetCursorPos 都读到同一个点, 目标位置=原地 -> 窗口一动不动。
                # 所以: 放行事件, 只记录钩子带回的真实指针坐标作为拖动基准。
                eng._drag_moves = getattr(eng, '_drag_moves', 0) + 1
                if info.flags & 0x1:      # LLMHF_INJECTED: 别人注入的鼠标事件
                    eng._drag_injected = getattr(eng, '_drag_injected', 0) + 1
                eng._drag_evt = (x, y, time.time())   # 权威指针坐标(不会被冻结)
                dx, dy = eng._drag_off
                eng._drag_target = (x - dx, y - dy)
                # 采样日志: 每秒最多 5 条, 看鼠标真实轨迹和注入标记
                now = time.time()
                if now - getattr(self, '_movelog_t', 0) > 1.0:
                    self._movelog_t = now
                    tx, ty = eng._drag_target
                    cp = POINT()
                    u32.GetCursorPos(ctypes.byref(cp))
                    log('移动#%d 事件(%d,%d) 光标(%d,%d) 目标(%d,%d) fl=0x%X ex=0x%X'
                        % (eng._drag_moves, x, y, cp.x, cp.y, tx, ty,
                           info.flags, info.dwExtraInfo))
                if not self._dragmove_pending:
                    self._dragmove_pending = True
                return u32.CallNextHookEx(None, ncode, wparam, lparam)

            elif wparam == WM_LBUTTONUP and eng.dragging:
                press_t = getattr(eng, '_drag_press_t', 0)
                press_pos = getattr(eng, '_drag_press_pos', (x, y))
                moves = getattr(eng, '_drag_moves', 0)
                inj = getattr(eng, '_drag_injected', 0)
                dur_ms = int((time.time() - press_t) * 1000) if press_t else -1
                hw = eng.target()
                ar = window_rect(hw) if hw else None
                log('拖动结束: 持续%dms 移动事件%d个(注入%d) 期望窗口=%s 实际窗口=%s'
                    % (dur_ms, moves, inj, eng._drag_target, ar))
                # 快速点击(按住<300ms且几乎没移动) = 切换为吸附模式:
                # 悬浮条跟着鼠标走, 不用按住, 再点一下放下
                if 0 <= dur_ms < 300 and moves < 3:
                    self.stuck = True
                    eng.notify('已吸附到鼠标, 移动鼠标到目标位置后再点一下放下')
                    log('进入吸附模式')
                    return 1
                eng.dragging = False
                eng._drag_target = None
                self._drag_stop_timer()
                hwnd = eng.target()
                if hwnd:
                    l, t, r, b = window_rect(hwnd)
                    eng.cfg.data['pos'] = [l, t]
                    eng.cfg.save()
                eng.reassert(force=True)
                return 1
        return u32.CallNextHookEx(None, ncode, wparam, lparam)

    def _kbd_ll(self, ncode, wparam, lparam):
        if ncode >= 0 and wparam == 0x0100 and self.drag_mode:  # WM_KEYDOWN
            info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if info.vkCode == 0x1B:  # Esc
                self._unhook_drag()
                self.engine.notify('拖动模式已关闭')
                return 1
        return u32.CallNextHookEx(None, ncode, wparam, lparam)

    # ---- 方向键移动: 点按一步, 长按加速 ----
    MOVE_TIMER = 4
    MOVE_TICK = 16          # 连续移动的定时器间隔(ms)
    MOVE_HOLD_DELAY = 0.22  # 按住多久才开始连续移动(保证"点按=一步")
    MOVE_V0 = 420.0         # 连续移动的起始速度 px/s
    MOVE_VMAX = 1500.0      # 按住约 1.1s 后的最高速度 px/s
    MOVE_RAMP = 1.1         # 从起始速度加速到最高速度所需时间(s)

    def _start_key_move(self, dx, dy, vk=None, mods=None):
        """方向键按下: 先走一步(点按效果), 同时启动定时器准备长按加速"""
        e = self.engine
        if e.hidden or self.stuck or e.dragging:
            return
        d = self.cfg.data
        step = max(1, int(d.get('move_step') or 20))
        e.move_by(dx * step, dy * step, save=False)
        now = time.time()
        self._mv_dir = (dx, dy)
        self._mv_vk = vk or (0x26 if dy < 0 else (0x28 if dy > 0 else (0x25 if dx < 0 else 0x27)))
        self._mv_mods = MOD_CONTROL | MOD_ALT if mods is None else mods
        self._mv_t0 = now
        self._mv_last = now
        self._mv_acc = [0.0, 0.0]
        if not self._mv_timer:
            self._mv_timer = True
            u32.SetTimer(self.hwnd, self.MOVE_TIMER, self.MOVE_TICK, None)

    def _stop_key_move(self, save=True):
        if self._mv_timer:
            self._mv_timer = False
            u32.KillTimer(self.hwnd, self.MOVE_TIMER)
        had = self._mv_dir is not None
        self._mv_dir = None
        self._mv_acc = [0.0, 0.0]
        if had and save:
            self.cfg.save()

    def _move_tick(self):
        """长按期间的连续移动: 速度随时间提升, 松开按键/修饰键立即停下"""
        e = self.engine
        if not self._mv_dir:
            self._stop_key_move(save=False)
            return
        dx, dy = self._mv_dir
        down = bool(u32.GetAsyncKeyState(self._mv_vk) & 0x8000)
        if down:
            if self._mv_mods & MOD_CONTROL:
                down = bool(u32.GetAsyncKeyState(0x11) & 0x8000)   # Ctrl
            if down and self._mv_mods & MOD_ALT:
                down = bool(u32.GetAsyncKeyState(0x12) & 0x8000)   # Alt
            if down and self._mv_mods & MOD_SHIFT:
                down = bool(u32.GetAsyncKeyState(0x10) & 0x8000)   # Shift
        now = time.time()
        held = now - self._mv_t0
        if not down or e.hidden or not e.enabled:
            self._stop_key_move()
            return
        if held < self.MOVE_HOLD_DELAY:
            self._mv_last = now
            return
        dt = max(0.0, min(0.06, now - self._mv_last))
        self._mv_last = now
        k = min(1.0, (held - self.MOVE_HOLD_DELAY) / max(0.01, self.MOVE_RAMP))
        spd = self.MOVE_V0 + (self.MOVE_VMAX - self.MOVE_V0) * k
        self._mv_acc[0] += spd * dt * dx
        self._mv_acc[1] += spd * dt * dy
        sx, sy = int(self._mv_acc[0]), int(self._mv_acc[1])
        if sx or sy:
            self._mv_acc[0] -= sx
            self._mv_acc[1] -= sy
            e.move_by(sx, sy, save=False)


    # ---- 自定义快捷键(托盘菜单 -> 自定义快捷键 -> 选动作 -> 按新键) ----
    CAP_ACTIONS = [
        ('boss', '老板键: 隐藏/显示'),
        ('next', '下一屏'),
        ('prev', '上一屏'),
        ('micro_next', '微滚: 下 1 格'),
        ('micro_prev', '微滚: 上 1 格'),
        ('move_up', '上移悬浮条'),
        ('move_down', '下移悬浮条'),
        ('move_left', '左移悬浮条'),
        ('move_right', '右移悬浮条'),
        ('lines_up', '行数 +1'),
        ('lines_down', '行数 -1'),
        ('detect', '重新识别文字区域'),
        ('toggle_moyu', '退出/进入摸鱼模式'),
        ('exit', '还原窗口并退出'),
    ]

    def open_capture(self, action):
        if self.drag_mode:
            self.engine.notify('请先关闭拖动模式, 再设置快捷键')
            return
        if self.cap_win and u32.IsWindow(self.cap_win):
            self.close_capture()
        self.cap_action = action
        self.cap_pending = None
        self._cap_mods = 0
        self._create_cap_window()
        self.cap_hook = u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._cap_proc,
                                              k32.GetModuleHandleW(None), 0)
        log('按键捕获开始: %s hook=%s err=%d'
            % (action, self.cap_hook, ctypes.get_last_error()))
        if not self.cap_hook:
            self.engine.notify('键盘钩子安装失败, 无法捕获按键(err=%d)'
                               % ctypes.get_last_error())
            self.close_capture()
            return
        u32.SetTimer(self.hwnd, 5, 15000, None)   # 15s 没动静自动取消

    def _create_cap_window(self):
        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ('cbSize', wintypes.UINT), ('style', wintypes.UINT),
                ('lpfnWndProc', WNDPROC), ('cbClsExtra', ctypes.c_int),
                ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE),
                ('hIcon', wintypes.HICON), ('hCursor', wintypes.HANDLE),
                ('hbrBackground', wintypes.HBRUSH), ('lpszMenuName', wintypes.LPCWSTR),
                ('lpszClassName', wintypes.LPCWSTR), ('hIconSm', wintypes.HICON),
            ]
        if not getattr(self, '_cap_cls_ok', False):
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = self._cap_proc_wnd
            wc.hInstance = k32.GetModuleHandleW(None)
            wc.lpszClassName = 'FanqieMoyuCapture'
            self._cap_wc = wc
            u32.RegisterClassExW(ctypes.byref(wc))
            self._cap_cls_ok = True
        wa = RECT()
        u32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(wa), 0)
        w, h = 480, 150
        x = wa.left + ((wa.right - wa.left) - w) // 2
        y = wa.top + ((wa.bottom - wa.top) - h) // 2
        self.cap_win = u32.CreateWindowExW(
            WS_EX_TOOLWINDOW | WS_EX_TOPMOST, 'FanqieMoyuCapture', 'hotkey',
            WS_POPUP, x, y, w, h, None, None, k32.GetModuleHandleW(None), None)
        u32.ShowWindow(self.cap_win, SW_SHOWNOACTIVATE)
        u32.SetWindowPos(self.cap_win, HWND_TOPMOST, x, y, w, h,
                         SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def _cap_paint(self):
        hwnd = self.cap_win
        hdc = u32.GetDC(hwnd)
        rc = RECT()
        u32.GetClientRect(hwnd, ctypes.byref(rc))
        bg = g32.CreateSolidBrush(0x0029221F)
        u32.FillRect(hdc, ctypes.byref(rc), bg)
        g32.DeleteObject(bg)
        bar = RECT(0, 0, rc.right, 3)
        acc = g32.CreateSolidBrush(0x005CB2F0)
        u32.FillRect(hdc, ctypes.byref(bar), acc)
        g32.DeleteObject(acc)

        def text(txt, top, size, color, weight=400):
            f = g32.CreateFontW(-size, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 0,
                                'Microsoft YaHei')
            old = g32.SelectObject(hdc, f)
            g32.SetBkMode(hdc, 1)
            g32.SetTextColor(hdc, color)
            r = RECT(24, top, rc.right - 24, top + size + 12)
            u32.DrawTextW(hdc, txt, -1, ctypes.byref(r), 0x0000 | 0x0020)
            g32.SelectObject(hdc, old)
            g32.DeleteObject(f)

        label = dict(self.CAP_ACTIONS).get(self.cap_action, self.cap_action)
        cur = (self.cfg.data['hotkeys'] or {}).get(self.cap_action, '')
        text('设置快捷键: ' + label, 22, 19, 0x005CB2F0, 700)
        text('请按下新的组合键', 66, 16, 0x00E8E2DA)
        text('Esc 取消   ·   退格/Delete 恢复默认   ·   当前 ' + pretty_hotkey(cur),
             100, 13, 0x009A9FAB)
        u32.ReleaseDC(hwnd, hdc)
        u32.ValidateRect(hwnd, None)

    def _cap_wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == 0x000F:            # WM_PAINT
                self._cap_paint()
                return 0
            if msg == 0x0086:            # WM_NCACTIVATE: 不抢焦点也要能画
                return 1
            if msg == 0x0002:            # WM_DESTROY
                return 0
        except Exception as ex:
            log('设置窗口消息出错: %r' % ex)
        return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

    CMOD = {0x10: MOD_SHIFT, 0xA0: MOD_SHIFT, 0xA1: MOD_SHIFT,
            0x11: MOD_CONTROL, 0xA2: MOD_CONTROL, 0xA3: MOD_CONTROL,
            0x12: MOD_ALT, 0xA4: MOD_ALT, 0xA5: MOD_ALT,
            0x5B: MOD_WIN, 0x5C: MOD_WIN}

    def _cap_kbd(self, ncode, wparam, lparam):
        """捕获按键: 按下/抬起都自己记账, 不依赖 GetAsyncKeyState 的时机"""
        if ncode < 0:
            return u32.CallNextHookEx(None, ncode, wparam, lparam)
        info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        vk = info.vkCode
        down = wparam in (0x0100, 0x0104)
        up = wparam in (0x0101, 0x0105)
        if not (down or up):
            return 1
        bit = self.CMOD.get(vk)
        if down:
            if bit:
                self._cap_mods |= bit        # 只按修饰键: 继续等主键
                return 1
            mods = self._cap_mods
            spec = spec_from_key(vk, mods)
            if vk == 0x1B:                   # Esc 取消
                self.cap_pending = ('cancel', None)
            elif vk in (0x08, 0x2E, 0x2D):   # 退格/Delete/Insert 恢复默认
                self.cap_pending = ('default', None)
            else:
                self.cap_pending = ('spec', spec)
            u32.PostMessageW(self.hwnd, WM_CAPDONE, 0, 0)
        else:
            if bit:
                self._cap_mods &= ~bit
        return 1

    def _apply_capture(self):
        pend = self.cap_pending
        action = self.cap_action
        self.cap_pending = None
        if not pend or not action:
            return
        kind, spec = pend
        label = dict(self.CAP_ACTIONS).get(action, action)
        if kind == 'cancel':
            self.close_capture()
            self.engine.notify('已取消设置')
            return
        if kind == 'default':
            spec = DEFAULT_CFG['hotkeys'].get(action)
            if not spec:
                self.close_capture()
                return
        if not spec:
            self.close_capture()
            self.engine.notify('这个键不支持, 换一个试试')
            return
        try:
            parse_hotkey(spec)
        except ValueError as ex:
            self.close_capture()
            self.engine.notify('不支持的按键: %s' % ex)
            return
        d = self.cfg.data
        old = (d['hotkeys'] or {}).get(action)
        d['hotkeys'][action] = spec
        self.cfg.save()
        self._reregister_hotkeys()
        if action not in self.hk_specs:
            # 注册失败(通常是被别的软件占用) -> 回滚
            d['hotkeys'][action] = old
            self.cfg.save()
            self._reregister_hotkeys()
            self.engine.notify('%s 已被其他程序占用, 没有生效' % pretty_hotkey(spec))
            log('快捷键设置失败(占用): %s=%s' % (action, spec))
        else:
            self.engine.notify('%s 已设为 %s' % (label, pretty_hotkey(spec)))
            log('快捷键已改: %s=%s' % (action, spec))
        self.close_capture()

    def close_capture(self):
        u32.KillTimer(self.hwnd, 5)
        if self.cap_hook:
            u32.UnhookWindowsHookEx(self.cap_hook)
            self.cap_hook = None
        if self.cap_win and u32.IsWindow(self.cap_win):
            u32.DestroyWindow(self.cap_win)
        self.cap_win = None
        self.cap_action = None

    def _unreg_hotkeys(self):
        for hid in list(self.hk_ids):
            u32.UnregisterHotKey(self.hwnd, hid)
        self.hk_ids.clear()
        self._hk_actions.clear()
        self.hk_specs.clear()
        self.hk_next_id = 1

    SCROLL_TIMER = 6

    def toggle_moyu(self):
        """退出/进入摸鱼模式。退出 = 番茄还原成完整窗口(可正常点选书),
        程序和热键都还在, 再按一次回到摸鱼条。"""
        e = self.engine
        if e.enabled:
            e.disable(restore=False)   # 保留 original, 保证还能回到摸鱼
            key = (self.cfg.data['hotkeys'] or {}).get('toggle_moyu', '')
            e.notify('已退出摸鱼模式, 按 %s 回来' % pretty_hotkey(key))
            log('退出摸鱼模式(手动)')
        else:
            e.enable()
            log('回到摸鱼模式(手动)')

    def _start_scroll(self):
        u32.SetTimer(self.hwnd, self.SCROLL_TIMER, 30, None)

    def _reregister_hotkeys(self):
        self._unreg_hotkeys()
        self._reg_hotkeys()

    # ---- 热键 ----
    KNOWN_ACTIONS = {
        'boss', 'next', 'prev', 'micro_next', 'micro_prev',
        'move_up', 'move_down', 'move_left', 'move_right',
        'lines_up', 'lines_down', 'detect', 'exit', 'toggle_moyu',
    }

    def _reg_hotkeys(self):
        hk = self.cfg.data['hotkeys']

        def act(name):
            e = self.engine
            d = self.cfg.data

            def run():
                try:
                    if name == 'boss':
                        e.set_hidden(not e.hidden)
                    elif name in ('next', 'prev', 'micro_next', 'micro_prev'):
                        if name in ('next', 'micro_next'):
                            e.scroll(d['scroll_notches'] if name == 'next' else 1,
                                     down=True)
                        else:
                            e.scroll(d['scroll_notches'] if name == 'prev' else 1,
                                     down=False)
                        self._start_scroll()
                    elif name in ('move_up', 'move_down', 'move_left', 'move_right'):
                        vk, mods = self.hk_specs.get(name, (None, None))
                        dx, dy = {'move_up': (0, -1), 'move_down': (0, 1),
                                  'move_left': (-1, 0), 'move_right': (1, 0)}[name]
                        self._start_key_move(dx, dy, vk, mods)
                    elif name == 'lines_up':
                        e.set_lines(d['lines'] + 1)
                    elif name == 'lines_down':
                        e.set_lines(d['lines'] - 1)
                    elif name == 'detect':
                        e.detect()
                        e.reassert(force=True)
                        self._start_edge_watch()
                    elif name == 'toggle_moyu':
                        self.toggle_moyu()
                    elif name == 'exit':
                        e.disable(restore=True)
                        self.quit()
                except Exception as ex:
                    log('热键 %s 出错: %r' % (name, ex))

            return run

        self._hk_actions = {}
        if self.hk_ids:
            return  # 已注册过, 防止重复调用导致全部注册失败
        for name, spec in hk.items():
            if name not in self.KNOWN_ACTIONS:
                continue  # 忽略旧配置里已废弃的动作(如宽度调节)
            try:
                mods, vk = parse_hotkey(spec)
            except ValueError as ex:
                log('热键配置无效 %s=%r: %s' % (name, spec, ex))
                continue
            hid = self.hk_next_id
            self.hk_next_id += 1
            if u32.RegisterHotKey(self.hwnd, hid, mods | MOD_NOREPEAT, vk):
                self.hk_ids[hid] = name
                self.hk_specs[name] = (vk, mods)
                self._hk_actions[name] = act(name)
            else:
                log('热键注册失败 %s=%r (可能被其他软件占用)' % (name, spec))

    # ---- 白边观察(定时实况检测, 直到稳定) ----
    def _start_edge_watch(self):
        self._edge_tries = 8
        u32.SetTimer(self.hwnd, 2, 800, None)

    def _edge_tick(self):
        """白边观察: 无论成败都只跑有限次, 且拖动中绝不截图(会阻塞消息循环)"""
        e = self.engine
        try:
            if not e.enabled or e.hidden or e.dragging or self.stuck or self.drag_mode:
                return
            if e.live_edge_check():
                self._edge_tries = min(10, self._edge_tries + 2)
        except Exception as ex:
            log('白边观察出错: %r' % ex)
        finally:
            self._edge_tries -= 1
            if self._edge_tries <= 0:
                u32.KillTimer(self.hwnd, 2)

    # ---- 拖动驱动: 独立 60Hz 定时器, 与鼠标事件洪水解耦 ----
    DRAG_TIMER_MS = 15

    def _drag_start_timer(self):
        u32.SetTimer(self.hwnd, 3, self.DRAG_TIMER_MS, None)

    def _drag_stop_timer(self):
        u32.KillTimer(self.hwnd, 3)

    def _apply_drag_move(self):
        self._dragmove_pending = False
        e = self.engine
        if not (e.dragging or self.stuck):
            return
        # 移动事件已放行, 系统光标不再被冻结 -> 直接读光标最准(无延迟)
        pt = POINT()
        if u32.GetCursorPos(ctypes.byref(pt)):
            cx, cy = pt.x, pt.y
        else:
            ev = getattr(e, '_drag_evt', None)
            if not ev:
                return
            cx, cy = ev[0], ev[1]
        if e._drag_off:
            tx, ty = cx - e._drag_off[0], cy - e._drag_off[1]
        elif e._drag_target:
            tx, ty = e._drag_target
        else:
            return
        ok = e.move_to(tx, ty, save=False)
        hw = e.target()
        l, t = (window_rect(hw)[:2] if hw else (0, 0))
        now = time.time()
        if now - getattr(self, '_drag_save_t', 0) > 0.5:
            self._drag_save_t = now
            e.cfg.save()
            log('拖动中: 指针(%d,%d) 目标(%d,%d) 实际(%d,%d) %s'
                % (cx, cy, tx, ty, l, t, 'OK' if ok else '被拒'))

    # ---- 消息循环 ----
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAY:
                if lparam == 0x0205:  # 右键
                    hmenu = self._menu()
                    pt = POINT()
                    u32.GetCursorPos(ctypes.byref(pt))
                    u32.SetForegroundWindow(hwnd)
                    cmd = u32.TrackPopupMenu(hmenu, TPM_RETURNCMD | TPM_RIGHTBUTTON,
                                             pt.x, pt.y, 0, hwnd, None)
                    u32.DestroyMenu(hmenu)
                    if cmd:
                        self._action(cmd)
                elif lparam == 0x0203:  # 双击
                    self._action(1)
                return 0
            if msg == WM_HOTKEY:
                name = self.hk_ids.get(wparam)
                if name:
                    self._hk_actions[name]()
                return 0
            if msg == WM_DRAGMOVE:
                self._apply_drag_move()
                return 0
            if msg == WM_CAPDONE:
                self._apply_capture()
                return 0
            if msg == WM_TIMER:
                if wparam == 1:
                    self.engine.reassert()
                elif wparam == 2:
                    self._edge_tick()
                elif wparam == 3:
                    self._apply_drag_move()
                elif wparam == self.MOVE_TIMER:
                    self._move_tick()
                elif wparam == 5:
                    log('按键捕获超时, 自动取消')
                    self.close_capture()
                elif wparam == 7:
                    # 启动时番茄还没开: 每 2 秒探一次, 出现就自动接管
                    if self.engine.target():
                        u32.KillTimer(self.hwnd, 7)
                        log('番茄窗口已出现, 自动开启摸鱼模式')
                        self.engine.enable()
                elif wparam == self.SCROLL_TIMER:
                    if self.engine.scroll_tick() <= 0:
                        u32.KillTimer(self.hwnd, self.SCROLL_TIMER)
                return 0
            if msg == WM_CLOSE:
                self.quit()
                return 0
        except Exception as ex:
            log('窗口消息出错: %r' % ex)
        return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self):
        self._reg_hotkeys()
        u32.SetTimer(self.hwnd, 1, Engine.REASSERT_MS, None)
        if not self.engine.enable():
            # 番茄还没开: 不退出, 挂在托盘里等它出现(方便"先开工具再开书")
            u32.SetTimer(self.hwnd, 7, 2000, None)
        self._start_edge_watch()
        self._refresh_tip()
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        log('退出')

    def quit(self):
        try:
            self.engine.disable()
        except Exception:
            pass
        try:
            self._unhook_drag()
        except Exception:
            pass
        try:
            u32.KillTimer(self.hwnd, 2)
        except Exception:
            pass
        try:
            for hid in list(self.hk_ids):
                u32.UnregisterHotKey(self.hwnd, hid)
        except Exception:
            pass
        try:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.nid))
        except Exception:
            pass
        self._stop_key_move(save=False)
        try:
            self.close_capture()
        except Exception:
            pass
        u32.KillTimer(self.hwnd, 1)
        u32.PostQuitMessage(0)


def ensure_icon():
    if os.path.exists(ICO_FILE):
        return
    try:
        from PIL import Image, ImageDraw
        sizes = [16, 24, 32, 48, 64, 128, 256]
        imgs = []
        for s in sizes:
            img = Image.new('RGBA', (s, s), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            r = max(2, s // 6)
            d.rounded_rectangle([1, 1, s - 2, s - 2], radius=r, fill=(38, 42, 52, 255))
            lw = max(1, s // 10)
            for i, yfrac in enumerate((0.30, 0.50, 0.70)):
                y = int(s * yfrac)
                x0 = int(s * 0.22)
                x1 = int(s * (0.78 if i < 2 else 0.55))
                d.line([x0, y, x1, y], fill=(240, 178, 92, 255), width=lw)
            imgs.append(img)
        imgs[0].save(ICO_FILE, format='ICO', sizes=[(s, s) for s in sizes],
                     append_images=imgs[1:])
        log('生成图标: %s' % ICO_FILE)
    except Exception as e:
        log('生成图标失败: %r' % e)


def _kill_same_exe():
    """exe 模式: 结束与本进程镜像路径相同的其他实例(释放热键)。
    纯 Win32 实现, 不调用外部命令; 只比镜像路径, 不会误伤别的 python。"""
    psapi = ctypes.WinDLL('psapi', use_last_error=True)
    psapi.EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD,
                                    ctypes.POINTER(wintypes.DWORD)]
    psapi.EnumProcesses.restype = wintypes.BOOL
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                               wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    me = os.getpid()
    target = os.path.abspath(sys.executable).lower()
    QUERY, TERM = 0x1000, 0x0001     # PROCESS_QUERY_LIMITED_INFORMATION / TERMINATE
    arr = (wintypes.DWORD * 4096)()
    need = wintypes.DWORD()
    if not psapi.EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(need)):
        return
    n = need.value // ctypes.sizeof(wintypes.DWORD)
    for i in range(n):
        pid = arr[i]
        if not pid or pid == me:
            continue
        h = k32.OpenProcess(QUERY | TERM, False, pid)
        if not h:
            continue
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if (k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
                    and os.path.abspath(buf.value).lower() == target):
                k32.TerminateProcess(h, 1)
                log('清理旧实例 pid=%d' % pid)
        finally:
            k32.CloseHandle(h)


def kill_old_instances():
    """结束旧实例(释放其占用的全局热键), 需管理员权限"""
    if FROZEN:
        try:
            _kill_same_exe()
        except Exception as e:
            log('清理旧实例(exe): %r' % e)
        # 迁移期/并存期: 源码版(python 跑 fanqie_moyu.py)也要清掉, 否则它继续
        # 占着全局热键, 新起的 exe 会大面积注册失败。
        try:
            import subprocess
            cmd = ("Get-CimInstance Win32_Process | "
                   "Where-Object { $_.Name -match '^python' -and "
                   "$_.CommandLine -match 'fanqie_moyu' -and "
                   "$_.ProcessId -ne %d } | "
                   "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
                   % os.getpid())
            subprocess.run(['powershell', '-NoProfile', '-Command', cmd],
                           capture_output=True, timeout=15)
        except Exception as e:
            log('清理源码版实例: %r' % e)
        return
    try:
        import subprocess
        cmd = ("Get-CimInstance Win32_Process | "
               "Where-Object { $_.Name -match '^python' -and "
               "$_.CommandLine -match 'fanqie_moyu' -and "
               "$_.ProcessId -ne %d } | "
               "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
               % os.getpid())
        subprocess.run(['powershell', '-NoProfile', '-Command', cmd],
                       capture_output=True, timeout=15)
    except Exception as e:
        log('清理旧实例: %r' % e)


def install_crash_log():
    """windowed(exe) 模式下没有控制台, 未捕获异常和硬崩溃都会静默消失。
    这里把两类都写进日志: excepthook(普通异常) + faulthandler(段错误/访问冲突)。"""
    def hook(t, v, tb):
        try:
            import traceback
            log('未捕获异常:\n' + ''.join(
                traceback.format_exception(t, v, tb)))
        except Exception:
            pass
    try:
        sys.excepthook = hook
    except Exception:
        pass
    try:
        import faulthandler
        f = open(LOG_FILE, 'a', encoding='utf-8', buffering=1)
        faulthandler.enable(file=f, all_threads=True)
        globals()['_FAULT_FILE'] = f      # 保持引用, 别被回收
    except Exception as e:
        log('faulthandler 启用失败: %r' % e)


def rotate_log():
    """日志超过 512KB 就留一份 .old 重开, 避免无限膨胀"""
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 512 * 1024:
            old = LOG_FILE + '.old'
            try:
                if os.path.exists(old):
                    os.remove(old)
                os.replace(LOG_FILE, old)
            except Exception:
                pass
    except Exception:
        pass


def main():
    if '--no-elevate' not in sys.argv and not is_admin():
        elevate_and_exit()
        return
    dpi_aware()
    rotate_log()
    kill_old_instances()
    time.sleep(0.5)
    log('=' * 40)
    log('%s v4.2 启动 (frozen=%s admin=%s)' % (APP_NAME, FROZEN, is_admin()))
    install_crash_log()
    App().run()


if __name__ == '__main__':
    main()
