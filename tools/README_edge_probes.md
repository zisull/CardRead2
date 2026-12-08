# 贴边隐藏探针（临时诊断工具）

这组脚本用于验证「pywebview 能不能实现窗口贴边隐藏」，不参与产品构建。

## 直接可用（不依赖已回退的功能代码）

| 脚本 | 验证内容 |
|---|---|
| `edge_hide_demo.py` | **可肉眼验证的 demo**。实时显示状态机判定，右下角有手动缩回/展开按钮 |
| `probe_edge_move.py` | 窗口能否被移动、能否移出屏幕 |
| `probe_edge_bounds.py` | 窗口边框厚度、缩回 8px 是否真实可见 |
| `probe_edge_boot.py` | `create_window` 后多久能拿到句柄 |
| `probe_edge_offset.py` | `SetWindowPos` 坐标精度（实测 0px 偏差） |

```bash
.venv\Scripts\python.exe tools\edge_hide_demo.py
```

## 需要先恢复 src/core/edge_hide.py 才能跑

| 脚本 | 验证内容 |
|---|---|
| `probe_edge_chain.py` | 状态机全链路（注入鼠标坐标） |
| `probe_edge_real.py` | 真实鼠标环境（SetCursorPos） |

这两个从 git 历史取代码：

```bash
git show 1b5b722:src/core/edge_hide.py > src/core/edge_hide.py
```

## 实测结论

见桌面 `贴边隐藏-实测结论.md`。摘要：

- 窗口移动/移出屏幕/切可见区域：**全部可用**
- 无边框窗口边框厚度 **0px**，8px 把手真实可见
- 上次失效在集成层（4 个缺陷），非框架限制
