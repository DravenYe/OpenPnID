#!/usr/bin/env python
"""生成一张“像真实 CAD 图”的合成样本，和配套的 Excel 阀门表。

工厂手里的图是 CAD 图：图块名随手起，有的符号炸成了散线，位号是普通文字，
管线是一段段线条，端点不严丝合缝，图层也不规范。这份样本故意保留这些毛病。

**它是合成的**，工艺参考甲醇储运单元的典型配置，不是任何真实装置，也不是
任何出版物的原图。它证明流程跑得通，不能当作真实工况验证。

这里只用 ezdxf，不引用 openpnid 的任何代码：样本要是由被测的软件自己写的，
就等于自己考自己。

    python examples/cad_sample.py [输出目录]
"""
import sys
from pathlib import Path

import ezdxf
from openpyxl import Workbook

# 真实图纸多半不在原点附近
OX, OY = 12000.0, 8000.0

LAYERS = {"0": 7, "管线": 5, "PIPE-1": 4, "阀": 1, "图层3": 3, "TEXT": 2,
          "设备": 6, "图框": 8, "新建图层": 30, "Defpoints": 9}

# 图上有什么、怎么连，只给测试核对用，导入器读不到
TRUTH = {
    "items": {
        "T-101": "Tank", "P-101A": "CentrifugalPump", "P-101B": "CentrifugalPump",
        "E-101": "TubularHeatExchanger",
        "V-101": "GateValve", "V-102": "BallValve", "V-103": "BallValve",
        "V-104": "BallValve", "V-106": "GateValve", "V-108": "GateValve",
        "V-109": "BallValve", "V-110": "BallValve", "V-111": "BallValve",
        "V-DA": "BallValve", "V-REC": "BallValve", "V-N2": "BallValve",
        "CV-101": "SwingCheckValve", "FV-101": "GlobeValve",
    },
    # 炸成散线的符号：导入器只能看出这里有个东西，认不出是什么
    "exploded": {"V-105": "BallValve", "CV-102": "SwingCheckValve"},
    "paths": [
        ("T-101", "V-101"), ("V-102", "P-101A"), ("P-101A", "CV-101"),
        ("V-104", "P-101B"), ("P-101A", "V-DA"), ("V-106", "FV-101"),
        ("FV-101", "E-101"), ("E-101", "V-108"), ("V-109", "E-101"),
        ("E-101", "V-110"), ("V-N2", "T-101"), ("V-111", "T-101"),
    ],
    # 这些看着相交，但只是跨过去，没有连接
    "not_connected": [("V-REC", "V-102"), ("T-101", "V-104")],
}


# 工程师看过 scan 的结果后写的映射
MAPPING = {
    "blocks": {
        "阀门1": "GateValve", "A$C12F5E07": "GateValve", "QF-2": "BallValve",
        "CV_控制阀": "GlobeValve", "止回": "SwingCheckValve",
        "PUMP01": "CentrifugalPump", "泵": "CentrifugalPump",
        "罐-常压1": "StorageTank", "换热器E": "TubularHeatExchanger",
        "箭头": "OffPage",
    },
    "actuated": ["CV_控制阀"],
    "pipe_layers": ["管线", "PIPE-1", "图层3"],
    "symbol_layers": ["阀"],
    "frame_layers": ["图框"],
}


# 工程师看完待确认清单后的回答。键都是清单里的 ref，来自图上的位置，重跑不变。
CORRECTIONS = {
    "join": ["open@84,330", "open@84,360"],         # 差 2 个单位，确实是接到阀上的
    "drop": ["open@300,330", "open@560,60"],        # 注释引线，和一段废线
    "tags": {"sym@195,160": "V-104"},               # 现场核对过的漏标位号
    "ends": {"open@118,360": {"tag": "去放空总管"}},
    "chambers": {"E-101": {"shell": ["CW-2001", "CW-2002"],
                           "tube": ["MeOH-1004", "MeOH-1005"]}},
}


def _blocks(doc) -> None:
    """同一种东西在不同人手里叫不同的名字。"""
    def bowtie(block):
        for a, b in (((-4, -2.5), (-4, 2.5)), ((-4, 2.5), (4, -2.5)),
                     ((4, -2.5), (4, 2.5)), ((4, 2.5), (-4, -2.5))):
            block.add_line(a, b)

    for name in ("阀门1", "A$C12F5E07"):               # 闸阀
        bowtie(doc.blocks.new(name))
    ball = doc.blocks.new("QF-2")                      # 球阀
    bowtie(ball)
    ball.add_circle((0, 0), 1.6)
    glob = doc.blocks.new("CV_控制阀")                  # 调节阀
    bowtie(glob)
    glob.add_line((0, 0), (0, 7))
    glob.add_circle((0, 9), 2)
    check = doc.blocks.new("止回")
    check.add_lwpolyline([(-4, -2.5), (4, -2.5), (4, 2.5), (-4, 2.5)], close=True)
    check.add_line((-4, 2.5), (4, -2.5))
    for name in ("PUMP01", "泵"):                       # 离心泵
        pump = doc.blocks.new(name)
        pump.add_circle((0, 0), 8)
        pump.add_line((0, 8), (8, 0))
        pump.add_line((0, -8), (8, 0))
    tank = doc.blocks.new("罐-常压1")                    # 基点在左下角
    tank.add_lwpolyline([(0, 0), (34, 0), (34, 50), (0, 50)], close=True)
    tank.add_line((0, 44), (34, 44))
    hx = doc.blocks.new("换热器E")
    hx.add_lwpolyline([(-22, -6), (22, -6), (22, 6), (-22, 6)], close=True)
    for y in (-3, 0, 3):
        hx.add_line((-22, y), (22, y))
    arrow = doc.blocks.new("箭头")
    arrow.add_lwpolyline([(0, -3), (8, -3), (12, 0), (8, 3), (0, 3)], close=True)
    # 图上一个符号都没用到的图块，真实文件里到处都是
    doc.blocks.new("旧版图框A1").add_line((0, 0), (10, 10))


def write(folder: str | Path) -> tuple[Path, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    doc.styles.add("仿宋", font="simfang.ttf")
    for name, color in LAYERS.items():
        if name not in doc.layers:
            doc.layers.add(name, color=color)
    _blocks(doc)
    msp = doc.modelspace()

    def at(x, y):
        return OX + x, OY + y

    def line(a, b, layer="管线"):
        msp.add_line(at(*a), at(*b), dxfattribs={"layer": layer})

    def poly(points, layer="PIPE-1"):
        msp.add_lwpolyline([at(*p) for p in points], dxfattribs={"layer": layer})

    def block(name, x, y, rotation=0, layer="阀"):
        msp.add_blockref(name, at(x, y), dxfattribs={"layer": layer,
                                                     "rotation": rotation})

    def text(value, x, y, height=3.0, layer="TEXT", rotation=0):
        msp.add_text(value, height=height, dxfattribs={
            "layer": layer, "style": "仿宋", "rotation": rotation}).set_placement(at(x, y))

    def mtext(value, x, y):
        msp.add_mtext(value, dxfattribs={"layer": "TEXT", "char_height": 3.0,
                                         "insert": at(x, y)})

    def scatter(x, y, kind):
        """炸开的符号：同样的线，只是不再是图块，还落在“阀”层。"""
        if kind == "ball":
            segs = (((-4, -2.5), (-4, 2.5)), ((-4, 2.5), (4, -2.5)),
                    ((4, -2.5), (4, 2.5)), ((4, 2.5), (-4, -2.5)))
        else:
            segs = (((-4, -2.5), (4, -2.5)), ((4, -2.5), (4, 2.5)),
                    ((4, 2.5), (-4, 2.5)), ((-4, 2.5), (-4, -2.5)),
                    ((-4, 2.5), (4, -2.5)))
        for a, b in segs:
            line((x + a[0], y + a[1]), (x + b[0], y + b[1]), "阀")

    # ---- 图框：线和文字都不是工艺内容
    for a, b in (((0, 0), (594, 0)), ((594, 0), (594, 420)), ((594, 420), (0, 420)),
                 ((0, 420), (0, 0)), ((10, 10), (584, 10)), ((584, 10), (584, 410)),
                 ((584, 410), (10, 410)), ((10, 410), (10, 10)),
                 ((424, 10), (424, 50)), ((424, 50), (584, 50))):
        line(a, b, "图框")
    text("甲醇储运单元 工艺管道及仪表流程图", 430, 35, 5, "图框")
    text("图号 U100-PID-01  版次 B  合成样本", 430, 22, 3.5, "图框")
    text("注：1. 本图为合成样本，不代表任何真实装置。", 30, 30, 3, "TEXT")

    # ---- 储罐：基点在左下角
    block("罐-常压1", 40, 200, layer="设备")
    text("T-101", 48, 256)

    # 出料：罐 → V-101 → 分支
    line((74.6, 230), (110.4, 230))                    # 差 0.6 才碰到罐
    block("阀门1", 115, 230)
    text("V-101", 109, 235)
    line((119, 230), (160, 230))
    # 主分支竖管，T 接：上面的横管正好落在它中段
    poly([(160, 300), (160, 160)], "管线")

    # A 泵支路
    line((160, 300), (190.7, 300))
    block("QF-2", 195, 300)
    mtext("{\\fSimSun|b0|i0|c134;V-102}", 189, 308)    # 位号是带格式的 MTEXT
    line((199.5, 300), (232, 300))
    block("PUMP01", 240, 300, layer="设备")
    text("P-101A", 232, 312, 3.5)
    line((248.4, 300), (285.6, 300))
    block("止回", 290, 300)
    text("CV-101", 283, 305)
    line((294, 300), (340, 300))
    # 上面一段在 340 断开又接上，两条线之间有 0.5 的缝
    line((340.5, 300), (370, 300), "图层3")
    block("QF-2", 375, 300)
    text("V-103", 369, 305)
    poly([(379, 300), (430, 300), (430, 230)])

    # A 泵排净
    poly([(240, 292), (240, 262.8)], "管线")
    block("QF-2", 240, 258, rotation=90)
    text("V-DA", 244, 256)
    line((240, 253.4), (240, 232), "PIPE-1")
    block("箭头", 240, 232, rotation=270, layer="0")
    text("去排净", 244, 214)

    # 最小回流：从 V-103 上游的 T 接回罐，跨过吸入管不相连
    line((340, 300), (340, 270))
    block("QF-2", 340, 265, rotation=90)
    text("V-REC", 344, 263)
    poly([(340, 260), (340, 250), (74, 250)])

    # B 泵支路
    line((160, 160), (190, 160))
    block("QF-2", 195, 160)                            # 这台位号漏标了
    line((199, 160), (232, 160))
    block("泵", 240, 160, layer="设备")
    text("P-101B", 232, 172, 3.5)
    line((248, 160), (286, 160))
    scatter(290, 160, "check")                         # 止回阀炸成了散线
    text("CV-102", 283, 165)
    line((294, 160), (370, 160))
    scatter(375, 160, "ball")                          # 球阀炸成了散线
    text("V-105", 369, 165)
    poly([(379, 160), (430, 160), (430, 230)])

    # 总管：线没断，阀门直接压在线上
    line((430, 230), (530, 230), "PIPE-1")
    block("A$C12F5E07", 455, 230)
    text("V-106", 449, 235)
    block("CV_控制阀", 490, 230)
    text("FV-101", 483, 243)

    # 换热器和去 C-201
    block("换热器E", 556, 230 - 40, layer="设备")
    text("E-101", 548, 170)
    poly([(530, 230), (530, 190), (534, 190)], "PIPE-1")
    poly([(578, 190), (586, 190), (586, 120), (560, 120)], "管线")
    block("阀门1", 555, 120)
    text("V-108", 549, 125)
    line((551, 120), (500, 120))
    block("箭头", 500, 120, rotation=180, layer="0")
    text("去 C-201", 474, 112)

    # 冷却水
    line((556, 184), (556, 150))
    block("QF-2", 540, 145)
    text("V-109", 534, 150)
    poly([(556, 150), (556, 145), (544, 145)])
    line((536, 145), (500, 145))
    block("箭头", 488, 145, rotation=0, layer="0")
    text("CW 来", 474, 137)
    line((556, 196), (556, 280))
    block("QF-2", 556, 285, rotation=90)
    text("V-110", 560, 283)
    line((556, 290), (556, 320))
    block("箭头", 556, 320, rotation=90, layer="0")
    text("CW 回", 560, 340)

    # 氮封和放空
    poly([(50, 250), (50, 330), (84, 330)])
    block("QF-2", 90, 330)
    text("V-N2", 84, 336)
    line((94, 330), (120, 330))
    block("箭头", 132, 330, rotation=180, layer="0")
    text("N2", 124, 322)
    poly([(66, 250), (66, 360), (84, 360)])
    block("QF-2", 90, 360)
    text("V-111", 84, 366)
    line((94, 360), (118, 360))                        # 到这里就停了，图上没画去哪

    # 管线号：只标了一部分，另外的靠沿线传
    text("MeOH-1001-DN80", 125, 233)
    text("MeOH-1002-DN50", 205, 303)
    text("MeOH-1003-DN50", 205, 163)
    text("MeOH-1004-DN50", 436, 233, layer="新建图层")
    text("MeOH-1006-DN40", 200, 253)
    text("MeOH-1005-DN50", 520, 123)
    text("CW-2001-DN40", 505, 148)
    text("CW-2002-DN40", 560, 300, rotation=90)
    text("N2-3001-DN25", 53, 300, rotation=90)
    text("VENT-3002-DN50", 69, 300, rotation=90)
    text("DRN-6001-DN20", 244, 245)

    # 一条注释引线，落在了管线层上；图上没有比这更常见的了
    line((300, 330), (340, 300.2), "PIPE-1")
    text("见设备表", 285, 333)

    # 一处没画完的：断口比公差大得多
    line((600 - 40, 60), (600 - 30, 60), "管线")

    dxf = folder / "U100-PID-01.dxf"
    doc.saveas(dxf)

    book = Workbook()
    sheet = book.active
    sheet.title = "阀门表"
    sheet.append(["位号", "阀门类型", "公称直径", "介质", "备注"])
    rows = [
        ("V-101", "闸阀", "DN80", "甲醇", ""),
        ("V-102", "球阀", "DN50", "甲醇", ""),
        ("V-103", "闸阀", "DN50", "甲醇", "图上画的是球阀，以现场为准"),
        ("V-104", "球阀", "DN50", "甲醇", ""),
        ("V-105", "球阀", "DN50", "甲醇", ""),
        ("V-106", "闸阀", "DN50", "甲醇", ""),
        ("V-108", "闸阀", "DN50", "甲醇", ""),
        ("V-109", "球阀", "DN40", "冷却水", ""),
        ("V-110", "球阀", "DN40", "冷却水", ""),
        ("V-111", "球阀", "DN50", "放空气", ""),
        ("V-DA", "球阀", "DN20", "甲醇", ""),
        ("V-N2", "球阀", "DN25", "氮气", ""),
        ("V-112", "球阀", "DN25", "氮气", "2024 年技改新增，图未更新"),
        ("CV-101", "止回阀", "DN50", "甲醇", ""),
        ("CV-102", "止回阀", "DN50", "甲醇", ""),
        ("FV-101", "调节阀", "DN50", "甲醇", ""),
    ]                                                   # V-REC 漏在表外
    for row in rows:
        sheet.append(row)
    xlsx = folder / "U100-阀门表.xlsx"
    book.save(xlsx)
    return dxf, xlsx


if __name__ == "__main__":
    for path in write(sys.argv[1] if len(sys.argv) > 1 else "out/cad-sample"):
        print(path)
