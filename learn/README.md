# 学习模块

用样本图边做边学。**和工作模式（P&ID 编辑器、能量隔离）分开**：学习用样本图，答案由程序算出，
答错没有后果，不碰工作数据。

定位和边界：

- 这是给自己学 P&ID、DEXPI 和能量隔离用的练习，不是培训认证。每个单元都标“未经专家确认”，学完不等于有资质。
- 题图是程序生成的教学样本，不来自任何真实工厂的图纸。
- 2026-11-23 起 P&ID 单元冻结，DEXPI 单元只随核心代码的修改更新讲解。

文档：

- [CURRICULUM-PID.md](CURRICULUM-PID.md)：P&ID 学习的整体规划（顺序、来源）
- [FINDINGS-DEXPI.md](FINDINGS-DEXPI.md)：照着 DEXPI 2.0.1 规范落地时发现的问题和处理，是工具改进的输入

## 结构

```
learn/
  server.py          无状态：出题、判对错（不要往里加状态）
  units/
    __init__.py      登记处：BUILDERS 里一行一个单元，加单元不用动别处
    common.py        共用：裁图、样本图、知识点 CONCEPTS、常量
    overlay.py       题图上的条件框（note）、红圈和窗口分开的裁图（crop_at）
    connect.py …     P&ID 单元一个文件一个，共 15 个，顺序和分阶段见 CURRICULUM-PID.md
    dexpi_reverse.py DEXPI 单元三 反过来读（题里给一段导出的 XML，问它在图上是什么；`item.given` 题前可见）
    dexpi_reading.py DEXPI 单元二 图上的东西是什么（对导出文件做实验：数、或改一份样本副本再导出）
    dexpi_symbols.py DEXPI 单元一 符号叫什么（XML 片段取自真实导出，事实表取自 dexpi_facts.json）
    dexpi_facts.json 规范原文快照，由 tools/make_learn_dexpi_facts.py 生成；测试在有 PDF 时核对
  web/index.html     页面（多单元切换、进度记在浏览器里）
```

## 一个单元长什么样

`units/<名字>.py` 里 `build()` 返回：

```python
{"id": "...", "title": "...", "review": REVIEW,        # unreviewed / ai_reviewed / confirmed
 "concepts": [{"title", "body"}, ...],                 # 开头三个要点
 "question": "...", "options": [...] 或 None,          # None 表示每题自带 options
 "labels": {答案键: 显示名}, "kinds": {题型: 显示名},
 "takeaway": "...", "allright": "...",                 # 小结里的话
 "items": [{"id", "kind", "answer", "at", "why", "svg", "concepts": [知识点编号], "options"?,
             "xml"?: [{"title", "code", "partial"?}], "facts"?: [[名称, 内容]], "question"?: "本题自己的题干", "given"?: [{"title", "code"}]}]}
```

`public()` 只给页面 `id` 和 `options`，**不给答案、讲解、知识点、XML、事实表**（`valve.gate` 会泄露符号题的答案）；
答完 `check()` 才返回对错、讲解、知识点，以及题目带的 `xml`（片段）和 `facts`（名称、内容的行）。
`why` 按 `\n` 分段显示，一段一个节点：英文按整段查词典，**不要在 `why` 里 `.format()` 或拼进动态内容**（拼出来的整段词典里没有）。
`item.question` 是这一题自己的题干（没有就用单元的 `question`），页面拿得到，所以**别把答案写进题干**。
`unit.track`（`pid` / `dexpi`，不写就是 `pid`）决定页面上单元排在哪一行，同一个知识点跨类别互相指。
`GET /api/concept/<编号>` 反查哪些单元的哪些题挂了这个知识点，只给位置不给答案；页面用它做"知识点跳转"，也可用 `?unit=…&item=…` 直接打开某一题。

## 知识点编号

`common.py` 的 `CONCEPTS`：P&ID 单元和 DEXPI 单元共用。同一个知识点两边各有题，答完互相指过去。
**只加不改**：别的单元和笔记在引用已有的编号。每道题必须挂至少一个已登记的编号（测试检查）。

## 做法的规矩（都是出过错才定的）

1. **答案由程序从样本图的模型里算出来，不手写。** 测试要用另一条路径重新推导一遍。
2. **图和讲解必须一致。** 出过两次：三通那题图上看不出三通符号，讲解却说"有三通"；闸阀讲解写"中间什么都没有"，
   图上其实有竖线。写完讲解一定截图对着看。
3. **考形状的题，裁图要隐藏文字**（`_crop(..., text=False)`），否则 `FV-201` 已经告诉了答案。
4. **讲解里凡是引标准的话，都要用查询工具对原文**，注明出处，不要凭记忆：
   `tools/hsg253.py`（HSG 253）、`tools/dexpi_spec.py`（DEXPI 2.0.1）。工具找不到不等于原文没有。
5. **每个单元标 `unreviewed`，界面提示"未经专家确认"。** 只有有资质的人能标 `confirmed`，我们不替他标。
   学了不等于有资质，不出"合格证"。
6. **"我不确定"是正当选项，不算错。**
7. **英文必须齐**：页面、讲解、知识点名称都要有词条。测试会列出漏的。
8. 改了界面或流程，同步改 `docs/使用说明.html` 和文末"更新记录"。

## 怎么跑

```bash
python -m suite --port 5171      # 套件，导航里有"学习"（仓库根目录下运行）
python -m pytest -q tests/test_learn.py
```
