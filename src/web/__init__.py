from .api import Api


def main():
    """惰性入口：import src.web.* 时不要顺带拉起 GUI 后端

    main.py 顶层 import webview / pythonnet，测试只覆盖 src.core 等纯逻辑，
    CI 不装这些 GUI 依赖；包初始化直接导入会让整个测试收集阶段失败。
    """
    from .main import main as _main
    return _main()


__all__ = ['Api', 'main']
