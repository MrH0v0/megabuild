# 巨构建造工具链重构计划（面向 `6.2sol` Worker）

> **目标**：以**最终巨构复刻成片效果**为最高优先级，构建一套专为千格级 / 亿体素级 Minecraft 巨构设计的**离线优先建造引擎 + 精细建筑资产 SDK + 自动几何体检 + 光影视觉闭环 + 独立巨构 MCP 服务（`megabuild/`）**，使下游建筑 Agent（如 `dsh+dsv41f`）能够真正复刻 `wish/` 目录中的白石山地巨城，而不是受困于活服 RCON `/fill` 与粗大长方体拼装。

---

## 一、架构决策与核心设计

### 1.1 为什么必须重构（已验证的现场根因）
1. **写盘瓶颈绑架建筑表现力**：现有 MCB 依赖活服 RCON `/fill`（`mcp_minecraft/jobs.py` 每 64 条命令 `save-all flush`），在 MC 26.3 超高世界（`Y=-64..2031`，每区块 **131 个 section**）中极易 OOM/超时，迫使建筑模型为了“省命令数”放弃自然崖壁、真拱券和楼梯/半砖细部，退化成轴对齐矩形盒拼装。
2. **建模抽象过低**：缺少地形贴地生根机制、真 MC 建筑语汇原语、带状态旋转的单件资产库与确定性几何体检，导致反复出现悬空塔底、断头台阶和“贴片黑板拱门”。
3. **视觉闭环严重失真**：旧正交渲染限制 12M 像素且无太阳光/阴影/AO（前后几百格白墙糊成一片），旧透视限制 `max_distance=512`、宽 960px 且无纹理，模型看不出纵深与结构穿帮。

### 1.2 核心架构决策（已定稿）
- **独立纯净的巨构 MCP 入口（防下游模型习惯性退回 `/fill`）**：
  - 提供独立 MCP 服务端 `megabuild/mcp_server.py`（并由 `lab/lab.py mega-mcp` 启动），只暴露高杠杆的巨构离线建造、资产工坊、体检与光影渲染工具，不混入旧版 20 个 RCON `/fill` 工具。
  - 原有 `mcp_minecraft/` 与 `tests/`（107 项测试）保持向后兼容全绿，仅做最小必要的启动器增强（`MC_MEMORY` 与 stderr 日志）。
- **双轨高保真视觉闭环**：
  - **必选内置引擎（`megabuild/renderer.py`）**：纯 Python + NumPy + Pillow，无限视距透视 + 分带大跨度正交，标配 **26.3 原生方块纹理 + 暖太阳方向光 + 真实体素阴影投射 + 冷天空环境光 + 体素 AO 凹角遮蔽 + 大气透视雾 + 终审 2× 超采样抗锯齿**。
  - **照片级终审眼（`megabuild/chunky.py`）**：优先集成 Chunky CLI（支持高空世界路径追踪）；若可自动获取/已安装 Chunky JAR 则在验收中出路径追踪成片，若受网络/离线环境限制无法获取则清晰标注并以 `renderer.py` 的 2K 超采样高质模式作为硬保底，不得阻塞主流程，也不得伪造结果。

### 1.3 系统数据流

```mermaid
flowchart LR
    subgraph Builder["下游建筑 Agent (dsh+dsv41f 等)"]
        B1["1. 小沙盒精雕单件资产"]
        B2["2. 地形场 + 总图装配"]
        B3["3. 审图 + 体检驱动修补"]
    end

    subgraph MegaBuild["megabuild/ 巨构引擎 (纯 Python + NumPy + Pillow)"]
        P["prefab.py & grammar.py\n精细建筑原语 + 全状态旋转资产库"]
        T["terrain.py\nSDF/噪声崖壁 + 自动贴地生根"]
        L["anvil.py & world_store.py\n稀疏高空 .mca 离线直写 & 图层合成"]
        U["audit.py\n越界 / 悬空 / 断头 / 空白面体检"]
        R["renderer.py + chunky.py\n无限距暖阳冷影/AO/雾效 + 路径追踪"]
        MCP["mcp_server.py\n独立纯净巨构 MCP 工具面"]
    end

    subgraph MC26["Minecraft 26.3 验证与交付"]
        M["离线 Region (.mca)\nDataVersion=5023, Y=-64..2031"]
        S["26.3 服务端冷启验服\n可配 MC_MEMORY + 存档导出"]
    end

    Builder <--> MCP
    MCP --> P & T & L & U & R
    P --> L
    T --> L
    L --> M
    M --> U
    M --> R
    M --> S
```

### 1.4 环境与 Minecraft 26.3 精确格式基线（已从本机实测核实）
- **Python 依赖**：当前 `.venv` 为纯 `numpy 2.4.1` + `Pillow 12.2.0`（Windows）。核心引擎严格保持**纯 Python + 向量化 NumPy + Pillow**，不引入需要本地 C/C++ 编译器的脆弱依赖。
- **MC 26.3 区块格式**：
  - `DataVersion = 5023`
  - Overworld 区域路径：`<world>/dimensions/minecraft/overworld/region/r.<rx>.<rz>.mca`（通过 `mcp_minecraft/mc.py` 的 `dimension_region()` 解析，勿写死旧版 `world/region/`）
  - 高度范围（`lab-height` 数据包）：`min_y = -64`, `height = 2096`, `max_y = 2031`, `yPos = -4`，共 **131 个 section（`Y = -4 .. 126`）**
  - **关键边界硬约束**：Anvil section 的 `Y` 字段是**有符号 `TAG_BYTE`（`[-128, 127]`）**，`126` 距上界仅差 1，编码层必须显式校验 `-4 <= sy <= 126` 并拒绝越界坐标，禁止静默溢出或回绕。

---

## 二、硬性红线与 `6.2sol` Worker 执行守则

1. **绝不破坏现有存档与实验产出**：禁止修改、覆盖或删除 `mcserver/lab/server/world`、`mcserver/lab/exports/`、`build/` 和 `wish/`。所有开发世界、探针产出和渲染图必须写入隔离目录 `mcserver/megabuild-audit/<run-id>/`。
2. **绝不破坏现有测试**：仓库既有 `tests/` 下的 107 项测试必须保持全绿；不得破坏原有 `mcp_minecraft/` API。
3. **禁止偷懒回退到 RCON 写巨构**：`megabuild/` 所有主写入链路必须是离线 `.mca` 直写，活服 RCON 仅用于最终验服或单机交互。
4. **禁止全局稠密 3D 数组**：2000×2096×2000 稠密 `uint16` 数组单份超 16 GB，必 OOM。全链路必须使用 **`16×16×16` 稀疏 section** 和 **按 `512×512` Region 流式处理**，单进程峰值内存红线 **< 2.5 GiB**。
5. **分支与保密规范**：在独立新分支（如 `feat/megabuild-engine`）开发；代码置于 `megabuild/`，单元测试置于 `tests/test_megabuild_*.py`，真实探针置于 `lab/mega_*.py`，交接文档置于 `docs/MEGABUILD-HANDOFF.md`。严禁打印或提交 `mcserver/` 内任何 RCON 密码。
6. **严格按阶段推进（Gate-by-Gate）**：严格执行 Phase 1 → 2 → 3 → 4 → 5。**每个 Phase 必须先通过全部单元测与真实探针、记录真实测量数字与产出图路径，才允许进入下一 Phase**。

---

## 三、分阶段实施计划与硬验收门禁

### Phase 1：高空稀疏离线 Anvil 引擎与图层合成器

**交付文件**：
- `megabuild/__init__.py`
- `megabuild/anvil.py` — MC 26.3 稀疏高空 Anvil 读写器：
  - `ChunkBuffer` / `SparseSection`：按 `sy ∈ [-4, 126]` 仅存储非空 `16×16×16` `uint16` section，空 section 以单元素 `minecraft:air` 调色板写出，严格校验 `Y ∈ [-64, 2031]`；
  - 向量化 bit-packing（`bits = max(4, ceil(log2(len(uniq))))`），输出 MC 26.3 兼容 Chunk NBT（`DataVersion=5023`, `yPos=-4`, `Status='minecraft:full'`, `isLightOn=Byte(0)`, 131 段 `PostProcessing`, `biomes`, `block_entities`, `block_ticks`, `fluid_ticks`, `structures`）；
  - **零解压增量 Region 更新**：修改单个 `.mca` 时，用 `nbt.chunk_payload()` 原样拷贝未修改区块的压缩字节，仅重编码脏区块（支持 `zlib` 级别可配，默认 `level=2`），校验单 chunk 压缩后扇区数 `<= 255`，通过同目录临时文件 + `os.replace()` 原子替换；
  - 写盘前强制校验 `worldfiles.instance_lock` 与 `offline_world` 锁，若目标世界被活服占用则立即报错拒绝。
- `megabuild/world_store.py` — 分层世界合成与离线连接修正：
  - `LayerStore`：支持有序命名图层（如 `00_terrain`, `10_foundations`, `20_landmarks`, `30_districts`, `40_details`, `50_foliage_water`），每层以稀疏补丁保存，修改任一图层只重合成受影响的 region，支持回滚与增量提交；
  - **离线批量状态修正**：复用 `mcp_minecraft/mc.py` 的 `connected_state` / `normalize_block` 逻辑，落盘前于内存一次性算好围栏、石墙、玻璃板、铁栏杆的 4 向连接态及树叶 `persistent=true`。
- 最小启动器增强（保持向后兼容）：
  - `mcp_minecraft/mc.py` 与 `lab/lab.py`：支持 `MC_MEMORY`（如 `8G`/`12G`）和 `MC_DISABLE_WATCHDOG=1`（`max-tick-time=-1`），将 `mc.py` 服务端 `stderr` 重定向至日志文件而非 `DEVNULL`。

**Phase 1 硬门禁**：
1. `pytest tests/test_megabuild_anvil.py`：验证 `Y=-64`/`Y=2031` 边界、越界报错、增量写保留同 region 其余已有区块字节不变、离线连接状态与树叶 `persistent=true`、活服锁定拒绝。
2. 真实 26.3 探针 `lab/mega_scale_probe.py`：
   - 隔离初始化带 `lab-height` 的 26.3 世界；
   - 离线写入 **1024×1024 占地、横跨 `Y=0..2031`、至少 50,000,000 个非空气精细方块**（含噪声起伏 + 楼梯/半砖/石墙状态）；
   - **定量门槛**：写盘耗时 **< 90 s**、峰值内存 **< 2.5 GiB**；
   - 启动真实 Minecraft 26.3 服务端冷启加载，随机抽检 500 格（必含 `Y > 1800` 及带状态方块），读回 **100% 一致**，日志无 Chunk 报错或区块重置。

---

### Phase 2：地形贴地引擎、精细建筑构件语汇与单件资产工坊

**交付文件**：
- `megabuild/terrain.py` — 地形高度场与 3D SDF 引擎：
  - 向量化 2D/3D FBM、Ridged Multifractal 山脊、陡崖侵蚀、阶梯台地削平（自然挡墙过渡）、碎石坡（talus）、峡谷/河道/瀑布布尔雕刻；
  - 按坡度与海拔自动混合岩石/苔石/草皮材质，彻底取代“黑灰蛋糕台阶”；
  - **核心防悬空原语**：`TerrainField.ground_at(x, z)` 与 `ground_skirt(patch, terrain, base_materials)` —— 任何建筑/塔基/拱墩放置时，自动沿底面各列向下生长石基直至嵌入地形实岩，从机制上杜绝悬空塔底与垂空桥脚。
- `megabuild/grammar.py` — 真 MC 精细建筑构件库（自动产出正确块状态与朝向，禁止用扁平长方体糊弄）：
  - `arch_vault(...)`：多层嵌套圆拱 & 哥特尖拱（倒置/正置楼梯 + 半砖平滑拱腹、拱心石、嵌套线脚、挑檐）；
  - `recessed_window(...)`：真凹进拱窗/柳叶窗（石墙/栏杆窗棂 + 玻璃 + 窗台半砖 + 窗楣，禁止 1 格黑块贴片）；
  - `arcade_colonnade(...)`：直线与弧形多层券廊/柱列（柱础、柱身、柱头、女儿墙栏杆）；
  - `spire_tower(...)` & `rotunda_dome(...)`：多段收分哥特尖塔（扶壁、飞扶壁、女儿墙、收分石顶而非 1 格细铜针）与圆形柱廊穹顶塔；
  - `pitched_roof(...)`：真实楼梯+半砖双坡/四坡屋顶与山花挑檐；
  - `grounded_stairway(...)`：连续真台阶（自动按起止高程计算踏步与平台，下方实心颊墙与挡土墙自动落地，禁止凌空截断）；
  - `foliage_cluster(...)` & `waterfall(...)`：柏树/松树/灌木树池与多级悬崖瀑布。
- `megabuild/prefab.py` — 单件资产工坊与总图装配器：
  - `.mbprefab.npz` + `.json` 清单（体素数组、调色板、基准锚点、连接口标签、验收状态 `verified`、验收渲染图路径）；
  - **精确 90°/180°/270° 旋转与 X/Z 镜像**：完整变换全部 MC 方块状态——`facing`、`axis`、`north/east/south/west`（含 `wall` 的 `none/low/tall`）、楼梯 `shape`（`inner_left/right`, `outer_left/right`）、门/活板门 `hinge`；
  - `Assembler`：支持批量贴地装配（自动调用 `ground_skirt`）、沿圆弧/曲线/网格阵列排布、调色板替换（Palette Swap）及冲突策略（`overwrite` / `keep_solid` / `carve_air`）。

**Phase 2 硬门禁**：
1. `pytest tests/test_megabuild_prefab.py`：全部带朝向方块状态 4×90° 旋转恒等、2× 镜像恒等；楼梯内外转角与石墙高低连接旋转完全正确；斜坡贴地装配 0 漏缝。
2. `pytest tests/test_megabuild_grammar.py`：每种建筑构件的 3D 几何不变量全部通过（拱洞净空、台阶相邻落差 `<= 1` 且底部落地、尖塔不越界）。

---

### Phase 3：确定性几何与空间自动体检器

**交付文件**：
- `megabuild/audit.py`：
  1. **越界审计**：精确报告试图超出 `Y ∈ [-64, 2031]` 或声明场地盒的坐标聚类与数量；
  2. **3D 悬空连通块检测**：分块 6-邻接（可配 26-邻接）连通分量分析，检出未接触地形/底面支撑层的独立非空气结构簇（支持装饰白名单如吊灯/链条），输出每个悬空簇的 `bbox`、`voxel_count`、`gap_to_ground` 及推荐特写机位 `closeup_camera`；
  3. **台阶与拱洞连通性体检**：检测注册台阶的凌空截断与注册拱洞的误堵塞；
  4. **四面立面覆盖与低熵条码检测**：从南/北/东/西扫描可见表面，标出大面积裸露空白墙或过度单调重复墙面；
  - 统一输出结构化 JSON（`passed`, `errors`, `warnings`, `closeup_cameras`）。

**Phase 3 硬门禁**：
1. `pytest tests/test_megabuild_audit.py`：对人工故障夹具（悬空塔、断头台阶、超 `Y=2031` 尖顶、背面空白墙）达到 **100% 检出**；对合规样板 **0 误报**。
2. 对现有 V7 场地执行**只读**校准审计（绝不改写任何文件），验证能自动检出其已知的悬空与超界缺陷。

---

### Phase 4：带暖阳冷影/AO/大气雾的无限距离线渲染器 + Chunky 终审桥接

**交付文件**：
- `megabuild/renderer.py`（纯 NumPy + Pillow，直读 `.mca` 或内存体素）：
  - **解除大范围硬限制**：
    - 透视渲染支持 **无限视距（实测覆盖 `max_distance = 4000+` 格）**，采用两级稀疏加速（Chunk/Region 包围盒 + `16×16×16` section 跳空 DDA），支持最高 `1920px` 宽及终审 `ssaa=2` 超采样抗锯齿；
    - 四向正交立面采用**水平分带流式渲染自动拼接**，彻底移除 12M 中间画布上限；
  - **高质感立体光照管线**：
    1. **暖太阳方向光 + 真实体素投射阴影**（可配太阳方位角/仰角，让拱洞深影、塔群互投阴影、山体阴坡立即可读）；
    2. **冷天空环境光 + 体素环境光遮蔽（Voxel AO）**（检查法向切平面 8 邻域遮挡，窗洞/凹龛/檐口/柱廊自然呈现明暗层次，彻底消灭白纸感）；
    3. **大气透视雾（Aerial Perspective + 高度雾）**（按视线距离向天空蓝灰平滑过渡，拉开 2000 格前中后景纵深）；
    4. **MC 26.3 原生纹理采样**（复用客户端 JAR 纹理，透视与正交均支持真实贴图、楼梯/半砖形状及水体/玻璃半透明合成）；
  - **标准审图机位套件**：`asset_turntable`（单件资产 4 角度验收拼图）、`megacity_overview`（四向带阴影立面 + 45° 远景透视主图 + 俯视）、以及针对 `audit.py` 缺陷的自动特写图。
- `megabuild/chunky.py` — Chunky 路径追踪终审桥接：
  - 支持自动探测（`CHUNKY_JAR` / `tools/chunky/`）或按需引导拉取 Chunky CLI，自动生成 `scene.json` 并用本机 Java 25 无头渲染照片级终审图；若无网络或未安装则清晰报告状态并无缝回落到 `renderer.py` 高质量超采样模式。

**Phase 4 硬门禁**：
1. `pytest tests/test_megabuild_renderer.py`：验证阴影投射方向、凹角 AO 变暗、大气雾深度单调性、透明合成、`2400×2000` 正交不报错、`max_distance=3000` 透视不超上限。
2. 真实渲染探针 `lab/mega_render_probe.py`：
   - 对 Phase 1 的 1024×1024 高空世界及只读的 V7 场地出图；
   - **定量门槛**：单张 `1600×900` 远距透视（>1500 格，含纹理+阴影+AO+雾效）耗时 **< 25 s**、峰值内存 **< 2.5 GiB**；画面清晰呈现阴影投影、凹角明暗与远近雾感。

---

### Phase 5：独立巨构 MCP 入口、端到端垂直切片样板与下游交接

**交付文件**：
- `megabuild/mcp_server.py` + `lab/lab.py` 新增 `mega-mcp` 子命令（**独立纯净的巨构 MCP 工具面**，不混入旧 RCON `/fill` 工具，防止下游建筑 Agent 退回低效习惯）：
  - `mega_world_init`：初始化隔离高空工作世界（自带 `lab-height`）与图层库；
  - `mega_prefab_save` / `mega_prefab_inspect` / `mega_prefab_list`：单件精雕资产入库、自动体检与 4 角度带光审图验收；
  - `mega_layer_commit`：离线图层合成与原子写入 `.mca`（支持按 region 增量更新，返回 `world_revision` 与统计）；
  - `mega_audit`：运行确定性几何体检，返回缺陷列表与推荐特写机位；
  - `mega_render`：带暖阳冷影/AO/雾效的无限距透视、分带正交与特写渲染（返回 `image/png` + 路径 + 元数据；支持 `quality="draft"|"final"` 与可选 Chunky 终审）；
  - `mega_world_finalize`：离线交付后用 26.3 服务端冷启验服/升版并导出最终可游玩存档。
- `lab/mega_slice_probe.py` — **以 `wish/` 参考图为审美标杆的端到端垂直切片验收**：
  - 在隔离世界按标准工作流搭建 **`wish/` 风格的核心切片（约 384×384×480）**：
    1. 制作并单独验收 5 件精细资产（双层嵌套主拱、多段收分哥特尖塔、圆穹顶柱廊塔、弧形多层券廊、阶梯坡顶民居）；
    2. 生成自然噪声陡崖山体 + 阶梯台地 + 崖壁瀑布；
    3. 贴地装配全部资产 + 落地登山大台阶；
    4. 执行 `mega_audit` → 必须 **0 越界、0 非法悬空**；
    5. 执行 `mega_render`（若 Chunky 可用同步出路径追踪大片）→ 输出远景主图、南/东/北三向带阴影立面、拱门与台阶近景特写；
    6. 启动真实 MC 26.3 服务端冷启加载校验并导出完整存档。
- `docs/MEGABUILD-HANDOFF.md` — 给下游建筑 Agent（`dsh+dsv41f` 等）的精炼实战手册：
  - 固化**五步强制流程**：① 单件资产工坊逐件精雕并过审图 → ② 地形场与主骨架落位 → ③ 贴地装配各区并融合崖壁 → ④ `mega_audit` 悬空/越界/断头清零 → ⑤ 远近景光影终审与 26.3 冷启导出。

**Phase 5 硬门禁（最终验收清单）**：
1. 既有 107 项测试 + 新增全部 `tests/test_megabuild_*.py` **100% 通过**。
2. `lab/mega_scale_probe.py`（50M 精细体素离线写入 + 26.3 实服 500 格回读）**100% 通过**。
3. `lab/mega_slice_probe.py` 产出图经视觉核查：自然岩山非蛋糕台阶、真多层拱券非黑板贴片、塔基与台阶 100% 落地、阴影/AO/大气雾层次清晰、26.3 冷启无报错。
4. 通过标准 MCP stdio 客户端走通 `lab/lab.py mega-mcp` 握手、工具发现与全链路调用（返回有效 PNG 与 JSON），且旧 `lab/lab.py mcp` 零回归。

---

## 四、里程碑与定量门槛速查表

| Phase | 核心产出 | 必跑命令 | 硬验收门槛 |
| --- | --- | --- | --- |
| **P1** | `anvil.py`, `world_store.py`, 启动器 `MC_MEMORY` | `pytest tests/test_megabuild_anvil.py` + `lab/mega_scale_probe.py` | 50M 精细体素写盘 < 90 s；内存 < 2.5 GiB；26.3 实服 500 格回读 100% 匹配 |
| **P2** | `terrain.py`, `grammar.py`, `prefab.py` | `pytest tests/test_megabuild_prefab.py tests/test_megabuild_grammar.py` | 全部状态 4×90° 旋转恒等；斜坡贴地 0 漏缝；拱洞/台阶几何不变量全过 |
| **P3** | `audit.py` | `pytest tests/test_megabuild_audit.py` + V7 只读校准 | 故障夹具 100% 检出；合规样板 0 误报；能抓出 V7 现有悬空与超界 |
| **P4** | `renderer.py`, `chunky.py` | `pytest tests/test_megabuild_renderer.py` + `lab/mega_render_probe.py` | 1600×900 远距透视（>1500 格，含纹理+阴影+AO+雾效）< 25 s；内存 < 2.5 GiB |
| **P5** | `mcp_server.py`, `mega_slice_probe.py`, `MEGABUILD-HANDOFF.md` | 全量 `pytest` + `lab/mega_slice_probe.py` + MCP stdio 冒烟 | `mega_audit` 0 越界 0 悬空；26.3 冷启无错；新旧测试 100% 全绿 |
