"""真实窗口自检：设置页「存储与清理」卡片是否渲染、数据是否到位

用法：python tools/e2e_settings_probe.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import webview  # noqa: E402

from src.web.api import Api  # noqa: E402


api = Api()
print('overview:', api.get_storage_overview()['total_bytes'], 'bytes', flush=True)
for item in api.get_storage_overview()['items']:
    print(f"  {item['key']:<12} {item['bytes']:>10} B  {item['files']:>3} 个  "
          f"cleanable={item['cleanable']} 建议={item['recommended']}", flush=True)

window = webview.create_window('settings probe',
                              url=os.path.join(ROOT, 'src', 'web', 'static', 'nautical.html'),
                              js_api=api, width=1280, height=900)
# 复刻 main.py 的时序：建窗后立刻初始化（此时还拿不到句柄，靠重试）
api._window = window
api._init_edge_hide(window)


def after_start():
    # 等前端脚本挂载完成（首次加载 WebView2 冷启动会慢）
    ready = False
    for _ in range(20):
        time.sleep(1)
        try:
            ready = bool(window.evaluate_js("typeof navTo === 'function'"))
        except Exception:
            ready = False
        if ready:
            break
    print('navTo ready:', ready, flush=True)
    diag = window.evaluate_js("""
JSON.stringify({
  href: location.href,
  ready: document.readyState,
  title: document.title,
  navTo: typeof navTo,
  scripts: document.querySelectorAll('script').length,
  settings: !!document.getElementById('pageSettings'),
  card: !!document.getElementById('storageCard')
})
""")
    print('DIAG:', diag, flush=True)
    if ready:
        window.evaluate_js("navTo('settings')")
        time.sleep(3)
    out = window.evaluate_js("""
(function(){
  var card = document.getElementById('storageCard');
  if (!card) return 'NO_CARD';
  var summary = document.getElementById('storageSummary');
  var rows = document.querySelectorAll('#storageList label');
  var boxes = document.querySelectorAll('#storageList input[data-key]');
  var bar = document.getElementById('storageBar');
  return JSON.stringify({
    summary: summary ? summary.textContent : '',
    rows: rows.length,
    checkboxes: boxes.length,
    checked: Array.prototype.filter.call(boxes, function(b){return b.checked;}).length,
    barSegments: bar ? bar.children.length : 0
  });
})()
""")
    print('CARD:', out, flush=True)

    edge = window.evaluate_js("""
(function(){
  var card = document.getElementById('edgeCard');
  if (!card) return 'NO_EDGE_CARD';
  var t = document.getElementById('edgeHideToggle');
  var d = document.getElementById('edgeHideDelay');
  return JSON.stringify({
    exists: true,
    toggleDisabled: t ? t.disabled : null,
    checked: t ? t.checked : null,
    delay: d ? d.value : null,
    status: (document.getElementById('edgeStatus') || {}).textContent || ''
  });
})()
""")
    print('EDGE:', edge, flush=True)

    if '--clean' in sys.argv and ready:
        # 只勾章节解析缓存（可再生），验证 点击 → 后端 → 进度 整条链
        print('click:', window.evaluate_js("""
(function(){
  var boxes = document.querySelectorAll('#storageList input[data-key]');
  Array.prototype.forEach.call(boxes, function(b){ b.checked = (b.dataset.key === 'parse_cache'); });
  document.getElementById('storageCleanBtn').click();
  return 'clicked';
})()
"""), flush=True)
        for _ in range(20):
            time.sleep(0.5)
            txt = window.evaluate_js("document.getElementById('storageProgressText').textContent")
            if txt and '完成' in txt:
                break
        print('progress:', txt, flush=True)
        print('summary :', window.evaluate_js("document.getElementById('storageSummary').textContent"),
              flush=True)

    time.sleep(1)
    window.destroy()


webview.start(after_start)
