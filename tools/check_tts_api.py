"""检查 tts_test 回包结构与缓存统计（会真实合成一次短句）"""
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.web.api import Api  # noqa: E402

api = Api()

cfg = api.get_tts_config()
print('has_key:', cfg['has_key'], '| voice:', cfg['voice'], '| cache:', cfg['cache'])

r = api.tts_test()
print('tts_test success:', r.get('success'), r.get('error', ''))
seg = (r.get('segments') or [{}])[0]
print('segment keys:', sorted(seg.keys()))
print('url:', seg.get('url'))
if seg.get('url'):
    with urllib.request.urlopen(seg['url'], timeout=5) as resp:
        blob = resp.read()
    print('http fetch:', resp.status, len(blob), 'bytes | RIFF?', blob[:4])
print('cache after:', api.get_tts_config()['cache'])
