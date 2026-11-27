from .model import Drawing


def pump_loop() -> Drawing:
    d = Drawing(drawing_no="PID-P101")
    d.title_block.project = "OpenPnID 教学例图"
    d.title_block.plant = "泵输送单元"
    d.title_block.title = "罐—泵—跨页 最小智能图"
    d.title_block.designer = "OpenPnID"
    d.place("Tank", 70, 148, tag="T-101")
    d.place("BallValve", 140, 148, tag="V-101")
    d.place("ReciprocatingPump", 220, 148, tag="P-101")
    d.place("BallValve", 300, 148, tag="V-102")
    d.place("FlowOutPipeOffPageConnector", 360, 148, tag="to-OSBL")
    d.connect("Tank-1", "out", "BallValve-1", "in",
              line_number="1001", fluid_code="P", dn="80")
    d.connect("BallValve-1", "out", "ReciprocatingPump-1", "suction",
              line_number="1001", fluid_code="P", dn="80")
    d.connect("ReciprocatingPump-1", "discharge", "BallValve-2", "in",
              line_number="1002", fluid_code="P", dn="50")
    d.connect("BallValve-2", "out", "FlowOutPipeOffPageConnector-1", "in",
              line_number="1002", fluid_code="P", dn="50")
    return d


def methanol_transfer() -> Drawing:
    """Methanol rundown: tank, 1+1 spare pumps, min-flow recycle, S&T exchanger.

    See examples/PROCESS.md. Built for isolation research, not as a copy of
    any published drawing.
    """
    d = Drawing(drawing_no="PID-MeOH-101", width=594, height=420)
    d.title_block.project = "隔离研究用例 / Isolation research case"
    d.title_block.plant = "甲醇中间罐及输送单元 / Methanol day tank and transfer, T-101 / P-101A,B"
    d.title_block.title = "甲醇输送 管道及仪表流程图 / Methanol transfer P&ID"
    d.title_block.scale = "NTS"
    d.title_block.designer = "OpenPnID"
    d.title_block.checker = "—"
    d.title_block.revisions = [
        {"rev": "0", "date": "2026-09-18", "note": "首次发布（研究用）/ First issue, for research",
         "by": "OpenPnID"},
        {"rev": "A", "date": "2026-09-20", "note": "符号库改为 DEXPI C01 几何 / Symbols redrawn to DEXPI C01",
         "by": "OpenPnID"},
    ]

    def put(cls, x, y, tag, rotation=0.0):
        return d.place(cls, x, y, tag=tag, item_id=tag, rotation=rotation)

    def pipe(a, ap, b, bp, line, fluid, dn):
        d.connect(a.id, ap, b.id, bp, line_number=line, fluid_code=fluid, dn=dn)

    t101 = put("StorageTank", 55, 230, "T-101")
    v101 = put("BallValve", 110, 222, "V-101")
    te101 = put("PipeTee", 145, 222, "TEE-101")    # in line with V-102 / V-104's inlets
    cap = put("BlindFlange", 175, 222, "BF-101")

    v102 = put("BallValve", 150, 300, "V-102")
    p101a = put("CentrifugalPump", 210, 300, "P-101A")
    cv101 = put("SwingCheckValve", 265, 300, "CV-101")
    te103 = put("PipeTee", 305, 300, "TEE-103")
    cap3 = put("BlindFlange", 305, 325, "BF-103")      # turns to its vertical stub when piped
    v103 = put("BallValve", 350, 300, "V-103")
    vrec = put("BallValve", 305, 260, "V-REC", rotation=270)       # in the drop, out at y 255

    v104 = put("BallValve", 150, 145, "V-104")
    p101b = put("CentrifugalPump", 210, 145, "P-101B")
    cv102 = put("SwingCheckValve", 265, 145, "CV-102")
    v105 = put("BallValve", 320, 145, "V-105")

    te102 = put("PipeTee", 390, 222, "TEE-102")
    cap2 = put("BlindFlange", 365, 222, "BF-102")
    v106 = put("BallValve", 435, 222, "V-106")
    fv101 = put("GlobeValve", 475, 222, "FV-101")
    d.actuate(fv101.id, tag="FV-101-YC")
    e101 = put("TubularHeatExchanger", 530, 222, "E-101")
    v108 = put("BallValve", 558, 222, "V-108")
    osbl = put("FlowOutPipeOffPageConnector", 568, 222, "to-C-201")   # arrow ends at 578, inside the frame

    v109 = put("BallValve", 530, 155, "V-109")
    v110 = put("BallValve", 530, 290, "V-110")
    cw_in = put("FlowInPipeOffPageConnector", 500, 155, "from-CW")
    cw_out = put("FlowOutPipeOffPageConnector", 500, 290, "to-CW")

    n2 = put("FlowInPipeOffPageConnector", 32, 340, "from-N2")        # arrow from 22, inside the frame
    vn2 = put("BallValve", 42, 340, "V-N2")
    v111 = put("BallValve", 78, 340, "V-111")
    vent = put("FlowOutPipeOffPageConnector", 105, 340, "to-vent")

    vda = put("BallValve", 210, 265, "V-DA")
    drna = put("FlowOutPipeOffPageConnector", 210, 240, "to-drain-A")
    vdb = put("BallValve", 210, 110, "V-DB")
    drnb = put("FlowOutPipeOffPageConnector", 210, 85, "to-drain-B")
    vdt = put("BallValve", 55, 175, "V-DT")
    bf_t = put("BlindFlange", 55, 150, "BF-T101")

    meoh, cw, n2f, ventf, drn = "MeOH", "CW", "N2", "VENT", "DRN"
    pipe(t101, "out", v101, "in", "1001", meoh, "80")
    pipe(v101, "out", te101, "a", "1001", meoh, "80")
    pipe(te101, "b", cap, "in", "1001", meoh, "80")
    pipe(te101, "c", v102, "in", "1002", meoh, "50")
    pipe(v102, "out", p101a, "suction", "1002", meoh, "50")
    pipe(p101a, "discharge", cv101, "in", "1002", meoh, "50")
    pipe(cv101, "out", te103, "a", "1002", meoh, "50")
    pipe(te103, "c", cap3, "in", "1002", meoh, "50")
    pipe(te103, "b", v103, "in", "1002", meoh, "50")
    pipe(v103, "out", te102, "c", "1004", meoh, "50")
    pipe(te103, "d", vrec, "in", "1006", meoh, "40")
    pipe(vrec, "out", t101, "in", "1006", meoh, "40")

    pipe(te101, "d", v104, "in", "1003", meoh, "50")
    pipe(v104, "out", p101b, "suction", "1003", meoh, "50")
    pipe(p101b, "discharge", cv102, "in", "1003", meoh, "50")
    pipe(cv102, "out", v105, "in", "1003", meoh, "50")
    pipe(v105, "out", te102, "d", "1003", meoh, "50")
    pipe(cap2, "in", te102, "a", "1004", meoh, "50")
    pipe(te102, "b", v106, "in", "1004", meoh, "50")
    pipe(v106, "out", fv101, "in", "1004", meoh, "50")
    pipe(fv101, "out", e101, "tube_in", "1004", meoh, "50")
    pipe(e101, "tube_out", v108, "in", "1005", meoh, "50")
    pipe(v108, "out", osbl, "in", "1005", meoh, "50")

    pipe(cw_in, "out", v109, "in", "2001", cw, "40")
    pipe(v109, "out", e101, "shell_in", "2001", cw, "40")
    pipe(e101, "shell_out", v110, "in", "2002", cw, "40")
    pipe(v110, "out", cw_out, "in", "2002", cw, "40")

    pipe(n2, "out", vn2, "in", "3001", n2f, "25")
    pipe(vn2, "out", t101, "n2", "3001", n2f, "25")
    pipe(t101, "vent", v111, "in", "3002", ventf, "50")
    pipe(v111, "out", vent, "in", "3002", ventf, "50")

    pipe(p101a, "drain", vda, "in", "4001", drn, "20")
    pipe(vda, "out", drna, "in", "4001", drn, "20")
    pipe(p101b, "drain", vdb, "in", "4001", drn, "20")
    pipe(vdb, "out", drnb, "in", "4001", drn, "20")
    pipe(t101, "drain", vdt, "in", "4002", drn, "25")
    pipe(vdt, "out", bf_t, "in", "4002", drn, "25")

    def sheet(item, **rows):
        item.attrs.update(rows)

    sheet(t101,
          Ident="T-101", Service="甲醇中间罐", Fluid="MeOH",
          DesignP="常压", DesignT="未知（未给）", Volume="未知（未给）",
          IsolationRole="能量源（静压头）")
    sheet(p101a,
          Ident="P-101A", Service="甲醇输送（运行）", Type="离心泵",
          Fluid="MeOH", DesignP="未知（未给）", Spare="P-101B",
          IsolationRole="检修对象")
    sheet(p101b,
          Ident="P-101B", Service="甲醇输送（备用）", Type="离心泵",
          Fluid="MeOH", DesignP="未知（未给）", Spare="P-101A",
          IsolationRole="倒灌能量源")
    sheet(e101,
          Ident="E-101", Service="甲醇预冷", Type="管壳换热器",
          TubeSide="MeOH", ShellSide="循环冷却水",
          DesignP="未知（未给）", IsolationRole="管/壳分腔")
    sheet(fv101,
          Ident="FV-101", Service="进料流量调节", Type="调节阀",
          FailPosition="FC（故障关）", Loop="FC-101",
          IsolationRole="控制阀，不可作主隔离")
    sheet(cv101, Ident="CV-101", Type="止回阀", IsolationRole="不可作隔离手段")
    sheet(cv102, Ident="CV-102", Type="止回阀", IsolationRole="不可作隔离手段")
    sheet(vrec, Ident="V-REC", Service="最小回流", IsolationRole="漏支路切断阀")
    sheet(v102, Ident="V-102", Service="P-101A 吸入切断", IsolationRole="可隔离")
    sheet(v103, Ident="V-103", Service="P-101A 排出切断", IsolationRole="可隔离")
    sheet(v104, Ident="V-104", Service="P-101B 吸入切断", IsolationRole="可隔离")
    sheet(v106, Ident="V-106", Service="排出总管切断", IsolationRole="可隔离")
    sheet(v102, Size="DN50")
    sheet(v103, Size="DN50")
    sheet(v104, Size="DN50")
    sheet(v101, Size="DN80", Service="罐出口切断")
    sheet(osbl, Service="去精馏塔 C-201", Fluid="MeOH", IsolationRole="出界区倒灌")
    sheet(cw_in, Service="循环冷却水来", Fluid="CW")
    sheet(n2, Service="氮气密封来", Fluid="N2")

    # Level and pressure taps have nozzles of their own (DEXPI: a measurement
    # sits at a nozzle, never on the equipment itself).
    d.add_nozzle("T-101", "lg", "east", 10, 10)
    d.add_bubble("LG-101", "L", "G", 88, 268, attached_to="T-101", loop="LG-101",
                 attached_port="lg")
    d.add_bubble("FT-101", "F", "T", 448, 252,
                 attached_to="FV-101", signal_to="FV-101", loop="FC-101")
    return d


def distillation() -> Drawing:
    """苯—甲苯二元连续精馏，化工原理教材精馏章的经典装置。

    工艺描述（转成图的依据）：

      原料（苯—甲苯混合液）自界区来，经流量调节后从塔中部进料板进入板式精馏塔
      T-201。塔顶上升蒸汽进全凝器 E-201，用循环冷却水冷凝后进回流罐 V-201。
      罐内液体由回流泵 P-201A/B（一开一备）抽出，一部分打回塔顶作回流，其余
      作为塔顶产品（苯）送出界区。塔釜液进再沸器 E-202，用低压蒸汽加热部分
      汽化后返回塔釜；釜液（甲苯）由塔釜泵 P-202 送出界区。

      泵入口均设过滤器。再沸器蒸汽冷凝液经疏水阀排出。塔顶、塔釜产品出界区
      处分别设八字盲板和插板，供检修时做正隔离。

      进料流量经孔板 FE-201 测量，塔釜温度由套管 TW-201 取源。

      控制：进料流量 FC-201；回流罐液位 LC-201 控制回流量；塔顶压力 PC-201；
      塔釜液位 LC-202 控制釜液采出；塔釜温度 TC-201 调节再沸器蒸汽量。
      安全：塔顶设弹簧式安全阀 PSV-201，泄放至火炬总管。

    操作参数为教学用代表值，不取自任何一本教材的具体算例。
    """
    d = Drawing(drawing_no="PID-T201-01", width=841, height=594)
    tb = d.title_block
    tb.project = "化工原理教学例题 / Unit-operations teaching case"
    tb.plant = "苯—甲苯连续精馏单元 T-201"
    tb.title = "苯—甲苯精馏 管道及仪表流程图"
    tb.designer = "OpenPnID"
    tb.revisions = [{"rev": "0", "date": "2026-09-20",
                     "note": "按教材工艺描述生成", "by": "OpenPnID"}]

    def put(cls, x, y, tag, rotation=0.0):
        return d.place(cls, x, y, tag=tag, item_id=tag, rotation=rotation)

    def pipe(a, ap, b, bp, line, fluid, dn):
        d.connect(a.id, ap, b.id, bp, line_number=line, fluid_code=fluid, dn=dn)

    # --- 塔与主要设备 ---
    t201 = put("ProcessColumn", 250, 300, "T-201")
    e201 = put("TubularHeatExchanger", 440, 500, "E-201")     # 全凝器
    v201 = put("PressureVessel", 600, 500, "V-201")           # 回流罐
    p201a = put("CentrifugalPump", 600, 400, "P-201A")
    p201b = put("CentrifugalPump", 600, 350, "P-201B")
    e202 = put("TubularHeatExchanger", 420, 170, "E-202")     # 再沸器
    p202 = put("CentrifugalPump", 620, 120, "P-202")

    # --- 进料 ---
    fin = put("FlowInPipeOffPageConnector", 60, 300, "from-FEED")
    v1 = put("GateValve", 100, 300, "V-201A")
    fe201 = put("FlowMeasuringElement", 125, 300, "FE-201")
    fv201 = put("GlobeValve", 160, 300, "FV-201")
    d.actuate(fv201.id, tag="FV-201-YC")
    v2 = put("GateValve", 200, 300, "V-201B")
    pipe(fin, "out", v1, "in", "BZ-2001", "BZ", "80")
    pipe(v1, "out", fe201, "in", "BZ-2001", "BZ", "80")
    pipe(fe201, "out", fv201, "in", "BZ-2001", "BZ", "80")
    pipe(fv201, "out", v2, "in", "BZ-2001", "BZ", "80")
    pipe(v2, "out", t201, "feed", "BZ-2001", "BZ", "80")

    # --- 塔顶 → 全凝器 → 回流罐 ---
    pipe(t201, "overhead", e201, "tube_in", "BZ-2002", "BZ", "150")
    d.pipes[-1].insulation = "50mm 岩棉"          # 塔顶气相保温
    pipe(e201, "tube_out", v201, "in", "BZ-2003", "BZ", "150")
    cwin = put("FlowInPipeOffPageConnector", 330, 560, "from-CW")
    cwout = put("FlowOutPipeOffPageConnector", 540, 560, "to-CW")
    vcw = put("BallValve", 380, 560, "V-205")
    pipe(cwin, "out", vcw, "in", "CW-3001", "CW", "100")
    pipe(vcw, "out", e201, "shell_in", "CW-3001", "CW", "100")
    pipe(e201, "shell_out", cwout, "in", "CW-3002", "CW", "100")

    # --- 回流罐 → 回流泵（一开一备）---
    v3a = put("BallValve", 600, 455, "V-206A")
    pipe(v201, "out", v3a, "in", "BZ-2004", "BZ", "100")
    st1 = put("Strainer", 600, 430, "ST-201A")
    pipe(v3a, "out", st1, "in", "BZ-2004", "BZ", "100")
    pipe(st1, "out", p201a, "suction", "BZ-2004", "BZ", "100")
    v3b = put("BallValve", 540, 350, "V-206B")
    pipe(v3a, "out", v3b, "in", "BZ-2004", "BZ", "100")
    st2 = put("Strainer", 570, 350, "ST-201B")
    pipe(v3b, "out", st2, "in", "BZ-2004", "BZ", "100")
    pipe(st2, "out", p201b, "suction", "BZ-2004", "BZ", "100")

    cv1 = put("SwingCheckValve", 660, 400, "CV-201A")
    cv2 = put("SwingCheckValve", 660, 350, "CV-201B")
    pipe(p201a, "discharge", cv1, "in", "BZ-2005", "BZ", "80")
    pipe(p201b, "discharge", cv2, "in", "BZ-2005", "BZ", "80")
    tee = put("PipeTee", 700, 400, "TEE-201")
    pipe(cv1, "out", tee, "a", "BZ-2005", "BZ", "80")
    pipe(cv2, "out", tee, "d", "BZ-2005", "BZ", "80")

    # 回流 + 塔顶产品
    lv201 = put("GlobeValve", 700, 440, "LV-201")
    d.actuate(lv201.id, tag="LV-201-YC")
    pipe(tee, "c", lv201, "in", "BZ-2006", "BZ", "80")
    vref = put("BallValve", 150, 440, "V-207")
    pipe(lv201, "out", vref, "in", "BZ-2006", "BZ", "80")
    pipe(vref, "out", t201, "reflux", "BZ-2006", "BZ", "80")

    v4 = put("BallValve", 760, 400, "V-208")
    dout = put("FlowOutPipeOffPageConnector", 800, 400, "to-PROD-BZ")
    sb = put("LineBlind", 780, 400, "SB-201")
    pipe(tee, "b", v4, "in", "BZ-2007", "BZ", "50")
    pipe(v4, "out", sb, "in", "BZ-2007", "BZ", "50")
    pipe(sb, "out", dout, "in", "BZ-2007", "BZ", "50")

    # --- 塔釜 → 再沸器 → 返塔 ---
    tw201 = put("Sensorwell", 250, 228, "TW-201")
    v5 = put("GateValve", 250, 200, "V-209")
    pipe(t201, "bottoms", tw201, "in", "TL-2008", "TL", "150")
    pipe(tw201, "out", v5, "in", "TL-2008", "TL", "150")
    pipe(v5, "out", e202, "tube_in", "TL-2008", "TL", "150")
    d.pipes[-1].insulation = "80mm 岩棉"           # 塔釜液保温
    pipe(e202, "tube_out", t201, "reboiler_return", "TL-2009", "TL", "150")

    stin = put("FlowInPipeOffPageConnector", 300, 90, "from-LS")
    tv201 = put("GlobeValve", 350, 90, "TV-201")
    d.actuate(tv201.id, tag="TV-201-YC")
    pipe(stin, "out", tv201, "in", "LS-4001", "LS", "80")
    pipe(tv201, "out", e202, "shell_in", "LS-4001", "LS", "80")
    trap = put("SteamTrap", 480, 130, "STR-201")
    cond = put("FlowOutPipeOffPageConnector", 480, 70, "to-COND")
    pipe(e202, "shell_out", trap, "in", "LS-4002", "LS", "50")
    d.pipes[-1].slope = "1:100 → STR-201"          # 冷凝液坡向疏水阀
    pipe(trap, "out", cond, "in", "LS-4003", "LS", "50")

    # --- 釜液采出 ---
    v6 = put("BallValve", 560, 120, "V-210")
    pipe(e202, "tube_out", v6, "in", "TL-2010", "TL", "80")
    st3 = put("Strainer", 590, 120, "ST-202")
    pipe(v6, "out", st3, "in", "TL-2010", "TL", "80")
    pipe(st3, "out", p202, "suction", "TL-2010", "TL", "80")
    cv3 = put("SwingCheckValve", 680, 120, "CV-202")
    pipe(p202, "discharge", cv3, "in", "TL-2011", "TL", "80")
    lv202 = put("GlobeValve", 730, 120, "LV-202")
    d.actuate(lv202.id, tag="LV-202-YC")
    pipe(cv3, "out", lv202, "in", "TL-2011", "TL", "80")
    sp = put("PipeFlangeSpade", 770, 120, "SP-201")
    bout = put("FlowOutPipeOffPageConnector", 800, 120, "to-PROD-TL")
    pipe(lv202, "out", sp, "in", "TL-2011", "TL", "80")
    pipe(sp, "out", bout, "in", "TL-2011", "TL", "80")

    # --- 安全阀 → 火炬 ---
    psv = put("SpringLoadedGlobeSafetyValve", 180, 500, "PSV-201")
    flare = put("FlowOutPipeOffPageConnector", 100, 540, "to-FLARE")
    pipe(t201, "overhead", psv, "in", "BZ-2012", "BZ", "100")
    pipe(psv, "out", flare, "in", "BZ-2012", "BZ", "100")

    # --- 仪表回路 ---
    d.add_bubble("FC-201", "F", "C", 160, 345, attached_to="FE-201",
                 signal_to="FV-201", loop="201")
    d.add_nozzle("V-201", "lt", "east", 22.5, 0)
    d.add_nozzle("T-201", "pt", "east", 10, 30)
    d.add_nozzle("T-201", "lt", "east", 10, -25)
    d.add_bubble("LC-201", "L", "C", 700, 500, attached_to="V-201",
                 signal_to="LV-201", loop="201", attached_port="lt")
    d.add_bubble("PC-201", "P", "C", 300, 322, attached_to="T-201", loop="201",
                 attached_port="pt")
    d.add_bubble("LC-202", "L", "C", 300, 278, attached_to="T-201",
                 signal_to="LV-202", loop="202", attached_port="lt")
    d.add_bubble("TC-201", "T", "C", 310, 230, attached_to="TW-201",
                 signal_to="TV-201", loop="201")
    return d


def two_sheet_unit():
    """One unit drawn on two sheets — what a real unit always looks like.

    Sheet 1 is the tank farm, sheet 2 the pump house and cooler. Two lines
    cross between them, so neither sheet is a complete graph on its own: that
    is exactly the situation off-page matching exists for.
    """
    from .package import Package

    def sheet(no, title, plant):
        d = Drawing(drawing_no=no, width=420, height=297)
        d.title_block.project = "跨页示例 / Two-sheet unit"
        d.title_block.title = title
        d.title_block.plant = plant
        d.title_block.designer = "OpenPnID"
        return d

    # --- 第 1 张：罐区 ---
    s1 = sheet("PID-U100-01", "甲醇罐区 管道及仪表流程图", "T-101 罐区")

    def put(d, cls, x, y, tag, **kw):
        return d.place(cls, x, y, tag=tag, item_id=f"{d.drawing_no}:{tag}", **kw)

    def pipe(d, a, ap, b, bp, line, fluid, dn):
        d.connect(a.id, ap, b.id, bp, line_number=line, fluid_code=fluid, dn=dn)

    n2 = put(s1, "FlowInPipeOffPageConnector", 60, 230, "from-N2")
    vn2 = put(s1, "BallValve", 110, 230, "V-101")
    t101 = put(s1, "StorageTank", 180, 180, "T-101")
    v102 = put(s1, "GateValve", 250, 165, "V-102")
    out1 = put(s1, "FlowOutPipeOffPageConnector", 330, 165, "to-P101")
    ret1 = put(s1, "FlowInPipeOffPageConnector", 60, 120, "from-RECYCLE")
    v103 = put(s1, "BallValve", 120, 120, "V-103")
    pipe(s1, n2, "out", vn2, "in", "N2-3001", "N2", "25")
    pipe(s1, vn2, "out", t101, "n2", "N2-3001", "N2", "25")
    pipe(s1, t101, "out", v102, "in", "MeOH-1001", "MeOH", "80")
    pipe(s1, v102, "out", out1, "in", "MeOH-1001", "MeOH", "80")
    pipe(s1, ret1, "out", v103, "in", "MeOH-1004", "MeOH", "50")
    pipe(s1, v103, "out", t101, "in", "MeOH-1004", "MeOH", "50")
    s1.add_nozzle(t101.id, "lg", "east", 10, 10)
    s1.add_bubble("LG-101", "L", "G", 245, 215, attached_to=t101.id, loop="101",
                  attached_port="lg")

    # --- 第 2 张：泵房与冷却 ---
    s2 = sheet("PID-U100-02", "甲醇输送与冷却 管道及仪表流程图", "P-101 泵房")
    in2 = put(s2, "FlowInPipeOffPageConnector", 55, 200, "from-P101")
    v201 = put(s2, "GateValve", 105, 200, "V-201")
    st201 = put(s2, "Strainer", 150, 200, "ST-201")
    p101 = put(s2, "CentrifugalPump", 205, 200, "P-101")
    cv201 = put(s2, "SwingCheckValve", 260, 200, "CV-201")
    e101 = put(s2, "TubularHeatExchanger", 330, 200, "E-101")
    v202 = put(s2, "BallValve", 250, 120, "V-202")
    back2 = put(s2, "FlowOutPipeOffPageConnector", 330, 120, "to-RECYCLE")
    cwin = put(s2, "FlowInPipeOffPageConnector", 250, 265, "from-CW")
    cwout = put(s2, "FlowOutPipeOffPageConnector", 390, 265, "to-CW")
    pipe(s2, in2, "out", v201, "in", "MeOH-1001", "MeOH", "80")
    pipe(s2, v201, "out", st201, "in", "MeOH-1001", "MeOH", "80")
    pipe(s2, st201, "out", p101, "suction", "MeOH-1001", "MeOH", "80")
    pipe(s2, p101, "discharge", cv201, "in", "MeOH-1002", "MeOH", "50")
    pipe(s2, cv201, "out", e101, "tube_in", "MeOH-1002", "MeOH", "50")
    pipe(s2, e101, "tube_out", v202, "in", "MeOH-1004", "MeOH", "50")
    pipe(s2, v202, "out", back2, "in", "MeOH-1004", "MeOH", "50")
    pipe(s2, cwin, "out", e101, "shell_in", "CW-2001", "CW", "40")
    pipe(s2, e101, "shell_out", cwout, "in", "CW-2002", "CW", "40")

    return Package("甲醇储运单元 U-100", [s1, s2])
