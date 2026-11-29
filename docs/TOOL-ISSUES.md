# 工具链缺陷记录（V6 开工前核查）

按交接要求，开工前先确认"当前实际连接的是优化后的版本"。核查结论：**当前连接的是优化前的旧版 MCP**，证据如下。

## 证据

| 项 | 观测 | 期望（`docs/AGENT-HANDOFF.md`） |
| --- | --- | --- |
| 仓库 HEAD | `3c4f8a9` 2026-11-28 03:57 "Benchmark and fault-test durable geometry saves"（含 `d7f8a4c` 03:15 正交列复用、`33fdec2` 03:25 首次写入按世界版本校验） | 与交接基线一致 ✔ |
| MCP 源码 mtime | `mcp_server.py` 03:17、`mc.py`/`jobs.py` 03:16、`worldview.py`/`isorender.py` 03:15 | 已更新 ✔ |
| **MCP 进程启动时间** | **2026-11-27 22:39:53**（`…\.venv\Scripts\python.exe -X utf8 -u …la…`），早于上述提交约 5 小时 | 应在提交后重启，加载新代码 ✘ |
| `render` 元数据 | 返回 `view/style/bounds/pixels/dimension`，**无 `world_revision`**（主实例与 audit 实例各测一次） | 应带 `world_revision` 以便图与版本绑定 ✘ |
| 正交视图纹理 | `view=south, style=textured` 返回 `"style": "palette"`（20×20×20 小范围也如此，排除大小因素） | 优化版正交支持纹理与深度遮挡 ✘ |
| `fill` / `place_blocks` 参数 | 当前工具 schema 无 `expected_revision` | 交接文档写明支持 ✘ |

结论：**进程仍是 22:39 启动的旧代码**。源码已更新，但宿主没有重启 MCP，所以能力与元数据都还是旧的。

## 影响

1. 无法满足"渲染证据与世界版本关联"——旧版不返回 `world_revision`，图无法与存档版本绑定。
2. 无法满足"写入前按 `expected_revision` 校验"——旧版不接受该参数，并发/过期写入的风险只能靠人工比对。
3. 正交取证继续被 palette 限制，纵深类结论只能靠 iso/perspective。

## 需要的外部动作

重启宿主会话（或让宿主重新拉起 MCP 子进程），使 `mcp_minecraft/mcp_server.py` 以当前 HEAD 加载。重启后我会用同样三项自检确认：`render` 返回 `world_revision`、正交 `textured` 生效、`fill` 接受 `expected_revision`。

## 记录规范

后续如再遇工具缺陷，一律记入本文件，附：时间、实例、工具名与参数、返回原文、以及可复现的最小命令。不修改 MCP 项目本身。

## 运行约束（非 MCP 缺陷，供后续施工遵守）

- **整城尺度的区块数**：2400×1300 的场地是 **12,382 个区块**，而 `forceload add` 单次上限 256 区块，整片一并加载会把服务端拖垮。首轮体量模型一次性 `loaded_area` 写入 2,500 万方块，服务端在处理中崩溃，未落盘的数据全部丢失（region 目录当时为空）。
- **正确做法**：按 400×400 的片写入，每片单独 forceload、写完后 `save-all flush`。改版后的写入器 24 片、10,236 条命令全部成功，`get_block` 读回确认。
- `style=palette` 在新版 `render` 被拒绝（`style must be textured or flat`）；`top` 视图请用 `flat` 或 `textured`。
