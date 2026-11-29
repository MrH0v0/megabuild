# V7 白色尖塔之城 — 施工状态（可持续恢复）

最后更新：轮次 1 末。会话被压缩/重启后先读本文件；V6 的旧记录见 `docs/V6-STATE.md`
（已被推翻，只留失败模式），工具缺陷见 `docs/TOOL-ISSUES-V7.md`。

## 一、范式（已定稿）

参考画面 = **竖向尖塔林 + 巨拱 + 深色岩体**。V5/V6 的"台地 + 小房子"阶梯山城被推翻。
V7 的五级嵌套：

1. **岩台**：西侧方山（x −950..470，z −6800..−5200，顶 Y760，草皮台面）+ 东侧三级岩柱
   （x 740..1070，顶 Y1340）；中间 x 470..740 是**贯通南北的深谷**。
2. **梯级城**：南坡 5 级台地（Y712/592/452/330/230），每级挡墙样式不同
   （券廊 / 扶壁 / 粗石 / 盲券），台面上一排坡顶房 + 栏杆 + 两道登山道。
3. **主城**：5 排 × 6–7 座塔体（x −800..470，z −6560..−5600，塔基 Y780，前沿第一排 Y700），
   平面=主矩形+偏心附楼，2–3 段收分，立面=竖缝（相位每段不同）+ 横向楼层带 + 扶壁肋。
4. **塔冠**：女儿墙 + 3–6 座小塔（金字塔顶）+ 2–6 根针尖（>110 高的用 `pinnacle()`
   带基座塔身+四角小尖，其余用 `spire_cone`），最高到 Y2031。
5. **巨拱高架**：拱脚落在西侧崖壁（x≈470，三段退台，顶 1908/1782/1662）与东岩柱之间，
   桥面 Y1908，上有柱廊层；深谷 z=−6270 处还有第二道低拱（桥面 Y1400）。
6. **登山道（近景代表区）**：z≈−5252 的券廊挡墙（x −600..258，顶 Y252）+ 大台阶 + 方尖碑
   + 两座侧厅 + 栏杆 + 树池。

## 二、环境（与 V6 交接不同，务必照做）

| 项 | 值 |
| --- | --- |
| 实例 | 主实例 `minecraft`，25565 / RCON 25575 |
| 服务端目录 | `mcserver/lab/server` |
| 启动 | **用 `python build/v7/server.py start`（12 G 堆）**，不要用 MCP 的 `server_start`（只给 4 G，写入到后段必掉服） |
| 停服 | `python build/v7/server.py stop`（会先 `save-all flush`） |
| server.properties | `max-tick-time=-1`、`sync-chunk-writes=false`（已改，保持） |
| 世界 | 该点原本是虚空；地面（Y61–63 草皮、3200×2000）是 V7 铺的 |
| 高度 | Y −64..2031（`lab-height`） |
| 渲染 | `python build/v7/shot.py south-a east-a hero2 north-a ...`（绕实例锁，75–150 s/张） |

## 三、脚本

| 文件 | 作用 |
| --- | --- |
| `build/v7/lib.py` | 遮罩（腐蚀/膨胀/贪心矩形）、墙（沿面 RLE + 竖缝节奏）、檐口、横带、栏杆、`spire`/`spire_cone`/`pinnacle` |
| `build/v7/detail.py` | LOD-B：`arcade`（真券+阶梯拱头）、`window_grid`、`entablature`、`balusters`、`gable_roof`、`grand_stair`、`obelisk`、`statue`、`tree_cypress`、`planter` |
| `build/v7/city.py` | 全部体量；`build(parts)` 可只生成一部分：rock / cascade / hero / city / viaduct / town / ground |
| `build/v7/preview.py` | 离线正交/等轴预览（painter 算法，1–5 s），**设计迭代先看这个** |
| `build/v7/write.py` | 分片写入：160×160 片、按片裁剪盒、forceload、逐片 save-all、进度 json、`--start N` 续跑、`--parts a,b`、`--verify N`、`--bench N` |
| `build/v7/wipe.py` | 停服 + 删 x −5..4 / z −16..−9 的 region（重置场地，160 MB/次） |
| `build/v7/shot.py` | 渲染（`mc.WorldSnapshot` + `mc._render_snapshot`） |
| `build/v7/server.py` | 12 G 堆启动器（自拼 classpath + java25） |

## 四、写入纪律（实测数字）

- `fill ... strict`，命令吞吐 ~400–1300 条/秒；**10.5 万条命令 = 16 分钟**（区块已存在时）。
- 首次写空区块会慢 3–5 倍（地形生成 + 光照）。
- 每片：forceload → 写（每 300 条 sleep 0.06 s）→ save-all → forceload remove → 停 3 s。
- **必须按片裁剪盒**；否则跨片 fill 落在未加载区块上会"成功但不写"。
- 抽检 `--verify`：重叠盒会被后写的覆盖，10% 左右不一致正常；读到 `air` 才是真缺。
- 4 G 堆 + 320 片 = 必掉服；**12 G + 160 片 = 稳定**（连续 3 次 10 万条无崩溃）。

## 五、当前成果（轮次 1 结束状态）

- 世界已写入 V7 全量：`build/v7/write8.log`，**103,962/103,962 条，24 条被拒，15.3 分钟，0 崩溃**
  （281 片 × 160 格）。生成器 `city.py` 全量 90,955 个盒、1.72 亿方块。
- 渲染：`build/renders_v7/{south-a,east-a,north-a,hero2,stair}.png`（`world_revision` 见 shot 日志）。
- 判读结论：
  - ✅ 尖塔林 + 塔冠（带基座塔身的哥特尖顶）+ 巨拱 + 深色岩柱的构图成立，竖向语言占主导。
  - ✅ 横带（每 26–38 格一道）把立面切成楼层，不再是纯条码。
  - ✅ 北面（`north-a`）密度与南面一致，塔冠层次完整；不是"只精修主视角"。
  - ✅ 东面原先是整片白墙，已改成三段退台崖壁 + 扶壁 + 券廊 + 大台阶。
  - ⚠ 中段（Y800–1200）仍是"竖条墙"，缺大尺度凹进/出挑形成的阴影层次。
  - ⚠ 岩柱/岩台仍偏"叠盒子"（已有 `rock_spurs()`，数量偏少）。
  - ⚠ 登山道原先的"巨大三角颊墙"已改成逐级台阶式颊墙（本轮已改并写入）。
  - ⚠ 塔基原浮在岩面以上 20 格（Y780 vs 岩顶 760），本轮已改到 Y754 并重写。

## 六、下一轮直接执行

1. 看 `renders_v7/stair.png` 与 `hero2.png`：颊墙是否已逐级、券头是否还是三角。
2. **中段加大尺度阴影**：在 4–6 处切 30–50 深、80–140 高的凹龛（先 `fill air` 再用
   `deepslate_tiles` 做背墙），并在 2–3 处加 12–20 出挑的连拱廊；平面渲染里只有这两招
   能产生深色层次。
3. 岩台/岩柱：`spurs` 数量 ×2，加 2–3 处崩塌碎石坡（talus）与顶部岩脊。
4. LOD-B 代表区：把 `hero_approach()` 的挡墙换成 `detail.arcade` 真券 + `entablature` +
   `balusters`，广场加 2 座带 `window_grid` 的房子；用 `stair`/`hero2` 机位复审。
5. 复核四面（south / north / east / west）＋ 航拍，确认无空白面。
6. 交付：`server.py stop` → MCP `world_export`；四面立面 + 4 等轴 + 航拍 + 3 近景；
   写 `docs/V7-REVIEW.md`（基于实际渲染的质量审查）。
