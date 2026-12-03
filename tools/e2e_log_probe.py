"""日志页自检：按级别着色 + 底色跟随主题 + 原生框选不被拦截

用法：python tools/e2e_log_probe.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import webview  # noqa: E402

from src.web.api import Api  # noqa: E402

api = Api()
window = webview.create_window('log probe',
                              url=os.path.join(ROOT, 'src', 'web', 'static', 'nautical.html'),
                              js_api=api, width=1200, height=860)


def after_start():
    for _ in range(20):
        time.sleep(1)
        try:
            if window.evaluate_js("typeof navTo === 'function'"):
                break
        except Exception:
            pass
    window.evaluate_js("navTo('log')")
    time.sleep(2)

    info = window.evaluate_js("""
(function(){
  var view = document.getElementById('logView');
  var cs = view ? getComputedStyle(view) : null;
  var root = getComputedStyle(document.documentElement);
  var lines = document.querySelectorAll('#pageLog .log-line');
  var levels = {};
  Array.prototype.forEach.call(lines, function(l){
    var c = l.className.replace('log-line','').trim() || 'none';
    levels[c] = (levels[c] || 0) + 1;
  });
  return JSON.stringify({
    lines: lines.length,
    levels: levels,
    bg: cs ? cs.backgroundColor : '',
    themeInputBg: root.getPropertyValue('--input-bg').trim(),
    color: cs ? cs.color : '',
    oldTextarea: !!document.getElementById('logText')
  });
})()
""")
    print('RENDER:', info, flush=True)

    # 关键：mousedown 不能被拦截（之前框选不自由就是被 preventDefault 掉了）
    blocked = window.evaluate_js("""
(function(){
  var line = document.querySelector('#pageLog .log-line');
  if (!line) return 'no-line';
  var ev = new MouseEvent('mousedown', {bubbles:true, cancelable:true});
  line.dispatchEvent(ev);
  return ev.defaultPrevented;
})()
""")
    print('mousedown 被拦截:', blocked, flush=True)

    sel = window.evaluate_js("""
(function(){
  var lines = document.querySelectorAll('#pageLog .log-line');
  if (lines.length < 2) return 'too-few';
  var r = document.createRange();
  r.setStart(lines[0], 0);
  r.setEnd(lines[1], lines[1].childNodes.length);
  var s = window.getSelection();
  s.removeAllRanges(); s.addRange(r);
  return s.toString().length;
})()
""")
    print('跨行选中字符数:', sel, flush=True)

    colors = window.evaluate_js(r'''
(function(){
  renderLogs([
    {time:'2026-12-03 12:00:00', level:'ERROR', message:'示例错误'},
    {time:'2026-12-03 12:00:01', level:'WARNING', message:'示例警告'},
    {time:'2026-12-03 12:00:02', level:'DEBUG', message:'示例调试'},
    {time:'2026-12-03 12:00:03', level:'INFO', message:'示例信息'}
  ]);
  function pick(sel, prop){
    var el = document.querySelector(sel);
    return el ? getComputedStyle(el)[prop] : 'missing';
  }
  var root = getComputedStyle(document.documentElement);
  return JSON.stringify({
    errorMsg: pick('#pageLog .log-line.lvl-error .log-msg', 'color'),
    errorBg: pick('#pageLog .log-line.lvl-error', 'backgroundColor'),
    warnLvl: pick('#pageLog .log-line.lvl-warn .log-lvl', 'color'),
    warnBg: pick('#pageLog .log-line.lvl-warn', 'backgroundColor'),
    debugMsg: pick('#pageLog .log-line.lvl-debug .log-msg', 'color'),
    infoMsg: pick('#pageLog .log-line.lvl-info .log-msg', 'color'),
    themeWarning: root.getPropertyValue('--warning').trim(),
    themeFg3: root.getPropertyValue('--fg3').trim()
  });
})()
''')
    print('COLORS:', colors, flush=True)

    window.evaluate_js("copyLogText()")
    time.sleep(1)
    print('TOAST:', window.evaluate_js(
        "(document.querySelector('.toast') || {}).textContent || '(no toast)'"), flush=True)

    time.sleep(0.5)
    window.destroy()


webview.start(after_start)
