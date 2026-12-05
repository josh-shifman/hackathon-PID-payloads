"""Host the official MuJoCo simulate UI in the Windows workspace."""

import ctypes
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path


def dock(parent, signal):
    user = ctypes.windll.user32
    user.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.IsWindow.argtypes = [wintypes.HWND]
    user.MoveWindow.argtypes = [
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.BOOL,
    ]
    windows = []
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback
    def find_window(hwnd, _):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid():
            name = ctypes.create_unicode_buffer(256)
            user.GetClassNameW(hwnd, name, len(name))
            if name.value.startswith("GLFW") and user.IsWindowVisible(hwnd):
                windows.append(hwnd)
                return False
        return True

    while not windows:
        if not user.IsWindow(parent) or signal.with_suffix(".stop").exists():
            os._exit(0)  # The host closed while GLFW was starting.
        user.EnumWindows(find_window, 0)
        time.sleep(0.05)
    hwnd = windows[0]
    style = user.GetWindowLongW(hwnd, -16)
    user.SetWindowLongW(hwnd, -16, (style & ~0x80CF0000) | 0x40000000)
    user.SetParent(hwnd, parent)
    if user.GetParent(hwnd) != parent:
        signal.with_suffix(".error").write_text(
            "Windows could not dock the MuJoCo viewer.", encoding="utf-8"
        )
        user.PostMessageW(hwnd, 0x0010, 0, 0)
        return
    signal.write_text(str(hwnd), encoding="ascii")
    previous = None
    while user.IsWindow(hwnd):
        if not user.IsWindow(parent) or signal.with_suffix(".stop").exists():
            user.PostMessageW(hwnd, 0x0010, 0, 0)
            return
        rect = wintypes.RECT()
        user.GetClientRect(parent, ctypes.byref(rect))
        size = (max(1, rect.right), max(1, rect.bottom))
        if previous != size:
            user.MoveWindow(hwnd, 0, 0, *size, True)
            previous = size
        time.sleep(0.08)


def launch(scene, parent, signal, project=None):
    import mujoco
    import mujoco.viewer
    from bridge import RobotBridge, read_project
    from runtime.run_sim import UnoRuntime

    runtime = None
    try:
        if project:
            config, assets = read_project(Path(project))
            bridge = RobotBridge(scene, config, assets)
            model, data = bridge.model, bridge.data
            runtime = UnoRuntime(Path(project), config, assets)
            last_time = -1
            duty = 0

            def control(active, state):
                nonlocal runtime, last_time, duty
                if active is not model:
                    return
                if state.time < last_time:
                    runtime.close()
                    runtime = UnoRuntime(Path(project), config, assets)
                if state.time != last_time:
                    duty = runtime.advance(float(model.opt.timestep), bridge.distance())
                    last_time = state.time
                low, high = model.actuator_ctrlrange[bridge.actuator]
                state.ctrl[bridge.actuator] = low + duty * (high - low)

            mujoco.set_mjcb_control(control)
        else:
            model = mujoco.MjModel.from_xml_path(str(scene))
            data = mujoco.MjData(model)
        if parent and os.name == "nt":
            threading.Thread(target=dock, args=(parent, signal), daemon=True).start()
        mujoco.viewer.launch(
            model=model, data=data, show_left_ui=True, show_right_ui=True
        )
    except Exception as err:
        signal.with_suffix(".error").write_text(str(err), encoding="utf-8")
        raise
    finally:
        if runtime:
            mujoco.set_mjcb_control(None)
            runtime.close()
