# Minecraft 建造实验环境

这是 Windows 上的独立 Minecraft Java Edition 26.3 创造模式实验场。Overworld 的方块坐标范围是 Y=-64 至 Y=2031。Minecraft 与 RCON 仅监听本机。数据、运行时、存档和测试输出位于 `mcserver/lab/`。

## 启停和接管

在仓库根目录打开 PowerShell 7。

```powershell
# 初次安装。在同意 https://aka.ms/MinecraftEULA 后使用 -AcceptEula。
pwsh -NoProfile -File lab/setup.ps1 -AcceptEula
$labPython = '.\.venv\Scripts\python.exe'
& $labPython -X utf8 lab/lab.py start
& $labPython -X utf8 lab/lab.py status
node lab/dsh_desktop.mjs
```

用现有 PCL 启动原版 26.3，在「多人游戏 → 直接连接」加入 `127.0.0.1:25565`。DSH 使用已安装的 **DeepSeek Harness Desktop**。打开本工作区的新会话，选一个支持图片的已配置模型。接入脚本会在 Desktop 用户配置中追加一个 MCP 条目并保留备份。工具名为 `mcp__minecraft__server_status`、`mcp__minecraft__fill`、`mcp__minecraft__render` 等。如果运行中的 Desktop 没加载新条目，结束当前任务后正常退出并重开 Desktop。

大批量生成时，把体素按不会重叠的矩形切成文件。每个 `.npy` 是整数数组 `[x,y,z]`，索引对应同一份 JSON 方块调色板。默认跳过 `air`，只有明确需要清空实验区域时才使用 `--write-air`。

```powershell
& $labPython -X utf8 lab/batch.py path/to/tile.npy path/to/palette.json 0 100 0
```

单片最多 1,048,576 个体素，水平轴各不超过 128 方块。测试高频交错材质时应进一步缩小单片，保留每片返回的 JSON。发生超时或报错后，先读取该片现状再决定是否重试。工具调用超时可能发生在部分命令已经写入之后。渲染按区和高度分片，使用同一范围的多个旋转视图；整城尺寸的高密度渲染仍待测。

为同一条命令加 `--durable` 可启用持久任务。CLI 先输出带 `job_id` 的 JSON，然后等待任务结束。强制中断后，在同一个实验实例里用 ID 查询和续跑。续跑从存盘的计划读取，原始输入可移走。

```powershell
& $labPython -X utf8 lab/batch.py path/to/tile.npy path/to/palette.json 0 100 0 --durable
$jobId = '复制输出中的 job_id'
& $labPython -X utf8 lab/batch.py --status $jobId
& $labPython -X utf8 lab/batch.py --resume $jobId
# 要取消时在另一个 PowerShell 窗口执行
& $labPython -X utf8 lab/batch.py --cancel $jobId
```

两个入口都沿用 `--write-air` 语义。持久入口在区块内合并相邻同材质体素，并使用 `strict` 放置。围栏、墙和玻璃板的连接状态需写进调色板。同步入口继续自动处理连接。正常取消保留已写入的方块。强制中断后的续跑可重放最后未确认的一批。[持久任务语义](../docs/BUILD-JOBS.md)

断链与断电的恢复语义和实测数字也记在 [持久任务语义](../docs/BUILD-JOBS.md#lost-links-and-lost-power)。`& $labPython -X utf8 lab/job_outage_probe.py` 在独立世界上强行终止服务端两次（批中与保存窗口），并切断 RCON 链路一次，逐格核对续跑结果与票据集。

`& $labPython -X utf8 lab/batch_recovery_probe.py` 会用独立世界验证 1,048,576 格和 8 种材质。探针按 8×4×8 材质单元生成样本，在真实写入应答与检查点之间终止批量进程。它逐格核对中断后的世界和续跑后的世界，重启后再次核对票据。计时及原始应答保存在 `mcserver/maintainer-audit/batch-recovery-*/`。

## 存档

先正常停服，再导出或导入来源世界的完整文件夹。

```powershell
& $labPython -X utf8 lab/lab.py stop
& $labPython -X utf8 lab/lab.py export my-build-01
& $labPython -X utf8 lab/lab.py import-world 'C:\path\to\offline-save'
& $labPython -X utf8 lab/lab.py start
```

导出写入 `mcserver/lab/exports/my-build-01`，已有名称会报错。导入先在工作区制作并配置副本，再保留之前的实验世界至 `mcserver/lab/backups/`。来源必须处于离线状态，现有存档的模组、数据包兼容性和版本迁移需在副本中验证。导出后可复制到 26.3 客户端的 `saves` 中打开，保留 `datapacks/lab-height`，否则超高区块无法正确读取。

## 验收命令

仅在可丢弃的实验世界执行。写入测试会放置合成方块或远处基准体素，存档测试会停服并重启。

```powershell
python -m pytest -q
& $labPython -X utf8 lab/smoke.py --tiles 10 --report smoke
& $labPython -X utf8 lab/dsh_smoke.py
& $labPython -X utf8 lab/batch_probe.py --tiles 12 --report batch-mixed-online
& $labPython -X utf8 lab/job_outage_probe.py
& $labPython -X utf8 lab/save_smoke.py
& $labPython -X utf8 lab/render_probe.py wide --smoke-report smoke
& $labPython -X utf8 lab/render_probe.py tall
```

`dsh_smoke.py` 启动 DSH Headless 和回环地址上可预测的测试模型端点，核对 MCP 填充、通过 DSH PowerShell 工具调用 NumPy 批量写入、从存档读回及 PNG 进入模型请求。此测试无需模型账户。真实视觉复测时，在测试区放置四块不同颜色的方形，再让 Desktop 模型用 MCP 在另一片空地填充、用 `view=top` 渲染四色样本，并按象限报告收到的图片颜色。提交给模型的提示只包含坐标，核对时以返回 PNG 的实际像素为准。俯视图使用近似色表，检查纹理或细节时用 `view=iso`。见 [实测记录](RESULTS.md)。

城邦复刻的误差归因、隔离端口、透视与剖面参数、复现命令和两轮存档位置见 [工具链审查](TOOLCHAIN-AUDIT.md)。
