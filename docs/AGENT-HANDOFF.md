# MCB 下游 Agent 交接

运行基线为 Minecraft Java Edition 26.3、Java 25、Python 3.11 与当前 MCB 分支。实验 Overworld 启用 `lab-height` 数据包后可写 Y=-64 至 Y=2031。坐标为绝对方块坐标，包围盒两端均包含，体素轴顺序为 `[x,y,z]`，高度沿 +Y。

## 接入和工作流

- 已配置的 Windows 实验实例用项目虚拟环境执行 `lab/lab.py mcp`，通过 stdio 接入。自建实例可直接执行 `mcp_minecraft/mcp_server.py`，将 `MC_SERVER_DIR` 指向目标服务端目录，将 `MC_DIR` 指向含对应客户端 JAR 的目录，并设置 `MC_VERSION`。先调用 `server_status` 核对版本、实例与在线状态。实验桥接的启动、停止、导入与导出参数见 [实验环境](../lab/README.md)。
- 用 `tools/list` 获取宿主实际暴露的工具和参数。常见握手版本为 `2025-11-25`，兼容 `2025-06-18`、`2025-03-26` 和 `2024-11-05`。采用 `2026-07-28` 的客户端使用 `server/discover` 或带协议元数据的请求。工具错误看 `result.isError` 和 `content`，协议错误看 JSON-RPC `error`。作业结果与渲染元数据是 `content` 中的 JSON 文本。渲染同时返回 `image/png` 内容块和服务器端文件路径，优先读取图片内容块。
- 先以整幅 `iso` 和 `top` 定位，再将检查框缩到具体结构进行高清观察。把稀疏几何保存成多个方块盒，把高熵材质切成不重叠的 NumPy 片。将 `job_id` 和生成参数写入自己的任务记录。持久作业完成且票据清理后，再读回关键坐标、渲染并停服导出完整存档。

## 建造与读取

下表的 **盒子** 是 `x1,y1,z1,x2,y2,z2` 六个整数。构造修改前可从同一精确包围盒取得 `world_revision` 并传入 `expected_revision`。

| 接口 | 参数与语义 |
| --- | --- |
| `fill` | 盒子、`block`、`mode=replace`、`replace_only?`、`expected_revision?`。模式为 `replace`、`keep`、`destroy`、`hollow`、`outline`。大盒拆成至多 32,768 格的原版命令，可一次加载许多区块。 |
| `place_blocks` | `blocks=[[x,y,z,"block"],...]`、`mode=replace`、`expected_revision?`。模式为 `replace`、`keep`、`destroy`。用于少量细节，坐标须为整数。同步接口会处理常见连接状态。 |
| `build_layers` | `x,y,z,legend,layers`。层自下向上，字符串行沿 +Z，字符沿 +X。未定义的 `.` 和空格跳过，显式映射到 `air` 可清空。 |
| `clone` | 源盒子、目标最低角 `dx,dy,dz`、`mode=replace`。还支持 `masked` 和 `move`。拆片复制需要目标与源分离。 |
| `job_start` | `operations` 为含 `from`、`block` 和可选 `to` 的列表，`expected_revision` 可选。`to` 省略时为单格。仅 Overworld，按序执行，跨区块及超大填充自动拆分，上限为拆分后 1,000,000 条放置命令。 |
| `job_status`、`job_cancel`、`job_resume` | `job_id` 为 32 位十六进制 ID。`job_list` 无参数，返回最近 20 个。 |
| `get_block` | `x,y,z,dimension?`。返回单格方块与存储的状态。 |
| `get_blocks` | 盒子、`mode=summary`、`limit=400`、`dimension=minecraft:overworld`。可用 `summary`、`list`、`layers`。盒子最多 8,000,000 格，`layers` 最多 40,000 格，`list` 返回上限可设 0–10,000。 |
| `run_command`、`run_commands` | 分别接收 `command` 与 `commands`。直接经 RCON 执行，遵循原版的命令长度和区块要求。它们绕过 MCB 的版本前置条件和作业票据协调。 |
| `server_status`、`server_start`、`server_stop`、`server_log` | 先查实例状态。`server_log` 可传 `lines` 和 `contains`。导出前正常停服，保留高空数据包。原始 MCB 的 `world_import`、`world_export` 用名称选取离线副本。Windows 实验桥接通过 CLI `import-world <path>` 导入，`world_export(save_name)` 输出至本地实验导出目录。 |
| `player_info`、`read_chat`、`say`、`datapack_write` | 可选 `name` 查询玩家视线和落点。聊天工具分别接收 `lines` 和 `message`。数据包写入接收 `pack,path,content,reload`，`path` 相对数据包的 `data/`，异步重载结果用 `server_log` 检查。 |

`job_start` 参数示例，每项对应一个盒子或单格。

```json
{"operations":[{"from":[0,1200,0],"to":[15,1201,15],"block":"minecraft:stone"},{"from":[0,1202,0],"block":"minecraft:quartz_slab[type=top]"}]}
```

同步 Python 入口为 `mc.place_array(x0,y0,z0,ids,palette,skip_air=True,fix=True,expected_revision=...)`。CLI 读取整数 `.npy` 和 JSON 字符串调色板。单片最多 **1,048,576** 个体素，X/Z 轴各最多 128 格，整个片的高度须落在实验范围内。默认跳过调色板中的 `air` 项。需要写入空气时加 `--write-air`。同步保持原有放置和连接逻辑，`--durable` 使用区块内合并与原版 `strict`，围栏、墙、玻璃板及特殊朝向可在调色板显式定义。基础方块 ID 可带状态，持久计划使用简洁的方块状态语法，方块实体数据需分别处理。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -X utf8 lab/batch.py tile.npy palette.json -32 1200 64 --durable
$jobId = '<首次输出中的 job_id>'
& $py -X utf8 lab/batch.py --status $jobId
& $py -X utf8 lab/batch.py --resume $jobId
& $py -X utf8 lab/batch.py --cancel $jobId
```

## 持久化、取消与并发

- 作业在配置的服务端目录下将计划、状态和票据租约写入 `.mcb-jobs/jobs.sqlite3`，绑定原世界的目录和身份。重启后仍用同实例、同世界及同作业 ID。恢复所需的命令已在 SQLite 内，原始 NumPy 文件可以移走。交付存档本身时先结清任务票据，随后导出世界和数据包。
- `checkpoint` 是按命令计数的持久前缀，每批至多 64 条，强制保存应答以及该批已释放票据的持久清理之后才推进。`pending_until` 是可能未确认的批尾，`ticket_cleanup_pending` 表示租约仍在。相邻批可以复用同一区块票据。进程中断后磁盘可能已经包含部分未确认命令，续跑以 `strict` 重放，原有外部票据保留。
- 运行态为 `running` 或 `cancelling`，其余可见状态包括 `ready`、`cancelled`、`interrupted`、`failed`、`completed`。取消跨进程可见，已发送命令可以完成，随后保存已应答前缀并清理票据。连续单格命令最长每 4 条或在 5 ms 后的下一个命令边界检查取消，填充前也检查。硬杀 MCP 或 Java 后检查状态、恢复同世界，再 `job_resume`。不同版本对断链可能报告 `interrupted` 或 `failed`，两者都应读取 `error` 和租约，确认原因后恢复原作业。
- 写入和渲染遵守 MCB 实例锁，活动写入可能返回忙，尤其是长作业期间。游戏内编辑和直接 RCON 可以绕过锁。不要为重试单个工具调用而重复提交整份计划。同步接口发生错误时可能已有部分写入。持久化确认涵盖已实测的进程强制终止，物理断电和磁盘缓存丢失未测试。
- `expected_revision` 为 64 位十六进制。写入的最小包围盒须等于预览框，NumPy 使用完整片的边界，维度为 Overworld。它检查相交区块的已存档状态，范围外同区块的修改也可能使版本失效。持久任务只在首次写入前检查一次，之后按原计划续跑。冲突应重新渲染、核对后再用新版本提交。

## 渲染

`render` 接收盒子、`view=iso`、`style=textured`、`max_px=1400`、`rotation=0`、`dimension=minecraft:overworld` 和可选的 `camera`。`max_px` 可取 1–2048，`rotation` 仅用于等距，按 4 个方向循环。

| 视图 | 能力与上限 |
| --- | --- |
| `iso` | 稀疏区块段投影，支持纹理及平涂，共享透明深度合成。可用客户端 JAR 的方块纹理，资源缺失时返回调色板。大跨度会缩小原有相对距离，细线可能在整幅取景里消失。 |
| `top` | 最高可见方块的调色板地图，水平面积最多 12,000,000 列。会遮住屋顶下和树冠下的结构。 |
| `north`、`south`、`east`、`west` | 方向表示观察者所在侧。可用纹理、平涂、深度遮挡与跨区块透明合成。投影的水平格数乘高度、再乘 4，须不超过 12,000,000。缩小 `max_px` 无法跨过这项检查。观察轴两端相等时得到单层剖面。 |
| `perspective` | 调色板、16:9、宽度最多 960 像素。`camera.position` 为眼睛坐标，`camera.target` 为注视点，`fov` 为 20–110°，默认 70°，`max_distance` 为 1–512 格，默认 256。相机可达范围内最多 64,000,000 个实际索引元素，混合区块段占用较多，纯色段紧凑表示。 |

返回元数据中的 `style` 表示实际样式，`bounds`、`pixels`、`dimension` 和 `world_revision` 用来记录取景结果。在线渲染先强制保存，再对读取区块做内容校验。并发变化会返回可重试错误。四向立面用相同范围、方向、分辨率及纹理资源重渲染时可以复用未变化的列，命中时可见 `incremental` 字段。进程内缓存最多 8 个视图，额外内存约 64 MiB，等距和透视重算每帧。

纹理来自本机安装的客户端 JAR。渲染器近似楼梯、半砖和常见透明方块，复杂方块模型、方块实体、资源包、真实光照及流体效果以客户端为准。世界切片可以指定维度，上述高空范围和建造验证只覆盖实验 Overworld。Anvil 外置区块和 LZ4 压缩暂无支持。更大稀疏包围盒可以观察，实际占用区块、可见面密度和输出清晰度仍决定耗时及内存。

## 已知性能基线

同一台 Windows 电脑的 26.3 独立实例，每组为 128×64×128、1,048,576 格、八种材质的持久任务。括号内的尺寸为同材质单元。不同日期和工作分支快照下的单次结果可作容量估计。

| 材质分布 | 放置命令 | 规划 | RCON 放置 | 几何存盘 | 额外票据存盘 | CLI 总耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 8×4×8 | 3,822 | 0.171 s | 3.043 s | 3.598 s | 3.612 s | 13.08 s |
| 4×2×4 | 29,726 | 0.649 s | 12.095 s | 23.393 s | 3.860 s | 54.94 s |
| 逐格随机 | 926,038 | 16.779 s | 261.738 s | 262.159 s | 1.747 s | 733.03 s |

两组粗材质证据见本地审计目录下的 `batch-precision-4890n9vc`，逐格随机见 `batch-precision-19br3kxr`。CLI 时间还含区块加载、SQLite 等开销。几何结构尽量以方块盒表达，同尺寸的随机材料成本可相差数十倍。详细存盘恢复及渲染基准见 [存盘实测](SAVE-CHECKPOINTS.md) 和 [稀疏渲染与状态审查](SPARSE-RENDER.md)。

## 3200×1600 格高空稀疏实测

测试基于干净的 MCB `3c4f8a9` 和真实 26.3 服务端，通过 MCP stdio 驱动。五根通用几何柱的实际包围盒为 `[-1600,80,-288]` 至 `[1599,1679,287]`，宽 3200 格、高 1600 格、深 576 格。Anvil 逐区块统计为 **357,522 个非空气方块**，占 29.49 亿格包围盒约 0.012%。27 条实际放置命令建成，含加载和存盘共 7.20 秒。

| 取景 | 实际样式 | PNG 像素 | 单次 MCP 耗时 |
| --- | --- | ---: | ---: |
| 全幅等距 | 纹理 | 2048×1968 | 12.32 s |
| 全幅俯视 | 调色板 | 2048×368 | 13.19 s |
| 全幅东立面 | 纹理 | 737×2048 | 15.33 s |
| Y=1648–1679 局部等距 | 纹理 | 1280×1664 | 0.36 s |
| 相同局部透视 | 调色板 | 960×540 | 2.90 s |
| 编辑后相同局部等距 | 纹理 | 1280×1664 | 0.27 s |

三张全幅 PNG 返回相同的 `world_revision`。整幅等距能辨认全部五柱，局部纹理可辨认透明玻璃与半砖。南立面需 `3200 × 1600 × 4 = 20,480,000` 个中间画布像素，触发 12,000,000 上限。东立面沿 Z 只有 576 格，能一次生成。需要全高南或北立面时，可沿 X 分成宽度至多 1875 格的取景。另外，整幅 `get_blocks` 被 8,000,000 格限制拒绝，实际计数使用离线 Anvil 的稀疏统计。

批量计划对五个区域各改 48 格。第 73 条应答后强制终止 Java 和 MCP，Anvil 只保留检查点 64 对应的修改。运行时有两张临时票据，Java 重启后保留已保存的一张。新 MCP 进程从同一作业恢复，执行 176 条命令，其中 9 条是重放。恢复写入约 1.00 秒，最终核对 240 个目标坐标全部正确。再启服只剩原有两张票据，局部渲染的版本号与 PNG 均发生变化。建造、观察、强制重启、恢复与最终验收合计 **106.33 秒**。

同一干净基线通过 107 项自动测试。原始结果与图片保存在 [独立测试报告](../mcserver/maintainer-audit/large-sparse-btxgeu_a/report.json)、[全幅等距](../mcserver/maintainer-audit/large-sparse-btxgeu_a/full-iso.png)、[高空局部](../mcserver/maintainer-audit/large-sparse-btxgeu_a/detail-iso.png) 和 [编辑后局部](../mcserver/maintainer-audit/large-sparse-btxgeu_a/detail-after.png)。

复跑命令如下，探针会启动独立 JVM，使用动态本机端口，并强制终止本探针自己的 JVM 与 MCP 进程。

```powershell
& ./.venv/Scripts/python.exe -X utf8 lab/large_sparse_probe.py
```
