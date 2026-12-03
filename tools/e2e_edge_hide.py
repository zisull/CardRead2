"""贴边隐藏实机自检

不依赖真实拖拽：直接用物理像素摆好窗口位置，再驱动状态机，验证
吸附对齐 → 缩回只剩把手 → 鼠标进把手唤回。

用法：python tools/e2e_edge_hide.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import webview  # noqa: E402

from src.core.edge_hide import STRIP_WIDTH, make_probe  # noqa: E402
from src.web.api import Api  # noqa: E402
from src.web.native_window import window_handle  # noqa: E402

api = Api()
window = webview.create_window('edge probe',
                              url=os.path.join(ROOT, 'src', 'web', 'static', 'nautical.html'),
                              js_api=api, width=800, height=600, x=120, y=120)


def after_start():
    time.sleep(3)
    api._window = window
    hwnd = window_handle(window)
    probe = make_probe(hwnd)
    if probe is None:
        print('FAIL: 拿不到窗口句柄', flush=True)
        window.destroy()
        return

    ok = api._init_edge_hide(window)
    print('初始化:', ok, flush=True)
    print('状态:', api.get_edge_hide(), flush=True)

    work = probe.workarea()
    rect = probe.rect()
    width = rect[2] - rect[0]
    print('工作区:', work, '| 窗口宽:', width, flush=True)

    # 摆到「右边缘差 6px」的位置，模拟用户拖过去松手
    desired = work[2] - 6 - width
    probe.move_x(desired)
    time.sleep(0.4)

    api.set_edge_hide(True, 800)
    st = api.edge_hide_action('snap')
    print('吸附后:', st, flush=True)
    snapped = probe.rect()
    print('窗口右边缘 =', snapped[2], '工作区右边缘 =', work[2],
          '| 对齐:', abs(snapped[2] - work[2]) <= 1, flush=True)

    st2 = api.edge_hide_action('collapse')
    collapsed_rect = probe.rect()
    visible = collapsed_rect[2] - work[2]
    print('缩回后:', st2, '| 可见宽度 =', work[2] - collapsed_rect[0],
          '（期望', STRIP_WIDTH, '）', flush=True)

    # 模拟鼠标移到把手：直接调 expand（轮询探测在别处已验证）
    st3 = api.edge_hide_action('expand')
    expanded = probe.rect()
    print('唤回后:', st3, '| x =', expanded[0], '期望', work[2] - width, flush=True)

    # ── 轮询线程实测：真实鼠标位置驱动缩回与唤回 ──
    import ctypes
    user32 = ctypes.windll.user32
    api.set_edge_hide(True, 600)
    api.edge_hide_action('expand')
    time.sleep(0.3)

    user32.SetCursorPos(work[0] + 200, work[1] + 200)   # 鼠标移到左边远处
    time.sleep(1.2)                                     # 延迟 600ms + 余量
    mid = probe.rect()
    auto_collapsed = (work[2] - mid[0]) <= 16
    print('鼠标离开后自动缩回:', auto_collapsed, '| 可见宽度 =', work[2] - mid[0], flush=True)

    user32.SetCursorPos(work[2] - 3, mid[1] + 100)      # 移到把手上
    time.sleep(0.1)
    print('  光标读回 =', probe.cursor(), '| mid =', mid, flush=True)
    time.sleep(1.0)
    back = probe.rect()
    auto_expanded = abs(back[0] - (work[2] - width)) <= 2
    print('鼠标进把手自动唤回:', auto_expanded, '| x =', back[0], flush=True)

    # 关掉，确认能自愈
    api.set_edge_hide(False)
    time.sleep(0.3)
    print('关闭后:', api.get_edge_hide(), flush=True)
    window.destroy()


webview.start(after_start)
