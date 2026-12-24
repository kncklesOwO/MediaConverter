"""The few Windows calls Tk has no equivalent for."""
import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32")
shell32 = ctypes.WinDLL("shell32")
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                              ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.DestroyIcon.argtypes = [wintypes.HICON]


class _NotifyIconData(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]


shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NotifyIconData)]


def prepare_process():
    """Sharp text on scaled displays, and our own taskbar identity."""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)
    except OSError:
        pass
    shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("MediaConverter.App"))


def _hwnd(widget):
    return user32.GetAncestor(widget.winfo_id(), 2)  # GA_ROOT


def dark_title_bar(window, dark):
    window.update_idletasks()
    value = ctypes.c_int(dark)
    ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(
        wintypes.HWND(_hwnd(window)), 20, ctypes.byref(value), ctypes.sizeof(value))


def notify(root, icon_path, title, text):
    """Show a Windows notification; its tray icon removes itself again."""
    data = _NotifyIconData(cbSize=ctypes.sizeof(_NotifyIconData), hWnd=_hwnd(root), uID=1)
    icon = user32.LoadImageW(None, str(icon_path), 1, 0, 0, 0x10 | 0x40)  # icon, from file
    data.uFlags = 0x2 | 0x4 | 0x10  # icon, tip, info
    data.hIcon = icon
    data.szTip = "Media Converter"
    data.szInfoTitle = title[:63]
    data.szInfo = text[:255]
    shell32.Shell_NotifyIconW(2, ctypes.byref(data))  # drop a still visible one
    shown = shell32.Shell_NotifyIconW(0, ctypes.byref(data))

    def remove():
        shell32.Shell_NotifyIconW(2, ctypes.byref(data))
        user32.DestroyIcon(icon)
    root.after(8000, remove)
    return bool(shown)


def reveal(path):
    """Select a file in Explorer, without passing its name through a command line."""
    ole32 = ctypes.WinDLL("ole32")
    shell32.ILCreateFromPathW.restype = ctypes.c_void_p
    shell32.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
    shell32.SHOpenFolderAndSelectItems.argtypes = [
        ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitialize(None)
    item = shell32.ILCreateFromPathW(str(path))
    if item:
        shell32.SHOpenFolderAndSelectItems(item, 0, None, 0)
        ole32.CoTaskMemFree(ctypes.c_void_p(item))
    ole32.CoUninitialize()
