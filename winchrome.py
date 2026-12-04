"""Вікно без системної рамки: перетягування, зміна розміру, розгортання — через Win32.

Інтерфейс малює власний заголовок і кнопки; коли користувач тисне на заголовок чи край,
JS викликає drag()/resize(), а тут ми стежимо за мишею, поки кнопка затиснута.
"""

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.MonitorFromWindow.restype = wintypes.HANDLE
user32.MonitorFromPoint.restype = wintypes.HANDLE
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]

GWL_STYLE = -16
WS_MINIMIZEBOX, WS_SYSMENU = 0x00020000, 0x00080000
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
VK_LBUTTON, VK_RBUTTON, SM_SWAPBUTTON = 0x01, 0x02, 23
DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DONOTROUND, DWMWCP_ROUND = 33, 1, 2
MONITOR_DEFAULTTONEAREST = 2


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _rect(hwnd):
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return [r.left, r.top, r.right - r.left, r.bottom - r.top]


def _set_rect(hwnd, x, y, w, h):
    user32.SetWindowPos(hwnd, None, int(x), int(y), int(w), int(h), SWP_NOZORDER | SWP_NOACTIVATE)


def _cursor():
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _button_down():
    vk = VK_RBUTTON if user32.GetSystemMetrics(SM_SWAPBUTTON) else VK_LBUTTON
    return user32.GetAsyncKeyState(vk) & 0x8000


def _work_area(hwnd=None, point=None):
    if point:
        mon = user32.MonitorFromPoint(wintypes.POINT(*point), MONITOR_DEFAULTTONEAREST)
    else:
        mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(mon, ctypes.byref(info))
    r = info.rcWork
    return [r.left, r.top, r.right - r.left, r.bottom - r.top]


def tint_caption(hwnd, bg, fg):
    """Фарбує системний заголовок звичайного вікна (замість кольору акценту Windows)."""
    for attr, color in ((34, bg), (35, bg), (36, fg)):  # рамка, заголовок, текст
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        value = wintypes.DWORD(r | g << 8 | b << 16)  # COLORREF: 0x00BBGGRR
        dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), 4)


def _corners(hwnd, rounded):
    value = ctypes.c_int(DWMWCP_ROUND if rounded else DWMWCP_DONOTROUND)
    dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(value), 4)


class Chrome:
    def __init__(self, min_size):
        self.hwnd = None
        self.min_size = min_size  # у логічних пікселях (до масштабування)
        self.maximized = False
        self.normal_rect = None

    def attach(self, hwnd):
        self.hwnd = hwnd
        # кнопка на панелі завдань згортає/розгортає вікно, як у звичайних програм
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style | WS_MINIMIZEBOX | WS_SYSMENU)
        _corners(hwnd, True)  # заокруглені кути Windows 11

    def _scale(self):
        return (user32.GetDpiForWindow(self.hwnd) or 96) / 96

    # ---------- розгортання ----------
    def toggle_maximize(self):
        if self.maximized:
            self._restore(self.normal_rect)
        else:
            self._maximize(_work_area(self.hwnd))
        return self.maximized

    def _maximize(self, area):
        if not self.maximized:
            self.normal_rect = _rect(self.hwnd)
        self.maximized = True
        _corners(self.hwnd, False)
        _set_rect(self.hwnd, *area)

    def _restore(self, rect):
        self.maximized = False
        _corners(self.hwnd, True)
        _set_rect(self.hwnd, *rect)

    # ---------- перетягування ----------
    def drag(self):
        """Рухає вікно за мишею, поки кнопка затиснута. Повертає, чи вікно розгорнуте."""
        cx, cy = _cursor()
        x, y, w, h = _rect(self.hwnd)
        moved = False
        while _button_down():
            nx, ny = _cursor()
            if not moved and abs(nx - cx) < 4 and abs(ny - cy) < 4:
                time.sleep(0.008)
                continue
            if not moved and self.maximized:
                # тягнемо розгорнуте вікно — відновлюємо розмір, курсор лишається на заголовку
                rw, rh = self.normal_rect[2], self.normal_rect[3]
                ratio = (cx - x) / max(w, 1)
                x, y, w, h = int(cx - rw * ratio), y, rw, rh
                self._restore([x, y, w, h])
            moved = True
            _set_rect(self.hwnd, x + nx - cx, y + ny - cy, w, h)
            time.sleep(0.008)
        if moved:
            # відпустили біля верхнього краю екрана — розгортаємо, як Aero Snap
            px, py = _cursor()
            area = _work_area(point=(px, py))
            if py <= area[1] + 2:
                self.normal_rect = [x + px - cx, max(area[1], y + py - cy), w, h]
                self._maximize(area)
        return self.maximized

    # ---------- зміна розміру ----------
    def resize(self, edge):
        """edge: комбінація n/s/e/w, напр. "se". Тягне край, поки кнопка затиснута."""
        if self.maximized:
            return
        cx, cy = _cursor()
        x, y, w, h = _rect(self.hwnd)
        s = self._scale()
        min_w, min_h = self.min_size[0] * s, self.min_size[1] * s
        while _button_down():
            nx, ny = _cursor()
            dx, dy = nx - cx, ny - cy
            nxw, nyw, nw, nh = x, y, w, h
            if "e" in edge:
                nw = max(min_w, w + dx)
            if "s" in edge:
                nh = max(min_h, h + dy)
            if "w" in edge:
                nw = max(min_w, w - dx)
                nxw = x + w - nw
            if "n" in edge:
                nh = max(min_h, h - dy)
                nyw = y + h - nh
            _set_rect(self.hwnd, nxw, nyw, nw, nh)
            time.sleep(0.012)
