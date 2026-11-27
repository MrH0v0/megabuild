# 持久任务存盘基准

测试使用 Minecraft Java 26.3、Temurin 25 和独立世界。在同一条 RCON 连接上交替测量空刷、64 条命令写入一个或八个已就绪区块后的强制存盘，以及普通保存后立即强制存盘。各项 80 个样本，舍弃前 16 项预热。空刷仍然执行 Vanilla 的存档流程，因此脏区块与空刷的差值描述增量存档开销。

| 每次操作的中位耗时 | `sync-chunk-writes=true` | `sync-chunk-writes=false` |
| --- | ---: | ---: |
| 同连接 RCON 查询 | 0.404 ms | 0.395 ms |
| 空刷 `save-all flush` | 12.563 ms | 12.047 ms |
| 写入一个区块后强制存盘 | 34.877 ms | 34.274 ms |
| 写入八个区块后强制存盘 | 41.045 ms | 40.184 ms |
| 八区块普通保存 | 11.696 ms | 11.498 ms |
| 紧接普通保存进行强制存盘 | 11.820 ms | 12.404 ms |
| 两段式保存的配对合计 | 23.463 ms | 23.701 ms |

原百万方块基线共发送 14,470 次几何存盘，累计 262.159 秒。63 次额外票据存盘累计 1.747 秒。短样本中，脏区块相对于空刷增加约 22 至 28 毫秒，RCON 查询不足 0.5 毫秒。关闭 `sync-chunk-writes` 收益小于 1 毫秒，实验保留默认值。JFR 在当前 Windows 启动环境中无法稳定创建可写的记录仓库，表中根据实际操作做对照，尚无 JVM 方法级的压缩与文件同步分摊。

独立实例的 26.3 JAR 显示，Vanilla `SaveAllCommand` 保存玩家数据、所有已加载维度和 `level.dat`。脏区块路径复制区块数据，交给后台写入 NBT。强制路径还会处理待卸载区块，等待保存队列，并对 Region 文件执行 `FileChannel.force`。普通保存可以提前排队，但不能替代强制保存。调用链记录在 `save-checkpoint-tcdemfbl/vanilla-save-calls.txt`。

原始对照数据在 `mcserver/maintainer-audit/save-checkpoint-tcdemfbl/`，历史百万方块基线在 `mcserver/maintainer-audit/batch-precision-19br3kxr/random/report.json`。

真实随机短任务使用 65,536 个体素和 57,873 条命令。两个独立新世界中，直接强制存盘累计 32.100 秒。每次强制存盘前插入普通保存时，强制部分为 17.405 秒，普通保存另耗 10.597 秒，总计 28.002 秒。完整 CLI 时间从 59.774 秒变为 61.060 秒。两个世界重启后的逐格散列和票据均相同。短任务的 A/B 报告分别在 `batch-precision-d2efwhp7/random/report.json` 和 `batch-precision-qh9ju3_6/random/report.json`。

```powershell
& ./.venv/Scripts/python.exe -X utf8 lab/save_checkpoint_probe.py
& ./.venv/Scripts/python.exe -X utf8 lab/save_checkpoint_probe.py --recover sync-on
& ./.venv/Scripts/python.exe -X utf8 lab/save_checkpoint_probe.py --recover sync-on --staged
```

恢复探针使用与基线相同种子、八种材质和 128×64×128 体素。第 128 条命令应答后，分别在开始存盘前、强制存盘应答后而 SQLite 尚未提交时终止 Java 与批处理进程。两个故障都从第 64 条命令的持久检查点续跑。核对的是两次故障后的 Anvil 数据、百万方块及其一格边界、原有票据和重启后的票据。`--staged` 只给含新几何的检查点加普通保存，清理票据与续跑入口仍走原始流程。

| 强制终止时机 | SQLite 检查点 | Anvil 中已存下的命令及方块 | 重启票据 |
| --- | ---: | ---: | --- |
| 第 128 条应答，开始存盘前 | 64 | 前 64 条，66 格 | 原有两条和任务临时一条 |
| 第 128 条已强制存盘，SQLite 提交前 | 64 | 前 128 条，134 格 | 原有两条和任务临时一条 |
| 续跑完成并再次启动 | 926,038 | 1,048,576 格全部匹配，边界改写为零 | 仅原有两条 |

最后一次续跑执行 925,974 条命令和 14,469 次几何检查点，耗时 968.288 秒。两次强制终止、重新启动、重放和校验合计 1,036.680 秒。普通保存用 176.770 秒，强制几何存盘用 262.766 秒，合计 439.535 秒，比同尺寸历史直接存盘的 262.159 秒多约 177.4 秒。作业恢复与票据强制存盘另用 3.027 秒。实验保留默认的单次几何强制存盘与原检查点逻辑。提交包含可复用的耗时对照和故障探针，上游可以独立采用。

完整结果在 `mcserver/maintainer-audit/save-checkpoint-nvtapt7w/recovery.json`。读回 SHA-256 和历史同种子基线一致。服务端测试使用进程强制终止，物理断电与 Windows 磁盘缓存丢失未覆盖。

跨进程取消另在独立世界复验。第二个 MCP 进程在第 70 条应答后取消，作业落盘到 70，清理临时票据。续跑执行余下 90 条，重启后逐格核对 214 格和原有的三条票据。报告在 `mcserver/maintainer-audit/save-cancel-dgzjew8s/report.json`。额外运行的旧断链探针有一项断言失败，Java 仍运行时读到了检查点之后已经应答的一个方块。该探针的日志位于 `mcserver/maintainer-audit/jobs-20261128-035539/`。
