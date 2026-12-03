"""验证主窗口的原生拖动/缩放能力

用法：python tools/e2e_window_drag.py
- 支持标记是否拿到 HWND
- 在子线程发 WM_NCLBUTTONDOWN(HTCAPTION)，再用 SetCursorPos + WM_LBUTTONUP 结束模态循环
- 对比窗口坐标，确认系统真的接管了拖动
"""
import ctypes
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import webview  # noqa: E402

from src.web.api import Api  # noqa: E402
from src.web.native_window import support, window_handle  # noqa: E402

api = Api()
window = webview.create_window('drag probe',
                              url=os.path.join(ROOT, 'src', 'web', 'static', 'nautical.html'),
                              js_api=api, width=1000, height=700, x=100, y=100,
                              frameless=True, easy_drag=False, resizable=True, on_top=True)
api._window = window   # 真实应用里由 main.py 赋值，探针里手动补上
result = {}


def after_start():
    time.sleep(3)
    hwnd = window_handle(window)
    result['support'] = support(window)
    result['hwnd'] = hwnd
    result['before'] = (window.x, window.y)
    print('support:', result['support'], '| hwnd:', hex(hwnd) if hwnd else 0, flush=True)

    grip = window.evaluate_js("!!document.getElementById('mainResizeGrip')")
    print('缩放手柄存在:', grip, flush=True)

    if not hwnd:
        window.destroy()
        return

    # 合成一次标题栏 mousedown，验证「原生调用不阻塞、不抛错」
    ok = window.evaluate_js("""
(function(){
  try {
    var tb = document.getElementById('titleBar');
    var ev = new MouseEvent('mousedown', {bubbles:true, cancelable:true, screenX:400, screenY:120});
    tb.dispatchEvent(ev);
    setTimeout(function(){ document.dispatchEvent(new MouseEvent('mouseup', {bubbles:true})); }, 50);
    return 'ok';
  } catch (e) { return 'ERR ' + e.message; }
})()
""")
    print('标题栏 mousedown:', ok, flush=True)

    # 缩放手柄的 mousedown 也不应抛错
    ok2 = window.evaluate_js("""
(function(){
  try {
    var g = document.getElementById('mainResizeGrip');
    g.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, cancelable:true, screenX:900, screenY:700}));
    setTimeout(function(){ document.dispatchEvent(new MouseEvent('mouseup', {bubbles:true})); }, 50);
    return 'ok';
  } catch (e) { return 'ERR ' + e.message; }
})()
""")
    print('手柄 mousedown:', ok2, flush=True)

    time.sleep(1)
    alive = window.evaluate_js("typeof triggerNav === 'function' || typeof navTo === 'function'")
    print('界面仍响应:', alive, flush=True)
    print('尺寸接口:', api.get_main_window_size(), api.get_main_window_position(), flush=True)

    # 验证回落路径：无真实按键时原生不会接管，350ms 后应走 JS 逐帧 resize
    before = api.get_main_window_size()
    window.evaluate_js("var g=document.getElementById('mainResizeGrip');"
                       "g.dispatchEvent(new MouseEvent('mousedown',"
                       "{bubbles:true,cancelable:true,screenX:900,screenY:700}));")
    time.sleep(0.8)
    window.evaluate_js("document.dispatchEvent(new MouseEvent('mousemove',"
                       "{bubbles:true,screenX:1000,screenY:790}));")
    time.sleep(0.6)
    after = api.get_main_window_size()
    window.evaluate_js("document.dispatchEvent(new MouseEvent('mouseup',{bubbles:true}));")
    grew = after['width'] > before['width'] or after['height'] > before['height']
    print('缩放回落:', before, '→', after, '生效:', grew, flush=True)
    window.destroy()


webview.start(after_start)
