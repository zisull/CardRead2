"""WebView2 行为微调

pywebview 在 `webview.start(debug=False)` 时会把
`CoreWebView2Settings.AreDefaultContextMenusEnabled` 设成 False，
副作用是连输入框/文本域的原生右键（复制、粘贴、全选）都没了。
应用本身不需要调试菜单，但文本编辑需要系统菜单，所以窗口加载后单独把它打开。

前端 `js/shared/utils.js` 里有一道守卫：只在输入框、文本域、contenteditable 或
已有选中文字时放行原生菜单，其余地方的右键行为保持不变。
"""
import threading
import time

from loguru import logger

# CoreWebView2 是异步初始化的，窗口刚创建时拿不到，需要短轮询
# 早于 webview.start() 调用时窗口还没起来，轮询窗口要留够时间
_INIT_RETRIES = 60
_INIT_INTERVAL = 0.5


def _apply(window) -> bool:
    """在 UI 线程上打开原生右键菜单

    CoreWebView2 只能在创建它的 UI 线程访问，直接跨线程读属性会抛
    `CoreWebView2 can only be accessed from the UI thread`，所以要 Invoke。
    """
    native = getattr(window, 'native', None)
    if native is None:
        return False
    control = getattr(native, 'webview', None) or getattr(native, 'web_view', None)
    if control is None:
        return False

    result = {}

    def _set():
        try:
            core = control.CoreWebView2
            if core is None:
                result['ok'] = False
                return
            core.Settings.AreDefaultContextMenusEnabled = True
            result['ok'] = True
        except Exception as e:  # noqa: BLE001 - 记录后由调用方判断
            result['error'] = e

    try:
        from System import Action  # pythonnet 提供的委托类型
        control.Invoke(Action(_set))
    except Exception:
        # 拿不到 WinForms 委托时退回直接调用（非 EdgeChromium 后端）
        try:
            _set()
        except Exception as e:  # noqa: BLE001
            result['error'] = e

    if result.get('error') is not None:
        logger.debug(f"开启原生右键菜单失败: {result['error']}")
        return False
    return bool(result.get('ok'))


def enable_native_context_menu(window) -> None:
    """给窗口开启 WebView2 原生右键菜单（后台重试，不阻塞调用方）"""
    if window is None:
        return

    def _run():
        for _ in range(_INIT_RETRIES):
            if _apply(window):
                return
            time.sleep(_INIT_INTERVAL)
        logger.debug("原生右键菜单未开启（WebView2 未就绪或非 EdgeChromium 后端）")

    threading.Thread(target=_run, name='ctx-menu-tweak', daemon=True).start()
