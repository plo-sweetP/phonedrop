"""Open a folder in File Explorer and bring that window to the front.

PhoneDrop runs in the background, and Windows normally stops background apps from
putting a window in front: Explorer just flashes in the taskbar, so "Open folder"
looks like it did nothing. This reuses an Explorer window already showing the
folder (or opens a new one) and gives it focus.
"""

import ctypes
import os
import subprocess
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
EXPLORER_CLASSES = ("CabinetWClass", "ExploreWClass")
SW_RESTORE, VK_MENU, KEYEVENTF_KEYUP = 9, 0x12, 0x2


def explorer_windows():
    """[(hwnd, title)] for visible File Explorer windows."""
    found = []

    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 64)
            if cls.value in EXPLORER_CLASSES:
                title = ctypes.create_unicode_buffer(1024)
                user32.GetWindowTextW(hwnd, title, 1024)
                found.append((hwnd, title.value))
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return found


def bring_to_front(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # Borrow focus permission from whatever window is in front right now (the browser).
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    me = kernel32.GetCurrentThreadId()
    attached = fg_thread and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, fg_thread, False)
    if user32.GetForegroundWindow() != hwnd:
        # Fallback: a tap of Alt counts as user input, which lets us take focus.
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        user32.SetForegroundWindow(hwnd)
    return user32.GetForegroundWindow() == hwnd


def open_folder_in_front(folder):
    """Show `folder` in File Explorer, in front of other windows. Returns True on success."""
    folder = os.path.normpath(str(folder))
    name = os.path.basename(folder)
    # Already open? Explorer titles are the folder name (or the full path, if that's turned on).
    for hwnd, title in explorer_windows():
        if title.lower() in (name.lower(), folder.lower()):
            return bring_to_front(hwnd)

    before = {h for h, _ in explorer_windows()}
    subprocess.Popen(["explorer.exe", folder])
    for _ in range(50):  # wait up to 5 s for the new window
        time.sleep(0.1)
        new = [h for h, _ in explorer_windows() if h not in before]
        if new:
            time.sleep(0.15)  # let it finish appearing
            return bring_to_front(new[0])
    return False
