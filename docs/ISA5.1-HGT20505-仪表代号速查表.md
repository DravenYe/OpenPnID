# ISA 5.1 / HG/T 20505 仪表代号与图形符号速查表

> 参考基准：**ANSI/ISA-5.1**（*Instrumentation Symbols and Identification*）与等效采用的中国化工行业标准 **HG/T 20505**（《过程测量与控制仪表的功能标志及图形符号》）。  
> 用途：供画标准 P&ID / DEXPI 图纸时速查仪表位号字母、仪表泡位置符号、测量/信号线型，以及未来在 `OpenPnID` 编辑器里做仪表位号提示与校验的参考字典。  
> 注：本表为公开工程速查整理，非付费标准原文。

---

## 一、仪表位号组成规则

标准仪表位号由 **功能标志（字母代号）** + **回路编号（数字，可带后缀）** 组成，例如 `FIC-101`、`PDIT-203A`、`ZSO-301`：

```text
[首位字母: 被测/引发变量] + [可选修饰字母] + [后继字母: 读出/输出/修饰功能] - [回路编号]
```

常用排列顺序：
1. **首位字母**（1 个）：被测变量或引发变量；
2. **首位修饰字母**（可选）：如 `D`（差，如 `PD` 压差、`TD` 温差）、`F`（比值，如 `FF` 流量比）、`Q`（积算/累积，如 `FQ` 累积流量）、`S`（安全，如 `PSV` 安全阀）；
3. **后继功能字母**（按惯例大致顺序）：读出/被动功能（`I`、`R`、`A`、`E`、`G`）→ 输出/主动功能（`C`、`T`、`S`、`V`、`Y`、`Z`）→ 功能修饰字母（`H`、`L`、`HH`、`LL`、`O`、`C` 等）。

---

## 二、字母代号总表（A–Z）

| 字母 | 首位字母：被测/引发变量 | 首位修饰 | 后继字母：读出/被动功能 | 后继字母：输出/主动功能 | 后继修饰 |
| :---: | :--- | :--- | :--- | :--- | :--- |
| **A** | 分析（Analysis，如成分、pH、电导等） | — | 报警（Alarm） | — | — |
| **B** | 烧嘴、燃烧（Burner / Combustion） | — | 供选用（User's choice） | 供选用（User's choice） | 供选用 |
| **C** | 供选用（常用：电导率 Conductivity） | — | — | 控制（Control） | 关（Close，如 `ZSC`） |
| **D** | 供选用（常用：密度 Density） | 差（Differential） | — | — | — |
| **E** | 电压（Voltage / EMF） | — | 检测元件（Sensor / Primary Element） | — | — |
| **F** | 流量（Flow Rate） | 比值（Ratio / Fraction） | — | — | — |
| **G** | 供选用（常用：尺寸/位置 Gauging） | — | 视镜、观察设备（Glass / Viewing） | — | — |
| **H** | 手动（Hand） | — | — | — | 高（High，如 `LAH`、`PSH`） |
| **I** | 电流（Electric Current） | — | 指示（Indicate） | — | — |
| **J** | 功率（Power） | 扫描（Scan） | — | — | — |
| **K** | 时间、时间程序（Time / Schedule） | 时间变化率（Time Rate） | — | 操作器/控制站（Control Station） | — |
| **L** | 物位、液位（Level） | — | 指示灯（Light） | — | 低（Low，如 `LAL`、`PSL`） |
| **M** | 供选用（常用：水分/湿度 Moisture） | 瞬时（Momentary） | — | — | 中、中间（Middle） |
| **N** | 供选用（项目自定义/备用） | — | 供选用 | 供选用 | 供选用 |
| **O** | 供选用（项目自定义/备用） | — | 节流孔板（Orifice / Restriction） | — | 开（Open，如 `ZSO`） |
| **P** | 压力、真空（Pressure / Vacuum） | — | 连接点、测试点（Point / Test） | — | — |
| **Q** | 数量（Quantity） | 积算、累积（Integrate / Totalize） | — | — | — |
| **R** | 核辐射、放射性（Radiation） | — | 记录（Record） | — | — |
| **S** | 速度、频率（Speed / Frequency） | 安全（Safety，如 `PSV`） | — | 开关（Switch） | — |
| **T** | 温度（Temperature） | — | — | 变送（Transmit） | — |
| **U** | 多变量（Multivariable） | — | 多功能（Multifunction） | 多功能（Multifunction） | 多功能 |
| **V** | 振动、机械分析（Vibration）※ | — | — | 阀、挡板、百叶窗（Valve / Damper） | — |
| **W** | 重量、力（Weight / Force） | — | 套管（Well，如 `TW` 温度套管） | — | — |
| **X** | 未分类（Unclassified，需图外说明） | X 轴 | 未分类 | 未分类 | 未分类 |
| **Y** | 事件、状态、存在（Event / State） | Y 轴 | — | 继动器、计算器、转换器（Relay / Compute / Convert） | — |
| **Z** | 位置、尺寸（Position / Dimension） | Z 轴 | — | 驱动器、执行机构、未分类最终控制元件（Actuator / Driver） | — |

> ※ **V** 在部分工程习惯（及部分国内标准注记）中也常用于表示**黏度（Viscosity）**，具体项目以图例页约定为准；**X** 常用于开关/联锁切断阀（如 `XV`）等未分类最终元件。

---

## 三、常见 P&ID 仪表位号组合速查

| 位号前缀 | 含义 | 常见 DEXPI 对应提示 |
| :--- | :--- | :--- |
| `PI` / `PG` | 现场压力表（Pressure Indicator / Gauge） | `ProcessInstrumentationFunction`（现场） |
| `PT` / `PIT` | 压力变送器 / 压力指示变送器 | 测点 `ProcessSignalGeneratingFunction` + `PIF` |
| `PIC` / `PICA` | 压力指示控制 / 压力指示控制报警 | 控制室 `PIF`（DCS 共享显示控制） |
| `PDIT` / `PDI` | 压差指示变送器 / 压差表 | 两侧测点（如过滤器/换热器进出口） |
| `PSH` / `PSL` / `PSHH` | 压力高/低/高高开关 | 联锁/报警触发 |
| `PSV` / `PRV` | 压力安全阀 / 泄压阀 | 管网安全阀元件（如 `SpringLoadedSafetyValve`） |
| `TI` / `TE` / `TW` | 温度表 / 温度检测元件 / 温度计套管 | `TW` 常对应 `Thermowell` / `Mount` |
| `TT` / `TIT` / `TIC` | 温度变送器 / 温度指示控制 | 温度回路 |
| `FE` / `FT` / `FI` / `FIC` | 流量元件（如孔板）/ 流量变送 / 流量指示控制 | `FE` 可为管段内元件（如 `OrificePlate`） |
| `FQI` / `FQIC` | 流量累积指示 / 累积控制 | 带 `Q` 积算修饰 |
| `LG` / `LI` / `LT` / `LIC` | 玻璃板液位计 / 液位指示 / 液位变送 / 液位控制 | 挂在容器/塔的液位管嘴上 |
| `LSHH` / `LSLL` | 液位高高 / 低低开关 | 常进 SIS 联锁 |
| `FV` / `PV` / `LV` / `TV` | 流量 / 压力 / 液位 / 温度调节阀 | DEXPI 中为 **阀类（如 `GlobeValve`）+ `ActuatingSystem`** |
| `FY` / `PY` / `LY` / `TY` | 电气转换器（I/P）、电磁阀、计算/继动器 | 信号转换/中间执行环节 |
| `XV` / `HV` / `SDV` / `BDV` | 开关阀 / 手动遥控阀 / 紧急切断阀 / 放空阀 | 联锁/安全切断常用 |
| `ZSO` / `ZSC` / `ZI` | 阀位开开关 / 阀位关开关 / 阀位指示 | 挂在阀门执行机构上的回讯器 |
| `HS` / `HIC` | 手动开关 / 手动操作器 | 控制室或现场手动触发 |
| `AI` / `AT` / `AE` | 在线分析仪表（pH、氧含量、可燃气体等） | 常需在旁注具体组分 |

---

## 四、仪表泡（Bubble）图形与安装位置（ISA 5.1）

| 图形样式 | 含义 | DEXPI `Location` 对应 |
| :--- | :--- | :--- |
| **圆形，无横线** | 就地安装（Field Mounted，现场可见） | `Field` |
| **圆形，中间一条实横线** | 中央控制室盘面安装（操作员可访问） | `CentralControlRoom` |
| **圆形，中间一条虚横线** | 控制室盘后安装（操作员通常不可见） | `CentralControlRoom`（辅助/盘后） |
| **圆形，中间两条实横线** | 现场辅助盘面安装（Local Control Panel） | `LocalControlRoom` |
| **方框内接圆（带实横线）** | DCS / 共享显示与共享控制（最常见于现代控制室） | `CentralControlRoom` |
| **方框内接菱形（带实横线）** | SIS / 安全仪表系统 / PLC 联锁逻辑 | 联锁/安全控制功能 |
| **六边形** | 计算机功能（高级控制/计算） | 计算机功能 |

---

## 五、仪表连接线与信号线型（ISA 5.1）

| 线型 | 示意 | 含义 | 说明 |
| :--- | :--- | :--- | :--- |
| **细实线** | `────────` | 仪表工艺连接线 / 测量引压线 / 供电供气源 | DEXPI 中对应 `MeasuringLineFunction` |
| **虚线** | `- - - - - -` | 电信号（4–20 mA、开关量电信号等） | DEXPI 中对应 `SignalLineFunction` |
| **带双斜杠实线** | `── // ── // ──` | 气动信号（如 20–100 kPa / 3–15 psi） | 气动调节阀、定位器输出 |
| **带 `X` 实线** | `── X ── X ──` | 毛细管（充液/充气热系统、远传法兰） | 隔膜压力/液位变送器常见 |
| **带小圆圈实线** | `── ○ ── ○ ──` | 软件或数据链路（DCS 内部软连接、通讯总线） | 现场总线、Modbus、DCS 内部控制逻辑 |
| **带 `L` 实线** | `── L ── L ──` | 液压信号 | 液压执行机构 |
| **波浪线** | `～～～～～～` | 电磁或声波信号（无导向，如无线/雷达/热辐射） | 无线仪表、非接触信号 |
| **粗实线** | `━━━━━━━━` | 主工艺管线（对照用，非仪表线） | DEXPI 中对应 `PipingNetworkSegment` |
