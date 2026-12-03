"""端到端自检：真实 Api 合成 → 回环 http 地址 → WebView2 播完

会真实调用一次小米接口（约 3~8 秒、消耗 1 次额度）。
用法：python tools/e2e_tts_play.py
"""
import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import webview  # noqa: E402

from src.web.api import Api  # noqa: E402

api = Api()
state = {'done': threading.Event(), 'result': None}


def synthesize():
    try:
        state['result'] = api.tts_synthesize('朗读链路自检。')
    except Exception as e:  # noqa: BLE001
        state['result'] = {'success': False, 'error': f'{type(e).__name__}: {e}'}
    finally:
        state['done'].set()


class Probe:
    def report(self, msg):
        print('[JS]', msg, flush=True)
        return True


HTML_HEAD = """<!doctype html><meta charset="utf-8"><body>
<p id="out">waiting</p>
<script>
const log = (m) => { document.getElementById('out').textContent = m; window.pywebview.api.report(m); };
"""

HTML_TAIL = """
</script></body>"""


def build_html(url):
    return HTML_HEAD + """
window.addEventListener('pywebviewready', () => {
const a = new Audio();
a.onloadedmetadata = () => log('loadedmetadata duration=' + a.duration.toFixed(2));
a.oncanplay = () => log('canplay readyState=' + a.readyState);
a.onerror = () => log('onerror code=' + (a.error && a.error.code));
a.onended = () => log('ENDED ok');
a.src = %s;
a.play().then(() => log('playing')).catch((e) => log('play rejected ' + e.name));
setTimeout(() => log('timeout readyState=' + a.readyState), 8000);
});
""" % repr(url) + HTML_TAIL


threading.Thread(target=synthesize, daemon=True).start()
state['done'].wait(timeout=120)

result = state['result'] or {}
print('synthesize:', result.get('success'), result.get('error', ''), flush=True)
segments = result.get('segments') or []
if not segments:
    sys.exit(1)
print('segments:', len(segments), '| url:', segments[0].get('url'), flush=True)

STATIC = os.path.join(ROOT, 'src', 'web', 'static')
probe_path = os.path.join(STATIC, '_e2e_tts.html')
with open(probe_path, 'w', encoding='utf-8') as f:
    f.write(build_html(segments[0]['url']))

try:
    webview.create_window('e2e tts', url=probe_path, js_api=Probe(), width=420, height=200)
    webview.start(debug=False)
finally:
    try:
        os.remove(probe_path)
    except OSError:
        pass
