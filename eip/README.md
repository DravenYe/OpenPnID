# 能量隔离方案设计工具 — 第一阶段原型

> **⚠ 工程免责声明 / Engineering disclaimer**
>
> 本模块是**演示和辅助参考**，证明标准 DEXPI 图纸能直接支撑按 HSG 253 编制隔离方案。它算出的边界、隔离点和等级**不是**可以直接执行的隔离方案：
> 规则集未经真实项目校对，阀门能否上锁、能否排净、残余能量等现场事实图纸上没有。**任何方案在现场执行前，必须由有资质的工程师按本单位的程序审核、批准。**
>
> This module is a **demonstration and an aid**, showing that a standard DEXPI drawing can carry an HSG 253 isolation analysis. Its boundaries, isolation points and grades are **not** a plan to be carried out as they stand. **Before any isolation is performed on site, the plan must be reviewed and approved by a competent, qualified engineer under your site's own procedures.**

OpenPnID 的隔离模块：读 DEXPI 图纸，算能量源边界，由工程师定措施，出方案。
读图用 `openpnid.importer`，图的语义都在这里，`openpnid` 不知道这个模块存在。
打开时默认载入 DEXPI 官方参考图 C01（`openpnid/samples/`，CC BY 4.0，DEXPI e.V.）。

设计依据见 [`docs/eip-设计说明.md`](../docs/eip-设计说明.md)。

## 跑起来

在仓库根目录：

```bash
openpnid                                   # 整个套件，导航里点“能量隔离”（pip install -e . 之后）
python -m eip.server                       # 只开这个模块 http://localhost:5173
python examples/eip_demo.py                # 端到端演示，产物写入 out/
python examples/eip_simulate_permit.py     # 一份填好的隔离清单
python -m pytest eip/tests -q
```

测试用的 C01 随仓库放在 `openpnid/samples/`。别的官方示例（`data/TrainingTestCases-master/`，从
gitlab.com/dexpi/TrainingTestCases 获取）没有时，依赖它们的测试跳过。

## 它做什么

1. 读 DEXPI/Proteus XML（可上传任意图纸，配套 SVG 可一起多选——只有 XML 也能算隔离，
   但出不了标注图），建无向拓扑，识别能量源；载入邻图时配对跨页连接符，
   让能量通路跨过图纸边界（先看跨页符写明的对方图号和连接符编号，没写的再按管线号，见下文“当前限制”）
2. 逐个能量源做**边界分析**，对每条边界求节点割集，给出候选隔离点
3. 工程师**在图纸上点选落点**——支持滚轮缩放、拖拽平移，点对象加阀门类隔离点、
   点管段加盲板类，再逐点设置措施（上锁、双阀、DBB、插盲板、拆短节、电气隔离）。
   默认措施由规则集推导，一律往弱了标，要升级到 DBB / 插板得工程师自己指定
4. **每次编辑后重算覆盖**，未覆盖的边界一律报 blocking，禁止静默降级
5. 导出打成 zip 由浏览器下载：标注图（SVG / PDF，含图例与不落图措施表）、
   隔离清单（XLSX）、方案文件（JSON）

图、清单、JSON 全部从同一份 `Plan` 渲染，不可能出现图上 6 个点、清单 7 行的情况。

## 模块

| 文件 | 职责 |
|---|---|
| `eip/dexpi_io.py` | 用 `openpnid.importer` 读图；坐标和稳定标识从原始 Proteus XML 取 |
| `eip/rules.py` | 可替换规则集：可隔离阀型、能量源类型、隔离措施及其必填项 |
| `eip/topology.py` | NetworkX 无向图 + 节点元数据（类型、位号、图上坐标） |
| `eip/isolation.py` | 节点割、逐源边界分析、编辑后的覆盖重算 |
| `eip/plan.py` | 方案模型：生成、编辑、重算、校验、序列化 |
| `eip/render.py` | SVG 叠标记；PDF 导出（含 A3 尺寸修正） |
| `eip/exporter.py` | 隔离清单 XLSX（4 个工作表） |
| `server.py` + `web/index.html` | 最简编辑界面 |
| `eip/rules/*.json` | **可切换的规则集**（均为草案）。适用标准确定后替换或新增文件，不改代码 |
| `eip/schema/plan.schema.json` | 方案文件 JSON Schema，`Plan.save()` 会先校验再写出 |
| `eip/tests/test_core.py` + `test_server.py` | 回归测试：坐标链路、规则层、覆盖计算、证据层、腔室拆分、持久化、改版告警、方案存档、图纸上传、跨页接图 |
| `eip/tests/test_cross_page.py` | 跨页匹配：配对条件、跨图能量通路、配不上的不许猜 |
| `eip/tests/test_other_drawings.py` | 拿官方示例集当"不听话的真实图纸"压测：**绝不允许空图报设计完备** |
| `eip/tests/test_ui.py` + `ui/` | 图上点选的交互测试（jsdom 里真的点一下）。需 `npm i jsdom`，未装则自动跳过 |

## 规则：只按 HSG 253

规则集只有一套，`eip/rules/hsg253.json`，每条依据都写了段落号。方法论和用法见
[`docs/HSG253-方法论.html`](../docs/HSG253-方法论.html)。HSG 253 原文放在
`eip/rules/hsg253.pdf`，Crown copyright，不进版本库。

- **等级和方法**来自 Figure 4：I 可靠隔离、II 已证实隔离、III 未证实隔离，共八种方法。
- **基线**来自附录 6 的选择工具。打开工艺系统和动火，每条连得到检修对象的边界都要评估，
  不评估不算完备。物质可以填两类，取严的。管径按图上的 DN 带出。
- **受限空间和长期隔离**不能用选择工具，直接要求可靠隔离（第 97、113、116、204 段）。
- **作业类型必须选**，工具不替工程师假定。
- **低于基线**要有风险评估和独立批准人（第 128–130 段），SBB 用于危险物质同样如此（第 120 段）。
- **规则集没归类的设备**按能量源处理，宁可多算一条通路。

**隔离等级怎么算。** 几个点缺一不可时，边界取其中最弱的；任何一个点都能单独切断时，
它们是串联的，边界取最强的。全方案取最弱的边界。

## 只有工艺管道边参与计算

`MLGraphLoader` 出的图混合了工艺连通与仪表关联。C01 的 36 条边里 9 条不是管道
（测量回路、信号线、执行机构关联）。当成流体通路会产生**幻影能量路径**——实测中
T4750 经"液位计 → 执行机构 → 调节阀"连到全厂，所有边界全判为无法隔断。

规则集用 `process_edge_classes` / `non_process_edge_classes` 声明分类。被排除的边
**写入 `known_gaps` 而非丢弃**——导压管、取样管在 DEXPI 里也可能标成 `MeasuringLineFunction`，
那是真实流体通路。两张表都没有的边类按工艺边保守处理并报 `unclassified_edge`。

拓扑保留两张图：`full_graph`（全部边，供控制阀识别）和 `graph`（仅工艺边，隔离计算用）。

## 编号与作业票

隔离点按措施代号编号（`DBS-01` / `EL-02`），便于与作业票、锁具挂签关联。
代号：`PD` 物理断开 · `DBS` 双阀＋排放＋插板 · `SBS` 单阀＋排放＋插板 · `SP` 8 字盲板 ·
`BF` 盲法兰 · `DBB` 双阀加排放 · `DSB` 单阀体双密封 · `SBB` 单阀加排放 · `DV` 双阀 ·
`SV` 单阀 · `EL` 电气隔离。

（`permit_no_install` / `permit_no_remove`），清单上单列成栏，另有"作业票对照"工作表逐行互查。

## 使用者是工艺工程师

这决定了必填项在什么时候要。措施字段分两个阶段：

- **`design` 编制阶段** — 位置、介质、温度、压力、DN/PN、材质、垫片、排放去向、有效性确认方式。
  工艺工程师填，**缺失即阻断**
- **`execution` 执行阶段** — 作业票号、盲板编号、锁具编号、挂签编号、监护人，以及共用的
  **实施人 / 实施时间 / 验证人 / 验证时间**。属地/作业单位在作业时填，编方案时留空显示
  "待作业时填写"，**不阻断**

实施人与验证人由规则集的 `common_execution_fields` 自动追加到每一种措施上，在隔离清单里
**单列成栏**，留空打印为下划线供现场手填。**两者不得为同一人**——都填且相同时报 blocking。

`completeness.design_complete` 才是工艺工程师的交付标准。把作业票号设成编方案时的必填项，
等于用不属于该用户职责的理由卡住方案。

## 六个关键语义

**`method` 是判别式联合。** 选定措施后必填哪些字段由 `rules/default.json` 决定，
缺项直接校验失败。隔离清单的"执行细节"列就是从这些字段渲染的。

**覆盖性由算法算，不接受人工填报。** `covers` / `required_for` / `necessity` /
`coverage_verified_by_tool` 只由 `Plan.recompute()` 写，API 会丢弃前端传入的同名字段。
工程师声明某块盲板切断了某条边界，工具自己再算一遍。

**"必需"与"可单独切断"是两回事，都要给出。**

- `required_for` — 撤掉这一点，该边界就重新连通（这一点不可缺少）
- `covers` — 只用这一点也能切断该边界
- 两者皆空而边界已覆盖 → 该点冗余；`necessity` 字段给出结论

**引用不按运行时 UUID 解析，见 `plan._Resolver`。** 节点键每次加载都重新
随机生成（§2.4 已验证），存进文件毫无意义。`Plan.load()` 用 `proteus_id` 重新绑定，
并做两件事：比对图纸 SHA256，以及逐点检查引用是否还能解析。图纸改版后载入旧方案，
会得到 `drawing_changed` 和 `reference_unresolved` 两类 blocking 告警，失效的点标
`ref_unresolved` 但**不删除**——它是否还有效，必须由人重新确认。

**改版后只点名变了的。** 方案文件里的 `drawing_basis` 记着方案依据的对象（检修范围、
各能量源的全部通路、隔离点绑的阀）和它们的直接连接，按 PersistentID 记。哈希变了时逐个核对：
都没变就只给 warning，变了的对象写进 `drawing_changed` 的 `changes`，落在上面的隔离点各报一条
`point_affected`。底稿不完整（有对象没有唯一的 PersistentID、通路没穷举完、旧方案）时照旧整体阻断，
并写明原因。

**分类必须会喊，不许"未知即无害"。** 规则集要对每个出现过的对象类显式表态
（`isolatable_classes` / `not_isolatable_classes` / `energy_source_classes` /
`neutral_classes` 四选一）。不在四张表里的类一律报 `unclassified`，写入 `known_gaps`
并把 `plan_confidence` 降为 `low`。默认沉默处理等于静默漏项——这正是本工具要消灭的东西。

同理，无解要分两种：`no_isolation_available`（通路上根本没有阀）与
`only_control_valves_available`（有阀但按规程不能用）。两者的处置建议完全不同，
所以算法报不可隔离时会再算一次"放宽控制阀限制"来区分。

实际跑 C01 的 P4712 就能看到这套规则的价值：**算法给出 0 个候选点**，因为通往各能量源的
阻断阀全部是控制阀（带执行机构，内漏、无可靠上锁条件、故障位非保证），按规则集策略被排除。
工具逐条说明"仅有控制阀 GlobeValve-2，按规程不可用"，而不是笼统报无解。按泵检修惯例在
进出口法兰各插一块盲板后，6 条真正连通的边界全部切断，两块盲板均标为 `required`。
（图上共列 8 条边界——换热器按腔室拆开后两侧各自独立，其中 2 条本就不通向 P4712。）

## 隔离点的五种作用判定

`necessity` 由 `recompute()` 写，人工填报无效：

| 值 | 含义 | 处置 |
|---|---|---|
| `required` | 撤掉它就失去覆盖 | 保留 |
| `duplicate` | 与另一点切断同一处 | 留其一 |
| `redundant` | 单独即可切断某边界，但别处也覆盖了 | 确认是否有意为之 |
| `ineffective` | 什么也没切断 | 位置可能选错 |
| `not_applicable` | 电气点等，不参与工艺覆盖 | — |

## 当前限制

- **跨页匹配先认跨页符写明的对方，再按管线号**。DEXPI 2.0.1 的 `PipeOffPageConnectorReferenceByNumber`
  带 `ReferencedDrawingNumber` 和 `ReferencedConnectorNumber`（规范第 355 页，FINDINGS D-10），写了就按它配；
  老图没写时退回按管线号配。配不上的一律保持 blocking，不做任何猜测。**未经真实成对图纸验证**
  （官方 C08 目录里没有 XML），测试用的是改过管线号的 C01 副本
- **无隔离属性层**。阀门可锁性、可达性、排放点能否排净均未知（DEXPI 阀门对象只有类名、
  管道等级和编号），措施适用性仅按阀型类名和执行机构邻接判断。控制阀识别靠"是否与
  `actuator_classes` 相邻"，这是拓扑推断不是台账事实。每个点的 `unverified_assumptions`
  会把这些未核实的前提逐条列出，并检查填写的阀位号在不在图上
- **规则集未经真实项目校对**。选择工具的物质类别基于英国 CHIP 分类，用于其他法规体系要对照
- **引用键只对带 `PersistentID` 的图纸成立**。方案优先按 `命名空间:PersistentID` 引用，
  存了它就只认它，找不到报 blocking，绝不退回文件内才唯一的 `proteus_id`。
  图纸没有 `PersistentID` 时只能按 `proteus_id`，跨改版不可靠，靠 SHA256 告警兜底
- **多候选方案在 C01 上跑不出来**。这张图结构太简单，任何检修对象都只有一个候选割集
  （`exclude` 策略下甚至一个都没有）。枚举逻辑靠构造图做了测试，但**未经真实图纸验证**
- **残余能量的量算不出来**。工具没有压力/温度/持液量数据，只给图纸上的介质与管线线索
  并明写"未评估"。但**该做哪些释放确认动作**是有规则的，见下节。复位顺序与审批链未实现，
  `status` 恒为 `draft`
- **没有撤销**。误删一个点、误换检修范围会直接改掉当前方案，靠改前先「另存为」兜底
- **PDF 中文靠机器上找不找得到系统字体**。`eip/render.py` 会尝试注册本机的中日韩字体
  （macOS 的黑体/宋体、Linux 常见的文泉驿/Noto CJK），找不到就退回默认字体，
  自己加的图例/表格文字会挤在一起，但不会阻断导出——图形区里的点号（`DBS-01`）本身是
  ASCII，不受影响

## 隔离到位 = 切断 + 证实无能量

切断是图上的事，证实是现场动作。少了后一半，工艺边可以全绿而设备里还有压、还有料。

**作业类型决定用什么标准判断**：

| 作业类型 | 判断标准 | 依据 |
|---|---|---|
| 打开工艺系统 | 逐条边界按选择工具算基线 | 第 115 段、附录 6 |
| 动火作业 | 同上，另加防范残留物料的措施 | 第 99–100 段 |
| 进入受限空间 | 可靠隔离 | 第 97、113、116 段 |
| 长期隔离 | 可靠隔离 | 第 113、116、204 段 |
| 不打开工艺系统 | 不做工艺隔离等级要求 | 第 1 段 |

达不到是 **blocking**，不是提醒。

**确认动作按作业类型和隔离类型自动适用**：泄压排净、储能释放与固定、降温（工艺侧总是适用）；
置换吹扫、气体分析（动火/受限空间/打开系统）；验电、试启动确认（方案里有电气隔离点时）。
每项分编制阶段（工艺工程师定判据：排放点、去向、合格标准）和执行阶段（作业单位填实测值），
编制阶段缺项阻断方案。清单 XLSX 里单列「能量释放确认」工作表。

**措施声明必须和图上的割一致。** DBB 是两台阻断阀加中间排放，规则集用 `required_nodes`
声明它需要绑定几台独立阀体。只绑一台却按 II 级记账，等于把一张球阀说成 DBB——
工具会把该点降级为实际能证实的等级（III）并报 blocking，补绑第二台阀才恢复。

## 内部规则集

公司内部的规则集放在 `data/internal/rules/`，不进版本库。有就会出现在界面的规则集列表里，
测试用 `pytest data/internal` 单独跑。

## 出口产物

点界面上的「导出」，浏览器直接下载一个 `<方案名>-<日期>.zip`（`GET /api/export.zip`）——
本机跑不用去翻服务器目录，换成域名访问也一样能拿到文件。zip 内含：

- `方案.json`（含边界证据、拓扑、盲区，供 AI 审查）
- `隔离清单.xlsx`（隔离清单、能量源边界、阻断项与校验、能量释放确认、溯源，5 个工作表）
- `标注图.pdf` / `标注图.svg`——载了邻图且邻图上真有隔离点时，**每张有点的图纸单独出一页**
  （`标注图-C01V04.pdf`、`标注图-C01B.pdf`……），落在邻图上的点不会被画到主图上去

有未清的阻断项时，导出会被拦（409，返回缺什么），需要看未完成方案的图/清单时前端会确认后
带 `force=1` 重新请求。

标注图左下角有图例（工艺/电气、必需/冗余、盲板/阀门、未隔离边界分别是什么画法），
以及一张「不落图措施」小表——电气隔离点这类不画在图上的措施，点号、位置、措施照样列出来，
免得现场对着图找不到清单里的点。

### JSON 是给模型读的那一份

图给人在现场对位，**隔离是否到位的判断以 JSON 为准**，不要靠辨认图上的圈。
为此 JSON 带的是证据而不只是结论：

- `topology.edges` 每条边带管线号、介质代码、DN、管道等级，两端用跨加载稳定的
  `proteus_id`；`nodes` 自带 `isolatable / control_valve / energy_source / unclassified`
  标记。模型可以**不信本文件的结论**，自己在这张图上重算一遍覆盖
  （`tests/test_core.py::test_json_alone_is_enough_to_recompute_coverage` 就是这么验收的）
- `all_paths_to_scope` 给出每个能量源到检修范围的简单通路，不是一条最短路——
  旁路就藏在这里面。至多列 12 条，第一条是最短的；超上限，或者展开节点数超过预算（有环路的大管网），
  `paths_truncated` 会如实标注。截断时旁路是否存在**不会漏报**：只找到一条时会补一条绕开最短路某条边的通路。
  整套装置（上千个节点、上百个能量源）一台设备约 10 秒；不连通的源直接排除，不去枚举。
  实现在 `eip/isolation.py` 的 `_all_paths`、`_PathIndex`、`_blocked_nodes`，测试在 `eip/tests/test_isolation_scale.py`
- `residual_energy` / `restoration_sequence` **不是空数组**，而是明写"未评估"及其原因。
  空数组会被读成"已评估、没有问题"
- `plan_confidence`（本方案算得清不清楚）与 `rule_set_status`（规则集成不成熟）
  是两个独立维度。混在一起时草案规则集会把所有方案压成 low，这个字段就失去区分力
- `how_to_read` 写明工具验证了什么、**没有**验证什么（跨页、电气拓扑、阀门可锁性、
  介质危险性、残余能量……），以及给审查者的硬约束：只能指出可能的遗漏，
  不得因为文件未提及某风险就宣布方案完整
- 每个隔离点带 `unverified_assumptions`：措施要求两个阀体而图上只有一个、
  填的阀位号在图上找不到、属性层缺失……逐条列出。`coverage_verified_by_tool: true`
  只说明"这条边断了"，不说明整套 DBB＋排放都落实了

### 图必须反映物理现实

- **换热器按腔室拆分**：壳程与管程物理上不连通，但 MLGraphLoader 把整台设备并成
  一个节点，"壳程→设备→管程"就成了一条幻影通路。DEXPI 的 Nozzle 带 chamber 引用，
  据此精确拆开，拆完两侧各自成为独立能量源（介质也各自独立）
- **端点悬空的管线会被静默丢弃**：MLGraphLoader 只在两端都解析到对象时才建边。
  C01 上换热器另一侧的四条管线（47130/47131/47140/47141）就是这样消失的——
  现在它们会作为 `dangling_connection` 报进 known_gaps
- `covered` 为真有三种来路，`covered_because` 分开讲：被本方案切断／本就不通／
  本图没有该源的连接信息（**盲区，不等于无需隔离**）。界面的覆盖率只统计
  本来就连通的边界，避免"8/8 已切断"看起来像做了 8 处隔离
- 检修范围可以是多台设备；位号找不到时**报错**，不再静默落到"图上所有往复泵"

编辑中的方案存在 `out/plans/<方案名>.json`，一个方案一个文件，可在界面上切换载入。
