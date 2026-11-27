# OpenPnID — 开源智能 P&ID 编辑器（标准 DEXPI 2.0.1）

[English → README.md](README.md) · [路线图](docs/ROADMAP.md) · [使用说明](docs/使用说明.html)

在浏览器里画 P&ID，画出来的就是标准 DEXPI 2.0.1，不是私有库再导出。主打四件事：

- **交互式画图**：放设备、连管线、挂仪表回路，连管即建 `PipingNetworkSegment`
- **合规导出**：DEXPI XML（2.0.1 原生）和 Proteus XML，过官方 XSD 和语义校验，pyDEXPI 交叉校验
- **工程出图**：PDF、DXF、SVG，ISO 5457 图框和 ISO 7200 标题栏
- **清单自动生成**：设备表、管道表、阀门表、仪表索引

不复制任何商业 P&ID 软件的符号库、库表结构或界面。数据模型按 [DEXPI](https://dexpi.org/specifications/)（CC BY 4.0）。

**核心是一个吞吐 DEXPI 的工具**：读得进别人的图、画得出新的图、导得出合规的
DEXPI，以及 DXF/PDF/SVG。**拿这份 DEXPI 去做什么，由上面的模块决定**——隔离分析、
HAZOP 节点、SIL 回路、数字孪生底座、资产位号对齐、变更管理，都可以。
`eip/`（按 HSG 253 出能量隔离方案）是第一个示范下游应用。

## 现状

0.1.0，alpha。功能开发先停在这里，正在做对外发布前的收尾，细节见 [`docs/ROADMAP.md`](docs/ROADMAP.md)。
编辑器里的示例是 DEXPI 官方参考图（2.0.1 原生 XML 和 C01 Proteus），© DEXPI e.V.，CC BY 4.0，见 [`openpnid/samples/`](openpnid/samples/README.md)。

> **工程免责声明。** 本工具，特别是隔离模块，只用于演示和辅助参考，产出不是经过验证的工程交付物。
> 任何隔离方案、任何用于现场作业的图纸，使用前都必须由有资质的工程师按本单位程序审核、批准。

所以 `openpnid` 不内置任何一种下游的判断逻辑。体检报告按 **profile** 分：
`dexpi`（默认，只问这张图作为 DEXPI 是否成立）、`isolation`（能否支撑作业票）。
要加别的用途，加一个 profile 或一个模块，不改核心。

## 目录

| 路径 | 是什么 | 定位 |
|---|---|---|
| `openpnid/` | **核心**：读写 DEXPI、符号库、编辑器 | 主线 |
| `openpnid/cad/` 等 | **CAD 导入**：从 DWG/DXF 起草，列待确认清单 | 实验性，已冻结（见 [`docs/CAD-导入-封版记录.md`](docs/CAD-导入-封版记录.md)） |
| `eip/` | **隔离模块**：按 HSG 253 算能量源边界和基线、出方案，见 [`eip/README.md`](eip/README.md) 和 [`docs/HSG253-方法论.html`](docs/HSG253-方法论.html) | 一号示范下游应用，只保持同步跑通；**仅供演示和辅助参考** |
| `learn/` | **学习模式**：P&ID 15 个单元、DEXPI 单元，题图是程序生成的教学样本 | 自学用，不是培训认证；P&ID 冻结只维护，DEXPI 随规范修复更新讲解 |
| `ontology/` | **运营本体**：v0 草案，见 [`ontology/README.md`](ontology/README.md) | 搁置 |
| `tests/` | 核心的测试；各模块的测试在自己目录下 | |
| `tools/` | 符号库和规范数据的生成与核对脚本 | |
| `examples/` | 可运行的例子 | |
| `docs/` | 手册、路线图 [`docs/ROADMAP.md`](docs/ROADMAP.md)、设计说明 | |
| `DEXPI 2.0.1/` | 规范正文和模型文件（不打进安装包） | |
| `packaging/` | 桌面版（PyInstaller、Inno Setup），由 `.github/workflows/desktop.yml` 出 Windows / macOS 安装包 | |
| `data/` | **不进版本库**：可选的官方测试用例、本地资料；没有它测试照样全绿 | |
| `out/` | 运行产物，可以随时删 | |

模块只依赖核心，核心不依赖任何模块，`tests/test_boundaries.py` 卡着这一条。
要加模块，在根目录新建一个包就行。

实测链路：商业软件导出 → `openpnid` 读入 → `eip` 出隔离方案，见
`eip/tests/test_openpnid_roundtrip.py`。

## 第一版范围

- **符号库**：`openpnid/symbols/` 一个符号一个 JSON。几何是数据，
  同一份既写进 DEXPI 的 `<ShapeCatalogue>`，又画成 SVG。加符号只加文件
- 罐/储罐、离心泵/往复泵、管壳与板式换热器、球阀/截止阀/蝶阀/止回阀、
  安全阀、异径管、盲法兰、三通、执行机构、跨页符
- 连管必须生成 `PipingNetworkSegment` + `Connection`（禁止只画线）
- 位号、管线号、介质、DN
- 导出 Proteus 4.1 XML 或 DEXPI XML（都**带符号几何**）和 SVG。Proteus 是多数软件现在读的，DEXPI XML 是规范未来只保留的；命令行 `-f xml` / `-f dexpi`，界面上两个按钮
- 用 `eip` 和 pyDEXPI **测试**往返（pyDEXPI 只在测试里出现，运行时不依赖）

- **DEXPI 文件里有字**：位号、管线号都写成 `<Label><Text>`，并用
  `ObjectAttributesReference` 绑回它显示的属性——图上的位号和数据里的是同一个东西。
  仪表泡作为 `ProcessInstrumentationFunction` 导出，不再只画在自己的图上
- **管线标记**：流向箭头（工艺/公用工程两种、按流向定朝向）、保温带、坡度标记
- **仪表回路三段式**：检测功能 → 信息流 → 执行功能，按 DEXPI 模型展开；
  测量线与信号线分线型（ISA 5.1），信号线几何随 `InformationFlow` 一起导出。
  现场泡与控制室泡按 ISA 5.1 分两种符号，对应 DEXPI 的 `Location`；
  读别人的文件时回路、测点、被驱动的阀一并读回来
- **过桥跳线与位号避让**：管线交叉处自动画半圆跨越（一律朝上，不随流向翻转）；
  位号被遮住时自动挪到不碰的位置。两张示例图的位号碰撞从 1/4 处降到 0
- **多图纸**：一个装置多张图，跨页符按 DEXPI 的 `ConnectorReference` 自动配对
  （按编号或 `to-X`/`from-X` 约定）；整包出一份多页 PDF、一份合并清单
- **清单输出**：设备表、管道表、阀门表、仪表索引，出 Excel（一表一页签、
  冻结表头、自动筛选）或 CSV。每行带**图区**，照着表能在图上找到东西
- **图纸体检**：`check` 一条命令给一个结论——**符号**（画不画得出）、
  **拓扑**（图连不连得起来）、**位号**（对象叫不叫得出名字）。
  三项的测量是通用的，**什么算不合格由 profile 决定**（`-p dexpi` / `-p isolation`）。
  待办按图纸分区报位置（"F7 区那台蝶阀没位号"），可直接派活；
  不合格时退出码非零，能卡流程
- **校验**：导出的文件逐条过 Proteus 4.1.1 XSD。对照组是官方 C01 参考图——
  它在同一套校验下通过，这才说明校验本身是严的而不是松的
- **导入**：读 Proteus/DEXPI。用官方测试用例里几家商业软件的 C01 导出实测：
  符号 98–100%、拓扑 73–100%，差的都是图纸自己留的悬空端，这些悬空端逐条报告。
  管段里的元件按文件顺序接在线上，换热器的腔室归属一并读回。
  仪表功能、回路、测点与被驱动的阀一并读入；
  工程属性按原来的属性集和 RDL URI 原样带回并写出（71–91%）；
  管道等级、保温这类有 DEXPI 归宿的，落到管段字段上，画到图上、进管道表，
  改完再按规范的属性名和 URI 写回。
  原系统的 `PersistentID` 同样，导回去才是更新而不是新建一份。
  在本工具里新建的对象有自己的 `PersistentID`（命名空间 `OpenPnID`），跨改版不变，
  下游靠它认对象；不往别的系统的命名空间里写。导入时本来就没有的不补，
  因为那份文件的 `ID` 跨导出并不稳定，推导出来的只是看着稳定。
  读不懂的**逐条报告，绝不静默丢弃**
- **出图**：一份几何四个输出 —— DEXPI XML（主文件）、DXF（CAD）、PDF（出版）、SVG（屏幕）
- ISO 5457 图框（分区网格、对中标记）+ ISO 7200 标题栏 + 版次表
- 管嘴标记按朝向画；对象可旋转、可左右镜像（选中后按 M 或点「翻转」）
- **正交走线**：绕开设备，且不与别的管线共线重叠
- **标注避让**：位号和管道号都不压设备、不压管嘴、不被管线穿过；
  竖直管段的管道号靠边排，不会被自己的管子划掉
- **可编辑**：拖动对象（吸附 2.5 mm 网格）、拖动管线的某一段改走向、
  双击恢复自动走线。手工走线会跟着对象移动，导入的走线原样保留。
  点管线改线号/介质/口径/管道等级/保温，点仪表泡改位号、回路和接线
  （测点接设备、驱动接阀）——改完都按 DEXPI 的属性名和 URI 写回

刻意不做：管道等级**驱动**（按等级库自动选件，本工具只记录和传递等级）、
联锁逻辑与因果表、多用户、从存量 CAD 全自动重建 DEXPI（CAD 导入只做机器起草、人确认）。

符号覆盖：**DEXPI 2.0.1 说要画在 P&ID 上的 138 个类，已全部覆盖（100%）**。
分母是把 527 个 DEXPI 类逐个归桶算出来的，不是手工圈的；跑 `python tools/dexpi_coverage.py`
看明细，口径说明见 `openpnid/symbols/README.md`。

`Process` 包（PFD/BFD，114 个叶子类）是 DEXPI 2.0.1 的一部分，本工具**尚未实现** ——
审计里按缺口报告，不按「不在范围内」抹掉。

## 符号库是怎么建起来的

142 个符号，几何三个来源：**29 个**来自 DEXPI 官方参考图（C01/C02，
CC BY 4.0，署名 DEXPI e.V.），**93 个**按 ISO 10628-2:2012 表 2 的图样逐格重绘，
**20 个**是表 2 里没有的（流量计、秤等），由本项目自绘。每个符号文件里都有
`source` 字段写着自己从哪来。

**ISO 登记号 109/141**——DEXPI 2.0.1 规定 Shape 上必填。号只从 C01 或表 2 重绘时一并
给出，号和图出自同一处；空着的 32 个，每一个都写了为什么（表 2 没有这个图样，
或它的图样没说清楚管线怎么接）。标准原文是付费的，不在仓库里；仓库里的是照它的
设计手写的矢量。

没有、也不会有任何商业软件的符号与库表结构。

不必信这段话，自己核：

```bash
python tools/spec_rdl.py            # RDL URI 与 DEXPI 规范正文逐条比对
python tools/iso_symbols.py --check # ISO 登记号能否追溯到 C01 或表 2 重绘
grep '"source"' openpnid/symbols/*.json
```

细节见 [`openpnid/symbols/README.md`](openpnid/symbols/README.md)。

## 说明书

`docs/使用说明.html` —— 软件顶栏的“使用说明”打开的就是它，随每次界面和功能改动更新。

`docs/OpenPnID-手册.html` 已归档（2026-11-24）：启动方式、界面和后来加的功能都已过时，
只有前三章（P&ID、DEXPI 是什么）和术语速查还能当入门读。

## 跑起来

```bash
git clone https://github.com/DravenYe/OpenPnID && cd OpenPnID
pip install -e .                 # Python 3.11 及以上
openpnid                         # 启动整个套件并打开浏览器 http://127.0.0.1:5170
```

另有 Windows、macOS（Apple 芯片和 Intel）桌面版，在 [Releases](https://github.com/DravenYe/OpenPnID/releases) 下载；
暂未签名，Windows 上点“更多信息 → 仍要运行”，macOS 第一次右键点应用选“打开”。工作文件存在 `~/OpenPnID`（或 `OPENPNID_HOME`）。

开发时也可以不安装，在仓库根目录直接跑：

```bash
python -m suite                          # 总入口 http://localhost:5170
python -m openpnid.server                # 只开编辑器 http://localhost:5174
python -m openpnid export methanol -o out/   # 命令行导出（用内置的生成样例图）
python -m pytest -q                      # 干净检出就能全绿；可选数据和 pyDEXPI 环境没有时跳过
```

隔离演示，从一张图到方案，再到图纸改版（产物在 `out/isolation-demo/`）：

```bash
python examples/isolation_demo.py
python -m eip.server                  # 界面 http://localhost:5173
```

从 CAD 图起草（**实验性，已冻结**：只用来辅助起草、导入底图，不会全自动出图）。图块是谁随手起的名字，位号是旁边的文字，管线是线条，所以这是重建，
不是读取。工具把推断过的地方列成待确认清单，人回答后再跑一遍：

```bash
PYTHONPATH=examples python examples/cad_demo.py       # 完整演示，到隔离方案
python -m openpnid scan 某图.dxf             # 看图块和图层，写映射
python -m openpnid import 某图.dxf --map 映射.json --fix 校核.json --list 阀门表.xlsx -f xml
```

读别人导出的图（已有图纸不必重画）：

```bash
python -m openpnid import 某装置.xml -f pdf dxf
python -m openpnid check  某装置.xml   # 体检（-p dexpi / isolation）
python -m openpnid report 某装置.xml   # 出清单 → xlsx
python -m openpnid package 图1.xml 图2.xml -f pdf xlsx
```

符号库：

```bash
python tools/symbol_sheet.py   # 图例页 -> out/symbols.svg
python tools/dexpi_coverage.py              # 还差哪些 DEXPI 类
python tools/dexpi_coverage.py --stub GateValve   # 建新符号骨架
```

可选：把写出的 `out/pump-loop.xml` 上传到隔离模块（`python -m eip.server`），检修对象填 `P-101`。

## 模块

| 路径 | 职责 |
|---|---|
| `openpnid/symbols/` | **符号库**：一个符号一个 JSON（几何、管嘴、DEXPI 类、RDL、ISO 登记号）|
| `openpnid/shapes.py` | 读符号库；渲染成 ShapeCatalogue 和 SVG |
| `openpnid/catalog.py` | 符号库的门面 + 非图形的 RDL URI |
| `openpnid/model.py` | 图纸对象模型；连管即建段 |
| `openpnid/proteus.py` | 写成 Proteus XML（不经过 pyDEXPI） |
| `openpnid/sheet.py` | 图幅：ISO 5457 图框、ISO 7200 标题栏、版次表 |
| `openpnid/layout.py` | 过桥跳线、位号避让（三个渲染器共用一份计算）|
| `openpnid/svg.py` | SVG 出图（屏幕、编辑器）|
| `openpnid/dxf.py` | DXF 出图（符号=BLOCK，DEXPI 身份存 XDATA）；有 ODA 转换器时可出 DWG |
| `openpnid/pdf.py` | PDF 出图，1:1 毫米 |
| `openpnid/package.py` | 多图纸：跨页配对、整包出图与清单 |
| `openpnid/importer.py` | **读别人的 Proteus/DEXPI**（各家商业软件的导出），带保真度报告 |
| `openpnid/dexpi_xml.py` | 读 DEXPI XML（DEXPI 2 自己的格式），进同一个模型 |
| `openpnid/dexpi_xml_write.py` | 写 DEXPI XML，放不进去的属性逐条报告 |
| `openpnid/dexpi_model.py` | 官方 `Core.xml`、`Plant.xml` 里的模型，校验类、属性、引用、枚举 |
| `openpnid/cad_import.py` | **从 DXF 起草图纸**（实验性，已冻结）：映射图块、线条成拓扑、列出待确认项 |
| `openpnid/cad/` | 上面那个导入器按步骤拆开的代码：`sheet` 图幅和图例、`reading` 读文件、`symbols` 认符号、`lines` 线条成拓扑、`equipment` 设备候选框、`naming` 位号和管线号、`drawing` 组装成图并提问、`tables` 管道表核对和设备表；别处都从 `cad_import` 引用 |
| `openpnid/backfill.py` | Excel 清单回填，和图纸交叉核对 |
| `openpnid/quality.py` | 图纸体检：符号 / 拓扑 / 位号 三项合成一个结论（按 profile 判定）|
| `openpnid/reports.py` | 设备表 / 管道表 / 阀门表 / 仪表索引 → xlsx / csv / markdown |
| `openpnid/__main__.py` | 命令行：`export` / `check` / `import` / `report` / `package` / `symbols` / `serve` |
| `learn/` | 学习模块：用样本图一题一题练，答案由程序从图的模型算出，不碰工作数据；单元在 `learn/units.py` |
| `suite/` | 总入口：导航外壳，把各模块挂在 `/m/<id>/` 下；加模块在 `server.MODULES` 登记 |
| `openpnid/server.py` + `openpnid/web/index.html` | 浏览器点选 |
| `tools/extract_c01_shapes.py` | 从 DEXPI C01 参考图提取符号（可重跑）|
| `tools/dexpi_coverage.py` | 对照 DEXPI 2.0.1 模型算覆盖率、生成新符号骨架 |
| `tools/symbol_sheet.py` | 把整个符号库画成一张图例页 |
| `RESOURCES.md` | 规范、示例、库的完整清单 |

## 许可

本仓库全部代码（含 `eip/`、`ontology/`）AGPL-3.0，见根目录 `LICENSE`，和 pyDEXPI、ChemE-as-Code 一致。AGPL 不适合你的用途时，可以谈商业授权，通过 [GitHub](https://github.com/DravenYe) 联系维护者。DEXPI 规范 CC BY 4.0，使用时保留 DEXPI e.V. 署名。
`openpnid/symbols/` 里 29 个符号几何取自 DEXPI 参考图（CC BY 4.0，署名 DEXPI e.V.），详见该目录的 `README.md`；
`openpnid/samples/` 里的示例图是 DEXPI 官方参考图，CC BY 4.0。
pyDEXPI 是 AGPL-3.0，只在两条可选测试里调用，没装时跳过，见 `RESOURCES.md`。
