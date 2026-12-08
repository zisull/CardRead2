"""贴边隐藏真实环境实测 —— 真实鼠标位置（SetCursorPos）+ 真实 Win32 探针

与 probe_edge_chain.py 的区别：不再伪造鼠标，而是真的用 SetCursorPos 挪动光标，
走完整的 _Win32 探针路径（GetCursorPos / GetAsyncKeyState / GetWindowRect）。

这一步用来判断「上次为什么没效果」：
  · 若通过 -> 机制本身没问题，失败在集成层（设置未生效 / 句柄失效 / 调用点遗漏）
  · 若失败 -> 真实探针有问题，直接定位到具体函数

跑法：.venv/Scripts/python.exe tools/probe_edge_real.py
注意：会短暂移动你的鼠标，约 10 秒后恢复。
"""
import ctypes
import sys
import threading
import time
from ctypes import wintypes

import webview

sys.path.insert(0, '.')

user32 = ctypes.windll.user32
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010


def hwnd_of(window):
    native = getattr(window, 'native', None)
    if native is None:
        return 0
    for holder in (native, getattr(native, 'form', None)):
        if holder is None:
            continue
        try:
            h = holder.Handle
            h = int(h.ToInt64()) if hasattr(h, 'ToInt64') else int(h)
            if h:
                return h
        except Exception:
            continue
    return 0


def set_cursor(x, y):
    user32.SetCursorPos(int(x), int(y))


def run(window):
    from src.core.edge_hide import EdgeHideController, make_probe

    def p(m):
        print(m, flush=True)

    hwnd = 0
    for _ in range(40):
        hwnd = hwnd_of(window)
        if hwnd:
            break
        time.sleep(0.25)
    if not hwnd:
        p('[FAIL] 拿不到句柄')
        return
    p(f'[OK] 句柄 0x{hwnd:X}')

    probe = make_probe(hwnd)
    if probe is None:
        p('[FAIL] make_probe 返回 None')
        return

    # 打印探针读到的原始值，确认 GetCursorPos / GetWindowRect 是否正常
    p(f'[探针] rect={probe.rect()}')
    p(f'[探针] workarea={probe.workarea()}')
    p(f'[探针] cursor={probe.cursor()}')
    p(f'[探针] left_down={probe.left_down()}')

    ctl = EdgeHideController(probe=probe, enabled=False, delay_ms=600)
    ctl.start()

    rect = probe.rect()
    work = probe.workarea()
    width = rect[2] - rect[0]
    p(f'[INFO] width={width} work={work}')

    # ---- A: 真把窗口放到左边缘，真把鼠标放到窗口里 ----
    user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(0), work[0], rect[1],
                        0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.25)
    set_cursor(work[0] + 300, rect[1] + 200)   # 窗口内部
    time.sleep(0.15)

    ctl.enabled = True
    ctl.tick(now=time.monotonic() + 10, force=True)
    time.sleep(0.2)
    st = ctl.state()
    p(f'[A] 真实吸附 edge={st["edge"]} | {"通过" if st["edge"] == "left" else "失败"}')

    # ---- B: 鼠标真移开到远处，等它缩回 ----
    set_cursor(work[2] - 200, work[3] - 200)   # 右下角，远离窗口
    collapsed = False
    t0 = time.monotonic()
    for i in range(40):
        set_cursor(work[2] - 200, work[3] - 200)  # 每次重设，防止被别的东西挪走
        ctl.tick()
        if ctl.collapsed:
            collapsed = True
            break
        time.sleep(0.08)
    r = probe.rect()
    p(f'[B] 真实缩回={collapsed}，x={r[0]}（期望 {(work[0]-width+8)}）'
      f' | {"通过" if collapsed and abs(r[0]-(work[0]-width+8)) <= 3 else "失败"}')

    # ---- C: 鼠标真回到 8px 把手 ----
    set_cursor(work[0] + 3, r[1] + 200)
    expanded = False
    for i in range(15):
        set_cursor(work[0] + 3, r[1] + 200)
        ctl.tick()
        if not ctl.collapsed:
            expanded = True
            break
        time.sleep(0.08)
    r2 = probe.rect()
    p(f'[C] 真实唤回={expanded}，x={r2[0]}（期望 {work[0]}）'
      f' | {"通过" if expanded and abs(r2[0]-work[0]) <= 3 else "失败"}')

    # ---- D: 检查 left_down 是否误判（关键：无鼠标按下时应为 False） ----
    p(f'[D] left_down 当前值={probe.left_down()}（应为 False）')

    ctl.stop()
    set_cursor(work[2] // 2, work[3] // 2)


def main():
    window = webview.create_window(
        '真实探针', html='<h1 style="font:20px sans-serif">real probe</h1>',
        width=800, height=500, frameless=True, easy_drag=False,
    )

    def worker():
        try:
            run(window)
        except Exception as e:
            print(f'[ERROR] {e}', flush=True)
            import traceback
            traceback.print_exc()
        finally:
            time.sleep(0.3)
            try:
                window.destroy()
            except Exception:
                pass

    threading.Thread(target=worker, daemon=True).start()
    webview.start(debug=False)


if __name__ == '__main__':
    main()
