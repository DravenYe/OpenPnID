# 符号库

一个符号 = 一个 JSON 文件。**加符号只改这个目录，别的地方一行都不用动。**

同一份几何喂两个渲染器：

```
openpnid/symbols/BallValve.json
    ├── shapes.shape_catalogue()  ->  DEXPI/Proteus XML 里的 <ShapeCatalogue>
    └── shapes.svg_markup()       ->  图纸 SVG、编辑器左侧面板、图例页
```

之前几何只活在 `svg.py` 的 if/elif 里，导出的 XML 没有图形。现在反过来：
几何是数据，代码只负责翻译。

## 这个符号库是怎么建起来的

142 个符号文件，几何有三个来源：

| 来源 | 数量 | 许可 |
|---|---|---|
| **DEXPI 官方参考图** C01（28）、C02（1） | 29 | CC BY 4.0，署名 DEXPI e.V. |
| **按 ISO 10628-2:2012 表 2 重绘**，OpenPnID 在 2.5 mm 网格上手写矢量 | 93 | 本项目，AGPL-3.0 |
| **OpenPnID 自绘**，表 2 里没有对应图样的（流量计、秤等） | 20 | 本项目，AGPL-3.0 |

**每个符号文件都有 `source` 字段，写着它自己从哪来。** 不是集中在某个清单里，
是跟着数据走的——文件被单独拿走，出处也跟着走。

官方几何用 `tools/extract_c01_shapes.py` 一次性提取，**可以随时重跑**：重跑只更新
来自参考图的几何和管嘴，人工整理过的字段（出处、RDL、登记号、中文名、角色、
属性表）原样保留。`tests/test_symbols.py` 里有一条测试跑一遍提取、再比对文件，
零改动才算过。

重绘的那 93 个由 `tools/make_iso_symbols.py` 生成：坐标按表 2 的点阵逐格写（一格
2.5 mm，拿 C01 校准过——截止阀 4×2 格对 C01 的 10×5 mm，泵圆半径 3 格对 7.5 mm），
每一个都叠在表 2 的图样上核对过。**设计是 ISO 的，矢量是自己写的**：符号标准本来
就是给人照着画的，DEXPI 的登记号指的正是这些设计；标准的原图不进这个仓库。

它们原先也是自绘的，照「常见画法」画。逐个对照表 2 才发现大多是同一类东西、不是
同一个符号——闸阀其实画成了通用阀（少了中间那道闸板），补偿器画成锯齿而标准是透镜
形，软管一道 S 弯而标准是三道波。所以是**先按表 2 重画，再给号**，号和图写在同一行。

剩下自绘的 20 个，表 2 里没有它们的图样，`iso_symbol` 为 null。

类别、属性表、RDL URI 都不是手填的：

- **类别和属性**从 `DEXPI 2.0.1/Dexpi.xmi`（仓库里有）的 UML 模型里取
- **RDL URI** 从 DEXPI 2.0.1 规范正文里抽（每个类页上印着一行 `RDL:`），
  不靠标签匹配去猜——猜过，五个猜错了
- **ISO 登记号**只从两处来：C01 参考图，或按表 2 重绘时一并给出；空着的每一个都
  在 `make_iso_symbols.NOT_NUMBERED` 里写了原因

### 怎么自己查

不用信这段话，三条命令自己核：

```bash
python tools/spec_rdl.py            # RDL 与规范正文逐条比对
python tools/iso_symbols.py --check # 登记号能不能追溯到 C01 或表 2 重绘
python -m pytest tests/test_symbols.py -q
grep '"source"' openpnid/symbols/*.json   # 每个符号的出处
```

### 没有用过什么

没有、也不会有任何商业软件的符号、库表结构或界面。这条不是靠自觉：符号库里每一个几何都能指回上面两个来源
之一，任何一个指不回去的，`source` 字段就会露出来。

**编造过的东西，删了。** `PipeTee` 曾经挂着 `ISO10628:2012-X8069-A`——不在官方
参考图里、正好是截止阀 `X8068` 加一、而且那个符号根本没有几何（表 2 里 X8069 是
角式截止阀）。删了，并且加了
测试防止它从提取脚本里再长回来（第一次只删了 JSON，没删脚本，重跑就复活了）。

## 关于 ISO 10628

我们引用它的**符号登记号**（`iso_symbol`，如 `ISO10628:2012-X8071-A`），照它的
**设计**画符号，不复制它的图册——号是溯源标识，矢量是自己写的或来自 CC BY 的参考图。

登记号有三种前缀，都是表 2 自己的：纯数字（`2062`）、`X`（`X8068`）、`C`
（`C0046`）。本文件早先的版本说 `X` 前缀"在 ISO 10628-2 里查不到、应是 DEXPI 的
扩展编号"——对着表 2 查过，是错的，截止阀 X8068 就在表 2 的 21.4。

**C01 不总是对的。** 表 2 核对 C01 的 18 个号，17 个一致。蝶阀是例外：C01 写
`X8130`，表 2 里没有这个号；标准给蝶阀的是 `X8075`，而且画了一根阀杆，C01 的图
没有。这里跟标准走。

补新符号：表 2 里有就进 `tools/make_iso_symbols.py` 按格画、叠图核对；没有就写
`null`，并在 `NOT_NUMBERED` 里写原因。不要编。

## 文件格式

```jsonc
{
  "key": "BallValve",              // 文件名必须与它一致；Drawing.place() 用它
  "shape": "BALL_VALVE_SHAPE",     // Proteus ComponentName；null = 不画符号
  "element": "PipingComponent",    // ShapeCatalogue 条目用的 Proteus 元素
  "dexpi_class": "BallValve",      // DEXPI 类名；null = 只是标注，不可放置
  "kind": "piping_component",      // equipment|piping_component|off_page|actuator|annotation
  "rdl": "http://data.posccaesar.org/rdl/RDS416654",   // ComponentClassURI
  "iso_symbol": "ISO10628:2012-X8071-A",   // 查不到就写 null，不要编
  "rdl_verified": true,            // true 仅当 URI 是从参考文件里读出来的
  "label": "球阀",
  "role": "isolatable",            // isolatable|control|check|relief|energy|instrument|other
  "scale": 1.0,
  "datasheet": ["Ident", "Service", "Size", "PipingClass"],
  "ports": [                       // 管嘴，坐标同下（Y 向上）
    {"name": "in",  "side": "west", "dx": -5, "dy": 0},
    {"name": "out", "side": "east", "dx":  5, "dy": 0}
  ],
  "geometry": [ /* 见下 */ ],
  "source": "DEXPI C01 reference P&ID (TrainingTestCases), CC BY 4.0, DEXPI e.V."
}
```

## 坐标约定

- **毫米**，1:1，不缩放（`scale` 留 1.0，除非真要整体放大）
- **Y 向上**（Proteus / DEXPI 的约定）。SVG 渲染时自动翻转，你不用管
- 原点 = 对象的插入点，也就是 `Position/Location` 写的那个点
- **对齐 2.5 mm 网格**。C01 全部符号都在这个网格上，混用会一眼看出来
- 管嘴要落在符号轮廓上（测试会卡这一条，容差 0.5 mm）

## 三种图元，仅此三种

Proteus 只有这些，外加 `Text`——官方参考图的 ShapeCatalogue 里用了 182 处。
符号库因此支持第四种基元 `text`，用来画 ISO 10628 区分驱动机的字母
（电机 M、发电机 G、透平 T）：没有它，这几类在图上是同一个圈。
文字只放单个字母这类图例标记，句子属于 `Label`，那是可以单独编辑和移位的
DEXPI 对象。

```jsonc
// 折线（闭合就把首点再写一遍）
{"type": "polyline", "points": [[-5, 2.5], [5, -2.5], [5, 2.5], [-5, -2.5], [-5, 2.5]],
 "width": 0.25}

// 圆。fill: "white" 用来遮住穿过的线，"stroke" 是实心点，不写就是空心
{"type": "circle", "center": [0, 0], "radius": 2.5, "width": 0.25, "fill": "white"}

// 弧：从 start 逆时针扫到 end，角度制，0° = +X 方向
{"type": "arc", "center": [-3, 0], "radius": 3.75, "start": 90, "end": 270, "width": 0.2}
```

线宽用 C01 的惯例：设备 0.3、管件 0.25、仪表 0.2。工艺管线是 0.5，
符号必须比管线细——ISO 10628 就是这么要求的。

## 加一个符号

```bash
# 1. 生成骨架（类名、DEXPI 属性表自动从 DEXPI 2.0.1 模型里取）
python tools/dexpi_coverage.py --stub GateValve

# 2. 编辑 openpnid/symbols/GateValve.json：填 rdl、label、role、ports、geometry
#    RDL URI 去 https://dexpi.org/tools-service/ 的 sandbox RDL 查

# 3. 看一眼
PYTHONPATH=. python tools/symbol_sheet.py     # -> out/symbols.svg
#    蓝点 = 管嘴，虚线框 = 外廓。管嘴飘在符号外一眼就能看见

# 4. 过测试
PYTHONPATH=. python -m pytest tests/test_symbols.py -q
```

不用改 `catalog.py`、`svg.py`、`proteus.py`、`openpnid/web/index.html`——它们都从这里读。

## 还差多少

```bash
python tools/spec_rdl.py                  # RDL URI 与规范正文比对
python tools/spec_rdl.py --fix            # 按规范改过来
python tools/spec_rdl.py --missing        # 还没做的类的官方 URI
python tools/dexpi_coverage.py            # 覆盖率报告
python tools/dexpi_coverage.py --buckets  # 每个 DEXPI 类被归进哪个桶
python tools/dexpi_coverage.py --groups   # 重新生成 _groups.json（面板分类）
python tools/dexpi_coverage.py --json     # 写 _coverage.json
```

### 分母怎么来的

以前这里写「129 个可放置类」。那个数是 `ProcessEquipment` 75 + `PipingComponent`
51 + `Nozzle` 3 —— **三支里叶子类需要 ShapeCatalogue 条目**的那些。标准本身没
错，但它是照着导出器的能力划的，不是照着 DEXPI 说 P&ID 上有什么划的，于是把
同样要画的东西悄悄漏在分母外了：仪表泡、执行机构、跨页连接器。分母自己定，
覆盖率就是自己给自己出考题。

现在改成：**DEXPI 2.0.1 的 527 个类全过一遍，每个叶子类只落一个桶**，分母由分类
结果算出来。桶的划分以 DEXPI 自己的包结构（`Core` / `Plant` / `Process`）为准，
只有三个包混了「画的」和「不画的」，才用代码里显式列出的名单判断。

| 桶 | 数量 | 含义 |
|---|---|---|
| **symbol** | **138** | **要画在图上 —— 这就是分母** |
| process | 114 | DEXPI 2.0.1 `Process` 包（PFD/BFD）。**不是别的标准，是我们没做的部分** |
| label | 39 | `*Label` 文字标注 |
| internal | 30 | 设备内部件（`Impeller`、`TubeBundle`…），画在父设备里 |
| value | 33 | 量值数据类型 |
| plumbing | 17 | 容器 / 引用 / 元数据 |
| graphics | 16 | Proteus 图形基元（`PolyLine`、`Shape`、`Text`），我们实现它，不是符号 |
| logical | 15 | 信号链上的逻辑功能，不画 |
| structure | 8 | 装置层级 |

527 个类里 410 个是叶子，其余 117 个是抽象父类（`Pump`、`Vessel`、`Compressor`），
从不放置。

**目前 138/138（100%）**：132 个有符号文件，6 个在代码里实现
（三类管嘴走 `Port.nozzle_class`，流向箭头/保温/坡度标记由 `proteus.py` 直接画）。
DEXPI 2.0.1 说要画在 P&ID 上的类，**已经全部有符号**。

最后一批 43 个是固体处理与运输设备（2026-09-21），几何由
`tools/make_solids_symbols.py` 画过第一版：按 ISO 10628 的画法惯例（固体机械用
矩形、旋转机械用圆、60 度料斗、倾斜皮带）在 2.5 mm 网格上绘制。那一版没对照标准
图样，所以当时一律不给号。其中表 2 有图样的，后来都由 `make_iso_symbols.py` 按表 2
重画并给了号；这个脚本只创建不存在的文件，重跑不会把它们改回去。

`FlowDetector` 曾被算作缺口，那是错的：它是 `MeasuringSystem` 唯一的子类，
规范 p.260 定义 MeasuringSystem 为「an assembly of artefacts that is designed
to measure and transmit a property」——逻辑装配，画出来的是它的部件和仪表泡。
已改归 `logical`，分母 139→138。

### ISO 登记号：109/141

`SymbolRegistrationNumber` 在 DEXPI 2.0.1 里是 Shape 上的**必填项**（规范 p.110，
Multiplicity 1），格式 `[standard]:[version]-[id]-[transform]`，transform 取
A–H（A 不变换，B/C/D 转 90/180/270，E 镜像，F/G/H 镜像加转，规范 p.111）。

| 来源 | 个数 |
|---|---|
| DEXPI C01 参考图，几何和号都原样沿用 | 16 |
| 按 ISO 10628-2:2012 表 2 重绘，号随图给（`tools/make_iso_symbols.py`） | 93 |
| **空着，每一个都写了原因**（`make_iso_symbols.NOT_NUMBERED`） | 32 |

空着的分三类：

- **表 2 里没有**：仪表类（流量计、温度计套管、仪表泡、执行机构——那是 ISA 5.1 /
  ISO 14617 的事）、跨页符、物性分界、旋塞阀、秤、内燃机。
- **表 2 的比这个类窄或不是一回事**：`MechanicalSeparator`（DEXPI 指流体分离，
  表 2 的 X8081 是固体筛分）、`PackagingSystem`（表 2 只有装袋机、码垛机）。
- **表 2 的图样没说清楚管线怎么接**：孔板、八字盲板、插板、垫环——表 2 画成带柄的
  圆片、不画接管；DEXPI 自己的 C03 参考图画孔板用的是法兰夹板，登记号也留空。
  猜穿过的位置等于给一张没人证明过的图配号。

几条对照表 2 才定下来的判断：

- **同一个号可以给几个类。** 表 2 的风机只有一个 X8164，所以轴流风机、离心风机、
  鼓风机四类画成同一个符号——本库早先按有无机壳、叶片还是风道把它们画成四样，
  那是自己的发挥，不是标准。类别和位号仍然分得开。C01 也这么做：两种比例的立式
  容器都给了 2062。
- **号指的是设计，不是例图的比例。** 表 2 每个容器、塔只画一个尺寸；图纸上要什么
  高度就画什么高度，封头弧度、塔盘虚线照表 2。卧式容器是 2062 转 90°，写作 `-B`。
- **不越过类定义去细化。** DEXPI 的干式/湿式冷却塔不区分自然/强制/引风，表 2 的
  六种具体塔都区分——所以两类都用通用塔 2521；两种干燥器、旋转泵同理用通用号。
- **DEXPI 的类名会误导。** `InLineMixer` 定义是「由管道支撑的**静态**混合器」，所以
  是 12.2（X2673），不是名字看起来像的 12.1 回转式。

**空着比编一个好。** 登记号是在声称"某标准就是这样画这个符号的"，没人核对过的号
是一条无法辩护的引用。`PipeTee` 曾经挂着 `ISO10628:2012-X8069-A`——不在 C01 里、
正好是截止阀 `X8068` 加一、而且那个符号根本没有几何。表 2 里 X8069 是角式截止阀。

```bash
python tools/make_iso_symbols.py          # 按表 2 重绘的，哪些与文件不一致
python tools/make_iso_symbols.py --write  # 写回
python tools/iso_symbols.py               # 还空着哪些
python tools/iso_symbols.py --check       # 格式与来源：只认 C01 或表 2 重绘
```

`iso_symbols.py --set` 还在，但它只写号、不动图——绕过它写的号会被 `--check` 和
测试挡下来，因为它既不在 C01 里、也不在重绘表里。**号和图必须出自同一行。**

**检修隔离相关的**：闸阀、八字盲板、插板都是 `role: "isolatable"`，能被下游的
隔离分析看见。盲板和插板属于正隔离，与阀门隔离不是一回事，这个区别目前靠
`datasheet` 里的 `IsolationType` 字段承载。

## 旋转

旋转是**放置**的属性，不是符号的属性：符号定义永远只有一份，各格式用自己
原生的方式转它。所以不要为了"立式泵"再画一个符号文件。

```python
d.place("CentrifugalPump", 100, 100, tag="P-101A", rotation=90)
```

| 输出 | 旋转怎么表达 |
|---|---|
| Proteus/DEXPI | `Position/Reference` 向量（转 90° 就是 `X=0 Y=1`），和 C01 一致 |
| DXF | `INSERT` 的 `rotation` |
| SVG | `<g transform="rotate(-θ)">`（Y 翻转，所以取负） |
| PDF | 画布 `translate` + `rotate` |

管嘴朝向由 `port.side` 加上对象旋转算出（`Item.port_angle()`），管嘴标记
`NOZZLE_SHAPE` 据此朝外画，四个输出一致。

## RDL URI 怎么来的

`ComponentClassURI` 是 DEXPI 里说明"这个对象是什么"的唯一标识。填错了下游
没人查得出来，所以不能猜——去问 POSC Caesar 的参考数据库。

```bash
python tools/resolve_rdl.py --check      # 还有哪些没核实
python tools/resolve_rdl.py --fix        # 查出来并写回 JSON
python tools/resolve_rdl.py --missing    # 画之前先把 URI 备好
python tools/resolve_rdl.py Strainer --suggest   # 查不到时列候选
```

PCA RDL 是活的 linked-data 服务，SPARQL 端点在
`https://data.posccaesar.org/rdl/sparql`。映射规则很简单：

> DEXPI 驼峰名 → 大写空格标签 → `rdfs:label` 精确匹配

这条规则拿 C01 里 11 个已知正确的 URI 反查验证过，**11/11 全中、零冲突**。

URI 有三种来源，性质不一样：

| 来源 | 含义 |
|---|---|
| **PCA** | 从 POSC Caesar RDL 查到，权威、可 HTTP 解析。绝大多数走这条 |
| **变体** | DEXPI 和 PCA 叫法不同但指同一个东西（如 `RestrictionOrifice` ↔ `RESTRICTION ORIFICE PLATE`）。**只收人工核对过的**，见 `resolve_rdl.py` 的 `VARIANTS` 表 |
| **DEXPI 命名空间** | PCA 里确实没有这个类，用 `sandbox.dexpi.org/rdl/<类名>`。这不是将就——C01 自己对 `PlateHeatExchanger`、`ControlledActuator`、跨页符就是这么做的。**注意它不能 HTTP 解析**，只是个标识符 |

工具只在**精确匹配**时自动写回。模糊结果一律打印出来让人挑——一个看起来很像
真的错 RDS 号，比一个承认的空缺危险得多。

预解析结果在 `_rdl_resolved.json`，画符号前先看它。

## 隔离件和"通"件别搞混

`PipeFlangeSpade`（插板，实心）是**正隔离**，role 是 `isolatable`；
`PipeFlangeSpacer`（垫环，中间是通的）**不隔离**，role 是 `other`。
这两个在现场是成对使用、互换位置的，符号上也只差中间那段实不实——
标错 role，下游的隔离分析会把一个通的垫环当成隔离点。

## kind 必须和 DEXPI 模型一致

`StaticMixer` 在 DEXPI 里是 **ProcessEquipment**，不是管件——标错了会被写进
`PipingNetworkSegment` 而不是作为带管嘴的独立设备，导出文件就错了。
`tests/test_symbols.py::test_kind_matches_the_dexpi_model` 会拿
`DEXPI 2.0.1/Dexpi.xmi` 逐个核对，新符号标错 `kind`/`element` 会直接红。

## 和 C01 不一致的地方

C01 把**角式**安全阀几何（进口朝下、出口朝东）挂在了直通类
`SpringLoadedGlobeSafetyValve` 上。几何没错，类名错了。这里把角式几何归还给
`SpringLoadedAngleGlobeSafetyValve`，直通式另画了一个。改动在
`tools/extract_c01_shapes.py` 的 META 里，重跑提取不会被冲掉。

## 目前还缺的机制

- **信号线只分两种**：测量线（实线）和信号线（虚线），已按 DEXPI 的
  `MeasuringLineFunction` / `SignalConveyingFunction` 区分；气动/电动/总线
  这些更细的线型还没分
- **设备数据表**（C01 的 `EquipmentBarLabel`）只画在 SVG 上，没进 DEXPI
- **镜像**：只有旋转，没有镜像。左右反向的泵现在只能靠转 180°
- **仪表泡里的字**：`instrumentation_bubble_*` 有外形，但泡里的功能码
  仍由 `svg.py:_isa_bubble()` 画。几何表达不了文字，要接 Proteus `<Label><Text>`
