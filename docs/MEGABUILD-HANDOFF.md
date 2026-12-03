# Megabuild 下游建造手册

Megabuild 在 Minecraft Java 26.3 高世界中用稀疏 section 生成地形、构件和建筑图层，再离线合成到 `.mca`。

## 启动独立 MCP

在仓库根目录将以下命令配置为 stdio 服务，客户端工作目录也设为仓库根目录。

```powershell
.\.venv\Scripts\python.exe lab/lab.py mega-mcp
```

服务名为 `megabuild`。用 `mega_world_init` 声明包含两端的 `[x0,y0,z0,x1,y1,z1]` 场地盒。它会在 `mcserver/megabuild-audit/<world_id>/` 新建工作世界和 `layers.sqlite3`。原生冷启需要已安装的 26.3 服务端 JAR 与 Java 25。软件渲染有客户端纹理时使用纹理，缺少纹理时按方块颜色出图。服务器冷启只用于隔离工作世界的初始化和验服。

## V3.2 推荐工作流（参考定标 -> 参数化白模 -> 零件拆装 -> 交付审计）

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

  审计与可见度报告计算父子尺寸比例时，优先读非空的 `parent_id`，缺失或全为空白时回退旧字段 `parent`。选中的 ID 指向自身时忽略这条关系。新节点使用 `parent_id`，写入时不接受空白或自引用。

### 2. 参考图像与稀疏线框定标（禁止拿正投影误差去拟合透视图）
- 调用 `mega_scene(op="calibrate_wireframe", spec=..., world_anchors=..., holdouts=..., name=...)`：
  - `spec` 必须显式区分 `projection: "perspective"`（配 `camera.fov`）或 `"ortho"`（配 `ortho_width`），绝不混用。
  - 通过 `known_spans`（如主拱净跨、双塔脚距的 `anchors` + `world_blocks` + `reference_px`）锁定真实世界格数；对单张参考图里被遮挡或深度不确定的部位，登记 `depth_intervals`（`axis` 为 `x`/`y`/`z`/`camera_depth` 及闭区间 `min`/`max`），并放进 `holdouts` 留出侧视图复核。
  - 工具会把当前场景/白模的 3D 稀疏线框前向投影半透明叠画到 `reference_image_path`（或纯底图），返回叠加 PNG 与逐锚点误差表（`dx`、`dy`、`px_error`、`in_frame`）。调 2 至 3 轮体量参数对齐后再开精细施工，不做单图自动 CV 重建。

  - 叠图按视口总像素数限额，`DEFAULT_MAX_OVERLAY_PIXELS = 3840 * 2160`。参考图尺寸必须与 `spec.viewport` 相同。超限时等比缩小参考图和视口，并按相同比例换算像素标注。Python 的 `render_wireframe_overlay(..., max_pixels=...)` 可为这次绘图设置预算，`CalibrationSpec` 本身仍检查默认上限。MCP 不接收 `max_pixels`。

### 3. 宏观拆件、纯平移局部沙盒与零落层试装并回
- 避免弱多模态模型在整城全局坐标里算错接缝，逐件按“取件 -> 局部施工 -> 试装 -> 差量并回”闭环作业：
  1. **纯平移取件**：调 `mega_scene(op="extract_part", id=<节点ID>, halo=5, road_surfaces=...)`。
     - 严格仅做**世界轴整数平移**（`local = world - origin_xyz`），**严禁对弧墙或楼梯做任意角度局部旋转**（Minecraft 方块仅支持 90 度无损旋转，强转必毁阶梯走势与朝向）。
     - 取件先算含核心与 halo 的包围盒体积，Y 按世界高度裁切。Python 的 `part_kit.extract_part` 默认 `max_cells=1048576`。超限即拒绝读取体素，并给出尺寸、所需格数和预算。MCP 可缩小 `halo`（默认 5），核心本身过大时应拆件。
     - 返回用 `base_revision` 记录当前主世界版本的 `PartKit`，自动切出核心盒 `core_bbox` 与外扩只读环带 `halo_bbox`（带入真实坡脚地形、邻墙、共用立柱只读锁 `read_only_columns`、周边端口与 V2.1 道路路权）。
  2. **零落层内存试装**：在局部坐标内完成修改后（`UNSET` 保留原格，显式 `air` 才凿空），先调 `mega_scene(op="trial_fit_part", kit=..., voxels=..., foundation=...)`。
     - 在内存中叠回最新主世界做全项门禁，**绝不写入主世界任何图层**，也不像旧预制件那样静默丢弃碰撞方块。
     - 遇到以下任一问题会拒绝试装并返回坐标样例：① `world_revision` 已过期（主世界被改过，须重调 `extract_part`）；② 篡改核心盒外的只读环带；③ 越权修改归属相邻节点的 `shared_columns`；④ 碰撞 `locked` / 受保护节点；⑤ 底面支撑列悬脚（允许在核心盒内部按 `foundation` 逐列向下实景接地，严禁裙边越出包络盒穿街）；⑥ 侵入周边登记道路上空路权（同时返回功能终点寻路诊断）。
     - 按原因和归属分组，每组最多保留 16 条坐标样例，列在 `diagnostics`。`diagnostic_summary.hits` 是命中总次数，`affected_cells` 是所有组按空间坐标去重后的格数，`omitted` 是未展示的命中数。`groups` 给出各组相同口径的计数，同一格可命中多个组。
  3. **单件层差量并回**：试装 `passed=true` 后，调 `mega_scene(op="assemble_part", kit=..., voxels=..., foundation=..., dry_run=False)`。工具会先读回目标层现有快照、仅合并本零件核心差量再提交，不误删同层兄弟零件；若复验不通过仍保证主世界零写入。

### 4. 空间探针、双安全体积眼位与像素射线一键联查
- 调 `mega_probe` 支持以下精确 `op`：
  - 基础几何：`column`、`box`、`surface_map`、`layer_of`、`raycast`。
  - 路权与终点用 `roadway_airspace` 和 `endpoint_reachability`。后者的 `coverage` 按实例汇总 `expected_instances`、`tested_instances`、`missing_ports`、`reachable`、`unreachable`、`undetermined`。每个终点的状态和原因见 `instances[].endpoints[]`。通过 `mega_probe` 限定搜索盒传 `bounds`，通过 `mega_scene` 传 `bbox`。
    - Python 的 `walk.find_endpoint_path` 和 `access.check_endpoint_access` 都接受正整数 `max_visited`，默认 200000。内部 `_StartBudget` 用同一上限预筛道路候选起点，所有道路共用一次起点扫描。每个终点的搜索另可访问最多 `max_visited` 个位置，起点开销不扣减这个次数。MCP 没有这个预算参数。
    - `status="undetermined"` 时按 `reason` 处理。`start_budget` 表示候选起点未扫完，先缩小道路范围或精简 `road_surfaces`。`search_budget` 表示搜索访问数已达上限，可收紧搜索范围或在 Python 调整预算。`search_boundary` 表示搜索能越出当前边界，可扩大盒子复查。`no_walkable_road` 表示给定起点里没有可站立位置，应核对支撑和净空。只有完整搜索能排除通路时才报 `unreachable`。实例没有终点或没有登记到道路起点时另报 `untested`，原因分别为 `no_endpoints`、`no_registered_road`。
  - 双安全体积相机与选机位：`validate_camera` 与 `rank_camera_candidates`（以及 `mega_render` 的 `camera_mode` 与 `candidates` 参数）。
    - **街面玩家视角务必传 `camera_mode="player_eye"`**：脚下实心踏面地砖视为合法站立支承，仅检查脚部/头部空气净空与前方近距视线；空中自由机位用 `camera_mode="free_camera"`。
    - 给定目标与多个候选机位时，自动过滤不合法机位并按无遮挡目标可见面积排序，返回锁定镜头参数与 `world_revision`。
  - 像素与目标一键联查用 `inspect_pixel` 或 `inspect_view_target`。两者都用锁定的 `camera` 中的 `viewport`。前者传 `pixel` 和可选 `road_direction`，后者传 `target` 和可选 `component_ratios`。
    - 一键返回命中世界 `XYZ`、方块状态、写入层列表、深度、顺路/横路剖面摘要，以及**多候选实例归属**（`attribution`: `"unique"` / `"ambiguous"` / `"unknown"` + `candidates`，同层多构件重叠时诚实列候选，不瞎猜）。
    - 透射感知可见度：自动区分**首层实体遮挡**与**透过玻璃等半透明块仍可见的目标面积**，分列返回绝对世界尺寸、构件比例、目标可见像素占比、最大连续可见块面积与画幅位置（不把形似、绝对尺度与可见面积揉成一个失真总分）。
    - 仅在需要整张实例归属图时传 `include_instance_map=true`（默认关闭）。`instance_map` 的 `MAX_INSTANCE_MAP_PIXELS=65536` 按视口宽乘高计，超限报错。等比缩小锁定相机的视口并重选像素，或关闭 `include_instance_map` 继续查询。
  - `surface_map` 按 XZ 闭区间与 `stride`（默认 4）预计算采样点数。`DEFAULT_MAX_SURFACE_SAMPLES=16384`，超限时零读块，返回 `status="sample_budget_exceeded"`、`samples`、`max_samples`。可用 `recommended_stride` 重查，或按 `tiling.first_bounds`、`side_blocks` 和行列数分块保留原步长。MCP 调整 `bounds` 和 `stride`，只有 Python 的 `surface_map` 接受 `max_samples`。
  - 透视图可能机位合法而主体仍被裁切。`mega_render`、`validate_camera` 和 `inspect_view_target` 返回的 `framing_warning` 会标出 `clipped_sides` 与 `out_of_frame_corners`。给 `mega_render` 传节点 ID 或包围盒作为 `frame_target` 自动取景，或手动后撤机位再检查。目标入框或场景为空时该字段为 `null`。
- 视觉草图与剖切：`mega_render(quality="preview", view="plan", mode="semantic")` 查看分区与审计叠加；`view="section_x"` / `section_y` / `section_z` 配 `slice_at`、`slab_thickness` 查剖面；`mode="diff"` 配 `revision` 查看增删改热力图。

- 语义视图使用 Python 的 `views.semantic` 按基础方块名分类，先剥离命名空间及方括号里的状态属性。例如带 `waterlogged=false` 的干楼梯按楼梯材质着色，不会因属性名含 water 被涂成水色。

### 5. 交付审计、多掩膜用地统计与冷启导出
- 记录灰模的 `layer_version` 后可用 `drop=true` 移出活动层。用 `mega_layer_commit(layer=..., rollback=...)` 恢复历史版本时，其中的节点 ID 必须与其他活动层唯一。冲突时拒绝整次回滚，活动版本保持不变。错误消息给出精确冲突总数及最多 10 条节点 ID 与所在层的样例。
- `mega_scene(op="check_overlaps")` 调用 `scene.conflicts`。读 `events` 时按 `kind`、`origin_layer`、`culprit_layer` 区分组。每组 `voxel_count` 是精确体素数，`bbox` 覆盖全部命中，`samples` 最多列出按 XYZ 排序的前 16 个坐标。
- 调 `mega_audit` 统一过交付门禁：除越界、浮空、阶梯/拱洞净空、层间保护冲突与端口连通外，支持传：
  - `road_surfaces` 与 `search_bounds`：启用全量道路上空路权检查与构件功能终点覆盖率门禁；
  - `land_use_masks`：复用流式顶面扫描（不增加全城深扫开销），按 `site`（全场地）、`walled`（墙内实域）及命名 `wards`（各街坊）三种分母并列统计真实屋面/道路/水面/空地覆盖率并与登记用地对账；
  - `visibility_targets`：把关键锁定机位的目标可见度报告一并写入 `audit.json`。
- `mega_export_mesh` 传 `name` 与 `node` 或 `bounds`，导出 Greedy Meshing 的 `.obj`/`.mtl` 仅作为人类按需 3D 检视快照（不回写体素）。
- 终审无阻断问题后，调 `mega_world_finalize` 执行 26.3 原生冷启、日志检查与抽样方块属性校验，在运行目录 `exports/` 输出可游玩存档。

### 6. MCP 工具与 Python 参数速查（至 V3.2）

下表列出 MCP 可传的字段。各章另注的 Python 参数（如 `max_visited`、`max_cells`、`max_errors_per_kind`、`max_samples`、`max_pixels`）不属于对应的 MCP 工具签名。

| MCP 工具 | 关键 `op` / 新增参数 | 用途 |
| --- | --- | --- |
| `mega_layer_commit` | `blockout`、`layer`、`rollback` | 参数化白模、负空间凿空及回滚，回滚前检查跨活动层 ID 冲突 |
| `mega_scene` | `list`、`upsert`、`remove`、`check_overlaps` | 场景大纲、保护与共用立柱管理 |
| `mega_scene` | `roadway_airspace`、`endpoint_reachability` | 读终点的 `status` 和 `reason` 区分未决与不可达 |
| `mega_scene` | `calibrate_wireframe` | 参考图透视/正交稀疏线框叠图与锚点误差 |
| `mega_scene` | `extract_part` 的 `halo`、`trial_fit_part`、`assemble_part` | 取件受体积上限约束，试装查看 `diagnostic_summary` 后再并回 |
| `mega_probe` | `validate_camera`、`rank_camera_candidates` | `player_eye` / `free_camera` 双体积校验与选机位 |
| `mega_probe` | `inspect_pixel`、`inspect_view_target` 的 `include_instance_map` | 查命中体素或目标可见度，实例图另受像素预算约束 |
| `mega_probe` | `surface_map` 的 `bounds`、`stride` | 顶面采样图超限时按建议增大步长或分块 |
| `mega_render` | `width`、`height`、`use_chunky`、`camera_mode`、`candidates`、`frame_target` | 查看 `framing_warning`。终审透视优先复用合格的 Chunky 快照，失败时回退软件 2× SSAA |
| `mega_audit` | `road_surfaces`、`search_bounds`、`land_use_masks`、`visibility_targets` | 交付门禁、路网错误聚类与多分母用地统计 |
| `mega_audit` | `min_cavity_depth`、`min_overhang_area`、`max_overhang_warnings` | 控制无支撑悬挑警告的阈值和数量 |
| `mega_world_finalize` | `spawn`、`export_name`、`checks` | 冷启抽查并导出，所有抽样共享一次验证期限 |

Python 脚本可直接使用以下接口。

| Python 接口 | 参数与默认值 | 结果或处理方式 |
| --- | --- | --- |
| `find_endpoint_path`、`check_endpoint_access` | `max_visited=200000` | 起点扫描和每个终点的搜索分别受限，超限按 `reason` 调整 |
| `walk_graph`、`audit` | `max_errors_per_kind=50` | 前者按错误簇取样，后者按错误类别取样，均保留精确计数 |
| `VoxelPatch.merge`、`VoxelPatch.write` | `strategy="overwrite"`，原始数组可传 `source_palette` | 合并独立调色板时按规范方块状态重映射 |

## 资产与精模施工

### 1. 逐件制作并验收资产

- 用 `mega_prefab_save` 保存小样。单件格式为 `{ "primitive": "...", "params": {...} }`，组合件用对象数组并可为每件指定 `at`、`turns`、`mirror`、`strategy`。为组合件传入建筑锚点 `anchor` 和入口等连接口 `ports`。
- 用 `mega_prefab_inspect` 查看四向转台和几何体检。确认透视里的拱券有深度，门窗能看出开孔、窗台与后置窗棂，塔冠有收分且屋面有真实台阶。
- 审图和体检都通过后以 `accept: true` 复调检查工具，写入 `verified` 与审图路径。用 `mega_prefab_list` 核对入库状态。

### 2. 落位地形和主骨架

- 用 `mega_layer_commit` 提交 `00_terrain`。地形参数含 `bounds`、`seed`、`relief`、`talus`、`terraces`、`channels`。台地参数为 `x,z,y,radius_x,radius_z,shoulder`，峡谷为 `path`、`half_width`、`depth`、`wall_slope`。
- 先画主拱、次拱、登山轴线和崖壁排水路径。给塔座与桥墩规划承重区，给开孔和可行走台阶预留净空。用不规则岩肩、碎坡和坡面植被保持山体连续。
- 在脚本里用 `TerrainField.sections(palette)` 把实际地形流入 `LayerStore.replace_layer`。用 `ground_at(x, z)` 取最终实岩顶面，台地和峡谷的后续改动要重算受影响的脚位。
- 判断支撑请用 Python 的 `TerrainField.solid_section(origin)`。它返回与 section 对齐的布尔掩膜，按 `ContourBench` 的生成顺序扣除券廊空腔，并保留原岩范围内由后续挡墙填实的格子。只按顶面高度推断实心，会把券廊内的悬脚误作已接地。

### 3. 贴地装配并离线提交

- 小规模装配可向 `mega_layer_commit` 传层名和 `placements`。每项含已验收资产的 `name` 和 `at`，可附整数四分之一圈 `turns`、`mirror` 和 `palette_swap`。靠地的承重列由 `ground_skirt` 延伸进实岩，架上的屋顶等附件传 `grounded: false`。
- 推断脚位以 3×3 连续基脚识别主承重区，1–2 格悬挑只补最多 3 格的近地空隙。明确登记的 `VoxelPatch.support` 保留独立承重柱。护基默认每下降 5 格外放 1 格，最多 12 格，沿高差混用石砖、安山岩和圆石。Python 直接调用可传 `batter_step` 和 `batter_limit`。拱门与道路各自落位后，再用高优先级图层切出全深净空。
- 大型布局可在 Python 中调用 `Assembler.place/grid/arc/curve`，按 `10_foundations`、`20_landmarks`、`30_districts`、`40_details`、`50_foliage_water` 顺序分层。图层按名字排序。相同名称的新版本会重算受影响的区块及连接邻居。用该层之前的 `layer_version` 可回滚。
- Python 跨 `Palette` 拼接时用 `VoxelPatch.merge(other, offset=..., strategy=...)`，它按来源调色板的规范方块状态名（含属性）自动重映射到目标 ID。用 `VoxelPatch.write(origin, blocks, strategy=..., source_palette=...)` 写原始数组时要显式传入来源调色板，省略就按目标 ID 解释。`blocks` 为三维 `uint16`，各边长 1 至 16。两种写法均检查索引有效性。
- 小心区分 `UNSET` 与空气。前者透出下层，后者通过 `carve_air` 真实切掉窗洞、门洞和通道。普通资产覆盖用 `overwrite`，保留已存在材料用 `keep_solid`。两者都跳过来源空气。`carve_air` 同时写入显式空气和实体，三种策略都跳过 `UNSET`。每次记录 `world_revision`。
- 区块格式固定为 DataVersion 5023、`yPos=-4`、Y=-64…2031。局部修改不重新编码同 Region 的其它区块。保持工作世界停服再提交。

### 4. 清零几何问题

- 用 `mega_audit` 查越界、悬空簇、台阶和拱洞。对未落盘的超界设计传 `intents`（包围盒数组）。在图层里登记拱洞全深净空和台阶路径，并用 `landings` 标明上下出口应接的实地。
- `audit` 与 `mega_audit` 对大面积无支撑底面给出 `warnings` 中的 `unsupported_overhang`。默认 `min_cavity_depth=6` 格、`min_overhang_area=64` 格，按相连底面面积优先保留最多 `max_overhang_warnings=30` 个。报告含 `area`、`max_cavity_depth` 和 `bbox`。登记的桥、拱及净空可豁免对应范围。设 `max_overhang_warnings=0` 只关闭此警告，不影响错误检查或通过条件。
- Python 的 `walk_graph(..., max_errors_per_kind=50)` 把同类且端点相邻的路网错误（如未登记的断崖 `unregistered_barrier`）聚成簇，每类优先展示较大的 50 簇。每条含 `cluster_size` 和坐标样例 `samples`。审计的 `walk_graph.error_counts` 按类精确计边，`total_barriers` 是全部未登记障碍边数，`cluster_counts` 按类精确计簇，`truncated_count` 是未展示的簇数。
- Python 的 `audit(..., max_errors_per_kind=50)` 按类保留高影响样例，优先可见浮空与影响范围大的问题。设为 0 可仅计数。读取 `stats.total_errors` 和 `stats.error_counts` 获取精确总数与分类计数（路网按簇计）。顶层 `omitted_count` 与 `stats.truncated_count` 均为省略的错误条数，`floating_closeups` 最多 20 项。MCP 使用默认限额，判定以 `passed` 和精确统计为准。
- 按报告 `closeup_camera` 查找缺陷。处理完整承重、开口与路线后重新验算，保持 `out_of_bounds=0` 和 `floating_components=0`。四面空白墙和条码式重复是视觉警告，逐面看图决定修整范围。
- 规模统计读最终 `stats.non_air_voxels`、`stats.occupied_chunks` 与 `stats.occupied_bounds`。逐层写盘报告中的体素数对应本轮重算的区块，同一区块可能重复出现。无切沟山体中，距实岩表面超过 48 格的完整内部 section 使用统一石材，外露岩层保留三维混材。

### 5. 远近景终审并冷启交付

- 用 `mega_render` 输出远景、南/东/北或四向立面、俯视及重点特写。透视参数使用 `eye`、`target`、`fov`，`max_distance` 可省略。工具同时返回 PNG 与路径、机位、用时等元数据。
- 终审透视用 `quality="final"`。软件默认 2× 超采样（SSAA），`mega_render` 接受宽、高各 1 至 4096 的整数，软件后端支持这一尺寸范围。设 `use_chunky=true` 可请求路径追踪。Chunky 的 `exposure` 默认 0.79，接受有限正数。软件引擎使用自身光照。
- Chunky 优先使用显式 `CHUNKY_JAR`，设置后不会另选版本。未设置时，在 `tools/chunky/` 及 `mcserver/megabuild-audit/chunky-setup-*/settings/lib/` 中合并候选，按识别出的版本从高到低选择，2.5+ 优先于 2.4.x。Java 类路径只含选中的核心和同目录依赖，排除其他 chunky-core 及改名的核心 JAR。对有 `dimensions/minecraft/overworld/region` 的 26.3 世界，核心必须能确认是 Chunky 2.5+，场景写 `sdfVersion=10`。旧版或版本未知即拒用。
- `CHUNKY_MEMORY` 默认 `8G`，`CHUNKY_TIMEOUT` 默认 600 秒，分别控制 Java 堆和单次 CLI 调用。场景使用 BIGPACKED 八叉树，首次加载按 `chunkList` 建树。`-render` 成功后先复用本次 `snapshots/` 中的 PNG，优先 `scene-<spp>.png`、其次匹配采样数，再按新近顺序检查。校验尺寸、PNG 完整性和前景边缘后才采用。没有合格快照才额外运行 `-snapshot`。
- 未找到 Java、核心不兼容或 Chunky 渲染失败时，终审透视自动回退软件 2× SSAA，无需调用方捕获缺 Java 异常。检查返回的 `engine`、`ssaa`、`chunky.enabled` 与 `chunky.reason` 才能确认实际后端和降级原因。
- 看全图的体量、层次和远近雾，再看拱洞是否贯通、立面阴影能否显示柱廊进深、塔基和阶梯是否落地。用 `mega_world_finalize` 声明安全的 `spawn`、输出名和实服 `checks`。26.3 冷启回读成功后，完整存档位于该运行目录的 `exports/`。
- `mega_world_finalize` 的 `checks` 共用 Python `verify(connection, samples, timeout=30, poll_interval=0.15)` 的单调时钟总期限，两项时间单位均为秒，仅 Python 可调。区块未加载时按剩余时间轮询，到期后尚无验证结果的项标为 `unverified=True`、`matched=False`。返回列表的 `unverified_count` 属性汇总未验项，已添加的 `forceload` 在正常、超时或异常退出时均释放。MCP 的逐项结果见 `finalize-samples.json`，有未验项就不会导出存档。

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

## 连续台地与自定义建筑资产

- 在 `mega_layer_commit` 的地形对象里传 `benches`，每项用 `x,z,y,radius_x,radius_z,height,depth,bay,stories` 定义连续台面、挡墙高度和下缘券廊。多层同心台地按高度由低到高裁切，台缘券廊沿整圈排券，保留靠山侧支承。
- 台阶和大道可用 `Assembler.cut_stairway` 按全宽切出通道净空，也可给已验收台阶资产的 `placements` 项传 `cut: {"headroom": 5, "shoulder": 2}`。工具按变换后的截面切坡，单层露天台地可切到坡面。叠层作业保护上方结构，在返回的阶梯特征中查看 `capped_columns`。已知顶界可传 `ceiling_clamp`。工具按坡面和指定顶界中较低的一处收住，遇到更低的上层台地或已有顶板会提前停止。
- `mega_prefab_save` 支持 `columned_portico`、`bracket_balcony`、`gothic_parapet`、`ceremonial_arch`、`royal_dome` 和 `court_complex`。材质可用 `"warm_white"` 或自行传 `Masonry` 参数。皇家穹顶用青金石、蓝混凝土、金块与铜肋。
- 自定义资产在 `recipe.voxels` 中用 `boxes` 登记包围盒与 `state`，用 `blocks` 登记单格状态。复杂脚本可生成 `VoxelPatch` 并用 `voxel_recipe(patch)` 编码区段。组合资产的净空登记随子件变换，组合脚位用于推断承重。单件可显式登记 `supports`、锚点与连接口。入库前生成四向转台，通过几何体检，再显式 `accept`。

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
python -m pytest -q -p no:cacheprovider tests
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
