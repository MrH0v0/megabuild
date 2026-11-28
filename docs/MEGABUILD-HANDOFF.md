# Megabuild 下游建造手册

Megabuild 面向 Minecraft Java 26.3 的千格级白石山城。用稀疏 section 生成地形、构件和建筑图层，再离线合成到 `.mca`。成图标准以 `wish/` 参考为准，重点看自然崖壁、贯通拱洞、真凹进的窗廊、承重接触和远近光影。

## 启动独立 MCP

在仓库根目录将以下命令配置为 stdio 服务，客户端工作目录也设为仓库根目录。

```powershell
.\.venv\Scripts\python.exe lab/lab.py mega-mcp
```

服务名为 `megabuild`。用 `mega_world_init` 声明包含两端的 `[x0,y0,z0,x1,y1,z1]` 场地盒。它会在 `mcserver/megabuild-audit/<world_id>/` 新建工作世界和 `layers.sqlite3`。本机需要已安装的 26.3 客户端 JAR、服务端 JAR 与 Java 25。服务器冷启只用于隔离工作世界的初始化和验服。

## 五步建造流程

### 1. 逐件制作并验收资产

- 用 `mega_prefab_save` 保存小样。单件格式为 `{ "primitive": "...", "params": {...} }`，组合件用对象数组并可为每件指定 `at`、`turns`、`mirror`、`strategy`。为组合件传入建筑锚点 `anchor` 和入口等连接口 `ports`。
- 用 `mega_prefab_inspect` 查看四向转台和几何体检。确认透视里的拱券有深度，门窗能看出开孔、窗台与后置窗棂，塔冠有收分且屋面有真实台阶。
- 审图和体检都通过后以 `accept: true` 复调检查工具，写入 `verified` 与审图路径。用 `mega_prefab_list` 核对入库状态。

### 2. 落位地形和主骨架

- 用 `mega_layer_commit` 提交 `00_terrain`。地形参数含 `bounds`、`seed`、`relief`、`talus`、`terraces`、`channels`。台地参数为 `x,z,y,radius_x,radius_z,shoulder`，峡谷为 `path`、`half_width`、`depth`、`wall_slope`。
- 先画主拱、次拱、登山轴线和崖壁排水路径。给塔座与桥墩规划承重区，给开孔和可行走台阶预留净空。用不规则岩肩、碎坡和坡面植被保持山体连续。
- 在脚本里用 `TerrainField.sections(palette)` 把实际地形流入 `LayerStore.replace_layer`。用 `ground_at(x, z)` 取最终实岩顶面，台地和峡谷的后续改动要重算受影响的脚位。

### 3. 贴地装配并离线提交

- 小规模装配可向 `mega_layer_commit` 传层名和 `placements`。每项含已验收资产的 `name` 和 `at`，可附整数四分之一圈 `turns`、`mirror` 和 `palette_swap`。靠地的承重列由 `ground_skirt` 延伸进实岩，架上的屋顶等附件传 `grounded: false`。
- 推断脚位以 3×3 连续基脚识别主承重区，1–2 格悬挑只补最多 3 格的近地空隙。明确登记的 `VoxelPatch.support` 保留独立承重柱。护基默认每下降 5 格外放 1 格，最多 12 格，沿高差混用石砖、安山岩和圆石。Python 直接调用可传 `batter_step` 和 `batter_limit`。拱门与道路各自落位后，再用高优先级图层切出全深净空。
- 大型布局可在 Python 中调用 `Assembler.place/grid/arc/curve`，按 `10_foundations`、`20_landmarks`、`30_districts`、`40_details`、`50_foliage_water` 顺序分层。图层按名字排序。相同名称的新版本会重算受影响的区块及连接邻居。用该层之前的 `layer_version` 可回滚。
- 小心区分 `UNSET` 与空气。前者透出下层，后者通过 `carve_air` 真实切掉窗洞、门洞和通道。普通资产覆盖用 `overwrite`，保留已存在材料用 `keep_solid`。每次记录 `world_revision`。
- 区块格式固定为 DataVersion 5023、`yPos=-4`、Y=-64…2031。局部修改不重新编码同 Region 的其它区块。保持工作世界停服再提交。

### 4. 清零几何问题

- 用 `mega_audit` 查越界、悬空簇、台阶和拱洞。对未落盘的超界设计传 `intents`（包围盒数组）。在图层里登记拱洞全深净空和台阶路径，并用 `landings` 标明上下出口应接的实地。
- 按报告 `closeup_camera` 查找缺陷。处理完整承重、开口与路线后重新验算，保持 `out_of_bounds=0` 和 `floating_components=0`。四面空白墙和条码式重复是视觉警告，逐面看图决定修整范围。
- 规模统计读最终 `stats.non_air_voxels`、`stats.occupied_chunks` 与 `stats.occupied_bounds`。逐层写盘报告中的体素数对应本轮重算的区块，同一区块可能重复出现。无切沟山体中，距实岩表面超过 48 格的完整内部 section 使用统一石材，外露岩层保留三维混材。

### 5. 远近景终审并冷启交付

- 用 `mega_render` 输出远景、南/东/北或四向立面、俯视及重点特写。透视参数使用 `eye`、`target`、`fov`，`max_distance` 可省略。工具同时返回 PNG 与路径、机位、用时等元数据。
- 终审用 `quality: "final"`。默认 2× 超采样，可用 `use_chunky: true` 选择路径追踪。将 `CHUNKY_JAR` 指向已安装的 `chunky-core-*.jar`，依赖 JAR 放在同一目录。`CHUNKY_MEMORY` 默认 `8G`，`CHUNKY_TIMEOUT` 默认 `600` 秒，分别应用于 Java 堆和每次 CLI 调用。场景用 BIGPACKED 八叉树，Y 上限取站点包含端加一，首次加载按 `chunkList` 建八叉树。没有可用核心或场景失败时，结果记录原因并使用软件 2× 超采样。核对 `engine`、`chunky.enabled` 和实际图片。
- 看全图的体量、层次和远近雾，再看拱洞是否贯通、立面阴影能否显示柱廊进深、塔基和阶梯是否落地。用 `mega_world_finalize` 声明安全的 `spawn`、输出名和实服 `checks`。26.3 冷启回读成功后，完整存档位于该运行目录的 `exports/`。

## 原语选型

| 用途 | 原语 |
| --- | --- |
| 多层圆拱和尖拱 | `arch_vault` |
| 内凹柳叶窗与拱窗 | `recessed_window` |
| 直走或弧形多层券廊 | `arcade_colonnade` |
| 收分主塔与圆穹顶 | `spire_tower`、`rotunda_dome` |
| 双坡屋顶和四坡屋顶 | `pitched_roof` |
| 有颊墙与承重的台阶 | `grounded_stairway` |
| 树池与崖壁多级瀑布 | `foliage_cluster`、`waterfall` |

## 拱门与台阶的净空登记

- 拱门的 `clearance_spans` 逐 XZ 柱登记从通行地面上方第一格到拱腹下缘的闭区间，并覆盖包括外伸门脸在内的完整进深。自定义门脸或拱门接道时，按实际设计补齐额外净空柱。
- 台阶的 `cells` 为依次相连的各级中心点，`treads` 同序登记每级可行走截面的两个边缘坐标。两侧设计栏杆位于可行走截面之外。体检检查每级全宽上方四格，可用 `headroom` 增高，并用 `clearance_spans` 登记两侧切坡及更高的露天净空。只有旧中心线或拱洞抽样点的记录会报净空登记不完整。
- `coverage` 按南、北、东、西和俯视逐格取第一个可见方块，以可见格数为分母报告建筑与裸露山体占比。分类依据方块材质，共用同材质的建筑与山体应按同一分类口径比较。在高裸岩覆盖区查看 `exposed_terrain` 的坐标和机位。
- 在原仓库用 `python lab/mega_audit_legacy_city.py` 可对 2026 年 11 月的隔离白石城复现两类漏报。脚本使用原台阶和门脸尺寸补齐旧登记，独立保存新报告，并校验历史 Region 与报告前后哈希。

## 连续台地与自定义建筑资产

- 在 `mega_layer_commit` 的地形对象里传 `benches`，每项用 `x,z,y,radius_x,radius_z,height,depth,bay,stories` 定义连续台面、挡墙高度和下缘券廊。多层同心台地按高度由低到高裁切，台缘券廊沿整圈排券，保留靠山侧支承。
- 台阶和大道可用 `Assembler.cut_stairway` 直接切开完整通道到地表，也可给已验收台阶资产的 `placements` 项传 `cut: {"headroom": 5, "shoulder": 2}`。工具按旋转、镜像后的实际截面切坡，两侧砌颊墙并登记完整净空。
- `mega_prefab_save` 支持 `columned_portico`、`bracket_balcony`、`gothic_parapet`、`ceremonial_arch`、`royal_dome` 和 `court_complex`。材质可用 `"warm_white"` 或自行传 `Masonry` 参数。皇家穹顶用青金石、蓝混凝土、金块与铜肋。
- 自定义资产可提交 `recipe: {"voxels": {"boxes": [{"bounds": [0,0,0,8,1,8], "state": "sandstone"}], "blocks": [[4,1,8,"air"]]}}`。复杂脚本可在本地生成 `VoxelPatch` 并用 `voxel_recipe(patch)` 编码区段。体素数据也可作为组合资产的子件，并保留 `features`、`supports`、锚点和连接口。入库仍须生成四向转台并通过几何体检，再显式 `accept`。

## 复现实验

```powershell
python -m pytest -q tests
.\.venv\Scripts\python.exe lab/mega_scale_probe.py
.\.venv\Scripts\python.exe lab/mega_asset_probe.py
.\.venv\Scripts\python.exe lab/mega_audit_probe.py
.\.venv\Scripts\python.exe lab/mega_render_probe.py --scale-run <scale-run> --chunky-jar <optional-core-jar>
.\.venv\Scripts\python.exe lab/mega_slice_probe.py assets
.\.venv\Scripts\python.exe lab/mega_slice_probe.py stage --world-id <id> --accept-assets
.\.venv\Scripts\python.exe lab/mega_slice_probe.py render --world-id <id>
.\.venv\Scripts\python.exe lab/mega_slice_probe.py finish --world-id <id>
```

在 `stage --accept-assets` 前查看五张资产图，在 `finish` 前查看远景、立面、特写和终审图。规模探针、V7 校准、渲染探针和切片探针都将 JSON 与图写入各自的 `mcserver/megabuild-audit/` 运行目录。V7 体检读取实际 Region 和施工拒写日志，前者用于组件连通性，后者用于已被服务端拒收的越界体素。

## 千格白石城复现

`lab/mega_city_probe.py` 的 `assets` 为本轮新建 26.3 隔离世界，并逐件生成 13 张四向转台。记下输出的世界 ID。以 `--id <id>` 执行 `terrain`，逐件审图后执行 `accept`。接着依次执行 `compose`、`audit` 和 `software`，审阅四向立面、俯视和特写后执行 `refine`、`terraces`。对环坡廊道先运行 `audit`，如报告有脱落的小饰件，运行 `clean-terraces` 后重跑 `audit`。再执行 `software` 和 `chunky`，审图后运行 `finish`。Windows 上同一世界的审计与渲染串行运行，26.3 初始化和冷启回读需要能连接本地回环端口。

基座城门至峰顶的登山路、主拱与次拱的全深净空会进入体检。逐层耗时与内存记录在 `*-write.json`，实际游戏回读和导出位置记录在 `finalize-report.json`。

已验证的隔离运行目录为 `mcserver/megabuild-audit/white-stone-city-20261129-021808-87c2bee6/`。实际占地与高度为 1326 × 1101 × 801 格，共 206,579,815 个非空气体素、4,719 个区块。各层暂存与写盘合计 98.38 秒，Python 写盘进程峰值 260.19 MiB。13 件资产有独立审图和入库记录。

最终体检为 0 越界、0 悬空、0 拱洞或台阶错误、0 空白立面警告，另有 96 条重复立面警告。北坡少数城区仍偏疏，部分护基侧面陡直，瀑布在远景里偏细。Chunky 核心 `2.5.0-SNAPSHOT.495.g5acb6c2` 在 188.61 秒内完成 1450 × 890、24 spp 的主图。同目录 `renders/` 还有 10 张软件审查图。26.3 冷启为 5.81 秒，原生回读 136/136 命中，服务端日志错误为 0。可游玩存档位于 `exports/White-Stone-City/`。
