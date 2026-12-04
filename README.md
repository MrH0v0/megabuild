<div align="center">

<img src="docs/megabuild-site/icon.png" width="60" height="60" alt="">

# MegaBuild · 宏伟巨筑

**把建筑蓝图变成可走进的 Minecraft 城市。**<br>
An offline Minecraft city and monument workbench for AI agents.

[![Release](https://img.shields.io/github/v/release/MrH0v0/megabuild?color=5879c6)](https://github.com/MrH0v0/megabuild/releases/latest)
![Minecraft Java 26.3](https://img.shields.io/badge/Minecraft%20Java-26.3-397854)
![MCP stdio](https://img.shields.io/badge/MCP-stdio-6d58a8)
[![License: MIT](https://img.shields.io/badge/License-MIT-345577)](LICENSE)

<img src="docs/megabuild-site/cover.jpg" width="1060" alt="曦门圣城的长桥、山间城郭与石砌主拱">

<sub>曦门圣城 Thalassa · MegaBuild 导出世界渲染</sub>

[**宣传页**](https://mrh0v0.github.io/megabuild/) · [建造手册](docs/MEGABUILD-HANDOFF.md) · [快速上手](#快速上手) · [版本发布](https://github.com/MrH0v0/megabuild/releases/latest)

</div>

## 从参考图到可游玩存档

MegaBuild 为 AI Agent 提供一套离线建造流程，适合大城市、纪念建筑和随地形展开的工程。它把规划、施工、渲染和返工连到同一个能回读的 Minecraft 世界。

| 阶段 | 可以做什么 |
| --- | --- |
| 定标与规划 | 把体素线框叠到参考图上检查尺度。参数化白模可提前留出道路、拱洞和净空。 |
| 逐件施工 | 把单个构件取到局部坐标中编辑。试装检查保护范围、碰撞及支撑，通过后再并回活动图层。 |
| 审图与返工 | 用街面视角、顶视图和剖面检查同一场景，从渲染像素追到方块、图层和候选构件。 |
| 验收与导出 | 审计越界、浮空、道路净空和已登记的功能终点。原版服务端冷启并回读抽样方块后导出存档。 |

## 曦门圣城 · Thalassa

工程示例的城址跨度为 **1,116 × 1,274 格**，导出存档包含 **123,987,749 个非空气方块**，分布于 **3,758 个含方块区块**。

| [街面渲染](docs/megabuild-site/street.webp) | [顶面语义图](docs/megabuild-site/blueprint.webp) |
| --- | --- |
| <img src="docs/megabuild-site/street.webp" width="420" alt="登山长街的玩家视角"> | <img src="docs/megabuild-site/blueprint.webp" width="308" alt="同一座城的顶面语义图"> |

## 快速上手

准备 Python 3.10+ 和支持 stdio MCP 的客户端。

```sh
git clone https://github.com/MrH0v0/megabuild.git
cd megabuild
python -m pip install -r requirements.txt
```

在客户端登记名为 `megabuild` 的 stdio 服务。将工作目录设为仓库根目录，启动命令为 `python lab/lab.py mega-mcp`。连接后，用 `mega_world_init` 定义场地，再按[建造手册](docs/MEGABUILD-HANDOFF.md)完成定标、施工和验收。原版冷启需要 Minecraft Java 26.3 服务端 JAR 与 Java 25。

## 项目资料

- [MegaBuild v3.2.0 版本说明](docs/releases/v3.2.0.md)
- [MegaBuild 建造手册与 MCP 工具速查](docs/MEGABUILD-HANDOFF.md)
- [宣传页源码](docs/index.html)
- [实时 Minecraft Builder MCP 手册](README.live.md) · [Русский](README.ru.md)
- [上游 Minecraft Builder MCP](https://github.com/3-03/minecraft-builder-mcp) · [MIT License](LICENSE)

MegaBuild 是开源社区项目，与 Mojang 或 Microsoft 无官方关联。
