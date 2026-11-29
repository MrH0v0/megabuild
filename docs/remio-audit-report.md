# 宏伟巨筑 · 架构与代码质量审视

**审视结论**　建议先修图层提交与回滚。离线核实了两个会误导建造者的结果：一次返回参数错误的请求，仍能在下一次普通提交时写入区块；清空地形层后，一个悬空方块在站点审计中通过。Windows 完整测试套件 **205 项通过，0 项失败，0 项跳过**。这两条业务路径均未被现有断言覆盖。

基线为当前工作树提交 `2f54993`。本报告复核了已有 Carbon 预扫描，并补查主工作树独有的脚本。文中的普通路径相对当前工作树，`../../` 开头的引用指向同一提交的主工作树，行号以本次读取的文件为准。证据分为现有测试、临时数据实测和静态调用链。临时数据均在系统临时目录中生成。未连接实际服务器、启动 JVM、运行在线探针、读取实例配置值或写入现有存档。Linux、原生冷启动及真实 RCON 断线属于未验证项。

## 一、架构全景

| 范围 | 入口、依赖与数据流 | 持久化或运行边界 |
| --- | --- | --- |
| 巨构建模 | `megabuild/geometry.py:35` 保存稀疏体素补丁。`megabuild/grammar.py:326` 等建筑原语与 `megabuild/terrain.py:145` 的地形场、开挖及基础裙边产生几何。`megabuild/prefab.py:32` 变换方块方向，`megabuild/prefab.py:255` 负责装配。 | `megabuild/anvil.py:24` 定义 DataVersion 5023、Y=-64..2031、段号 -4..126。补丁用 0 表示写空气、65535 表示保留下层。`megabuild/prefab.py:200` 保存 NPZ 和清单，加载时校验摘要及调色板。 |
| 巨构落盘、审计与制图 | `megabuild/mcp_server.py:361` 复用 stdio 协议层注册 8 个工具。图层版本 → `megabuild/world_store.py:235` 合成 → `megabuild/anvil.py:263` 重写受影响的区域；`megabuild/audit.py:574` 检查连通、净空、立面及覆盖情况。`megabuild/renderer.py:102` 建稀疏场景索引，`megabuild/chunky.py:48` 生成可选的 Chunky 场景。 | 每个运行目录保存图层 SQLite、站点 JSON、实例世界和预览。SQLite 保留原始区块与脏区块；区域文件逐个原子替换。`megabuild/mcp_server.py:310` 的最终导出依赖实验运行时进行冷验收。 |
| 在线 MCP 与 RCON | `.mcp.json` 指向 `mcp_minecraft/mcp_server.py`，源码有 25 个 `@tool` 注册。协议分派进入 `mcp_minecraft/mc.py:142` 的 RCON 客户端。直接建造由 `mcp_minecraft/mc.py:390` 持实例锁、检查版本并加载区块；批量体素入口为 `mcp_minecraft/mc.py:1407`。 | RCON 有包长和终止符检查，命令按序收发。即时工具根据回包报告结果。持久任务另存 SQLite 命令计划、世界身份、检查点与强加载票据；任务锁和实例锁分别保护同一作业与同一写入过程。见 `mcp_minecraft/jobs.py:99`、`mcp_minecraft/jobs.py:155`、`mcp_minecraft/jobs.py:266`。 |
| 世界文件与渲染 | `mcp_minecraft/nbt.py:191` 读取 Anvil 扇区，`mcp_minecraft/mc.py:775` 解出区块，`mcp_minecraft/mc.py:965` 建快照。`mcp_minecraft/isorender.py:452` 输出等距图，`mcp_minecraft/worldview.py:131` 用区块签名更新立面，`mcp_minecraft/blockcolors.py:61` 提供颜色。巨构几何读取器复用同一套世界读取接口。 | `mcp_minecraft/worldfiles.py:78` 检查存档会话锁，`mcp_minecraft/worldfiles.py:103` 支持发布失败后恢复旧目录。普通世界导入与导出已有暂存目录，见 `mcp_minecraft/mc.py:540`、`mcp_minecraft/mc.py:648`。 |
| `mcserver/` 与 `lab/` | 当前工作树没有 `mcserver/`，Git 无跟踪条目；主工作树中仅枚举到 `lab/`、`maintainer-audit/`、`megabuild-audit/`、`renders/` 四个一级目录。默认实例位置由 `mcp_minecraft/mc.py:41` 决定；实验实例选择见 `lab/lab.py:17`；巨构运行根见 `lab/mega_runtime.py:15`。 | `.gitignore` 排除运行态。按源码设计，实例配置含连接凭证，世界、备份、渲染和 `.mcb-jobs/jobs.sqlite3` 各有用途。此处未推定本机具体实例状态。`lab/batch.py:92` 将数组交给持久任务；`lab/lab.py:313` 提供巨构 stdio 入口。 |
| `mapgen/` | `mapgen/build.py:12` 使用稠密数组生成 Sky Gardens；`mapgen/world.py:104` 写区域，`mapgen/render.py:50` 输出预览。`mapgen/finalize.py:26` 建临时工作目录，随后调用 `mapgen/server.py:13` 运行原版服务端，最终由 `mapgen/world.py:22` 打包。 | 该生成器的区块格式常量为 4790，源码说明后续由服务器升级。ZIP 先写临时文件并校验，再替换交付包。完整 finalize 会运行 Java，本轮只检查源码和离线测试。 |
| 根目录安装、补丁与拼图 | 当前工作树根部的 Python 脚本只有 `install.py`，负责依赖及客户端注册。主工作树有 12 个 `patch_*.py`：`base/cap/mass2/peak/steep` 改体量与高度，`resume/save/settle/strict/tile/write` 改写入或恢复，以上对象均为 `build/v6_massing.py`；`timeout` 改 `build/v6_write_batched.py`。另有 `fix_stitch.py` 改拼图程序，`crop_frame.py` 裁切参考图。 | 这些主工作树根脚本经 Git 查验均为未跟踪文件，未复制进当前树。`../../build/stitch.py:28` 将同尺寸切片按前后顺序以背景色遮罩合成；`../../build/v6_massing.py:186` 有独立在线写入流程。安装器、补丁、拼图和在线写入均未执行。 |
| `tests/` | 21 个文件覆盖上述模块。多数使用临时目录、模拟 RCON 或内存体素；协议测试另起 Python 子进程。`tests/test_megabuild_mcp.py:25` 通过真实 lab CLI 交换握手和工具清单；`tests/test_mapgen.py:13` 替换 Java 启动过程。 | 仓库 CI 在 Ubuntu、Windows 上分别选 Python 3.11/3.13，见 `.github/workflows/tests.yml:12`。本机测试平台、版本与逐组数量见第三节。 |

## 二、问题清单

**分级依据**　High 指可能误写世界、误判验收或错误确认建造进度；Medium 指在明确条件下产生脏交付、错误结果、恢复或兼容问题；Low 指局部行为或可维护性问题。**Critical：本次没有达到该级别的发现。**

### High

**H1　图层接口拒绝请求后，图层仍可在下次提交时生效。** `megabuild/mcp_server.py:195`、`megabuild/mcp_server.py:213`、`megabuild/mcp_server.py:216` 先写入或选择图层；可选 features 的类型到 `megabuild/mcp_server.py:221` 才检查。`megabuild/world_store.py:207` 的事务已独立提交，世界发布与站点 JSON 又分属 `megabuild/mcp_server.py:230` 和 `megabuild/mcp_server.py:231`。实测：无效 features 返回错误后数据库已有 **1 个活动层、1 个脏区块**；随后只调用普通提交，实际写入 **1 个区块**，站点地形仍为 null。单次 JSON 原子替换也无法防止两个客户端基于旧站点数据覆盖对方的描述。
修复步骤：① 在选择版本前校验整次请求。② 把待发布的图层版本、features 和地形记录在同一个 SQLite 事务，复用现有脏区记录重试；站点 JSON 由已发布版本生成。③ 注入参数错误、第二个区域失败和 JSON 发布失败，分别断言拒绝无副作用、重试后磁盘与站点的版本一致；再交错提交两个不同图层，验证描述均保留。

**H2　清空地形层后，站点仍可把悬空构件判为接地。** 地形写入全站一个字段，空 placements 只更新图层和 features；回滚也只在历史 terrain 非空时才覆盖。审计随后用这份地形的实体掩码判断承重。见 `megabuild/mcp_server.py:196`、`megabuild/mcp_server.py:213`、`megabuild/mcp_server.py:219`、`megabuild/mcp_server.py:237`、`megabuild/audit.py:317`。临时世界实测：清空地形层后只保留坐标 (8,5,8) 的单块石头，站点审计通过；同一磁盘世界移除过时地形描述后，审计失败。
修复步骤：① 按图层版本保存地形归属，包括显式空值。② 替换、回滚时从活动版本重建有效地形，确保承重依据对应当前落盘几何。③ 将“地形 → 空层 → 悬空单块 → 回滚原地形”加入 API 回归，逐步断言接地结论。

**H3　跨分片移动在中途失败时留下部分已清空的源区。** `mcp_minecraft/mcp_server.py:266` 将盒子拆分，`mcp_minecraft/mcp_server.py:276` 对每片执行原版 move，`mcp_minecraft/mcp_server.py:282` 等整批执行后才汇总错误。服务端拒绝后续片段时，前面成功移动的源区已改变；若传输中断，`mcp_minecraft/mc.py:339` 到 `mcp_minecraft/mc.py:345` 的列表收集也无法向调用者返回已确认前缀。现有部分失败测试使用默认复制模式。此项为源码路径分析，未执行在线移动。
修复步骤：① 最小修复是在发任何命令前拒绝多分片 move，保留单片移动和已有分片复制。② 如需继续支持大移动，应先复制、校验全部目标，再按可恢复进度清理源区。③ 用模拟 RCON 分别覆盖第二片拒绝与连接中断，断言拒绝路径没有源区写入。

**H4　主工作树的建造脚本会把失败或未确认保存的分片记作完成。** `../../build/v6_massing.py:210` 对空回包也计成功；明确拒绝只在 `../../build/v6_massing.py:214` 打印。保存异常在 `../../build/v6_massing.py:217` 被记录后，`../../build/v6_massing.py:221` 仍推进进度。另在 `../../build/v6_massing.py:196` 从零计数，恢复时跳过前缀却记录本轮完成数，无法可靠用该数定位下次起点。风险限于使用此主工作树脚本的建造任务。
修复步骤：① 要求每条写入有可接受的回包，复用 `mcp_minecraft/mc.py:359` 的确认保存逻辑。② 只在整片确认落盘后原子记录最后连续完成的绝对分片序号；若可复用 Jobs，保存其 job_id 并依据检查点恢复。③ 以假连接覆盖拒绝、保存失败及连续两次续跑，断言失败片始终可重试。

### Medium

**M1　巨构最终导出中断会留下占用正式名称的半成品。** `megabuild/mcp_server.py:316` 对已存在的目标报错，`megabuild/mcp_server.py:355` 却直接复制到最终路径。底层 `mcp_minecraft/worldfiles.py:100` 用 copytree，复制过程出错可留下部分文件；下次同名导出随即被拒绝。普通导出已有可借用的暂存流程。
修复步骤：① 在 exports 内的临时目录复制并核验 level.dat。② 用同卷目录重命名发布，保持原有禁止覆写约定。③ 注入复制中断，断言最终路径未出现、同名重试成功。

**M2　另一会话提交后，软件预览会继续显示旧世界。** `megabuild/mcp_server.py:266` 的缓存键仅含世界 ID、边界和光照，`megabuild/mcp_server.py:284` 据此复用不可变场景；`megabuild/mcp_server.py:228` 仅清当前对象。临时双客户端实测：相同视角下，原客户端提交前后的 PNG 摘要相同，新客户端渲染同一落盘世界的摘要已变化。
修复步骤：① 在实例锁内读取已发布的图层版本摘要，将其加入缓存键。② 遇到未完成的区域发布，先提示恢复或绕开旧缓存，避免把中间状态作为该版本的预览。③ 用两个 MegaBuild 对象重复提交和渲染，比较同版本的新旧客户端图像。

**M3　顶部阶梯净空不足会中断整份审计。** 高世界可写最高 Y 为 2031，默认阶梯要求四格净空。`megabuild/audit.py:559` 合成的检查上界可能超出世界，`megabuild/audit.py:505` 直接抛异常。`megabuild/terrain.py:328` 在开挖时也先检查该上界。实测：最高踏面 Y=2027 返回报告且通过；仅提高一格到 2028 后，几何仍位于世界内，审计抛出 `ValueError`，其余问题无法返回。
修复步骤：① 将踏面所需净空与可写高度作显式比较。② 生成带坐标的“顶部净空不足”发现，继续审计其他构件；开挖入口在改动补丁前检查整段。③ 覆盖 2027、2028、2031 及最低 Y 附近支撑，保留四格净空的验收含义。

**M4　持久任务可接受超出当前世界高度的写入计划。** `mcp_minecraft/jobs.py:32` 检查坐标类型、整数位宽及 X/Z 世界边界，Y 仅受整型范围约束。`mcp_minecraft/jobs.py:198` 将整份计划入库，`mcp_minecraft/jobs.py:367` 顺序执行，`mcp_minecraft/jobs.py:383` 保存已确认前缀。若计划前部合法、后部超出实例高度，工作区可能已部分修改，按不可变计划恢复仍会遇到相同命令。
修复步骤：① 从目标主世界配置取得实际高度范围，把它传入计划校验；普通实例与高世界分别处理。② 在队列提交前检查所有有效操作的两个 Y 端点，并报告出错操作序号。③ 在普通和高世界的模拟实例中各测上下边界及“前合法、后越界”，断言拒绝时没有已提交的命令或 RCON 写入。

**M5　首条写入收到明确拒绝后，续跑仍会失去原版本检查。** `mcp_minecraft/jobs.py:318` 校验期望版本，`mcp_minecraft/jobs.py:365` 在发命令前持久删除条件；随后即便第一个回包明确表示未执行，`mcp_minecraft/jobs.py:373` 的失败路径也不恢复它。若用户在重试前编辑同一区域，零进度作业可以继续使用旧计划。另有必须保留的情况：写入已生效、保存回包失败时需要重放；`tests/test_jobs.py:298` 已验证这种恢复。
修复步骤：① 区分明确未执行、已确认执行与发送后结果未知。② 明确拒绝且无已写前缀时保留或恢复版本检查；结果未知时保留现有待确认区间，按已保存计划恢复。③ 增补首条服务端明确拒绝后世界变化的测试，同时保留已执行但保存失败的用例。

**M6　损坏区块在读取与展开调色板时，错误处理不一致。** `mcp_minecraft/nbt.py:207` 已核对扇区载荷长度；`megabuild/anvil.py:396` 的快速解码使用 unpack_from，截断时产生底层结构异常。`mcp_minecraft/mc.py:798` 会包装读取阶段异常，但 `mcp_minecraft/mc.py:809` 之后的调色板/长整型数组展开在这层保护之外。数据不足可在 reshape 失败，越界索引会在 `mcp_minecraft/mc.py:831` 取格时才失败；缺少 data 时即使调色板有多项也按统一索引处理。
修复步骤：① 区分空段、单元素段与需要打包索引的多元素段，核对调色板大小、数据长度、索引范围。② 让两种读取器在同一上下文中返回带区块、段号的解码错误；保留严格模式对损坏数据的报错。③ 补上正常扇区头但内部结构错误的离线测试；对照 `megabuild/anvil.py:121` 已有长度检查。

**M7　地图生成器接收的 Y 缓冲可能在写盘时变成空气。** `mapgen/world.py:45` 接受 ymin 与 h；保存前 `mapgen/world.py:105` 只验证横向对齐。`mapgen/world.py:124` 固定枚举 -4..19 段，且仅在整段落入缓冲时取数据，否则填空气。实测：ymin=1、h=16 和 ymin=320、h=16 两组均可在内存读回石头，序列化后所有段均无石头；对照 ymin=0、h=16 正常。内置配方 `mapgen/build.py:12` 使用 0..191，未触发此缺陷。
修复步骤：① 按当前地图格式明确支持的 Y 范围，越界应在写文件前拒绝。② 合法范围内的非对齐缓冲按与每段的交集复制并填充，或在接口明确只接受段对齐缓冲。③ 用边缘格的写后读回验证，而不只检查目录是否创建。

**M8　无 Codex CLI 的安装分支可把合法配置改成无法解析的 TOML。** `install.py:67` 按行及完整表头文本判断区段；合法的行尾注释会使原表头未被识别。`install.py:99` 随后追加同名表并原子发布。用内存字符串实测，带注释的原表头经同一转换后触发 `TOMLDecodeError`。原子替换只保证字节写入完整；备份可以恢复。
修复步骤：① 修改前按 TOML 语义识别目标表，保留其他配置与注释。② 先解析候选结果并核对工具条目，验证通过再替换。③ 在临时 config.toml 上测带注释表头、多行值、不同表顺序和连续安装两次。

**M9　巨构渲染与测试握手依赖 Windows 实验入口。** `megabuild/mcp_server.py:22` 引入实验运行时，`megabuild/mcp_server.py:250` 连软件预览也先请求 lab 配置；最终验收又从探针引入 verify，见 `megabuild/mcp_server.py:323`。`lab/mega_runtime.py:18` 延迟导入的 `lab/lab.py:7` 顶层依赖 msvcrt，`lab/lab.py:34` 修改进程环境。Ubuntu CI 也会收集 `tests/test_megabuild_mcp.py:31`，此测试直接执行上述 CLI。Windows 本轮已通过；Linux 导入失败是依据平台专属导入得出的静态判断，本轮没有 Linux 运行结果。
修复步骤：① 让软件渲染只接收实际需要的纹理路径，将实验端口、环境设置与锁留在显式启动入口。② 抽出正式导出所需的抽样核验函数，让探针调用它。③ 分开验证跨平台 stdio 枚举和 Windows 实验启动，在现有 CI 两个平台运行前者。

**M10　实例配置在写入中断时可能被截短。** `mcp_minecraft/mc.py:231` 以覆盖模式打开配置，然后逐行写入。进程或磁盘在中途报错时，下一次启动可能读到部分配置，影响实例连接；此结论来自写入实现，未打开任何实际配置文件。
修复步骤：① 先在内存构造完整配置。② 复用 `mcp_minecraft/worldfiles.py:125` 的同目录原子替换，保持既有访问权限约束。③ 只用虚构配置注入发布失败，断言旧文件字节保留。

**M11　普通世界导入的备份目录缺少与导出侧一致的路径检查。** 导入先用 `mcp_minecraft/worldfiles.py:19` 约束世界名，并在 `mcp_minecraft/mc.py:546` 检查内置归档路径。替换已有世界时，`mcp_minecraft/mc.py:558` 却直接复用实例的 backups 目录，随后由 `mcp_minecraft/worldfiles.py:110` 移动旧世界。如果本机已有的备份目录是指向别处的目录链接或 Windows 联接，同卷时旧世界的实际备份位置可能越出实例目录，跨卷时重命名可能失败。前提是本地目录布局具有这种情况，本轮未检查实际链接指向。导出侧在 `mcp_minecraft/mc.py:658` 已有相应检查。
修复步骤：① 在移动旧世界前，用现有 is_link 核对导入备份目录，检查解析后的备份父目录在约定实例根内。② 发现异常布局时在首次重命名前返回明确错误。③ 在独立临时目录测试普通备份及链接目录，断言拒绝时原世界保持可读。

### Low

**L1　根目录补丁依赖当前目录和精确源码文本，未命中仍报告修复成功。** `../../fix_stitch.py:1` 以当前目录定位拼图程序，`../../fix_stitch.py:3` 无条件替换，`../../fix_stitch.py:10` 写回并打印成功。当前目标 `../../build/stitch.py:25` 已是修正后的返回值，重复运行已无原匹配。`../../patch_resume.py:3` 起的多处替换还可能只命中一部分。
修复步骤：① 将仍需维护的改动直接落实在目标程序，每次交付可辨认其版本。② 若保留一次性迁移脚本，按脚本自身目录定位，全部预期匹配正确后再原子写回。③ 在临时副本上验证已应用与部分匹配两种情况，并输出实际发生的改变。

**L2　进程级互斥范围覆盖了不相关的实例。** `mcp_minecraft/worldfiles.py:11` 只创建一个普通 Lock；`mcp_minecraft/worldfiles.py:64` 在打开各实例独有的锁文件前先抢同一把锁。因此一个 Python 进程内两个不同运行目录也会互报繁忙。常见的单实例 stdio 用法不受此项影响。预扫描所称“生产路径已发生双锁失效”证据不足：巨构显式复用 mc.worldfiles，见 `megabuild/anvil.py:23`；安装器虽然走包名导入，但在该处只用 atomic_write，见 `install.py:13`。
修复步骤：① 用规范化实例目录作为进程内互斥键，保留现有跨进程文件锁。② 加同进程同目录互斥、不同目录并行和跨进程互斥三种测试。③ 整理 `mcp_minecraft/mc.py:22`、`mcp_minecraft/mcp_server.py:8` 的 sys.path 注入时，保留脚本启动方式并检查模块身份。

**L3　聊天数量为零时返回整批匹配记录。** `mcp_minecraft/mcp_server.py:346` 先从最近 2000 行日志筛选聊天，再以 `msgs[-lines:]` 截取；lines 为 0 时起点也为 0。输入来自工具调用，分派层 `mcp_minecraft/mcp_server.py:483` 只核对必填键和未知键。这里没有数量范围保护。
修复步骤：① 明确允许的整数范围和零条的空结果。② 在读日志前校验数量。③ 以模拟日志覆盖 0、1、负数和非整数，验证返回条数和输入错误；测试不读取实际聊天。

**L4　地图预览与在线渲染各维护一份颜色规则。** `mapgen/render.py:37` 与 `mcp_minecraft/blockcolors.py:61` 各自处理材料颜色；在线版本有精确名称与 end_stone 特例。类似地，`mapgen/build.py:1564` 的围栏/墙分类与 `mcp_minecraft/mc.py:1283` 的连接族分类独立演进。两条生成链使用不同世界格式，整体合并会扩大回归面。
修复步骤：① 选地图实际使用的材料和邻接组合，记录当前期望。② 只提取语义应一致的纯函数，明确保留的美术差异。③ 对内置地图预览和在线渲染分别作小样对照，确认颜色及连接方向。

## 三、测试实证与覆盖缺口

2026-11-30，在本工作树直接执行完整 `python -m pytest -v`，无测试筛选。第一次默认 shell 找不到 python，退出码 **1**；当前树无 .venv，主工作树 `..\..\.venv\Scripts\python.exe -m pytest -v` 因基础解释器不可用退出 **103**。随后把本机缓存的 CPython 加入该进程 PATH，通过 PYTHONPATH 引用已有 uv 缓存中的 pytest 及其依赖，重新执行同一命令。没有安装或下载依赖。

| 实际完成的运行 | 结果 |
| --- | --- |
| Windows，CPython 3.12.14，pytest 9.0.2，pluggy 1.6.0；NumPy 2.3.5，Pillow 13.0.0 | **退出码 0，收集 205，通过 205，失败 0，跳过 0；用时 38.41 秒。pytest 输出无警告摘要。** |
| 隔离设置 | MC_SERVER_DIR 和 MC_DIR 指向新临时目录，lab 选择 main，仅做协议枚举。设置 PYTHONDONTWRITEBYTECODE=1、PYTEST_DISABLE_PLUGIN_AUTOLOAD=1、PYTEST_ADDOPTS=`-p no:cacheprovider`；保留参数化用例与全部 21 个测试文件。 |

原始输出节选：

```text
collecting ... collected 205 items
tests/test_world_copies.py::test_export_rejects_source_locked_by_another_process PASSED [100%]
============================ 205 passed in 38.41s =============================
```

| 测试范围（文件名均位于 tests/） | 通过项 | 已证明的行为及尚缺的证据 |
| --- | ---: | --- |
| test_megabuild_anvil (18)、test_megabuild_mcp (3) | 21 | 已覆盖高度双端、分区域失败重试、实例锁与图层回滚。`tests/test_megabuild_anvil.py:192` 验证第二个区域失败后按原始基底恢复；`tests/test_megabuild_mcp.py:45` 验证普通构件层。缺 H1/H2 的拒绝后提交、地形失效、双客户端站点状态，以及 M1 导出中断。 |
| test_megabuild_prefab (19)、test_megabuild_grammar (13)、test_megabuild_construction (14)、test_megabuild_audit (15) | 61 | 覆盖资产摘要和变换、基础、净空与连通。`tests/test_megabuild_grammar.py:59` 的塔尖到顶，`tests/test_megabuild_audit.py:68` 测踏步阻塞；两者没有组合成 M3 的顶部阶梯用例。 |
| test_megabuild_renderer (16)、test_high_world_render (29)、test_state_geometry (2) | 47 | 覆盖高空渲染、投影、稀疏变化、半格几何。`tests/test_high_world_render.py:54` 已测损坏区块不会被当空气；需补 M6 的“可解码但数据形状错误”。在线快照签名的测试未覆盖 M2 的另一套巨构场景缓存。 |
| test_jobs (16)、test_loaded_area (3)、test_rcon (4) | 23 | 覆盖票据清理、保存失败再续跑、世界身份和 RCON 分包。`tests/test_jobs.py:278` 的失败发生于版本比较；`tests/test_jobs.py:298` 的失败发生于实际写入后保存。缺 M4 的实例高度及 M5 的首条命令确知未执行场景。 |
| test_building (14)、test_mcp_fill (6)、test_core (8)、test_dimensions (1)、test_mcp_protocol (9) | 38 | 覆盖命令切分、方块状态、NBT 往返、多维读块与 stdio。H3 的相邻覆盖为 `tests/test_mcp_fill.py:29` 的分片重叠拒绝、`tests/test_mcp_fill.py:38` 的默认复制部分失败；缺 move 源区保持断言。L3 也缺工具级数量边界验证。 |
| test_world_copies (6)、test_datapacks (4)、test_mapgen (3)、test_installer (2) | 15 | 覆盖归档/普通导出失败恢复、数据包发布、生成器退出与安装备份。`tests/test_mapgen.py:48` 查 X/Z 对齐，`tests/test_installer.py:10` 查 CLI 添加失败。应补 M7 的 Y 序列化和 M8 的无 CLI TOML 分支。M11 应补原世界备份路径异常时的保持性检查。主工作树建造、补丁与拼图脚本不在这套用例内。 |

额外的离线对照使用临时目录中的模拟站点、内存楼梯、地图缓冲和 TOML 字符串。观察到 H1、H2、M2、M3、M7、M8 的上述结果；对照程序最终退出 **0**。这些观察不计入 205 项。真实游戏对 RCON 移动的反馈、两次进程崩溃之间的磁盘状态、Java/Chunky 渲染与在线恢复均未实测。Git 的用户级 ignore 访问警告发生在仓库状态检查中，pytest 未报告该警告。

## 四、分阶段修复路线

1. **先保证一次失败不会变成下一次成功的写入。** 先处理 H1/H2，让图层、地形、审计采用同一已发布版本；随后处理 H3/H4、M4/M5。验收以拒绝请求的前后状态、源区是否保留、已确认检查点和固定版本的重试结果为准。
2. **再保证用户看到和导出的是当前世界。** 修 M1/M2，将最终导出发布与软件预览绑定到已完成提交；处理 M3/M6/M7 的高度、二进制及序列化边界。验收用同一世界的双客户端图像、边缘格写后读回、完整的审计报告及导出失败后同名重试。
3. **最后收敛环境和脚本依赖。** 修 M8–M11 与 L1–L4。用临时配置验证安装和保存，保留 stdio 正常启动，分开运行 Windows 实验入口与跨平台离线测试；对主工作树脚本使用临时源码副本、假回包和小图样本。每一阶段先跑表中受影响用例，合入前再跑完整离线套件。
