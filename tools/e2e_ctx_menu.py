"""验证原生右键菜单：窗口层已开启 + 前端只在可编辑/有选区时放行

用法：python tools/e2e_ctx_menu.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import webview  # noqa: E402

from src.web.api import Api  # noqa: E402
from src.web.webview_tweaks import enable_native_context_menu  # noqa: E402

api = Api()
window = webview.create_window('ctx probe',
                              url=os.path.join(ROOT, 'src', 'web', 'static', 'nautical.html'),
                              js_api=api, width=1200, height=800)
# 和 main.py 一样：建窗后立刻调用（此时 WebView2 还没初始化，靠重试）
enable_native_context_menu(window)


def after_start():
    for _ in range(20):
        time.sleep(1)
        try:
            if window.evaluate_js("typeof navTo === 'function'"):
                break
        except Exception:
            pass

    # 1) 窗口层设置是否真的打开（CoreWebView2 只能从 UI 线程读，需 Invoke）
    from System import Action
    holder = {}

    def _read():
        try:
            holder['v'] = window.native.webview.CoreWebView2.Settings.AreDefaultContextMenusEnabled
        except Exception as e:
            holder['v'] = f'ERR {e}'

    for _ in range(10):
        window.native.webview.Invoke(Action(_read))
        if holder.get('v') is True:
            break
        time.sleep(0.3)
    print('AreDefaultContextMenusEnabled =', holder.get('v'), flush=True)

    window.evaluate_js("navTo('log')")
    time.sleep(2)

    # 2) 守卫：文本框放行、普通区域仍然拦截
    out = window.evaluate_js("""
(function(){
  function fire(el){
    var ev = new MouseEvent('contextmenu', {bubbles:true, cancelable:true});
    el.dispatchEvent(ev);
    return ev.defaultPrevented;
  }
  var ta = document.getElementById('logText');
  var input = document.getElementById('logSearch');
  var body = document.querySelector('#pageLog .log-hint');
  var preventedTa = fire(ta);
  var preventedInput = fire(input);
  // 有选中文字时应当放行
  ta.focus(); ta.setSelectionRange(0, 10);
  var preventedSel = fire(ta);
  var sel = window.getSelection();
  if (sel) sel.removeAllRanges();
  var preventedBody = fire(body);
  return JSON.stringify({
    textareaBlocked: preventedTa,
    inputBlocked: preventedInput,
    bodyBlocked: preventedBody,
    selectionClearedForBodyTest: preventedSel
  });
})()
""")
    print('GUARD:', out, flush=True)
    time.sleep(0.5)
    window.destroy()


webview.start(after_start)
