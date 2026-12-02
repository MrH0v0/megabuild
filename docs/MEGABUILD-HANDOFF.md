# Megabuild 下游建造手册

Megabuild 在 Minecraft Java 26.3 高世界中用稀疏 section 生成地形、构件和建筑图层，再离线合成到 `.mca`。

## 启动独立 MCP

在仓库根目录将以下命令配置为 stdio 服务，客户端工作目录也设为仓库根目录。

```powershell
.\.venv\Scripts\python.exe lab/lab.py mega-mcp
```

服务名为 `megabuild`。用 `mega_world_init` 声明包含两端的 `[x0,y0,z0,x1,y1,z1]` 场地盒。它会在 `mcserver/megabuild-audit/<world_id>/` 新建工作世界和 `layers.sqlite3`。原生冷启需要已安装的 26.3 服务端 JAR 与 Java 25。软件渲染有客户端纹理时使用纹理，缺少纹理时按方块颜色出图。服务器冷启只用于隔离工作世界的初始化和验服。

## v3.0 推荐工作流（参考定标 -> 参数化白模 -> 零件拆装 -> 交付审计）

这套工作流专为复杂大场景与弱多模态模型设计：把“全局盲写千格大城”拆成**定标对齐、负空间预留、局部沙盒逐件施工、零落层试装并回、实景射线诊断**五道确定性关卡，避免反复整城重来。

### 1. 参数化白模推演与场景契约登记
- 给 `mega_layer_commit` 传 `blockout` 数组，默认生成 `05_blockout` 图层及其场景节点（白色建筑、黄道路、绿园林、浅蓝水院）。
- 除纯方盒 `bbox` 外，每条记录可通过 `shape`（或 `meta.blockout_shape`）声明 3 类超薄参数化体素原语，并自动供后续线框叠图提取真实 3D 稀疏轮廓：
  - **弧墙 / 折线墙带**（`type: "wall_band"` 或 `"polyline_wall"`）：传整数 XZ 控制点 `points`、`thickness`，以及 `base_y`/`top_y` 或逐段 `segment_elevations`。
  - **圆柱 / 穹顶**（`type: "cylinder"` 或 `"dome"`）：传 XZ 圆心 `center`、`radius`、`base_y`、`cylinder_height`、`dome_height`。
  - **拱洞 / 负空间凿空**（`type: "arch_void"` 或 `"negative_space"`）：按通车/通行方向 `axis`、净跨 `span`、`base_y`、`spring_y`、`crown_y` 直接凿出门洞负空间，不再退化成实心方盒挡视线。
- 在场景节点（`nodes` 或 `mega_scene(op="upsert")`）中尽早登记四类契约：
  1. **保护与端口**：`protection`（`writable` / `carve_only_registered` / `locked`）、`allowed_carvers`、`clearances`，以及 `ports`（记录踏面 `xyz`、`facing`、`width`、`kind="walk"` 与 `connects_to="节点名.端口名"`）。
  2. **道路上空路权（`airspace`）**：声明 `sky_policy`（`"open_sky"` 露天 / `"portico"` 骑楼 / `"archway"` 有顶门洞）、`min_clearance_y`、`max_check_height`、`allowed_instances`（允许跨越或有盖的节点 ID 白名单），彻底拦截“路面以上前 5 格空气、第 6 格建筑伸进街面上空”的穿帮。
  3. **构件用途与功能终点（`purpose` + `expected_endpoints`）**：凡是有登顶、站台、桥头、内室等真实到达目的的构件，显式声明用途与预期终点坐标或盒区（如 `[x,y,z]` 或 `[x0,y0,z0,x1,y1,z1]`）。施工期只报覆盖率诊断，不会锁死“先造塔、后接梯”的分层建造；交付审计时强制验收。
  4. **父子拆件与共用立柱唯一写入方**：拆成多段相邻墙体/街坊时，用 `parent_id` 关联父构件，用 `shared_columns` + `column_owner` 明确指定交界立柱的唯一写入节点 ID，相邻段对该列只读，分开返修也能严丝合缝。

### 2. 参考图像与稀疏线框定标（禁止拿正投影误差去拟合透视图）
- 调用 `mega_scene(op="calibrate_wireframe", spec=..., world_anchors=..., holdouts=..., name=...)`：
  - `spec` 必须显式区分 `projection: "perspective"`（配 `camera.fov`）或 `"ortho"`（配 `ortho_width`），绝不混用。
  - 通过 `known_spans`（如主拱净跨、双塔脚距的 `anchors` + `world_blocks` + `reference_px`）锁定真实世界格数；对单张参考图里被遮挡或深度不确定的部位，登记 `depth_intervals`（`axis` 为 `x`/`y`/`z`/`camera_depth` 及闭区间 `min`/`max`），并放进 `holdouts` 留出侧视图复核。
  - 工具会把当前场景/白模的 3D 稀疏线框前向投影半透明叠画到 `reference_image_path`（或纯底图），返回叠加 PNG 与逐锚点误差表（`dx`、`dy`、`px_error`、`in_frame`）。调 2 至 3 轮体量参数对齐后再开精细施工，不做单图自动 CV 重建。

### 3. 宏观拆件、纯平移局部沙盒与零落层试装并回
- 避免弱多模态模型在整城全局坐标里算错接缝，逐件按“取件 -> 局部施工 -> 试装 -> 差量并回”闭环作业：
  1. **纯平移取件**：调 `mega_scene(op="extract_part", id=<节点ID>, halo=5, road_surfaces=...)`。
     - 严格仅做**世界轴整数平移**（`local = world - origin_xyz`），**严禁对弧墙或楼梯做任意角度局部旋转**（Minecraft 方块仅支持 90 度无损旋转，强转必毁阶梯走势与朝向）。
     - 返回绑定当前主世界 `world_revision` 的 `PartKit`，自动切出核心盒 `core_bbox` 与外扩只读环带 `halo_bbox`（带入真实坡脚地形、邻墙、共用立柱只读锁 `read_only_columns`、周边端口与 V2.1 道路路权）。
  2. **零落层内存试装**：在局部坐标内完成修改后（`UNSET` 保留原格，显式 `air` 才凿空），先调 `mega_scene(op="trial_fit_part", kit=..., voxels=..., foundation=...)`。
     - 在内存中叠回最新主世界做全项门禁，**绝不写入主世界任何图层**，也不像旧预制件那样静默丢弃碰撞方块。
     - 遇到以下任一问题均直接硬拒绝并返回精确坐标：① `world_revision` 已过期（主世界被改过，须重调 `extract_part`）；② 篡改核心盒外的只读环带；③ 越权修改归属相邻节点的 `shared_columns`；④ 碰撞 `locked` / 受保护节点；⑤ 底面支撑列悬脚（允许在核心盒内部按 `foundation` 逐列向下实景接地，严禁裙边越出包络盒穿街）；⑥ 侵入周边登记道路上空路权（同时返回功能终点寻路诊断）。
  3. **单件层差量并回**：试装 `passed=true` 后，调 `mega_scene(op="assemble_part", kit=..., voxels=..., foundation=..., dry_run=False)`。工具会先读回目标层现有快照、仅合并本零件核心差量再提交，不误删同层兄弟零件；若复验不通过仍保证主世界零写入。

### 4. 空间探针、双安全体积眼位与像素射线一键联查
- 调 `mega_probe` 支持以下精确 `op`：
  - 基础几何：`column`、`box`、`surface_map`、`layer_of`、`raycast`。
  - 路权与终点：`roadway_airspace`（可传候选 `voxels`/`node` 做提交前预演）、`endpoint_reachability`（返回 `expected_instances`、`tested_instances`、`missing_ports`、`reachable`、`unreachable`、`undetermined`；**触及搜索盒边界未抵达返回 `undetermined`，切勿误判为 `unreachable`**）。
  - 双安全体积相机与选机位：`validate_camera` 与 `rank_camera_candidates`（以及 `mega_render` 的 `camera_mode` 与 `candidates` 参数）。
    - **街面玩家视角务必传 `camera_mode="player_eye"`**：脚下实心踏面地砖视为合法站立支承，仅检查脚部/头部空气净空与前方近距视线；空中自由机位用 `camera_mode="free_camera"`。
    - 给定目标与多个候选机位时，自动过滤不合法机位并按无遮挡目标可见面积排序，返回锁定镜头参数与 `world_revision`。
  - 像素与目标一键联查：`inspect_pixel`（传 `camera`、`viewport`、`pixel` 及可选 `road_direction`、`include_instance_map`）与 `inspect_view_target`（传 `camera`、`viewport`、`target` 及可选 `component_ratios`）。
    - 一键返回命中世界 `XYZ`、方块状态、写入层列表、深度、顺路/横路剖面摘要，以及**多候选实例归属**（`attribution`: `"unique"` / `"ambiguous"` / `"unknown"` + `candidates`，同层多构件重叠时诚实列候选，不瞎猜）。
    - 透射感知可见度：自动区分**首层实体遮挡**与**透过玻璃等半透明块仍可见的目标面积**，分列返回绝对世界尺寸、构件比例、目标可见像素占比、最大连续可见块面积与画幅位置（不把形似、绝对尺度与可见面积揉成一个失真总分）。
- 视觉草图与剖切：`mega_render(quality="preview", view="plan", mode="semantic")` 查看分区与审计叠加；`view="section_x"` / `section_y` / `section_z` 配 `slice_at`、`slab_thickness` 查剖面；`mode="diff"` 配 `revision` 查看增删改热力图。

### 5. 交付审计、多掩膜用地统计与冷启导出
- 记录灰模的 `layer_version` 后可用 `drop=true` 移出活动层（可随时 `rollback` 恢复）。
- 调 `mega_audit` 统一过交付门禁：除越界、浮空、阶梯/拱洞净空、层间保护冲突与端口连通外，支持传：
  - `road_surfaces` 与 `search_bounds`：启用全量道路上空路权检查与构件功能终点覆盖率门禁；
  - `land_use_masks`：复用流式顶面扫描（不增加全城深扫开销），按 `site`（全场地）、`walled`（墙内实域）及命名 `wards`（各街坊）三种分母并列统计真实屋面/道路/水面/空地覆盖率并与登记用地对账；
  - `visibility_targets`：把关键锁定机位的目标可见度报告一并写入 `audit.json`。
- `mega_export_mesh` 传 `name` 与 `node` 或 `bounds`，导出 Greedy Meshing 的 `.obj`/`.mtl` 仅作为人类按需 3D 检视快照（不回写体素）。
- 终审无阻断问题后，调 `mega_world_finalize` 执行 26.3 原生冷启、日志检查与抽样方块属性校验，在运行目录 `exports/` 输出可游玩存档。

### 6. V2.1 / V3.0 核心 `op` 速查

| MCP 工具 | 关键 `op` / 新增参数 | 用途 |
| --- | --- | --- |
| `mega_layer_commit` | `blockout`（含 `shape`: `wall_band`/`cylinder`/`dome`/`arch_void`） | 参数化白模与负空间凿空 |
| `mega_scene` | `list`、`upsert`、`remove`、`check_overlaps` | 场景大纲、保护与共用立柱管理 |
| `mega_scene` | `roadway_airspace`、`endpoint_reachability` | 路权预演与功能终点寻路诊断 |
| `mega_scene` | `calibrate_wireframe` | 参考图透视/正交稀疏线框叠图与锚点误差 |
| `mega_scene` | `extract_part`、`trial_fit_part`、`assemble_part` | 纯平移环带取件、零落层试装与差量并回 |
| `mega_probe` | `validate_camera`、`rank_camera_candidates` | `player_eye` / `free_camera` 双体积校验与选机位 |
| `mega_probe` | `inspect_pixel`、`inspect_view_target` | 像素到世界/图层/候选实例/剖面与透射可见面积 |
| `mega_render` | `camera_mode`、`candidates`、`frame_target`、`mode="semantic"/"diff"` | 贴地眼位渲染、自动择优机位与诊断视图 |
| `mega_audit` | `road_surfaces`、`search_bounds`、`land_use_masks`、`visibility_targets` | 交付全量门禁与多分母流式真实用地对账 |

## 资产与精模施工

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
- 终审用 `quality: "final"`。默认 2× 超采样，可用 `use_chunky: true` 选择路径追踪。Chunky 可选 `exposure`，默认 `0.79`，接受有限正数。白石在直射光下丢失纹理时，可试 `exposure: 0.75`，配合降低 `sun.elevation`。软件渲染沿用自身的光照设置。将 `CHUNKY_JAR` 指向已安装的 `chunky-core-*.jar`，依赖 JAR 放在同一目录。`CHUNKY_MEMORY` 默认 `8G`，`CHUNKY_TIMEOUT` 默认 `600` 秒，分别应用于 Java 堆和每次 CLI 调用。场景用 BIGPACKED 八叉树，Y 上限取站点包含端加一，首次加载按 `chunkList` 建八叉树。没有可用核心或场景失败时，结果记录原因并使用软件 2× 超采样。核对 `engine`、`chunky.enabled` 和实际图片。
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
- 台阶和大道可用 `Assembler.cut_stairway` 按全宽切出通道净空，也可给已验收台阶资产的 `placements` 项传 `cut: {"headroom": 5, "shoulder": 2}`。工具按变换后的截面切坡，单层露天台地可切到坡面。叠层作业保护上方结构，在返回的阶梯特征中查看 `capped_columns`。已知顶界可传 `ceiling_clamp`。工具按坡面和指定顶界中较低的一处收住，遇到更低的上层台地或已有顶板会提前停止。
- `mega_prefab_save` 支持 `columned_portico`、`bracket_balcony`、`gothic_parapet`、`ceremonial_arch`、`royal_dome` 和 `court_complex`。材质可用 `"warm_white"` 或自行传 `Masonry` 参数。皇家穹顶用青金石、蓝混凝土、金块与铜肋。
- 自定义资产可提交 `recipe: {"voxels": {"boxes": [{"bounds": [0,0,0,8,1,8], "state": "sandstone"}], "blocks": [[4,1,8,"air"]]}}`。复杂脚本可在本地生成 `VoxelPatch` 并用 `voxel_recipe(patch)` 编码区段。体素数据可作为组合资产的子件，净空登记随子件变换，组合整体根据合成后的脚位推断承重。单件可以显式登记 `supports`，保存时可填写资产锚点和连接口。入库仍须生成四向转台并通过几何体检，再显式 `accept`。

## 极坐标路网与合围街块

- 在 Python 中用 `megabuild.urban.PolarPlan` 指定 `center`、从内到外的 `rings`、至少两条不同方向的 `radials`、道路宽度和期望的 `parcel_frontage`。方向以弧度表示，从正 X 向正 Z 转动。`scale` 拉伸环路坐标系，`taper` 可让轮廓沿 Z 渐收，`shoulder` 调整两端与中段之间的曲线饱满度。`radial_widths` 指定各条放射道的宽度，`sector_frontages` 指定各道至下一道之间的期望街块面宽。用 `plan.point(radius, bearing)` 把极坐标映射回世界坐标。`RoundPlaza(x, z, radius)` 使用真实世界坐标和半径，适合在环路与放射道交会处留出圆形节点。
- `sweep` 可沿半径逐渐弯转横向街线，南北中轴位置固定。栅格化和 `point` 使用同一坐标变换，便于在大道节点落位门楼、桥头和广场。
- 将广播兼容的 X、Z 数组传给 `plan.raster(x, z)`。结果含环路、放射道、地块间小巷、广场、地块 ID，以及距两类地块边界的距离。地块 ID 随道路与广场切分，在道路和地块范围之外为负值。
- `raster.perimeter_wings(wing_depth, stories=(2, 3, 4), floor_height=8, ridge_height=4)` 生成合围建筑和中庭的掩码、相对地面高度、立面与沿墙方向距离。沿墙距离可用来布窗、排券与错开屋面瓦缝。将建筑、中庭、水景和道路按掩码写入独立的稀疏层。路网是平面规划，落盘时要接上各级地面、雕出完整的拱券净空，并复核阶梯接缝及承重。

## 分区、基础与公共空间

`ContourBench` 与 `PolarPlan` 使用相同的 `taper` 和 `shoulder` 轮廓。`Terrace` 只传旧式 `shoulder` 时，该值须非负，正值表示过渡坡宽。启用 `taper` 或显式指定 `blend_width` 时，轮廓参数 `shoulder` 的取值范围为 -0.5 到 0.5（含两端）。要单独控制轮廓饱满度与过渡坡宽，同时传 `shoulder` 与 `blend_width`。按从内向外的环带索引和从小到大排列的径向方位索引设置 `PolarPlan.zoning[(环带, 扇区)]`。在 `park`、`water_court`、`buffer` 分区内保留公共空间，`raster.zone_areas()` 返回各类地块的面积。

给单列承重柱或树干调用 `ground_skirt(..., strict=True)`，可在结果的 `skirt_report` 查看实际接地和跳过的列数。公共空间可从 `water_court`、`garden_pergola`、`arcade_hall` 开始组合。上述原语与自定义资产共用同一套预览、承重及净空检查。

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
