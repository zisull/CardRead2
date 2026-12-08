"""贴边隐藏 · 可肉眼验证的演示与诊断程序

这不是产品代码，是一个能让你亲手拖、亲眼看的最小实验件。
窗口里实时显示状态机的每一个判定输入和结果，拖一下就知道哪一步断了。

用法：
    .venv/Scripts/python.exe tools/edge_hide_demo.py

操作：
    1. 按住窗口任意位置拖动（走系统原生拖动，跟手）
    2. 把窗口拖到屏幕最左边或最右边，松手 → 应吸附并记住 side
    3. 鼠标移开窗口 1 秒 → 应缩回，只留 8px
    4. 鼠标移到那 8px 上 → 应立即展开
    5. 面板上能看到 edge / collapsed / rect / 判定原因

右下角有「手动缩回/展开」按钮，可直接验证移动能力，不依赖鼠标判定。
"""
import ctypes
import sys
import threading
import time
from ctypes import wintypes

import webview

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
MONITOR_DEFAULTTONEAREST = 0x00000002
VK_LBUTTON = 0x01

user32 = ctypes.windll.user32

SNAP_MARGIN = 12
STRIP = 8
TICK = 0.05


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ('cbSize', wintypes.DWORD),
        ('rcMonitor', wintypes.RECT),
        ('rcWork', wintypes.RECT),
        ('dwFlags', wintypes.DWORD),
    ]


def rect_of(hwnd):
    r = wintypes.RECT()
    if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
        return None
    return (r.left, r.top, r.right, r.bottom)


def workarea_of(hwnd):
    hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(wintypes.HMONITOR(hmon), ctypes.byref(info)):
        return None
    w = info.rcWork
    return (w.left, w.top, w.right, w.bottom)


def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return (pt.x, pt.y)


def left_down():
    return bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)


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


PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
* { box-sizing: border-box; margin: 0; }
html, body { height: 100%; overflow: hidden;
  font: 13px/1.7 "Consolas", "Microsoft YaHei", monospace;
  background: #14161c; color: #d6dae3; user-select: none; }
body { display: flex; flex-direction: column;
  border: 2px solid #2f4a6d; border-radius: 10px; }
#bar { -webkit-app-region: drag; padding: 10px 14px;
  background: linear-gradient(180deg,#1c2230,#161a24);
  border-bottom: 1px solid #26303f; display: flex;
  justify-content: space-between; align-items: center; }
#bar b { color: #6fa8dc; letter-spacing: .5px; }
#hint { color: #6b7686; font-size: 11px; }
#body { flex: 1; padding: 12px 14px; display: grid;
  grid-template-columns: 1fr 1fr; gap: 8px 16px; align-content: start; }
.k { color: #7d8798; }
.v { color: #e6ebf2; font-weight: 700; }
.ok { color: #6fcf97; }
.bad { color: #eb7a7a; }
#why { grid-column: 1 / -1; margin-top: 6px; padding: 8px 10px;
  background: #1a2030; border-left: 3px solid #3d5a80;
  border-radius: 4px; color: #b8c4d4; }
#btns { grid-column: 1 / -1; display: flex; gap: 8px; margin-top: 8px; }
button { -webkit-app-region: no-drag; flex: 1; padding: 8px;
  background: #223047; color: #cfe0f5; border: 1px solid #35507a;
  border-radius: 6px; cursor: pointer; font: inherit; }
button:hover { background: #2b3d5c; }
button:active { background: #1a2637; }
</style></head><body>
<div id="bar"><b>贴边隐藏 · 实时诊断</b><span id="hint">拖到屏幕左右边缘</span></div>
<div id="body">
  <div><span class="k">edge</span> <span class="v" id="edge">—</span></div>
  <div><span class="k">collapsed</span> <span class="v" id="coll">—</span></div>
  <div><span class="k">rect</span> <span class="v" id="rect">—</span></div>
  <div><span class="k">work</span> <span class="v" id="work">—</span></div>
  <div><span class="k">cursor</span> <span class="v" id="cur">—</span></div>
  <div><span class="k">左键按下</span> <span class="v" id="ld">—</span></div>
  <div><span class="k">距左/右边</span> <span class="v" id="dist">—</span></div>
  <div><span class="k">触发判定</span> <span class="v" id="gate">—</span></div>
  <div id="why">等待数据…</div>
  <div id="btns">
    <button onclick="pywebview.api.do_collapse()">手动缩回</button>
    <button onclick="pywebview.api.do_expand()">手动展开</button>
  </div>
</div>
<script>
function paint(d) {
  document.getElementById('edge').textContent = d.edge || '—';
  document.getElementById('edge').className = 'v ' + (d.edge ? 'ok' : '');
  const coll = document.getElementById('coll');
  coll.textContent = d.collapsed ? '是' : '否';
  coll.className = 'v ' + (d.collapsed ? 'ok' : '');
  document.getElementById('rect').textContent = d.rect || '—';
  document.getElementById('work').textContent = d.work || '—';
  document.getElementById('cur').textContent = d.cursor || '—';
  const ld = document.getElementById('ld');
  ld.textContent = d.left_down ? '是（暂停判定）' : '否';
  ld.className = 'v ' + (d.left_down ? 'bad' : 'ok');
  document.getElementById('dist').textContent = d.dist || '—';
  const gate = document.getElementById('gate');
  gate.textContent = d.gate || '—';
  gate.className = 'v ' + (d.gate_ok ? 'ok' : 'bad');
  document.getElementById('why').textContent = d.why || '';
}
</script></body></html>"""


class Demo:
    def __init__(self):
        self.window = None
        self.hwnd = 0
        self.edge = None
        self.collapsed = False
        self.locked_work = None
        self.hold_x = 0          # 展开状态下的 x，用于还原
        self.manual_hold = False  # 手动模式，暂停自动判定
        self._stop = threading.Event()
        self._last_paint = 0

    # ---- 生命周期 ----
    def wait_hwnd(self):
        for _ in range(40):
            h = hwnd_of(self.window)
            if h:
                self.hwnd = h
                return True
            time.sleep(0.25)
        return False

    def start(self):
        if not self.wait_hwnd():
            self.paint({'why': '拿不到窗口句柄，功能无法工作', 'gate_ok': False})
            return
        threading.Thread(target=self._loop, name='demo-loop', daemon=True).start()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:
                print(f'[tick 异常] {e}', flush=True)
            time.sleep(TICK)

    # ---- 移动 ----
    def move_to_x(self, x):
        r = rect_of(self.hwnd)
        if not r:
            return False
        ok = user32.SetWindowPos(
            wintypes.HWND(self.hwnd), wintypes.HWND(0), int(x), int(r[1]), 0, 0,
            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
        return bool(ok)

    def expanded_x(self, rect, work, edge):
        w = rect[2] - rect[0]
        return work[0] if edge == 'left' else work[2] - w

    def collapsed_x(self, rect, work, edge):
        w = rect[2] - rect[0]
        return work[0] - w + STRIP if edge == 'left' else work[2] - STRIP

    # ---- 手动 ----
    def do_collapse(self):
        if not self.hwnd:
            return
        if not self.edge:
            # 手动模式下没有 edge，按当前靠得更近的一侧算
            r, w = rect_of(self.hwnd), workarea_of(self.hwnd)
            if r and w:
                self.edge = 'left' if (r[0] - w[0]) <= (w[2] - r[2]) else 'right'
                self.locked_work = w
        if not self.edge:
            return
        r = rect_of(self.hwnd)
        work = self.locked_work or workarea_of(self.hwnd)
        if r and work:
            self.hold_x = r[0]
            self.move_to_x(self.collapsed_x(r, work, self.edge))
            self.collapsed = True
            self.manual_hold = True
        return True

    def do_expand(self):
        if not self.hwnd:
            return
        r = rect_of(self.hwnd)
        work = self.locked_work or workarea_of(self.hwnd)
        if r and work and self.edge:
            self.move_to_x(self.expanded_x(r, work, self.edge))
            self.collapsed = False
            self.manual_hold = False
        return True

    # ---- 主判定 ----
    def tick(self):
        if not self.hwnd:
            return
        rect = rect_of(self.hwnd)
        work = workarea_of(self.hwnd)
        cur = cursor_pos()
        ld = left_down()
        if not rect or not work:
            return

        w = rect[2] - rect[0]
        d_left = abs(rect[0] - work[0])
        d_right = abs(work[2] - rect[2])

        info = {
            'rect': f'{rect[0]},{rect[1]}  ({w}×{rect[3]-rect[1]})',
            'work': f'{work[0]},{work[1]} → {work[2]},{work[3]}',
            'cursor': f'{cur[0]},{cur[1]}',
            'left_down': ld,
            'dist': f'左 {d_left}px / 右 {d_right}px（阈值 {SNAP_MARGIN}）',
        }

        # 按住左键：完全让路
        if ld:
            info.update(edge=self.edge, collapsed=self.collapsed,
                        gate='暂停：鼠标按着', gate_ok=False,
                        why='拖动/点选期间不做任何贴边判断，松手后才会继续。')
            self._paint_throttled(info)
            return

        if self.manual_hold:
            info.update(edge=self.edge, collapsed=self.collapsed,
                        gate='手动模式（暂停自动判定）', gate_ok=True,
                        why='你点了「手动缩回」，自动判定已暂停。点「手动展开」恢复。')
            self._paint_throttled(info)
            return

        # 缩回状态：只看光标是否碰到把手
        if self.collapsed:
            wk = self.locked_work or work
            if self.edge == 'left':
                hit = cur[0] <= wk[0] + STRIP + 4 and rect[1] <= cur[1] <= rect[3]
            else:
                hit = cur[0] >= wk[2] - STRIP - 4 and rect[1] <= cur[1] <= rect[3]
            if hit:
                self.move_to_x(self.expanded_x(rect, wk, self.edge))
                self.collapsed = False
                info.update(gate='命中把手 → 展开', gate_ok=True,
                            why=f'光标 x={cur[0]} 落在 {STRIP}px 把手内，已展开。')
            else:
                info.update(gate='等待命中把手', gate_ok=False,
                            why=f'已缩回。把手在 {"左" if self.edge=="left" else "右"}侧 '
                                f'{STRIP}px 内，把鼠标移过去就会弹出。')
            info.update(edge=self.edge, collapsed=self.collapsed)
            self._paint_throttled(info)
            return

        # 展开状态：判断是否贴边
        if not self.edge:
            if d_left <= SNAP_MARGIN:
                self.edge = 'left'
                self.locked_work = work
                self.move_to_x(work[0])
                info.update(gate='吸附左侧', gate_ok=True,
                            why=f'距左边 {d_left}px ≤ {SNAP_MARGIN}px，已吸附。'
                                f'把鼠标移开窗口 1 秒会缩回。')
            elif d_right <= SNAP_MARGIN:
                self.edge = 'right'
                self.locked_work = work
                self.move_to_x(work[2] - w)
                info.update(gate='吸附右侧', gate_ok=True,
                            why=f'距右边 {d_right}px ≤ {SNAP_MARGIN}px，已吸附。')
            else:
                info.update(gate='窗口不在边缘', gate_ok=False,
                            why=f'窗口离边缘太远（左 {d_left}px / 右 {d_right}px，'
                                f'阈值 {SNAP_MARGIN}px）。把它拖到屏幕最左或最右再松手。')
            info.update(edge=self.edge, collapsed=self.collapsed)
            self._paint_throttled(info)
            return

        # 已吸附：光标离开窗口 1 秒就缩回
        inside = (rect[0] <= cur[0] <= rect[2] and rect[1] <= cur[1] <= rect[3])
        if inside:
            self._outside_since = None
            info.update(edge=self.edge, collapsed=False,
                        gate='已吸附，光标在窗口内', gate_ok=True,
                        why='光标移出窗口后开始计数，1 秒后缩回。')
        else:
            if not hasattr(self, '_outside_since') or self._outside_since is None:
                self._outside_since = time.monotonic()
            elapsed = time.monotonic() - self._outside_since
            if elapsed >= 1.0:
                wk = self.locked_work or work
                self.move_to_x(self.collapsed_x(rect, wk, self.edge))
                self.collapsed = True
                self._outside_since = None
                info.update(gate='已缩回', gate_ok=True,
                            why=f'光标离开 {elapsed:.2f}s，已缩回到 {STRIP}px 把手。')
            else:
                info.update(gate=f'离开窗口 {elapsed:.2f}s / 1.0s', gate_ok=True,
                            why='继续移开鼠标，1 秒后会缩回。')
        info.update(edge=self.edge, collapsed=self.collapsed)
        self._paint_throttled(info)

    def _paint_throttled(self, info):
        now = time.monotonic()
        if now - self._last_paint < 0.12:
            return
        self._last_paint = now
        self.paint(info)

    def paint(self, info):
        import json
        try:
            self.window.evaluate_js(f'paint({json.dumps(info, ensure_ascii=False)})')
        except Exception:
            pass


def main():
    demo = Demo()

    class Api:
        def do_collapse(self):
            return demo.do_collapse()

        def do_expand(self):
            return demo.do_expand()

    # inline html= 在 WebView2 下可能只渲染出背景色，写成文件用 url= 加载更稳
    import os
    import tempfile
    page_path = os.path.join(tempfile.gettempdir(), 'cardread_edge_demo.html')
    with open(page_path, 'w', encoding='utf-8') as f:
        f.write(PAGE)

    window = webview.create_window(
        '贴边隐藏诊断', url=page_path, js_api=Api(),
        width=520, height=380, frameless=True, easy_drag=False,
        background_color='#14161c',
    )
    demo.window = window

    def boot():
        demo.start()

    threading.Thread(target=boot, daemon=True).start()
    webview.start(debug=False)


if __name__ == '__main__':
    main()
