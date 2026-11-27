"""可替换的规则集：哪些阀可作隔离点、什么算能量源、有哪些隔离措施。

规则不硬编码（项目说明 §7.5）。适用标准确定后替换 rules/*.json 即可。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class RuleSet:
    raw: dict

    @property
    def id(self) -> str:
        return self.raw["rule_set_id"]

    @property
    def label(self) -> str:
        return self.raw["label"]

    @property
    def isolatable(self) -> set[str]:
        return set(self.raw["isolatable_classes"])

    @property
    def neutral(self) -> set[str]:
        return set(self.raw.get("neutral_classes", []))

    @property
    def actuators(self) -> set[str]:
        return set(self.raw.get("actuator_classes", []))

    @property
    def caution_classes(self) -> dict[str, str]:
        """可作隔离点、但阀型适用性存疑的阀 -> 存疑的理由。

        蝶阀、旋塞阀这类关严度与上锁可靠性不及球阀/闸阀，多数企业不接受其
        作主隔离。不能直接从可隔离表里删掉（那会让算法报"没阀"），
        但选中时必须告警。
        """
        return self.raw.get("caution_classes", {})

    @property
    def control_valve_policy(self) -> str:
        """exclude（不作候选）/ warn（可选但告警）/ allow（不限制）。"""
        return self.raw.get("control_valve_policy", "warn")

    def known_classes(self) -> set[str]:
        """规则集显式表过态的所有对象类。不在其中的一律报 unclassified。"""
        return (self.isolatable | self.neutral | self.actuators
                | set(self.raw.get("not_isolatable_classes", []))
                | set(self.energy_sources))

    @property
    def energy_sources(self) -> dict[str, dict]:
        return self.raw["energy_source_classes"]

    def needs_baseline(self, work_type: str | None) -> bool:
        """这类作业是否要逐条边界用选择工具定基线（附录 6）。"""
        return bool(self.work_types.get(work_type or "", {}).get("baseline"))

    @property
    def hazardous_categories(self) -> set[str]:
        """第 120 段说的危险物质，对应表 C 的类别。"""
        return set(self.raw.get("hazardous_categories", []))

    @property
    def methods(self) -> list[dict]:
        return self.raw["methods"]

    @property
    def categories(self) -> dict[str, dict]:
        """隔离等级（HSG 253 Figure 4）。没有分级的规则集返回空字典。"""
        return self.raw.get("isolation_categories", {})

    def category_of(self, method_id: str) -> dict | None:
        cat = (self.method(method_id) or {}).get("category")
        if not cat:
            return None
        meta = self.categories.get(cat)
        return {**meta, "id": cat} if meta else None

    @property
    def verification_needed(self) -> list[str]:
        """规则集自报的待校对项。草案就该喊出来是草案。"""
        return self.raw.get("verification_needed", [])

    def method(self, method_id: str) -> dict | None:
        return next((m for m in self.methods if m["id"] == method_id), None)

    @property
    def process_edges(self) -> set[str]:
        return set(self.raw.get("process_edge_classes", []))

    @property
    def non_process_edges(self) -> set[str]:
        return set(self.raw.get("non_process_edge_classes", []))

    @property
    def energy_release_steps(self) -> dict[str, dict]:
        """隔离之后必须做的能量释放与确认动作。

        隔离到位 = 切断 + 证实无能量。切断是图上的事，证实是现场动作：
        泄压排净、置换吹扫、气体分析、降温、验电、试启动。少了这一半，
        工艺边可以全绿而设备里还有压、还有料。
        """
        return self.raw.get("energy_release_steps", {})

    def release_steps_for(self, work_type: str | None,
                          domains: set[str]) -> list[dict]:
        """本方案适用哪些确认步骤。

        按作业类型（动火/受限空间要置换和气体分析）和方案里实际有的隔离类型
        （有电气点才要验电和试启动）筛选。
        """
        out = []
        for step_id, spec in self.energy_release_steps.items():
            when = spec.get("applies_when") or {}
            types = when.get("work_types")
            if types and work_type not in types:
                continue
            domain = when.get("domain")
            if domain and domain not in domains:
                continue
            out.append({**spec, "id": step_id})
        return out

    @property
    def work_types(self) -> dict[str, dict]:
        """作业类型 -> 该类作业要求的最低隔离等级。

        HSG 253 的用法是**先按作业风险定最低等级，再在该等级里选方法**。
        没有这一层，工具就只能报"你选的方法落到哪一级"，进罐作业锁一个单阀
        也照样通过——那是把标准用反了。
        """
        return self.raw.get("work_types", {})

    def required_category(self, work_type: str | None) -> dict | None:
        """该作业类型要求的最低等级。规则集没有分级体系时返回 None。"""
        spec = self.work_types.get(work_type or "")
        if not spec or not spec.get("min_category"):
            return None
        meta = self.categories.get(spec["min_category"])
        return {**meta, "id": spec["min_category"]} if meta else None

    @property
    def qra_matrix(self) -> dict | None:
        """基线隔离评估（Baseline Isolation Assessment）的查表数据。

        比 work_types 精确得多：不是按"这次作业算什么类型"一刀切,而是逐条能量源
        边界按介质危险性类别 × 释放因子（管径/压力）× 位置因子（人数/拥挤度）
        查表得出基线等级。没有这个矩阵的规则集返回 None,退回 work_types 的粗略后备。
        """
        return self.raw.get("qra_matrix")

    def qra_lookup(self, substance_category: str, line_size_bucket: str,
                   pressure_bucket: str, location_factor: str) -> dict | None:
        """逐边界查基线隔离等级。四个输入按公司 QRA 表格的原始分档取值。

        返回 None 表示规则集没有 qra_matrix,或传入的分档值不在表里——
        后者按"查不到"处理，不做任何猜测性的四舍五入或最近邻。
        """
        m = self.qra_matrix
        if not m:
            return None
        try:
            release = m["release_factor_table"]["table"][line_size_bucket][pressure_bucket]
            outcome = m["outcome_factor_table"]["table"][location_factor][release]
            code = m["baseline_matrix"]["table"][str(substance_category)][outcome]
        except KeyError:
            return None
        meaning = m["result_meaning"].get(code, {})
        cat_id = meaning.get("category")
        cat_meta = self.categories.get(cat_id) if cat_id else None
        return {
            "release_factor": release, "outcome_factor": outcome, "code": code,
            "category": {**cat_meta, "id": cat_id} if cat_meta else None,
            "label": meaning.get("label", code),
            "detail": meaning.get("detail", ""),
            "requires_method_ids": meaning.get("requires_method_ids"),
            "note": meaning.get("note", ""),
        }

    def required_nodes(self, method_id: str) -> int:
        """该措施需要在图上绑定几个独立阀体。

        DBB 的定义是两台阻断阀加中间排放。只绑一个图元就按 II 级"已证实隔离"
        记账，等于把一张球阀说成了 DBB——措施声明和图上实际切断的东西是两张皮。
        """
        return int((self.method(method_id) or {}).get("required_nodes", 1))

    def weakest_node_category(self) -> dict | None:
        """阀门类措施里等级最低的那一档。绑定不足的点降到这一级。"""
        cands = [m for m in self.methods
                 if m.get("placement") == "node" and m.get("domain") == "process"]
        cats = [self.category_of(m["id"]) for m in cands]
        cats = [c for c in cats if c]
        return max(cats, key=lambda c: c["rank"]) if cats else None

    def code_of(self, method_id: str) -> str:
        """措施代号。隔离点编号按代号分段（DBS-01 / EL-02），便于与作业票关联。"""
        return (self.method(method_id) or {}).get("code") or "IP"

    def permits_of(self, method_id: str) -> list[str]:
        """该措施需要单独办理的作业票。盲板抽堵的「堵」与「抽」各一张。"""
        permit = (self.method(method_id) or {}).get("permit")
        if not permit:
            return []
        return list(permit) if isinstance(permit, list) else [permit]

    @property
    def common_execution_fields(self) -> list[dict]:
        """追加到每一种措施上的共用字段（实施人 / 验证人等）。"""
        return self.raw.get("common_execution_fields", [])

    def fields_for(self, method_id: str) -> list[dict]:
        """该措施的完整字段清单 = 自有字段 + 共用字段。

        共用字段保证隔离清单里「实施人 / 验证人」始终成列，
        不会因为各措施把作业人叫成不同名字而凑不齐。
        """
        spec = self.method(method_id)
        if spec is None:
            return []
        own = {f["key"] for f in spec["fields"]}
        return spec["fields"] + [f for f in self.common_execution_fields
                                 if f["key"] not in own]

    def not_isolatable_reason(self, dexpi_class: str) -> str | None:
        return self.raw.get("not_isolatable_reason", {}).get(dexpi_class)

    @property
    def field_stages(self) -> dict[str, dict]:
        return self.raw.get("field_stages", {})

    def stage_blocks(self, stage: str) -> bool:
        """该阶段的必填项缺失是否阻断。未声明分阶段的规则集一律阻断。"""
        if not self.field_stages:
            return True
        return bool(self.field_stages.get(stage, {}).get("blocking", True))

    def validate_detail(self, method_id: str, detail: dict) -> list[dict]:
        """按该措施的必填项校验 method_detail，返回缺失项。

        这是 §2.6 判别式联合的执行点：method 决定必填什么。
        但缺项不都同等严重——工具的使用者是工艺工程师，作业票号、锁具编号、
        监护人这些属于执行阶段，由属地或作业单位在作业时填，
        编方案时留空不应阻断方案。见规则集的 field_stages。
        """
        spec = self.method(method_id)
        if spec is None:
            return [{"label": f"未知的隔离措施 {method_id!r}", "stage": "design",
                     "blocking": True, "key": None}]
        problems = []
        for f in self.fields_for(method_id):
            if not f.get("required"):
                continue
            value = detail.get(f["key"])
            if value is None or (isinstance(value, str) and not value.strip()):
                stage = f.get("stage", "design")
                problems.append({"key": f["key"], "label": f["label"], "stage": stage,
                                 "blocking": self.stage_blocks(stage)})
        return problems


DEFAULT_RULES = Path(__file__).resolve().parent / "rules/hsg253.json"
RULE_DIRS = (DEFAULT_RULES.parent,)


def rule_file(filename: str) -> Path:
    for directory in RULE_DIRS:
        if (directory / filename).is_file():
            return directory / filename
    raise ValueError(f"没有规则集 {filename}")


def available_rule_sets(directory: str | Path | None = None) -> list[dict]:
    """列出可选规则集。规则引擎必须可切换（项目说明 §7.5）。"""
    out = []
    for folder in ([Path(directory)] if directory else RULE_DIRS):
        for f in sorted(folder.glob("*.json")):
            data = json.loads(f.read_text(encoding="utf-8"))
            out.append({"file": f.name, "id": data.get("rule_set_id", f.stem),
                        "label": data.get("label", f.stem),
                        "draft": bool(data.get("verification_needed"))})
    return out


def load_rules(path: str | Path | None = None) -> RuleSet:
    return RuleSet(json.loads(Path(path or DEFAULT_RULES).read_text(encoding="utf-8")))
