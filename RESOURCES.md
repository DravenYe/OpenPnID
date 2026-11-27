# 可利用的资源

做开源智能 P&ID（DEXPI 原生作者工具）时，只使用下列公开规范、示例和库。
**不要**抄任何商业 P&ID 软件的界面、符号库或私有库结构。

DEXPI 规范是 CC BY 4.0，使用时保留署名即可。

## 1. 必须读的规范（数据模型）

| 资源 | 用途 | 链接 |
|---|---|---|
| **DEXPI Specification 2.0.1**（2026-09-30，取代 2.0） | **本项目的唯一标尺。** 正文 PDF 1082 页已存 `DEXPI 2.0.1/DEXPI_Specification_2.0.1.pdf`（CC BY 4.0） | [PDF](https://dexpi.org/wp-content/uploads/2026/09/DEXPI_Specification_2.0.1.pdf) · [dexpi.org/specifications](https://dexpi.org/specifications/) |
| 2.0.1 HTML | 类、属性、DEXPI XML 示例 | [index](https://dexpi.org/specification/2.0.1/html/) |
| DEXPI P&ID 1.4 | plant 模型细表 + **Proteus 映射**（第一版导出仍走这条） | [HTML](https://dexpi.org/static/pid_specification_1.4/) · [Proteus 映射](https://dexpi.org/static/pid_specification_1.4/concepts/proteus.html) · [PDF](https://dexpi.org/wp-content/uploads/2024/12/DEXPI_PID_Specification_1.4.pdf) |
| DEXPI P&ID 1.3 | 与官方示例 **当前对齐的版本** | [GitLab tag V1.3.0](https://gitlab.com/dexpi/Specification/-/releases) |
| Proteus Schema 4.2 / 4.1.1 | XML 语法。1.4 用 4.2；本机示例 C01 写的是 4.1.1。**4.1.1 已放进 `openpnid/schema/`，导出会逐条校验** | https://github.com/ProteusXML/proteusxml |

**已发布的 Proteus schema 自身有缺陷:** 4.1.1 和 4.2 都无法被严格处理器编译
（libxml2 直接拒绝整份 schema）。4.1.1 给基类 `PlantItem` 加了 `Symbol`
（注释写着 "MOD in 4.1.1: Symbol added"），却没从 `InformationFlow` 自己的
可重复 choice 里拿掉——两个可重复 choice 相接、都能匹配 `Symbol`，违反 XSD 的
UPA（唯一粒子归属）规则。`openpnid/validate.py` 在内存里去掉那一处重复再编译，
基类仍然允许它，**schema 接受与拒绝的文档集合完全不变**；仓库里那份保持与
DEXPI 发布版逐字节一致。4.2 同一位置同一问题。
| DEXPI Sandbox RDL | 类的 ISO 15926 参考数据（`ComponentClassURI`） | [dexpi.org/tools-service](https://dexpi.org/tools-service/) |

**RDL URI 以规范正文为准，不要用 SPARQL 查、更不要按类名拼。**
规范给每个类印了一行 `RDL:`，那才是 DEXPI 声明的标识符；`tools/spec_rdl.py`
把它抽出来（235 个类），符号库 89/89 已对齐。两条教训：

* PCA 里有同名概念 ≠ DEXPI 映射到它。`Chimney`、`Flare`、
  `MassFlowMeasuringElement`、`RestrictionOrifice`、`Sensorwell` 这五个，
  PCA 都有精确匹配的标签，DEXPI 却用 sandbox。按标签查会写进一个标准
  没做的映射，而且下游查不出来。
* sandbox URI 的末段也不能照类名拼：`StationarySieve` → `StationaryScreen`、
  `VibratingSieve` → `VibratingScreen`，但 `RevolvingSieve` 不变。无规律可循。

**属性同理。** `tools/spec_attrs.py` 抽的是每个数据属性那行 `RDL:`（252 个），
缓存在 `openpnid/symbols/_spec_attrs.json`，还记下哪些类声明了它——写属性之前
要先确认这个类真的有这条属性。Proteus 里 `GenericAttribute` 的 `Name` 就是
URI 的末段，后缀不是装饰：普通类型用 `…AssignmentClass`，枚举类型用
`…Specialization`（`PipingClassCode` vs `HeatTracingType`）。

但这只对 sandbox URI 成立。DEXPI 把 93 个属性映到 PCA 的 `RDS…` 编号上，
那些的 `Name` 推不出来，各家写法也不一致——同一个文件里
`MaterialOfConstructionCodeAssignmentClass` 配 `RDS1460719741`，
`UpperLimitDesignPressure` 却不带后缀配 `RDS1470835011`。这类属性只能原样带、
不能自己造名字。
| DEXPI Process 1.0 | PFD/BFD。**注意：它是 DEXPI 2.0.1 的 `Process` 包，不是另一套标准**——114 个叶子类，本工具尚未实现，审计里按「缺口」报告 | [HTML](https://dexpi.org/static/process_model_1.0/index.html) |

实现时优先打开的类页：`Equipment`、`Nozzle`、`PipingNetworkSystem`、`PipingNetworkSegment`、`PipingComponent`（阀）、`PipeOffPageConnector`。

## 1b. 从规范正文查证过的结论（带页码，别再重新猜）

以下几条曾经靠猜，现在都在 `DEXPI 2.0.1/DEXPI_Specification_2.0.1.pdf` 里有原文。

| 结论 | 出处 | 原文要点 |
|---|---|---|
| **Proteus Schema 仍是 DEXPI 2.0.1 的序列化格式**，OpenPnID 导出 Proteus 是合规的，不是落后一版 | p.126 | "like for all other packages in this specification, **mappings to Proteus Schema are defined that describe how instances of the package's types are serialized**" |
| 但 Proteus 是有期限的 | p.126 | "**Future versions of the DEXPI P&ID Specification will skip support for Proteus Schema**, such that additional features can be added to the Graphics package" |
| DEXPI XML 是**元格式**（序列化 UML 模型本身：`AbstractClass`/`DataProperty`/`Object`），schema 是 `DEXPI_XML_Schema.xsd`（2.0 时还是 RC_1 候选版） | p.13–19 | `DEXPI_XML_Schema.xsd`；根元素 `Model` |
| Graphics 包坐标系 **Y 轴向下、角度顺时针**；Proteus 相反 | p.129 | "In Proteus Schema, the vertical axis to the top, and angles are measured anti-clockwise" |
| `SymbolRegistrationNumber` 格式是规定死的：`[standard]:[version]-[id]-[transform]`，transform ∈ A–H（A 不变换，B/C/D 转 90/180/270，**E 镜像**，F/G/H 镜像+转） | p.110–111 | 例 `ISO10628:2012-2322-A`；Shape 上 **Multiplicity 1（必填）** |
| 这个号在 C01 里只有 18 个；其余要 ISO 10628-2:2012 表 2（付费标准，本地截图，已进 `.gitignore`）。对照表 2：C01 的 18 个里 17 个一致，**蝶阀 C01 写 X8130、表 2 是 X8075**。现在 109/141 有号——号随按表 2 重绘的图一起给（`tools/make_iso_symbols.py`），空着的都写了原因。厂商导出用另一套写法且不可信（有一份把储罐挂上离心泵的号） | 实测 | 见 `openpnid/symbols/README.md` |
| `PropertyBreak` 是画在图上的 | p.392 | "In a Diagram, a PropertyBreak is typically visualized by a `Core.Diagram.PropertyBreakShape`" |
| Graphics 包自 1.4 起是**规范性**内容，2.0 起 P&ID 和 process model 共用 | p.126 | "it is now a normative part of the specification… Since DEXPI 2.0.1, the Graphics package can be used for both P&IDs and process models" |

**`Dexpi.xmi` 里有 0 条 `ownedComment`** —— 模型文件不带任何说明文字，所以「哪些类要画符号」这类问题**无法从 XMI 推导**，必须查正文 PDF。

## 2. 本机已有的官方示例（验收金样）

路径：`data/TrainingTestCases-master/`（CC BY 4.0，**不进版本库**，从 gitlab.com/dexpi/TrainingTestCases 获取）。

| 文件 | 用来干什么 |
|---|---|
| `dexpi 1.3/.../C01 DEXPI Reference P&ID/C01V04-VER.EX01.xml` + `.svg` | 唯一接近完整的 P&ID。对照阀如何嵌在 Segment 里、管嘴、CenterLine、GenericAttributes |
| `P01 Pipe FromTo Nozzles/P01V01-VER.EX01.xml` | 最小合法图：两台设备 + 一条 `Connection`。写导出器的起点 |
| `E06 ... Nozzles Connected With PNS` | 泵/换热器经管网相连 |
| `C02` / `C03` | 残片；用来测「图不完整时不许装完备」 |
| `C08` | 跨页需求，但 **没有 XML**（只有 PDF/Excel） |
| `openpnid/samples/reference_pid.xml` + `.svg`（在本仓库，CC BY 4.0，编辑器的示例） | 官方参考图的 DEXPI XML 版，和 C01 是同一个装置，用来核对两种格式读出的结果一致 |
| `dexpi 1.2/example pids/C01 the complete DEXPI PnID/` | 同一张图的多厂商导出，看映射差异 |

命名规则见该目录的 `DEXPI Test cases DOC.pdf` / `formalized_testcase_naming.txt`。

## 3. 开源库（读写，不是画布）

| 库 | 许可 | 怎么用、怎么不用 |
|---|---|---|
| [pyDEXPI](https://github.com/process-intelligence-research/pyDEXPI) 1.1 / 1.2 | **AGPL-3.0** | **只作测试**：读我们写出的 Proteus，确认对象和边在。不要进作者核心，也不要在对外网络服务里调用 |
| [dexpi.specificator](https://pypi.org/project/dexpi.specificator/) | MIT | DEXPI e.V. 用来生成规范文档，不是 P&ID 编辑器 |
| NetworkX | BSD | 编辑时检查连通，可选 |
| [ProteusXMLDrawing](https://github.com/vegarringdal/ProteusXMLDrawing) | GPL-3.0 | 浏览器里画 Proteus 图形的实验；可参考，不要整仓并入（GPL） |
| [DEXPI2graphML](https://github.com/TUDoAD/DEXPI2graphML) | 学术 | DEXPI → 图，不是编辑器 |
| [preHAZOP](https://github.com/TUDoAD/preHAZOP) | 学术 | 下游安全分析，和 `eip` 同类 |

## 3b. 同类项目：ChemE-as-Code（2026-11-18 看过）

[cheme-as-code.org](https://cheme-as-code.org/code/)，TU Delft 的 Schweidtmann 课题组做的，和 pyDEXPI 出自同一组。
它把一座新装置的设计（流程图、DEXPI 2.0.1 P&ID、设备表、管线表、仪表表、因果表、HAZOP、布置、成本）
都存成文本放进 git，命令行工具叫 `cheme`（Python 3.12+）。它从零设计新装置，图由 AI 生成；
我们是给只有 CAD 图的老装置重建 P&ID，再按 HSG 253 做隔离。CAD 导入和能量隔离它都不做，所以它替代不了这两块。

| 仓库 | 许可 | 内容 |
|---|---|---|
| [core](https://github.com/ChemE-as-Code/core) | AGPL-3.0 | `cheme` 命令行：校验、格式化、出图、两版之间比图、流程计算、HAZOP；网页查看器 |
| [process-library](https://github.com/ChemE-as-Code/process-library) | 数据 CC BY 4.0，代码 AGPL-3.0 | 50 个工艺包（空分、合成氨、甲醇、氯碱、硫酸，以及蒸汽、冷却水等公用工程），每个都带 DEXPI P&ID 和各类清单 |
| [project-template](https://github.com/ChemE-as-Code/project-template) | 未声明 | 空白装置仓库，`cheme init` 用它生成 |

文档在 [docs.cheme-as-code.org](https://docs.cheme-as-code.org)，目录结构和各类文件格式见其中的 repository-layout 页。

**能帮上我们的地方：**

1. **多一个 DEXPI 来源来测我们的工具。** 现在能测导入器的只有我们自己写的文件和官方参考图。
   process-library 的 P&ID 是另一个程序写的，拿来能看出 `openpnid.importer` 读不读得懂别人的 DEXPI，
   隔离算法在陌生的图上能不能跑通。跨图引用、自环管段这类已知问题，用它测更容易暴露。
   甲醇包已在 2026-11-18 测过：导入全部读通，泵的隔离结果对，测出规则集缺 `Vessel` 和压缩机两类，已对照 HSG 253 补上。
   结果见 `docs/ROADMAP.md`，复现脚本在 `data/cheme-as-code/`。
2. **参考它的数据组织方式。** 它为设备表、管线表、仪表表、因果表定了 YAML 格式和 JSON Schema
   （`equipment/equipment-list.yaml`、`piping/line-list.yaml`、`control/instrument-list.yaml`、
   `control/cause-effect.yaml`）。定资料包格式、补阀门表和管道表的字段时可以参考。
3. **借鉴两个做法。** `cheme validate` 报的每条问题都带文件、行号和固定编号；`cheme diff`
   能在两个 git 版本之间比图。这和我们的 `PersistentID`、改版对照是同一类需求。

**注意：**

- **不能当标准答案。** 它自己写明这些设计是 AI 生成的概念阶段方案，没有独立的人工审查，
  50 个里有 49 个停在概念阶段。拿来测工具可以，放进学习模式当正确答案不行。
- **代码是 AGPL-3.0，和 pyDEXPI 一样。** 当外部工具用、拿数据测试都可以；它的代码不进我们的仓库和运行时，
  要用之前先问法务。数据（CC BY 4.0）使用时保留署名，测试用的副本放 `data/`，不进 git。
- **还是研究预览。** 截至 2026-11-18，core 仓库有 136 个未关闭的 issue，不能依赖。

## 4. 查看 / 校验（不做进产品核心）

| 工具 | 说明 |
|---|---|
| [pnb PID Verificator](https://www.plants-and-bytes.de/en/p-id-and-dexpi) | 官方生态里的 DEXPI 合规检查。基础版免费。导出后拿它验 |
| [pnb Toolbox Library](https://dexpi.org/software/) | 完整信息模型（含图形）的商业库，C++/.NET。不作为依赖 |
| DEXPI SVG Graphic Builder | 官方说已过时。C01 自带 SVG，可对照我们的 SVG 导出 |
| [dexpi.org/software](https://dexpi.org/software/) | 支持 DEXPI 导入导出的商业 CAE 名单。后期往返测试用，不是现在的依赖 |

## 5. 符号 / 图例（不抄商业库）

| 资源 | 说明 |
|---|---|
| **DEXPI C01 的 `<ShapeCatalogue>`** | **已采用**：24 个符号，CC BY 4.0，可直接用。只有 PolyLine / Circle / TrimmedCurve 三种图元，全在 2.5 mm 网格上。`tools/extract_c01_shapes.py` 已提取进 `openpnid/symbols/` |
| ISO 10628-2 符号登记号 | C01 每个符号带 `SymbolRegistrationNumberAssignmentClass`（如 `ISO10628:2012-X8071-A`）。**引用登记号，照设计自己写矢量**——标准的页面不进仓库。号和图要出自同一处，否则就是真号配错图 |
| ISA 5.1 / PIP / HG/T 20519 | 补符号时的形状参照。同样只抄"长什么样"，不复制图册 |
| [Equinor NOAKADEXPI](https://github.com/equinor/NOAKADEXPI) | 业主侧 DEXPI 符号 ID ↔ 类映射，可参考映射表，不要当完整符号库 |

阀在 DEXPI 里是 **Segment 内的 `PipingComponent`**，不是独立 `Equipment`。泵/罐才是 `Equipment` + `Nozzle`。

符号的"全系列"边界是可数的：DEXPI 2.0.1 信息模型（本仓库 `DEXPI 2.0.1/Dexpi.xmi`）里
可放置的叶子类共 **129** 个 = 设备 75 + 管件 51 + 管嘴 3。跑
`python tools/dexpi_coverage.py` 看还差哪些。

## 6. 下游验收：`eip` 模块

第一版合格线：本工具画出的 XML+SVG，用 `eip` 的 `load_drawing` + `Topology` 能建出工艺边，检修泵时能量源边界条数 > 0，且进出口球阀出现在 `isolatable_nodes()`。

相关代码：`eip/dexpi_io.py`、`eip/topology.py`、`eip/plan.py`。坐标必须写在 Proteus `Position/Location` 里。

## 7. 明确不用的

- 任何商业 P&ID / 工厂设计软件的界面、库表、符号
- 把 PDF 识别当第一期（做人在环描图，排期见 `docs/ROADMAP.md`）
- 在任何模块的运行时依赖 pyDEXPI（AGPL，`tests/test_boundaries.py` 卡着）。它从 v1.2.0 起已不写 Proteus，`syndata` 也不带模式数据
- DEXPI Process / PFD（第一期）
- 把 `TrainingTestCases-master` 整目录提交进本仓库
