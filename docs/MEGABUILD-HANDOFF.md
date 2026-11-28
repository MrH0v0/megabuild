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
- 自定义资产可提交 `recipe: {"voxels": {"boxes": [{"bounds": [0,0,0,8,1,8], "state": "sandstone"}], "blocks": [[4,1,8,"air"]]}}`。复杂脚本可在本地生成 `VoxelPatch` 并用 `voxel_recipe(patch)` 编码区段。体素数据可作为组合资产的子件，净空登记随子件变换，组合整体根据合成后的脚位推断承重。单件可以显式登记 `supports`，保存时可填写资产锚点和连接口。入库仍须生成四向转台并通过几何体检，再显式 `accept`。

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

## 象牙白石崖城标杆

`lab/mega_ivory_city.py` 是面向五张 `wish/` 图的终审建造脚本。使用 `init` 建隔离世界并记录返回的 ID。后续命令都附 `--id <id>`，从仓库根目录运行。

1. 依次运行 `terrain` 和 `assets`。参看 `prefab-renders/` 里的四向转台，审核 12 种城区体量和 13 件地标构件后运行 `accept`。
2. 依次运行 `city`、`landscape`、`audit` 和 `draft`。不规则山体使用六层偏置削填台地，四条沟谷打断台地轮廓。绕山布置独立跨谷桥，在仪仗大道上集中布置门桥、商业券廊、喷泉中庭、次拱与宫殿广场。
3. 逐张看初审图再运行 `polish` 和 `landscape`。修整层补齐跨谷引桥、贴岩券廊和转角平台，加深主拱端墙的柳叶窗与次拱两侧的石作。重新铺设水流与树丛时，先退回景观层，再按真实区块和已登记的逐柱净空放置。台阶、拱券、水流、斜坡树丛和接地承重都能独立复核。
4. 运行 `gate`。以最终区块核对四种几何错误均为零、五向建筑覆被各在 65%–78%、`barcode_facade` 至多 10 条。另查五向裸岩、植被与水面。按 `review-index.md` 检查全景、四向立面、俯视和局部构件，尤其是两面主拱、侧殿纵深、台阶净空与桥的两端。
5. 依次运行 `software`、`chunky`、`finish`。终审 Chunky 输出 `path-traced.png` 和眼高仰视 `street-hero.png`。地图从南面引桥开始，穿过商业长街及次级门户，进入圣殿广场。回读与导出结果写入 `finalize-report.json`。

本轮标杆隔离运行是 `ivory-cliff-citadel-20261129-053020-53c923d7`。最终区块占地 1,363 × 1,102 格、高 815 格，共 209,439,108 个非空气体素和 4,734 个区块。建筑覆被依次为俯视 74.10%、南 69.49%、北 75.12%、东 66.12%、西 68.67%。几何体检无错误，剩余 6 条 `barcode_facade` 警告。岩崖、水面、园林与建筑的原始分类以运行目录中的 `audit.json` 为准。俯视自然景观在 `natural-plan.json` 单独统计，合计裸岩及台地之外的水面与植被。

逐层暂存及写盘累计 101.08 秒，包含返工写盘，Python 构建进程峰值工作集为 391.98 MiB。两张 Chunky 图均为 1,550 × 1,000、24 spp。26.3 冷启用时 5.28 秒，原生回读 315/315，日志错误为 0。隔离目录的 `review-index.md` 汇总 14 张终审原图及 `exports/Ivory-Cliff-Citadel/` 存档。

## 上一版千格白石城复现

`lab/mega_golden_city.py init` 创建 26.3 隔离世界并输出世界 ID。后续命令附 `--id <id>`。

1. 运行 `assets`，查看 14 种城区建筑和 6 件地标构件的四向转台，再运行 `accept`。
2. 运行 `terrain` 和 `build`。六层连续台地完成削填、环形挡土券廊和铺装，登山路按各级完整横断面切坡，峰顶组合王宫、侧殿与教堂。
3. 运行 `audit` 和 `draft`。审图后依次运行 `infill`、`ornament`、`polish`，补紧街角、庭院绿植和喷泉，并处理重复竖肋、孤立饰件和踏步识别。
4. 运行 `gate`，验收 0 越界、0 悬空、0 台阶阻挡、0 拱洞阻挡，五向建筑覆被均至少 60%，条纹警告少于 48 条。运行 `software` 和 `chunky` 保存审图。软件审图包括四向立面、总平面、主拱两面、次拱、侧殿、城区和大台阶。
5. 查看最终图后运行 `finish`。26.3 初始化与冷启回读使用本机回环端口。Windows 上同一个世界的体检和渲染串行运行。

逐层耗时与内存记录在 `*-write.json`，几何和覆盖率记录在 `audit.json`，实际游戏回读和导出路径记录在 `finalize-report.json`。铺路、挡墙等工程材质也计入五向建筑覆被，城区房屋数量另记在 `ward-layout.json` 和 `infill-layout.json`。

旧城 `white-stone-city-20261129-021808-87c2bee6` 保留作只读负例。新版净空体检复现了旧城 6 处台阶阻挡与 3 处拱洞阻挡。旧城俯视建筑覆被 27.92%，重复立面警告 96 条，206,579,815 个非空气体素，4,719 个区块，写盘合计 98.38 秒。

新标杆位于 `mcserver/megabuild-audit/golden-mountain-capital-20261129-043045-278803db/`。实际占地与高度为 1,309 × 1,104 × 802 格，共 219,140,211 个非空气体素、4,500 个区块。逐层暂存与写盘共 205.30 秒，包含园林回退重写。491 栋城区建筑来自 14 种经过审图验收的资产，另有 6 件地标构件。

| 投影视角 | 旧城建筑覆被 | 新城建筑覆被 |
| --- | ---: | ---: |
| 俯视 | 27.92% | 93.62% |
| 南 | 49.38% | 89.36% |
| 北 | 45.60% | 89.57% |
| 东 | 41.02% | 87.77% |
| 西 | 45.03% | 87.93% |

新城通过几何验收，剩余 4 条重复立面警告。初审图保存在 `renders/draft-*.png`，另有 `draft-audit.json` 供复核修整前的净空和体检结果。

终审全景为 1500 × 940、24 spp 的 Chunky 路径追踪，实际用时 156.18 秒。26.3 冷启 5.79 秒，原生回读 219/219，服务端日志错误为 0。隔离目录的 `review-index.md` 汇总全部终审原图、报告和导出位置，存档在 `exports/Golden-Mountain-Capital/`。
