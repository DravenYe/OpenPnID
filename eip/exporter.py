"""隔离清单导出 XLSX。

明细列由 method_detail 渲染，而 method_detail 的必填项由 rule_set 决定（§2.6），
所以清单的详细程度跟着标准走，不是写死的。
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from .plan import Plan

# 单列成栏的共用字段——隔离清单要能追到人，不能混在"执行细节"里
SIGNOFF = [("implemented_by", "实施人"), ("implemented_at", "实施时间"),
           ("verified_by", "验证人"), ("verified_at", "验证时间")]
# 盲板的装和拆各有记录，隔离清单上都要写
PERMITS = [("permit_no_install", "堵盲板作业票号"), ("permit_no_remove", "抽盲板作业票号")]
BLANK = "＿＿＿＿"

HEAD = Font(bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="44546A")
WARN_FILL = PatternFill("solid", fgColor="FFF2CC")
BAD_FILL = PatternFill("solid", fgColor="F8CBAD")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _style_header(ws, row=1):
    for cell in ws[row]:
        cell.font = HEAD
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER


def _autosize(ws, maxw=46):
    for col in ws.columns:
        width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(maxw, max(10, width + 2))


def write_xlsx(plan: Plan, path: str | Path) -> Path:
    data = plan.to_dict()
    wb = Workbook()

    # --- 隔离清单 ---
    ws = wb.active
    ws.title = "隔离清单"
    ws.append(["序号", "点号", "位号 / 位置", "对象类型", "类别", "来源",
               "隔离等级", "代号", "隔离措施", "需另办作业票",
               *[label for _, label in PERMITS], "执行细节",
               *[label for _, label in SIGNOFF],
               "作用", "不可缺少（撤掉即失去覆盖）", "可单独切断",
               "现场已核实", "入选理由"])
    _style_header(ws)
    for p in data["isolation_points"]:
        spec = plan.rules.method(p["method"]) or {}
        all_fields = plan.rules.fields_for(p["method"])
        by_key = {f["key"]: f for f in all_fields}
        signoff_keys = {k for k, _ in SIGNOFF} | {k for k, _ in PERMITS}
        # 编制阶段与执行阶段分开列，现场拿到清单时一眼看出哪些格子还要自己填
        design, execution = [], []
        for f in all_fields:
            if f["key"] in signoff_keys:
                continue          # 已单列成栏
            v = p["method_detail"].get(f["key"])
            text = f'{f["label"]}：{v}' if v not in (None, "") else (
                f'{f["label"]}：____' if f.get("required") else None)
            if text is None:
                continue
            (execution if f.get("stage") == "execution" else design).append(text)
        for k, v in p["method_detail"].items():
            if k not in by_key and v not in (None, ""):
                design.append(f"{k}：{v}")
        detail = "；".join(design) or "（未填写）"
        if execution:
            detail += "\n【作业时填写】" + "；".join(execution)
        ws.append([
            p["seq"], p["point_id"], p["ref"]["tag"] or p["ref"]["proteus_id"] or "—",
            p["component_type"],
            {"process": "工艺", "electrical": "电气"}.get(p["domain"], p["domain"]),
            {"computed": "算法", "manual": "人工",
             "computed_overridden": "算法(已改)"}.get(p["origin"], p["origin"]),
            (f'{p["isolation_category"]["roman"]} {p["isolation_category"]["label"]}'
             if p.get("isolation_category") else "—"),
            p.get("measure_code", "—"),
            p["method_label"],
            "＋".join(p.get("permits") or []) or "—",
            *[(p["method_detail"].get(k) or BLANK) if p.get("permits") else "—"
              for k, _ in PERMITS],
            detail or "（未填写）",
            *[p["method_detail"].get(k) or BLANK for k, _ in SIGNOFF],
            {"required": "必需",
             "duplicate": "与 " + "、".join(p.get("duplicate_of", [])) + " 重复，留一即可",
             "redundant": "冗余（已有其他点覆盖）",
             "ineffective": "未切断任何边界",
             "not_applicable": "不参与工艺覆盖"}.get(p["necessity"], p["necessity"]),
            "、".join(p["required_for"]) or "—",
            "、".join(p["covers"]) or "—",
            "是" if p["field_verified"] else "否",
            p["reason"],
        ])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.border = BORDER
            c.alignment = Alignment(vertical="top", wrap_text=True)
        if str(row[6].value).startswith("III"):
            row[6].fill = BAD_FILL
        elif str(row[6].value).startswith("II"):
            row[6].fill = WARN_FILL
        if row[9].value not in (None, "—"):
            row[9].fill = WARN_FILL
        for i in (10, 11):                            # 堵盲 / 抽盲 作业票号
            if row[i].value == BLANK:
                row[i].fill = WARN_FILL
        if row[12].value == "（未填写）":
            row[12].fill = BAD_FILL
        for i in range(13, 17):                       # 实施人 / 时间 / 验证人 / 时间
            if row[i].value == BLANK:
                row[i].fill = WARN_FILL
        if str(row[17].value).startswith(("冗余", "未切断", "与 ")):  # 作用列
            row[17].fill = WARN_FILL
        if row[20].value == "否":                                     # 现场已核实列
            row[20].fill = WARN_FILL
    _autosize(ws)

    # --- 能量源边界（证据层，§2.5）---
    ws2 = wb.create_sheet("能量源边界")
    ws2.append(["边界", "能量源", "类型", "说明", "可用阀门隔离",
                "当前是否已切断", "隔离等级", "不可缺少的点", "可单独切断的点", "问题编号"])
    _style_header(ws2)
    for b in data["boundary_analysis"]:
        ws2.append([
            b["boundary_id"], b["energy_source"]["tag"], b["energy_source"]["source_type"],
            next((s["note"] for s in data["energy_sources_identified"]
                  if s["uuid"] == b["energy_source"]["uuid"]), ""),
            "是" if b["isolatable_by_valves"] else "否",
            "是" if b["covered"] else "否",
            (f'{b["isolation_category"]["roman"]} {b["isolation_category"]["label"]}'
             if b.get("isolation_category") else "—"),
            "、".join(b["handled_by"]) or "—",
            "、".join(b.get("cut_by_any", [])) or "—",
            b["issue_ref"] or "—",
        ])
    for row in ws2.iter_rows(min_row=2):
        for c in row:
            c.border = BORDER
        if row[5].value == "否":
            for c in row:
                c.fill = BAD_FILL
    _autosize(ws2)

    # --- 阻断项与校验 ---
    ws3 = wb.create_sheet("阻断项与校验")
    ws3.append(["类别", "级别", "关联", "说明"])
    _style_header(ws3)
    for i in data["unresolved_issues"]:
        ws3.append(["未解决问题", i["severity"], i.get("boundary_ref", ""), i["detail"]])
    for v in data["validation"]:
        ws3.append(["校验", v["severity"], v.get("point_id", ""), v["detail"]])
    for g in data["known_gaps"]:
        ws3.append(["已知盲区", "info", g["domain"], g["detail"]])
    for row in ws3.iter_rows(min_row=2):
        for c in row:
            c.border = BORDER
            c.alignment = Alignment(vertical="top", wrap_text=True)
        if row[1].value == "blocking":
            row[1].fill = BAD_FILL
        elif row[1].value == "warning":
            row[1].fill = WARN_FILL
    _autosize(ws3, maxw=80)

    # --- 还需办理的作业票 ---
    if data.get("required_permits"):
        wsp = wb.create_sheet("作业票对照")
        wsp.append(["作业票", "隔离点编号", "作业票号", "说明"])
        _style_header(wsp)
        for x in data["required_permits"]:
            for pid in x["point_ids"]:
                wsp.append([x["permit"], pid, x["numbers"].get(pid) or BLANK, x["note"]])
        wsp.append(["提示", "", "", "隔离方案本身不是作业许可，不能替代它。"])
        for row in wsp.iter_rows(min_row=2):
            for c in row:
                c.border = BORDER
                c.alignment = Alignment(vertical="top", wrap_text=True)
            row[0].fill = WARN_FILL
            if row[2].value == BLANK:
                row[2].fill = WARN_FILL
        _autosize(wsp, maxw=70)

    # --- 能量释放确认（切断之外的另一半）---
    steps = (data.get("energy_release") or {}).get("steps") or []
    if steps:
        wsr = wb.create_sheet("能量释放确认")
        wsr.append(["确认项", "阶段", "要求/判据", "填写内容", "依据"])
        _style_header(wsr)
        stage_label = {"design": "编制阶段", "execution": "作业时填写"}
        for step in steps:
            for f in step["fields"]:
                stage = f.get("stage", "design")
                value = step["detail"].get(f["key"]) or f.get("default") or ""
                wsr.append([step["label"], stage_label.get(stage, stage), f["label"],
                            value or BLANK, step["basis"] if f is step["fields"][0] else ""])
        wsr.append(["提示", "", "",
                    "切断只保证外面的能量进不来；管段内的压力、存料、余温与储能"
                    "必须另行释放并确认到位", ""])
        for row in wsr.iter_rows(min_row=2):
            for c in row:
                c.border = BORDER
                c.alignment = Alignment(vertical="top", wrap_text=True)
            if row[3].value == BLANK:
                row[3].fill = BAD_FILL if row[1].value == "编制阶段" else WARN_FILL
        _autosize(wsr, maxw=60)

    # --- 溯源 ---
    ws4 = wb.create_sheet("溯源")
    ws4.append(["项", "值"])
    _style_header(ws4)
    d = data["source_drawings"][0]
    for k, v in [
        ("方案编号", data["plan_id"]), ("标题", data["title"]),
        ("状态", data["status"]), ("生成日期", data["generated_on"]),
        ("规则集", data["rule_set"]),
        ("全方案隔离等级（取最弱边界）",
         f'{data["weakest_category"]["roman"]} {data["weakest_category"]["label"]}'
         if data.get("weakest_category") else "—"),
        ("方案计算完备度", f'{data["plan_confidence"]["level"]}'
                      + (f'（{"；".join(data["plan_confidence"]["reasons"])}）'
                         if data["plan_confidence"]["reasons"] else "")),
        # 规则集成不成熟与本方案算得清不清楚是两件事，分两行写，不合并
        ("规则集成熟度",
         {"draft": "草案，未经真实作业票校对", "verified": "已校对"}.get(
             data["rule_set_status"]["maturity"], data["rule_set_status"]["maturity"])
         + (f'（待校对 {len(data["rule_set_status"]["pending_verification"])} 项）'
            if data["rule_set_status"]["pending_verification"] else "")),
        ("残余能量评估",
         "未评估——本工具无压力/温度/持液量数据，须由工艺工程师逐条评估"
         if not data["residual_energy"]["assessed"] else "已评估"),
        ("图纸号", d["drawing_no"]), ("图纸文件", d["file"]),
        ("图纸版本", d["revision"] or "（未填）"), ("文件 SHA256", d["file_sha256"]),
        ("图纸来源", d["provenance"]),
        ("⚠ 提示", "本清单未经现场核实，不可作为隔离证书使用（§7.1、§7.2）"),
    ]:
        ws4.append([k, v])
    for row in ws4.iter_rows(min_row=2):
        for c in row:
            c.border = BORDER
    ws4.append(["签署", "实施人与验证人不得为同一人；验证人须确认隔离已按本清单实际执行到位"])
    ws4[f"B{ws4.max_row - 1}"].fill = WARN_FILL
    ws4[f"B{ws4.max_row}"].fill = WARN_FILL
    _autosize(ws4, maxw=80)

    path = Path(path)
    wb.save(path)
    return path
