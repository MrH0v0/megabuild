# 工具与运行约束记录（V7 期间新增，未修改 MCB 源码）

## 1. MCP 启动器把堆固定成 4 G，本世界起不来负载写入

- 位置：`mcp_minecraft/mc.py` `_start()` → `java -Xms1G -Xmx4G`，且 stdout/stderr 指向 `DEVNULL`。
- 现象：整城写入进行到后段时服务端进程直接消失，`logs/latest.log` 无 OOM、无 crash-report、
  无 `Stopping server`（因为 stderr 被丢掉了）。表现只是 RCON `WinError 10054`。
- 本世界 `lab-height` 把维度拉到 Y −64..2031，每区块 **131 个 section**；写入时同时加载
  数百区块 + 光照更新，4 G 不够。
- 绕过（不改源码）：`build/v7/server.py` 自己拼 classpath（`mcserver/lab/server/libraries` 全部 jar
  + `mcserver/lab/minecraft/versions/26.3/26.3.jar`）与 java（`mcserver/lab/java25/...`），
  用 `-Xmx12G` 起服，日志写 `build/v7/server.log`。用 12 G 后连续 3 次 9–10 万条写入未再掉服。
- 建议给工具链：把 `-Xmx` 做成环境变量（如 `MC_MEMORY`），并把 stderr 落到文件。

## 2. watchdog 会在大写入时杀掉服务端

- `server.properties` 的 `max-tick-time=60000`：写入让主线程落后 >60 s，watchdog 判超时并崩溃服务器。
- 已改成本项目录下的 `max-tick-time=-1`（关掉），并把 `sync-chunk-writes` 设为 `false`。
- 两个值都在 `mcserver/lab/server/server.properties`，重启后仍生效。

## 3. `/fill` 在未加载区块上"成功但不写"

- 结论已验证多次；所有写入必须先 `forceload`，并且**把每个 box 裁剪到当前片**，
  否则跨片的长 fill 会落到未加载区块而静默丢失。
- `build/v7/write.py` `tile_commands()` 做裁剪；`--verify` 用 region 文件回读核对。
  重叠盒互相覆盖，抽样 ~10% 不一致属正常；读到 `air` 才是真缺。

## 4. 大范围渲染会超时 / 超内存

- MCP `render` 对 >2000×1300 的正交面会报 `elevation canvas too large`；`iso`/`perspective`
  在大范围下会 `Request timed out`（MCP 请求超时）或
  `too many stored voxels in the camera range`（相机 `max_distance` 太大）。
- 绕过：`build/v7/shot.py` 直接 `mc.WorldSnapshot` + `mc._render_snapshot`，不取实例锁、
  不受 MCP 请求超时限制；单张 1600–1800 px 需 75–150 s。
- 若 MCP 侧还有排队的渲染任务，实例锁会挡住自己的脚本（`WorldBusyError`）；等它结束或换目录渲染。

## 5. 其它

- `gamerule doDaylightCycle` 在本版本改名为其它形式，`time set noon` 仍可用。
- `mcserver/lab/server/console.log` 已增长到 ~300 MB，可安全删除（启动器不读它）。
