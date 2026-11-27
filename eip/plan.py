"""隔离方案：生成、编辑、重算、校验、序列化。

方案由人编，完整性由算法算（项目说明 §2.6）。任何一次编辑之后都要
recompute()，`coverage_verified_by_tool` 只能由这里写，不接受人工填报。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .isolation import (Boundary, Cut, analyze_boundaries, candidate_plans,
                        recompute_coverage)
from .rules import RuleSet
from .topology import Topology

SCHEMA_VERSION = "0.1"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema/plan.schema.json"


class _Resolver:
    """把方案里存的引用解析回当前图纸的节点。

    存了 `stable_id` 就只认它，找不到就是找不到，绝不退回 `proteus_id`：
    `proteus_id` 只在单个文件内唯一，新版图纸里同一个 ID 可能已经是另一台阀。
    退回去的后果是方案静默地指向错误的阀，比报"引用失效"危险得多。

    没存 `stable_id` 的（老方案、或图纸本身没有 PersistentID）才按 `proteus_id`。

    一个系统可以把同一个标识盖在好几个元素上，这种标识不能唯一确定对象，
    所以不参与解析——任选一个等于替人决定。
    """

    def __init__(self, topo: Topology):
        self.by_pid = {n.proteus_id: u for u, n in topo.nodes.items() if n.proteus_id}
        seen: dict[str, list[str]] = {}
        for uuid, node in topo.nodes.items():
            if node.stable_id:
                seen.setdefault(node.stable_id, []).append(uuid)
        self.by_stable = {sid: us[0] for sid, us in seen.items() if len(us) == 1}

    def __call__(self, stable_id: str | None, proteus_id: str | None) -> str | None:
        if stable_id:
            return self.by_stable.get(stable_id)
        return self.by_pid.get(proteus_id) if proteus_id else None


def _node_record(topo: Topology, uuid: str, control_valves: set[str]) -> tuple[dict, bool]:
    """一个节点在隔离计算里是什么：类、位号、是不是控制阀、和谁直接相连。

    返回记录，以及它的邻居是否都有稳定标识——有一个没有，这份记录就不能拿来跨改版核对。
    """
    node = topo.nodes[uuid]
    links, complete = {}, True
    for nb in (topo.graph.neighbors(uuid) if uuid in topo.graph else ()):
        sid = topo.nodes[nb].stable_id if nb in topo.nodes else None
        if not sid:
            complete = False
            continue
        attrs = topo.piping.get(frozenset((uuid, nb))) or {}
        links[sid] = {k: attrs.get(k) for k in ("line_number", "fluid_code", "dn")}
    return {"type": node.dexpi_class, "tag": node.tag,
            "control_valve": uuid in control_valves, "links": links}, complete


def _basis_changes(basis: dict, topo: Topology, resolve: "_Resolver") -> list[dict]:
    """方案编制时记下的对象，在当前图纸里逐个核对。返回变了的，每条点名对象。"""
    controls = topo.control_valve_nodes()
    objects = basis["objects"]

    def name(sid: str) -> str:
        rec = objects.get(sid)
        if rec:
            return rec.get("tag") or rec.get("type") or sid
        u = resolve(sid, None)
        node = topo.nodes.get(u) if u else None
        return (node.tag or node.dexpi_class) if node else sid

    out = []
    for sid, old in objects.items():
        u = resolve(sid, None)
        if u is None:
            out.append({"stable_id": sid, "detail": f"{name(sid)}：在新图里找不到了"})
            continue
        new, complete = _node_record(topo, u, controls)
        what = []
        if new["type"] != old["type"]:
            what.append(f"类型 {old['type']} → {new['type']}")
        if (new["tag"] or None) != (old.get("tag") or None):
            what.append(f"位号 {old.get('tag') or '（空）'} → {new['tag'] or '（空）'}")
        if new["control_valve"] != old.get("control_valve", False):
            what.append("加了执行机构，成了控制阀" if new["control_valve"]
                        else "执行机构去掉了")
        gone = old["links"].keys() - new["links"].keys()
        came = new["links"].keys() - old["links"].keys()
        if gone:
            what.append("不再直接连着 " + "、".join(sorted(map(name, gone))))
        if came:
            what.append("新连上了 " + "、".join(sorted(map(name, came))))
        if not complete:
            what.append("新连上了没有 PersistentID 的对象")
        for nb in sorted(old["links"].keys() & new["links"].keys()):
            for key, label in (("line_number", "管线号"), ("fluid_code", "介质"),
                               ("dn", "DN")):
                a, b = old["links"][nb].get(key), new["links"][nb].get(key)
                if a != b:
                    what.append(f"到 {name(nb)} 的管段{label} {a or '（空）'} → {b or '（空）'}")
        if what:
            out.append({"stable_id": sid, "detail": f"{name(sid)}：" + "；".join(what)})
    return out


@dataclass
class Point:
    point_id: str
    method: str
    origin: str                      # computed | manual | computed_overridden
    domain: str = "process"
    component_type: str = ""
    node_uuid: str | None = None     # placement=node 时指向的图节点
    extra_nodes: list[str] = field(default_factory=list)
    """DBB / 双阀这类需要多台阀的措施，第二台及以后的阀节点。

    只绑一个图元却声明 DBB，等于把一张球阀说成"双阀加排放"——
    覆盖计算和等级判定都按实际绑定数算，不按声明算。"""
    extra_proteus_ids: list[str] = field(default_factory=list)   # 持久化用
    stable_id: str | None = None     # 跨改版引用，优先于 proteus_id，见 _Resolver
    edge: tuple[str, str] | None = None  # placement=edge 时切断的管段
    proteus_id: str | None = None
    tag: str | None = None
    drawing_no: str | None = None
    method_detail: dict = field(default_factory=dict)
    reason: str = ""
    confidence: str = "medium"
    field_verified: bool = False
    resolves_issue: str | None = None
    ref_unresolved: bool = False   # 载入时没找到对应图纸元素
    # 以下由 recompute() 写入，人工填报无效
    covers: list[str] = field(default_factory=list)       # 本点单独即可切断的边界
    required_for: list[str] = field(default_factory=list)  # 撤掉本点就会失去覆盖的边界
    necessity: str = "unknown"
    """required（撤掉就失去覆盖）/ duplicate（与另一点作用完全相同）/
    redundant（单独即可切断某边界，但别处也覆盖了）/ ineffective（什么也没切断）/
    not_applicable（如电气点，不参与工艺覆盖）"""
    duplicate_of: list[str] = field(default_factory=list)
    coverage_verified_by_tool: bool = False


class Plan:
    def __init__(self, topo: Topology, rules: RuleSet, scope: list[str],
                 title: str = "", plan_id: str = "ISO-DRAFT",
                 work_type: str | None = None):
        self.topo = topo
        self.rules = rules
        self.scope = scope
        self.title = title
        self.plan_id = plan_id
        # 作业类型决定本方案**要求**的最低隔离等级（进罐/动火要 I 级）。
        # 没有它，工具只能报"实际落到哪级"，不能判断够不够。
        self.work_type = work_type
        # 能量释放确认的填写内容：step_id -> {字段: 值}
        self.release_detail: dict[str, dict] = {}
        # 逐边界的 QRA 评估输入：boundary_id -> {substance_category, line_size_bucket,
        # pressure_bucket, location_factor}。比 work_type 精确——风险是按能量源/管线算的，
        # 不是按"这次作业算哪种类型"一刀切
        self.boundary_qra: dict[str, dict] = {}
        self.status = "draft"
        self.points: list[Point] = []
        self.sources = topo.energy_sources(exclude=set(scope))
        self.boundaries: list[Boundary] = analyze_boundaries(topo, scope, self.sources)
        self.alternatives: list[list[str]] = []   # 各候选割集（节点 uuid）
        self.load_warnings: list[dict] = []       # 从文件载入时的引用解析问题
        self._seq = 0
        # 一建好就把覆盖算一遍：本就不通的边界从这一刻起就是 covered，
        # 否则要等第一次编辑才更新，空方案导出的 JSON 会把它们报成"未切断"
        self.recompute()

    # -- 生成 ---------------------------------------------------------------

    @staticmethod
    def _valve_tag_field_count(method: dict) -> int:
        """措施字段里 valve_tag / valve1_tag / valve2_tag 这类阀位号字段的个数——
        不看措施叫什么名字，只看它的必填字段实际要求工程师指认几个独立阀体。
        算法一次只切一个图节点，配不上要求两个阀位号的措施。"""
        return sum(1 for f in method.get("fields", [])
                   if re.fullmatch(r"valve\d*_tag", f.get("key", "")))

    def _default_node_method(self) -> str:
        """算法候选点的默认措施：等级最低（最弱），且只要求一个阀位号。

        最小割每个源只给一个阀节点，算法能证实的就是"这一个阀断了"——
        配不上 DBB / 双阀那种需要两个独立阀体的声明。默认往弱了标，
        工程师若现场确认有条件做更高等级，再手动升级 method（§7.4：
        不允许工具替工程师把方案说得比验证过的更好）。
        """
        cands = [m for m in self.rules.methods
                 if m.get("placement") == "node" and m.get("domain") == "process"]
        if not cands:
            return "single_valve"
        cats = self.rules.categories
        return min(cands, key=lambda m: (
            -cats.get(m.get("category"), {}).get("rank", 0),
            self._valve_tag_field_count(m) or 99,
        ))["id"]

    def _default_edge_method(self) -> str:
        """在管段上落点时的默认措施：必填项最少的那一种物理隔离手段。

        盲板、插板、拆短节在图上效果相同（切断这条管段），差别在现场怎么做、
        要填什么。工具没有依据替工程师选定用哪种，就按"声明最少"来默认：
        选错的代价是改一个下拉框，标高了的代价是方案虚高。
        """
        cands = [m for m in self.rules.methods
                 if m.get("placement") == "edge" and m.get("domain") == "process"]
        if not cands:
            return "blind"
        return min(cands, key=lambda m: sum(
            1 for f in m.get("fields", [])
            if f.get("required") and f.get("stage", "design") == "design"))["id"]

    def seed_from_algorithm(self) -> list[str]:
        """用最小割填入候选隔离点。返回纯阀门无解的能量源标签。

        同时枚举 2–3 个结构不同的备选割集（§2.1）。最少上锁数不一定是现场最优解，
        工具给选择余地；若每个阀都必需、确实没有备选，就如实报告没有。
        """
        plans = candidate_plans(self.topo, self.scope, self.sources, k=3)
        self.alternatives = [cut for cut, _ in plans]
        cut, unresolvable = (plans[0] if plans
                             else ([], [s for s in self.sources]))
        for uuid in cut:
            info = self.topo.nodes[uuid]
            self.add_point(Point(
                point_id=self._next_id(self._default_node_method()),
                method=self._default_node_method(),
                origin="computed",
                component_type=info.dexpi_class,
                node_uuid=uuid,
                proteus_id=info.proteus_id,
                stable_id=info.stable_id,
                tag=info.tag,
                drawing_no=info.drawing_no,
                method_detail={},
                reason=f"算法割集：{info.label()} 位于检修范围与能量源之间的连通路径上",
                confidence="medium",
            ), recompute=False)
        self.recompute()
        return [self.topo.nodes[u].label() for u in unresolvable]

    def adopt_alternative(self, index: int) -> None:
        """采用第 index 个备选割集，替换掉全部算法生成的点。

        人工点（盲板、电气等）一律保留——它们是工程师的决定，不是算法的建议。
        """
        if not 0 <= index < len(self.alternatives):
            raise IndexError(index)
        self.points = [p for p in self.points if p.origin == "manual"]
        for uuid in self.alternatives[index]:
            info = self.topo.nodes[uuid]
            self.add_point(Point(
                point_id=self._next_id(self._default_node_method()),
                method=self._default_node_method(),
                origin="computed", component_type=info.dexpi_class, node_uuid=uuid,
                proteus_id=info.proteus_id, stable_id=info.stable_id,
                tag=info.tag, drawing_no=info.drawing_no,
                reason=f"备选方案 {index + 1}：{info.label()} 位于检修范围与能量源之间的连通路径上",
                confidence="medium"), recompute=False)
        self.recompute()

    def _next_id(self, method: str | None = None) -> str:
        """按措施代号分段编号：DBS-01、EL-02……便于与作业票、锁具挂签关联。"""
        code = self.rules.code_of(method) if method else "IP"
        used = {p.point_id for p in self.points}
        i = 1
        while f"{code}-{i:02d}" in used:
            i += 1
        return f"{code}-{i:02d}"

    # -- 编辑 ---------------------------------------------------------------

    def add_point(self, point: Point, recompute: bool = True) -> Point:
        if not point.point_id:
            point.point_id = self._next_id(point.method)
        self.points.append(point)
        if recompute:
            self.recompute()
        return point

    def update_point(self, point_id: str, **changes) -> Point:
        p = self.point(point_id)
        if "method" in changes and changes["method"] != p.method and p.origin == "computed":
            p.origin = "computed_overridden"
        for k, v in changes.items():
            if k in ("covers", "coverage_verified_by_tool"):
                continue  # 只能由 recompute() 写
            setattr(p, k, v)
        self.recompute()
        return p

    def remove_point(self, point_id: str) -> None:
        self.points = [p for p in self.points if p.point_id != point_id]
        self.recompute()

    def point(self, point_id: str) -> Point:
        for p in self.points:
            if p.point_id == point_id:
                return p
        raise KeyError(point_id)

    # -- 重算 ---------------------------------------------------------------

    def bound_nodes(self, p: Point) -> list[str]:
        """这个点实际绑在图上的阀节点（主节点 + 附加阀）。"""
        nodes = [p.node_uuid, *p.extra_nodes]
        seen, out = set(), []
        for n in nodes:
            if n and n in self.topo.graph and n not in seen:
                seen.add(n)
                out.append(n)
        return out

    def _cut_of(self, p: Point) -> Cut:
        spec = self.rules.method(p.method) or {}
        kind = spec.get("cuts", "none")
        if kind == "node":
            # 双阀类措施切的是它绑定的**全部**阀节点，不是只切主节点
            bound = self.bound_nodes(p)
            return Cut(nodes=set(bound)) if bound else Cut()
        if kind == "edge" and p.edge:
            return Cut(edges={tuple(p.edge)})
        return Cut()

    def _condition_hint(self, boundary) -> str:
        """What the flow diagrams say about this boundary, to start the assessment
        from. A process value, not a design limit, so it stays a hint."""
        for d in self.topo.drawings:
            found = d.plant.process_conditions.get(boundary.source_label)
            if found:
                said = [f"{found['pressure']} MPa(abs)" if "pressure" in found else "",
                        f"{found['temperature']} ℃" if "temperature" in found else ""]
                return f"流程图标的工艺值 {'、'.join(x for x in said if x)}，须确认；"
        return ""

    def _fluid(self, item: dict) -> str:
        """The fluid as the drawing set names it, for reading in a plan."""
        code = item.get("fluid_code")
        return next((d.plant.fluid_label(code) for d in self.topo.drawings
                     if code in d.plant.fluid_names), code or "介质未标")

    def effective_category(self, p: Point) -> dict | None:
        """这个点**实际证实到**的隔离等级，不是它声称的那一级。

        声明 DBB（II 级已证实隔离）却只绑了一台阀，工具能证实的只有
        "一台阀断了"——那就是单阀，III 级。按声明记账会让整个方案虚高一级，
        这是评审里"最不像 LOTO 的一点"。
        """
        declared = self.rules.category_of(p.method)
        need = self.rules.required_nodes(p.method)
        spec = self.rules.method(p.method) or {}
        if spec.get("cuts") != "node" or need <= 1:
            return declared
        have = len(self.bound_nodes(p))
        if have >= need:
            return declared
        weakest = self.rules.weakest_node_category()
        if not weakest or not declared:
            return declared
        return {**weakest, "degraded_from": declared["id"],
                "degraded_reason": f"该措施需要 {need} 台阀，图上只绑了 {have} 台"}

    def recompute(self) -> None:
        cuts = {p.point_id: self._cut_of(p) for p in self.points}
        recompute_coverage(self.topo, self.scope, self.boundaries, cuts)
        cut_by: dict[str, list[str]] = {p.point_id: [] for p in self.points}
        needed: dict[str, list[str]] = {p.point_id: [] for p in self.points}
        for b in self.boundaries:
            for pid in b.cut_by_any:
                cut_by.setdefault(pid, []).append(b.boundary_id)
            for pid in b.handled_by:
                needed.setdefault(pid, []).append(b.boundary_id)
        # 作用完全相同的点要认出来：它们既不"必需"（互相顶替），
        # 也不是"位置选错"，只是重复了，留一个即可。
        signatures: dict[tuple, list[str]] = {}
        for pid, cut in cuts.items():
            if cut.nodes or cut.edges:
                sig = (frozenset(cut.nodes),
                       frozenset(frozenset(e) for e in cut.edges))
                signatures.setdefault(sig, []).append(pid)

        for p in self.points:
            spec = self.rules.method(p.method) or {}
            p.covers = sorted(cut_by.get(p.point_id, []))
            p.required_for = sorted(needed.get(p.point_id, []))
            cut = cuts[p.point_id]
            sig = (frozenset(cut.nodes),
                   frozenset(frozenset(e) for e in cut.edges))
            p.duplicate_of = sorted(q for q in signatures.get(sig, [])
                                    if q != p.point_id)
            if spec.get("cuts") == "none":
                p.necessity = "not_applicable"
            elif p.required_for:
                p.necessity = "required"
            elif p.duplicate_of:
                p.necessity = "duplicate"
            elif p.covers:
                p.necessity = "redundant"
            else:
                p.necessity = "ineffective"
            p.coverage_verified_by_tool = p.necessity in (
                "required", "redundant", "duplicate")

    # -- 校验 ---------------------------------------------------------------

    def confidence(self) -> tuple[str, list[str]]:
        """本方案**计算**的完备度——只看工具算得清不清楚。

        规则集是不是草案属于另一个维度（见 rule_set_status）。两者混在一起时，
        草案规则集会把所有方案一律压成 low，这个字段就再也区分不出
        "算清楚了"和"没算清楚"。
        """
        reasons = []
        unclassified = self.topo.unclassified_nodes()
        if unclassified:
            reasons.append(
                f"{sum(len(v) for v in unclassified.values())} 个对象的类型未被规则集覆盖，"
                "可能存在未识别的能量通路")
        truncated = [b.boundary_id for b in self.boundaries if b.paths_truncated]
        if truncated:
            reasons.append(
                f"边界 {'、'.join(truncated)} 的通路枚举超出上限被截断，"
                "可能还有未列出的旁路")
        if self.topo.drawing.svg_path is None:
            reasons.append("图纸无配套 SVG，无法产出标注图")
        if not any(p.domain == "electrical" for p in self.points):
            reasons.append("未录入电气隔离点")
        if unclassified or truncated:
            return "low", reasons
        return ("medium" if reasons else "high"), reasons

    def unresolved_issues(self) -> list[dict]:
        """未覆盖的边界一律进这里并阻断审批，禁止静默降级（§7.4）。"""
        issues = []
        for b in self.boundaries:
            if b.covered:
                continue
            if b.blocked_by_control_valves:
                kind = "only_control_valves_available"
                detail = (
                    f"{b.source_label}（{b.source_type}）至检修范围的通路上，"
                    f"可用的阻断阀只有控制阀 {'、'.join(b.blocked_by_control_valves)}。"
                    "按规则集策略控制阀不可作主隔离（内漏、无可靠上锁条件、故障位非保证），"
                    "需在该通路上插盲板、拆短节，或经审批后另行论证")
            elif not b.isolatable_by_valves and (
                    unclassified_on_path := [
                        self.topo.nodes[u].label() for u in b.path
                        if u in self.topo.unclassified_node_uuids()]):
                # 路上确实有对象，只是规则集没表过态——跟"路上真没有阀"是两回事：
                # 前者该补规则集，后者才轮到插盲板（§7.5：未知不等于无害）。
                kind = "unclassified_component_on_path"
                detail = (
                    f"{b.source_label}（{b.source_type}）至检修范围的通路上有 "
                    f"{'、'.join(unclassified_on_path)}，规则集未对其类型表态（既未列为可隔离阀，"
                    "也未列为不可隔离）。在补齐规则集分类之前，无法判断这条通路是否有阀可隔离——"
                    "不能当作「无阀，只能插盲板」处理")
            elif not b.isolatable_by_valves:
                kind = "no_isolation_available"
                detail = (
                    f"{b.source_label}（{b.source_type}）至检修范围的通路上无可隔离阀门，"
                    "需插板、拆短节或其他物理隔离手段")
            else:
                kind = "boundary_not_covered"
                detail = (
                    f"{b.source_label}（{b.source_type}）与检修范围仍连通，"
                    "当前方案未切断该边界")
            issues.append({
                "issue_id": f"U-{b.boundary_id}",
                "severity": "blocking",
                "kind": kind,
                "boundary_ref": b.boundary_id,
                "detail": detail,
            })
        return issues

    def validation_errors(self) -> list[dict]:
        """必填项校验 + 覆盖矛盾。有 blocking 项时方案不可提交审批。"""
        errors = []
        stage_labels = self.rules.field_stages
        for step in self.energy_release()["steps"]:
            for miss in step["missing"]:
                if miss["blocking"]:
                    errors.append({
                        "point_id": None, "severity": "blocking", "stage": miss["stage"],
                        "step_id": step["id"],
                        "detail": f"能量释放确认「{step['label']}」缺少必填项"
                                  f"「{miss['label']}」——切断了不等于没有能量",
                    })
                else:
                    label = stage_labels.get(miss["stage"], {}).get("label", miss["stage"])
                    errors.append({
                        "point_id": None, "severity": "info", "stage": miss["stage"],
                        "step_id": step["id"],
                        "detail": f"「{step['label']} · {miss['label']}」待{label}填写",
                    })
        req = self.category_requirement()
        if req["meets_requirement"] is False:
            errors.append({
                "point_id": None, "severity": "blocking", "stage": "design",
                "detail": f"{req['work_type_label']}要求至少 "
                          f"{req['required_category']['roman']} 级"
                          f"（{req['required_category']['label'].split(' ')[0]}），"
                          f"本方案最弱环节只有 {req['actual_category']['roman']} 级。"
                          f"依据：{req['basis']}",
            })
        if self.work_type not in self.rules.work_types:
            errors.append({
                "point_id": None, "severity": "blocking", "stage": "design",
                "detail": "还没选作业类型。作业类型决定用什么标准判断隔离等级，"
                          "工具不替工程师假定",
            })
        needs_baseline = self.rules.needs_baseline(self.work_type)
        for b in self.boundaries:
            br = self.boundary_requirement(b)
            if needs_baseline and b.originally_connected and (not br or not br["resolved"]):
                errors.append({
                    "point_id": None, "severity": "blocking", "stage": "design",
                    "detail": f"{b.boundary_id}（{b.source_label}）还没做基线评估：{self._condition_hint(b)}"
                              "要填物质类别、压力和位置因子（HSG 253 附录 6）",
                })
                continue
            if not br:
                continue
            if not br["resolved"]:
                errors.append({"point_id": None, "severity": "warning", "stage": "design",
                               "detail": f"{b.boundary_id}（{b.source_label}）基线评估："
                                         f"{br['detail']}"})
            elif br["needs_review"]:
                if not (br["inputs"].get("review_note") or "").strip():
                    errors.append({
                        "point_id": None, "severity": "blocking", "stage": "design",
                        "detail": f"{b.boundary_id}（{b.source_label}）基线结果为「需进一步考虑」"
                                  f"（{br['detail']}）——未记录复核结论前不能按某个隔离等级了事",
                    })
            elif br["meets_requirement"] is False:
                cat = br["category"]
                actual = br["actual_category"]
                reason = ("" if br["method_satisfied"]
                         else f"；{br['note']}" if br.get("note") else "；措施不满足要求")
                if br["sbb_problem"]:
                    reason += "；SBB 一般不用于危险物质（第 120 段）"
                errors.append({
                    "point_id": None, "stage": "design",
                    "severity": "warning" if br["variation"] else "blocking",
                    "detail": f"{b.boundary_id}（{b.source_label}）按基线（物质类别 "
                              f"{br['inputs'].get('substance_category')}，后果因子 "
                              f"{br['outcome_factor']}）要求至少 {br['label']}"
                              f"（{(cat or {}).get('roman', '?')} 级），"
                              f"本边界实际{(actual or {}).get('roman', '未切断')}"
                              f"{reason}"
                              + ("。已按 variation 批准，须在隔离证书上注明（第 130 段）"
                                 if br["variation"] else
                                 "。确需低于基线时，填写风险评估和独立批准人（第 128–130 段）"),
                })
        for p in self.points:
            stages = self.rules.field_stages
            for miss in self.rules.validate_detail(p.method, p.method_detail):
                if miss["blocking"]:
                    errors.append({"point_id": p.point_id, "severity": "blocking",
                                   "stage": miss["stage"],
                                   "detail": f"缺少必填项「{miss['label']}」"})
                else:
                    label = stages.get(miss["stage"], {}).get("label", miss["stage"])
                    errors.append({"point_id": p.point_id, "severity": "info",
                                   "stage": miss["stage"],
                                   "detail": f"「{miss['label']}」待{label}填写"})
            if p.ref_unresolved:
                errors.append({"point_id": p.point_id, "severity": "blocking",
                               "detail": f"引用失效：{p.tag or p.proteus_id} 在当前图纸中"
                                         "已不存在或已改型，该隔离点必须人工重新确认"})
            spec = self.rules.method(p.method) or {}
            if spec.get("cuts") == "node" and not p.node_uuid:
                errors.append({"point_id": p.point_id, "severity": "blocking",
                               "stage": "design",
                               "detail": "该措施需落在一个图上对象，但未指定位置"})
            need = self.rules.required_nodes(p.method)
            if spec.get("cuts") == "node" and p.node_uuid and need > 1:
                have = len(self.bound_nodes(p))
                if have < need:
                    label = spec.get("label", p.method)
                    declared = self.rules.category_of(p.method)
                    effective = self.effective_category(p)
                    errors.append({
                        "point_id": p.point_id, "severity": "blocking",
                        "stage": "design",
                        "detail": f"{label}需要在图上绑定 {need} 台独立阀体，现在只绑了 {have} 台。"
                                  f"本点按实际能证实的等级计为 "
                                  f"{effective['roman'] if effective else '—'} 级，"
                                  f"而不是声明的 {declared['roman'] if declared else '—'} 级"
                                  "——请补绑第二台阀，或改用与实际相符的措施",
                    })
            if spec.get("cuts") == "edge" and not p.edge:
                errors.append({"point_id": p.point_id, "severity": "blocking",
                               "detail": "该措施需落在一段管线上，但未指定管段"})
            if p.necessity == "duplicate":
                errors.append({"point_id": p.point_id, "severity": "warning",
                               "detail": f"该点与 {'、'.join(p.duplicate_of)} 作用完全相同"
                                         "（切断同一处），保留其一即可"})
            elif p.necessity == "ineffective":
                errors.append({"point_id": p.point_id, "severity": "warning",
                               "detail": "该点未切断任何能量源边界——位置可能选错，或这条支路本就不通向能量源"})
            elif p.necessity == "redundant":
                errors.append({"point_id": p.point_id, "severity": "warning",
                               "detail": f"该点可切断 {'、'.join(p.covers)}，但撤掉它这些边界仍有其他点覆盖；"
                                         "多重隔离可能是有意为之，也可能是冗余，请确认"})
            caution = self.rules.caution_classes.get(p.component_type)
            if caution and p.node_uuid:
                errors.append({"point_id": p.point_id, "severity": "warning",
                               "stage": "design",
                               "detail": f"{p.tag or p.proteus_id} 是 {p.component_type}："
                                         f"{caution}"})
            if p.node_uuid in self.topo.control_valve_nodes():
                sev = ("blocking" if self.rules.control_valve_policy == "exclude"
                       else "warning")
                errors.append({"point_id": p.point_id, "severity": sev,
                               "detail": f"{p.tag or p.proteus_id} 是控制阀（带执行机构）。"
                                         "控制阀内漏、不具备可靠上锁条件、故障位不能作为隔离保证，"
                                         "不应作为主隔离手段"})
            if spec.get("requires_valved_isolation_during_install") and not p.ref_unresolved:
                errors.append({"point_id": p.point_id, "severity": "warning",
                               "detail": "可靠隔离（HSG 253 I 级）在**安装过程中**本身需要"
                                         "适当标准的阀门隔离作为前置条件，该临时隔离需另行安排"})
            impl = (p.method_detail.get("implemented_by") or "").strip()
            veri = (p.method_detail.get("verified_by") or "").strip()
            if impl and veri and impl == veri:
                errors.append({"point_id": p.point_id, "severity": "blocking",
                               "stage": "execution",
                               "detail": f"实施人与验证人同为「{impl}」。隔离的实施与验证"
                                         "必须由不同人完成，自己做自己查等于没查"})
            cat = self.rules.category_of(p.method)
            if cat and cat["id"] == "non_proved":
                errors.append({"point_id": p.point_id, "severity": "warning",
                               "detail": f"{cat['roman']} 级未证实隔离：破系统之前无法确认"
                                         "阀门关闭是否有效，需风险评估支持"})
            if spec.get("adequacy_warning"):
                errors.append({"point_id": p.point_id, "severity": "warning",
                               "detail": spec["adequacy_warning"]})
            # 填了图上不存在的阀位号：不阻断（可能真在别的图上），但必须报出来，
            # 不能让它藏在 coverage_verified_by_tool 后面
            for item in self.unverified_assumptions(p):
                if item["kind"] == "tag_not_found_on_drawing":
                    errors.append({"point_id": p.point_id, "severity": "warning",
                                   "stage": "design", "detail": item["detail"]})
        for label, nozzles in self.unconnected_scope_nozzles():
            errors.append({
                "point_id": None, "severity": "warning", "stage": "design",
                "kind": "scope_nozzle_unconnected",
                "detail": f"检修对象 {label} 有 {len(nozzles)} 个管嘴没接管线："
                          f"{'、'.join(nozzles)}。是备用口或已盲死的，到现场确认；"
                          "否则可能是图上漏画或识别漏了管线，那一侧的能量源工具看不到",
            })
        return errors

    def unconnected_scope_nozzles(self) -> list[tuple[str, list[str]]]:
        """检修设备上没接管线的管嘴，只看接了一部分的设备。

        一根都没接的由 topology_sanity() 按 scope_not_connected 阻断，这里不重复。
        接了一部分的不阻断：真实图纸上常有备用口、排净口不接管。但它也可能是
        漏画或 CAD 漏识别的那根管，那一侧的能量源就漏了，所以要报出来让人看。
        仪表管嘴不算，它接的是测点不是管线；文件把哪个管嘴记成仪表测点的，也不算。
        """
        drawings = {d.drawing_no: d for d in self.topo.drawings}
        out, seen = [], set()
        for u in self.scope:
            node = self.topo.nodes.get(u)
            if not node or node.kind != "equipment":
                continue
            item_id = node.base_proteus_id or node.proteus_id
            drawing = drawings.get(node.drawing_no)
            if not drawing or (node.drawing_no, item_id) in seen:
                continue
            seen.add((node.drawing_no, item_id))
            item = next((i for i in drawing.plant.items if i.id == item_id), None)
            ports = [p for p in (item.ports if item else [])
                     if p.nozzle_class != "InstrumentNozzle"]
            used = {(p.from_item, p.from_port) for p in drawing.plant.pipes} | {
                (p.to_item, p.to_port) for p in drawing.plant.pipes} | {
                (b.attached_to, b.attached_port) for b in drawing.plant.bubbles
                if b.attached_port}
            open_ports = [p for p in ports if (item_id, p.name) not in used]
            if open_ports and len(open_ports) < len(ports):
                out.append((node.tag or item_id,
                            [p.sub_tag or p.name for p in open_ports]))
        return out

    def unverified_assumptions(self, p: Point) -> list[dict]:
        """这个点声称的做法里，哪些前提工具核实不了、哪些核实了却对不上。

        DEXPI 图纸里阀门只有类名、管道等级和编号——**没有**可锁性、阀体是否
        双密封、排放能否排净。工程师把点标成 DBB，工具能证实的只有"这一个阀
        节点断了"。不写清楚，`coverage_verified_by_tool: true` 会被读成
        "整套 DBB＋排放都落实了"。

        但有一件事工具能查：措施里填的阀位号在不在本图上。填了图上没有的位号
        要当场报出来——手绘附图最常出问题的正是这里。
        """
        spec = self.rules.method(p.method) or {}
        out: list[dict] = []

        needed = self._valve_tag_field_count(spec)
        if needed > 1 and p.node_uuid:
            out.append({
                "kind": "extra_valves_not_on_drawing",
                "detail": f"{spec.get('label', p.method)} 需要 {needed} 个独立阀体，"
                          f"但本点只落在图上的 {p.tag or p.proteus_id} 一个对象上。"
                          "其余阀是否存在、是否同标准、能否上锁，本图证实不了",
            })

        for f in self.rules.fields_for(p.method):
            if not re.fullmatch(r"(valve\d*|bleed)_tag", f.get("key", "")):
                continue
            value = str(p.method_detail.get(f["key"]) or "").strip()
            if value and not self.topo.find_by_label(value):
                out.append({
                    "kind": "tag_not_found_on_drawing", "field": f["key"],
                    "detail": f"「{f['label']}」填的是 {value}，本图上找不到这个位号。"
                              "可能在别的图上、可能是现场标识、也可能填错——须人工确认",
                })

        if spec.get("cuts") == "node":
            out.append({
                "kind": "no_attribute_layer",
                "detail": "阀门可锁性、阀体是否双密封、排放点能否排净，"
                          "DEXPI 图纸属性里没有，工具一概不知道；"
                          "措施适用性仅按阀型类名判断",
            })
        return out

    def boundary_category(self, boundary: Boundary) -> dict | None:
        """一条边界的隔离等级。

        几个点缺一不可（并联支路各切一处）时，取其中**最弱**的：用 DBB 和单阀
        分别切断两条支路，整体只能算单阀。没有必需点，说明任何一个点单独就能
        切断，它们是串联的，这条边界靠的是其中**最强**的那一道。
        """
        if not boundary.covered:
            return None
        pids = boundary.handled_by or boundary.cut_by_any
        # 用实际证实到的等级，不用声明的——绑不够阀的 DBB 只能按单阀算
        cats = [self.effective_category(p)
                for p in self.points if p.point_id in pids]
        cats = [c for c in cats if c]
        if not cats:
            return None
        pick = max if boundary.handled_by else min
        return pick(cats, key=lambda c: c["rank"])

    def weakest_category(self) -> dict | None:
        """全方案的隔离等级——同样取最弱的那条边界。"""
        cats = [c for c in (self.boundary_category(b) for b in self.boundaries) if c]
        return max(cats, key=lambda c: c["rank"]) if cats else None

    def category_requirement(self) -> dict:
        """本作业要求的最低隔离等级 vs 方案实际达到的等级。

        受限空间和长期隔离不能用选择工具，直接要求可靠隔离（第 97、113、116、204 段）。
        达不到要求是 **blocking**，不是提醒。
        """
        spec = self.rules.work_types.get(self.work_type, {})
        required = self.rules.required_category(self.work_type)
        actual = self.weakest_category()
        meets = None
        if required and actual:
            meets = actual["rank"] <= required["rank"]   # rank 越小等级越高
        return {
            "work_type": self.work_type,
            "work_type_label": spec.get("label", self.work_type or "未选作业类型"),
            "basis": spec.get("basis", ""),
            "required_category": required,
            "actual_category": actual,
            "meets_requirement": meets,
            "note": ("本规则集没有隔离等级体系，不做等级校验"
                     if not required else
                     "等级不足时按 blocking 处理，须提高隔离措施等级或改变作业方式"),
        }

    def boundary_requirement(self, b: Boundary) -> dict | None:
        """这条边界按 HSG 253 附录 6 要求的基线等级 vs 实际达到的。

        风险是按物质、管径、压力、位置逐条边界算的。物质可以有两类，取严的
        （附录 6 第 7 段）。管径没填时按图上的 DN 带出。没有任何输入返回 None，
        要不要因此阻断由 validation_errors() 按作业类型决定。
        """
        inputs = dict(self.boundary_qra.get(b.boundary_id) or {})
        if not inputs:
            return None
        inputs.setdefault("line_size_bucket", self.line_size_bucket(b) or "")
        substances = [s for s in (inputs.get("substance_category"),
                                  inputs.get("substance_category_2")) if s]
        results = [self.rules.qra_lookup(
            s, inputs.get("line_size_bucket", ""), inputs.get("pressure_bucket", ""),
            inputs.get("location_factor", "")) for s in substances]
        if not results or None in results:
            return {"resolved": False, "inputs": inputs,
                    "detail": "物质类别、管径、压力、位置不全，或取值不在表里，查不出基线等级"}
        result = min(results, key=lambda r: ("R", "I", "II", "III").index(r["code"]))

        actual = self.boundary_category(b)
        need_review = result["code"] == "R"
        meets = None
        method_ok = True
        if not need_review and result["category"] and actual:
            meets = actual["rank"] <= result["category"]["rank"]
        ids = result.get("requires_method_ids")
        if ids and not need_review:
            pids = b.handled_by or b.cut_by_any
            used = {p.method for p in self.points if p.point_id in pids}
            method_ok = bool(used & set(ids))
            if meets is not False:   # 等级够但方法不对，同样不满足
                meets = meets and method_ok if meets is not None else method_ok

        # 第 120 段：SBB 一般不用于危险物质，用要有风险评估支持。
        pids = b.handled_by or b.cut_by_any
        uses_sbb = any(p.method == "sbb" for p in self.points if p.point_id in pids)
        sbb_problem = uses_sbb and bool(set(substances) & self.rules.hazardous_categories)
        if sbb_problem and meets:
            meets = False
        return {
            "resolved": True, "inputs": inputs, **result,
            "actual_category": actual, "meets_requirement": None if need_review else meets,
            "needs_review": need_review, "method_satisfied": method_ok,
            "sbb_problem": sbb_problem,
            # 第 128–130 段：低于基线要有风险评估，并由独立于方案提出者的人批准。
            "variation": bool((inputs.get("variation_reason") or "").strip()
                              and (inputs.get("variation_approved_by") or "").strip()),
        }

    def line_size_bucket(self, b: Boundary) -> str | None:
        """这条边界通路上最大的管径，归到表 D 的档。DN 的毫米数除以 10 约等于厘米。"""
        sizes = []
        for path in b.paths:
            for a, c in zip(path, path[1:]):
                found = re.search(r"\d+", str(self.topo.edge_info(a, c).get("dn") or ""))
                if found:
                    sizes.append(int(found.group()))
        if not sizes or not self.rules.qra_matrix:
            return None
        buckets = self.rules.qra_matrix["release_factor_table"]["line_size_buckets"]
        biggest = max(sizes)
        return buckets[0] if biggest >= 200 else buckets[1] if biggest > 50 else buckets[2]

    def required_permits(self) -> list[dict]:
        """本方案涉及哪些需要单独办理的作业票。

        规则集可以要求某些措施单独办票——
        隔离方案本身不是作业票，不能替代它。清单上要写清还需要办什么。
        """
        out: dict[str, list[str]] = {}
        notes: dict[str, str] = {}
        for p in self.points:
            for permit in self.rules.permits_of(p.method):
                out.setdefault(permit, []).append(p.point_id)
                notes.setdefault(permit,
                                 (self.rules.method(p.method) or {}).get("permit_note", ""))
        field = {"堵盲板作业票": "permit_no_install", "抽盲板作业票": "permit_no_remove"}
        return [{"permit": k, "point_ids": sorted(v), "note": notes.get(k, ""),
                 "numbers": {pid: (self.point(pid).method_detail.get(field.get(k, "")) or "")
                             for pid in sorted(v)}}
                for k, v in sorted(out.items())]

    def topology_sanity(self) -> list[dict]:
        """拓扑本身站不站得住。

        不少真实导出解析不出连接（官方示例里有图是 0 条边）。
        图是空的时候，"所有边界都已切断"这句话也是空的——它只是说明
        工具什么都没算出来。必须先判定拓扑可不可信，再谈方案完不完备，
        否则换一张解析不出来的图，工具会信心十足地报"设计完备"。
        """
        issues = []
        if self.topo.graph.number_of_edges() == 0:
            issues.append({
                "kind": "empty_topology", "severity": "blocking",
                "detail": f"图纸 {self.topo.drawing.drawing_no} 上没有解析出任何工艺连接"
                          f"（{self.topo.graph.number_of_nodes()} 个对象、0 条管道边）。"
                          "隔离计算无从谈起——本方案的任何覆盖结论都不成立，"
                          "需确认该图是否为完整的 DEXPI 导出",
            })
        isolated = [self.topo.nodes[u].label() for u in self.scope
                    if u in self.topo.graph and self.topo.graph.degree(u) == 0]
        if isolated:
            issues.append({
                "kind": "scope_not_connected", "severity": "blocking",
                "detail": f"检修对象 {'、'.join(isolated)} 在图上没有任何管道连接。"
                          "工具找不到通向它的能量通路，这几乎一定是图纸解析不完整，"
                          "而不是真的无需隔离",
            })
        missing = [u for u in self.scope if u not in self.topo.graph]
        if missing:
            issues.append({
                "kind": "scope_missing_from_graph", "severity": "blocking",
                "detail": f"{len(missing)} 个检修对象不在拓扑图中，无法计算其能量边界",
            })
        return issues

    def completeness(self) -> dict:
        """方案在两个阶段上的完备度。

        工具的使用者是工艺工程师——他们负责的是编制阶段。执行阶段的字段
        （作业票号、锁具编号、监护人）由属地或作业单位在作业时填，
        编方案时空着是正常的，不能算方案没做完。
        """
        errs = self.validation_errors()
        # 位置缺失、引用失效、控制阀策略等阻断项不带 stage 标签（不是必填项校验产生的），
        # 但它们显然是编制阶段的问题——只有显式标了 execution 的才算执行阶段待办，
        # 不能因为没打标签就被 design_complete 漏掉（曾经的 bug：这类项被算成"设计完备"）。
        design = [e for e in errs
                  if e["severity"] == "blocking" and e.get("stage") != "execution"]
        pending = [e for e in errs if e.get("stage") == "execution"]
        sanity = self.topology_sanity()
        return {
            # 拓扑不可信时一律不算完备：空图上"没有未覆盖的边界"是句空话
            "design_complete": (not design and not self.unresolved_issues()
                                and not sanity),
            "design_blocking_count": len(design) + len(sanity),
            "execution_pending_count": len(pending),
            "topology_trustworthy": not sanity,
            "topology_issues": sanity,
            "note": "执行阶段字段由作业单位在作业时填写，编制阶段留空不阻断方案",
        }

    def energy_release(self) -> dict:
        """隔离之后必须做的能量释放与确认动作，以及每项填到什么程度。

        这是"隔离到位"的另一半：切断只保证外面的能量进不来，
        管段里原本就有的压力、存料、余温、储能还在。HSG 253 的 II 级之所以
        叫"已证实隔离"，正是因为能在排放点确认——没有这一步，
        工艺边全绿也不代表可以动手。
        """
        # 工艺侧要不要泄压置换，取决于有没有工艺能量边界，不取决于录了几个点；
        # 电气侧则是录了电气隔离点才适用。
        domains = {p.domain for p in self.points}
        if any(b.originally_connected for b in self.boundaries) or not domains:
            domains.add("process")
        steps = self.rules.release_steps_for(self.work_type, domains)
        stages = self.rules.field_stages
        out = []
        for spec in steps:
            detail = self.release_detail.get(spec["id"], {})
            missing = []
            for f in spec.get("fields", []):
                if not f.get("required"):
                    continue
                value = detail.get(f["key"])
                if value is None or (isinstance(value, str) and not value.strip()):
                    stage = f.get("stage", "design")
                    missing.append({"key": f["key"], "label": f["label"],
                                    "stage": stage,
                                    "blocking": self.rules.stage_blocks(stage)})
            out.append({
                "id": spec["id"], "label": spec["label"], "basis": spec.get("basis", ""),
                "fields": spec.get("fields", []),
                "detail": detail,
                "missing": missing,
                "design_complete": not any(m["blocking"] for m in missing),
                "stage_labels": {k: v.get("label", k) for k, v in stages.items()},
            })
        return {
            "steps": out,
            "note": "切断只保证外面的能量进不来；管段内的压力、存料、余温与储能"
                    "必须另行释放并确认。design 阶段由工艺工程师定判据，"
                    "execution 阶段由作业单位在作业时填实测值",
        }

    def residual_energy(self) -> dict:
        """隔离之后管段里还剩什么。

        这里**不能拿空数组冒充"没有"**——空数组会被读成"已评估，未发现残余能量"。
        工具没有压力、温度、持液量数据，能给的只是图纸上的介质与管线线索，
        评估本身必须由工艺工程师做。
        """
        return {
            "assessed": False,
            "why": "本工具无压力、温度、持液量与介质属性层，不能判断残余能量。"
                   "下列仅为图纸上的介质与管线线索，须由工艺工程师逐条评估，"
                   "并给出泄压、排净、置换、冷却的具体要求",
            "hints": [
                {"boundary_ref": b.boundary_id, "source": b.source_label,
                 "medium": b.medium, "media_on_paths": b.media,
                 "line_numbers": b.lines,
                 "note": "隔离点与检修范围之间的管段仍可能存有该介质及其压力与温度"}
                for b in self.boundaries if b.covered
            ],
        }

    def restoration_sequence(self) -> dict:
        """复位顺序。工具知道有哪些点，但不知道按什么顺序恢复才安全。"""
        return {
            "generated": False,
            "why": "复位顺序取决于工艺状态（升压、置换、联锁复位、转动设备试车），"
                   "不是隔离顺序的简单逆序，本工具不生成",
            "points_to_restore": [p.point_id for p in self.points],
            "note": "拆除隔离须逐点确认并重新办票——盲板抽堵的「抽」是单独一张作业票",
        }

    def rule_set_status(self) -> dict:
        """规则集成熟度。与"本方案算得清不清楚"是两件事，必须分开报。

        以前两者混在 plan_confidence 里：规则集是草案 → 所有方案一律 low，
        这个字段就再也区分不出"算清楚了"和"没算清楚"。
        """
        return {
            "id": self.rules.id,
            "maturity": "draft" if self.rules.verification_needed else "verified",
            "pending_verification": self.rules.verification_needed,
            "note": "规则集未经真实作业票校对时为 draft。这不代表本方案的覆盖算错了，"
                    "但代表「什么算够」的判据还没有被确认",
        }

    def how_to_read(self) -> dict:
        """给审查者（人或模型）的使用说明。

        工具的目标是替代作业票上 AI 读不了的手绘附图，所以必须写死：
        哪些结论是算出来的、哪些根本没算、以及不许拿"文件没提"当作"没有问题"。
        """
        return {
            "audience": "本文件供人与模型共同审查。PDF/SVG 标注图供人在现场对位；"
                        "隔离是否到位的判断以本 JSON 为准，不要靠辨认图上的圈来下结论",
            "verified_by_tool": [
                "在 topology 列出的对象与连接范围内，每个已识别能量源到检修范围是否仍连通",
                "每个隔离点实际切断了哪些边界（coverage_verified_by_tool），"
                "工程师的声明不作数，由算法重算",
                "每个点是必需、冗余、重复还是无效（necessity）",
                "每条边界的隔离等级取其必需点中最弱的一个",
            ],
            "not_verified_by_tool": [
                "跨页/跨图的支路——跨页连接符只登记未匹配，见 known_gaps",
                "被排除的非工艺连接中可能实际充有介质的导压管、取样管",
                "电气拓扑——电气点仅人工录入，其覆盖性未经算法验证",
                "阀门可锁性、阀型是否真的构成 DBB、排放点能否排净、现场可达性",
                "介质危险性是否配得上所选措施等级（如 SBB 用于危险物料）",
                "残余能量与复位顺序，见 residual_energy / restoration_sequence",
                "图纸本身是否与现场一致",
            ],
            "rules_for_reviewers": [
                "只能指出可能的遗漏；**不得**因为本文件未提及某项风险就宣布方案完整",
                "判断是否有旁路时，必须用 topology.edges 自行重算，"
                "不要只读 boundary_analysis 的结论——后者是本工具的结论，不是证据",
                "引用对象一律用 proteus_id；uuid 每次加载都会变",
                "结论若超出本文件的证据范围，必须明说「超出本文件可判定范围」，"
                "不要给出推测性的结论",
                "known_gaps 里的每一项都是真实盲区，不是免责套话",
            ],
        }

    def known_gaps(self) -> list[dict]:
        gaps = []
        if any(p.domain == "electrical" for p in self.points):
            gaps.append({
                "domain": "electrical", "reason": "manual_entry_only",
                "detail": "电气隔离点由人工录入，本工具不计算电气拓扑，其覆盖性未经算法验证",
            })
        else:
            gaps.append({
                "domain": "electrical", "reason": "not_entered",
                "detail": "本方案未录入任何电气隔离点。若检修对象带电机或电加热，方案不完整",
            })
        for item in self.topo.dangling:
            gaps.append({
                "domain": "topology", "reason": "dangling_connection",
                "detail": f"管线 {item['line_number']}（{self._fluid(item)}"
                          f"，{item['dn'] or 'DN 未标'}）只有一端接在图上的对象"
                          f"（{item['connected_end'] or '未知'}），另一端在图纸数据里是空的。"
                          "这条管线不会出现在拓扑图里，隔离计算也算不到它——"
                          "悬空的一端若通向其他设备或别的图纸，就是一条工具看不见的能量通路，"
                          "必须人工确认",
            })
        for drawing in self.topo.drawings:
            for line in drawing.report.skipped:
                gaps.append({
                    "domain": "topology", "reason": "import_skipped",
                    "detail": f"{drawing.drawing_no}：{line}。读图时没能落到模型上，"
                              "计算里没有它，必须人工确认",
                })
        for uuid, parts in self.topo.split_nodes.items():
            for part in parts:
                info = self.topo.nodes.get(part)
                if info and part not in self.topo.graph:
                    gaps.append({
                        "domain": "topology", "reason": "chamber_without_connections",
                        "detail": f"{info.label()} 是 {info.tag or info.base_proteus_id} "
                                  "的一个独立腔室（与另一侧物理不连通），但本图上没有它的"
                                  "任何工艺连接。不能据此认为该侧无需隔离——"
                                  "它的管线可能画在别的图上，或因端点悬空未被解析",
                    })
        for item in self.topo.off_page_unmatched:
            loaded = "、".join(d.drawing_no for d in self.topo.drawings)
            gaps.append({
                "domain": "off_page", "reason": "unmatched_connector",
                "detail": f"{item['drawing_no']} 上管线 {item['line_number'] or '（无管线号）'}"
                          f"（{self._fluid(item)}）的跨页连接符没有配对成功"
                          f"——当前只载入了 {loaded}。这条管线在图纸边界上断了，"
                          "另一端连向什么、有没有能量源，工具看不到；"
                          "需载入对应的邻图，或人工确认",
            })
        for item in self.rules.verification_needed:
            gaps.append({
                "domain": "rule_set", "reason": "draft_pending_verification",
                "detail": f"规则集待校对：{item}",
            })
        from collections import Counter
        for cls_, cnt in sorted(Counter(
                c for _, _, c in self.topo.excluded_edges).items()):
            gaps.append({
                "domain": "topology", "reason": "non_process_edge_excluded",
                "detail": f"{cnt} 条 {cls_} 连接已排除出隔离计算（仪表信号关联不是流体通路）。"
                          "但若其中存在导压管、取样管等实际充有介质的管线，"
                          "它们是真实能量通路，需人工判断是否单独隔离",
            })
        for cls_, cnt in sorted(Counter(
                c for _, _, c in self.topo.unclassified_edges).items()):
            gaps.append({
                "domain": "topology", "reason": "unclassified_edge",
                "detail": f"{cnt} 条 {cls_} 连接不在规则集的边分类表里，"
                          "已按工艺管道保守处理（宁可多算一条通路），需人工确认",
            })
        unclassified = self.topo.unclassified_nodes()
        for cls, labels in sorted(unclassified.items()):
            gaps.append({
                "domain": "classification", "reason": "unclassified_component",
                "detail": f"对象类 {cls}（{len(labels)} 个：{'、'.join(labels[:6])}"
                          f"{' 等' if len(labels) > 6 else ''}）不在规则集的任何一张分类表里。"
                          "工具既未把它当能量源，也未把它当可隔离点——"
                          "这可能漏掉一条能量通路，需人工判定并补进规则集",
            })
        cv = self.topo.control_valve_nodes()
        if cv:
            policy = self.rules.control_valve_policy
            gaps.append({
                "domain": "control_valve", "reason": f"policy_{policy}",
                "detail": f"图中有 {len(cv)} 个控制阀（带执行机构）："
                          f"{'、'.join(sorted(self.topo.nodes[u].label() for u in cv))}。"
                          + {"exclude": "按规则集策略已排除，不作候选隔离点",
                             "warn": "按规则集策略可选，但不建议作主隔离",
                             "allow": "规则集未限制其作隔离点，请确认这符合适用规程"}[policy],
            })
        gaps.append({
            "domain": "attribute", "reason": "no_attribute_layer",
            "detail": "尚无隔离属性层：阀门可锁性、阀型适用性、可达性、排放点能否排净均未知，"
                      "method 的适用性判断仅基于阀型类名",
        })
        return gaps

    # -- 改版核对的底稿 -------------------------------------------------------

    def drawing_basis(self) -> dict:
        """方案依据的那部分图：检修范围、各能量源的全部通路、每个隔离点涉及的节点。

        下次载入时图纸哈希变了，就拿它逐个核对，只点名真正变了的对象和隔离点。
        有一个节点没有稳定标识、或者通路没穷举完，这份底稿就不完整，载入时
        退回整体告警——核对不全的时候不能说"没变"。
        """
        region = set(self.scope)
        truncated = False
        for b in self.boundaries:
            region.add(b.source_uuid)
            region.update(b.path)
            for path in b.paths:
                region.update(path)
            truncated |= b.paths_truncated
        for p in self.points:
            region.update(self.bound_nodes(p))
            if p.edge:
                region.update(p.edge)
        region &= set(self.topo.nodes)

        controls = self.topo.control_valve_nodes()
        resolve = _Resolver(self.topo)
        objects, why = {}, []
        for u in sorted(region, key=lambda x: self.topo.nodes[x].label()):
            sid = self.topo.nodes[u].stable_id
            if not sid or resolve(sid, None) != u:
                why.append(f"{self.topo.nodes[u].label()} 没有唯一的 PersistentID")
                continue
            record, complete = _node_record(self.topo, u, controls)
            objects[sid] = record
            if not complete:
                why.append(f"{self.topo.nodes[u].label()} 连着没有 PersistentID 的对象")
        if truncated:
            why.append("有能量源的通路太多没有穷举完")
        return {"complete": not why,
                "incomplete_because": why[:5],
                "note": "方案依据的对象和它们的直接连接，按 PersistentID 记。图纸改版后"
                        "载入时逐个核对，只点名变了的；不完整时退回整体告警",
                "objects": objects}

    # -- 序列化（§4 结构）----------------------------------------------------

    def to_dict(self) -> dict:
        d = self.topo.drawing
        return {
            "schema_version": SCHEMA_VERSION,
            "plan_id": self.plan_id,
            "title": self.title,
            "status": self.status,
            "created_by": "",
            "reviewed_by": None,
            "approved_by": None,
            "generated_on": date.today().isoformat(),
            "rule_set": self.rules.id,
            "source_drawings": [{
                "file": item.path.name,
                "drawing_no": item.drawing_no,
                "revision": "",
                "file_sha256": item.sha256,
                "provenance": "native_cae",
                "role": "primary" if item is d else "linked",
            } for item in self.topo.drawings],
            "cross_page": {
                "matched": [
                    {"line_number": m["line_number"], "fluid_code": m["fluid_code"],
                     "dn": m["dn"],
                     "between": [e["drawing_no"] for e in m["ends"]],
                     "by": m.get("by", "line_number"),
                     "note": ("按跨页符写明的对方图号配对" if m.get("by") == "reference"
                              else "按管线号配对") + "，两端已在拓扑上接通"}
                    for m in self.topo.off_page_matched
                ],
                "unmatched": self.topo.off_page_unmatched,
                "note": "配对先看跨页符写明的对方（DEXPI 2.0.1 的 ReferencedDrawingNumber、"
                        "ReferencedConnectorNumber，规范第 355 页），没写的再按管线号。"
                        "未配对的跨页符是能量通路的断点，一律进 known_gaps，不做任何猜测",
            },
            "work_type": self.work_type,
            "release_detail": self.release_detail,
            "category_requirement": self.category_requirement(),
            "work_types_available": self.rules.work_types,
            "boundary_qra": self.boundary_qra,
            "qra_matrix": self.rules.qra_matrix,
            "scope": {
                "description": self.title,
                "target_objects": [
                    {"uuid": u, "proteus_id": self.topo.nodes[u].proteus_id,
                     "stable_id": self.topo.nodes[u].stable_id,
                     "tag": self.topo.nodes[u].tag,
                     "type": self.topo.nodes[u].dexpi_class,
                     "drawing_no": self.topo.nodes[u].drawing_no}
                    for u in self.scope
                ],
            },
            "energy_sources_identified": [
                {"uuid": b.source_uuid, "tag": b.source_label,
                 "source_type": b.source_type, "note": b.note}
                for b in self.boundaries
            ],
            "boundary_analysis": [
                {
                    "boundary_id": b.boundary_id,
                    "energy_source": {
                        "uuid": b.source_uuid,
                        "proteus_id": self.topo.nodes[b.source_uuid].proteus_id,
                        "tag": b.source_label,
                        "source_type": b.source_type,
                        "medium": b.medium,
                        "media_on_paths": b.media,
                        "line_numbers": b.lines,
                    },
                    "path_to_scope": [
                        {"uuid": u, "proteus_id": self.topo.nodes[u].proteus_id,
                         "tag": self.topo.nodes[u].tag,
                         "type": self.topo.nodes[u].dexpi_class,
                         "drawing_no": self.topo.nodes[u].drawing_no}
                        for u in b.path
                    ],
                    # 旁路就藏在这里：只看 path_to_scope（最短路）会漏掉并联通路
                    "all_paths_to_scope": [
                        [self.topo.nodes[u].proteus_id for u in path]
                        for path in b.paths
                    ],
                    "path_count": len(b.paths),
                    "bypass_exists": len(b.paths) > 1,
                    "paths_truncated": b.paths_truncated,
                    "paths_note": (
                        f"通路数超过 {len(b.paths)} 条，仅列出前若干条——"
                        "本文件不足以证明已穷举，判断漏项时须回到 topology 自行重算"
                        if b.paths_truncated else
                        "已穷举本图内该源到检修范围的全部简单通路"),
                    "isolatable_by_valves": b.isolatable_by_valves,
                    "blocked_by_control_valves": b.blocked_by_control_valves,
                    "covered": b.covered,
                    # covered 为真有三种来路，混在一起会让"全部已切断"失真
                    "originally_connected": b.originally_connected,
                    "in_graph": b.in_graph,
                    "covered_because": (
                        "本图没有该源的任何连接信息（盲区，不等于无需隔离）"
                        if not b.in_graph else
                        "该源本就不通向检修范围，未做隔离" if not b.originally_connected
                        else "已由本方案的隔离点切断" if b.covered else "尚未切断"),
                    "isolation_category": self.boundary_category(b),
                    "handled_by": b.handled_by,
                    "cut_by_any": b.cut_by_any,
                    "issue_ref": None if b.covered else f"U-{b.boundary_id}",
                    "qra": self.boundary_requirement(b),
                }
                for b in self.boundaries
            ],
            "topology": self.topo.as_dict(),
            "isolation_points": [
                {
                    "seq": i,
                    "point_id": p.point_id,
                    "ref": {"proteus_id": p.proteus_id, "stable_id": p.stable_id,
                            "drawing_no": p.drawing_no,
                            "tag": p.tag, "node_uuid": p.node_uuid,
                            # 双阀类措施绑定的第二台及以后的阀
                            "extra_proteus_ids": [
                                self.topo.nodes[u].proteus_id
                                for u in p.extra_nodes if u in self.topo.nodes],
                            "extra_stable_ids": [
                                self.topo.nodes[u].stable_id
                                for u in p.extra_nodes if u in self.topo.nodes],
                            "extra_nodes_runtime": list(p.extra_nodes),
                            "edge": self._edge_pids(p.edge),
                            "edge_stable": self._edge_stable(p.edge),
                            "edge_runtime": p.edge,
                            "runtime_uuid_note": "node_uuid / edge_runtime 每次加载都会变，"
                                                 "重新载入优先按 stable_id 解析，"
                                                 "没有时才按 proteus_id，见 _Resolver"},
                    "component_type": p.component_type,
                    "domain": p.domain,
                    "origin": p.origin,
                    "method": p.method,
                    "method_label": (self.rules.method(p.method) or {}).get("label", p.method),
                    # 这个点在图上切掉什么：node（拿掉该对象）/ edge（断开该管段）/ none。
                    # 模型据此就能在 topology 上自己重算覆盖，不必猜措施语义
                    "cuts": (self.rules.method(p.method) or {}).get("cuts", "none"),
                    "measure_code": self.rules.code_of(p.method),
                    "permits": self.rules.permits_of(p.method),
                    # declared 是工程师选的措施对应的等级，effective 是工具能证实的。
                    # 绑不够阀时两者不同，一切等级判定用 effective
                    "isolation_category": self.effective_category(p),
                    "declared_category": self.rules.category_of(p.method),
                    "required_nodes": self.rules.required_nodes(p.method),
                    "bound_nodes": len(self.bound_nodes(p)),
                    "method_detail": p.method_detail,
                    "covers": p.covers,
                    "required_for": p.required_for,
                    "necessity": p.necessity,
                    "duplicate_of": p.duplicate_of,
                    "coverage_verified_by_tool": p.coverage_verified_by_tool,
                    # coverage_verified_by_tool 只说明"这条边断了"，不说明整套
                    # 措施都落实了。差额在这里逐条列出，别让它被读成后者
                    "coverage_verified_means": (
                        "算法已验证：移除本点后该边界重新连通（即本点确实切断了它）。"
                        "这不代表所声明的阀数、排放、上锁条件已经核实——见 "
                        "unverified_assumptions"),
                    "unverified_assumptions": self.unverified_assumptions(p),
                    "resolves_issue": p.resolves_issue,
                    "ref_unresolved": p.ref_unresolved,
                    "reason": p.reason,
                    "confidence": p.confidence,
                    "field_verified": p.field_verified,
                }
                for i, p in enumerate(self.points, 1)
            ],
            "alternative_plans": [
                {
                    "index": i,
                    "point_count": len(cut),
                    "adopted": i == 0 and any(p.origin != "manual" for p in self.points),
                    "points": [
                        {"proteus_id": self.topo.nodes[u].proteus_id,
                         "tag": self.topo.nodes[u].tag,
                         "type": self.topo.nodes[u].dexpi_class}
                        for u in cut
                    ],
                }
                for i, cut in enumerate(self.alternatives)
            ],
            "alternative_plans_note": (
                "备选方案必须覆盖同一组能量源，只是用不同的阀；禁掉某阀后若有更多能量源"
                "变成无解，那是降级方案，不作为备选列出。"
                if len(self.alternatives) > 1 else
                "该割集中每个阀都不可缺少，不存在结构不同的备选方案"
                if self.alternatives else
                "工艺侧无可用阻断阀，算法未能给出任何候选割集"),
            "load_warnings": self.load_warnings,
            "drawing_basis": self.drawing_basis(),
            "energy_release": self.energy_release(),
            "residual_energy": self.residual_energy(),
            "restoration_sequence": self.restoration_sequence(),
            "unresolved_issues": self.unresolved_issues(),
            "validation": self.validation_errors(),
            "required_permits": self.required_permits(),
            "completeness": self.completeness(),
            "field_stages": self.rules.field_stages,
            "isolation_categories": self.rules.categories,
            "weakest_category": self.weakest_category(),
            "plan_confidence": dict(zip(("level", "reasons"), self.confidence())),
            "rule_set_status": self.rule_set_status(),
            "known_gaps": self.known_gaps(),
            "how_to_read": self.how_to_read(),
        }

    def _edge_pids(self, edge) -> list[str] | None:
        """把运行时 uuid 的边转成 Proteus ID 对，供持久化。"""
        if not edge:
            return None
        return [self.topo.nodes[u].proteus_id if u in self.topo.nodes else None
                for u in edge]

    def _edge_stable(self, edge) -> list[str | None] | None:
        """同 _edge_pids，但给稳定标识。"""
        if not edge:
            return None
        return [self.topo.nodes[u].stable_id if u in self.topo.nodes else None
                for u in edge]

    def schema_errors(self, schema_path: str | Path = SCHEMA_PATH) -> list[str]:
        """按 JSON Schema 校验结构。结构错误要在文件递给 AI 之前就拦下（§4）。"""
        try:
            import jsonschema
        except ImportError as exc:
            # 以前这里 `return []`——没装 jsonschema 就当校验通过，结构错误的文件
            # 照样写出去给 AI 读，而且没有任何人知道校验根本没跑过。
            raise RuntimeError(
                "缺少 jsonschema，无法校验方案文件结构。装上再导出："
                "pip install -r requirements.txt") from exc
        schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        return [f"{'/'.join(str(x) for x in e.path) or '<根>'}: {e.message}"
                for e in validator.iter_errors(self.to_dict())]

    def save(self, path: str | Path, check_schema: bool = True) -> Path:
        if check_schema:
            errors = self.schema_errors()
            if errors:
                raise ValueError("方案文件结构不合 Schema，拒绝写出：\n  "
                                 + "\n  ".join(errors[:5]))
        path = Path(path)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return path

    # -- 载入 ---------------------------------------------------------------

    @classmethod
    def load(cls, path: str | Path, topo: Topology, rules: RuleSet) -> "Plan":
        """从方案文件重建 Plan。

        引用按 `_Resolver` 重新解析——运行时 UUID 每次加载都变，
        存进文件的 `node_uuid` 没有意义（§2.4 已验证）。

        解析不上的引用**不丢弃也不静默**：点照样保留，但标为引用失效并报 blocking。
        图纸哈希不一致时同样报警——这就是 §2.4 那个"图纸改版告警"的雏形。
        """
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        resolve = _Resolver(topo)

        scope, lost_scope = [], []
        for obj in data["scope"]["target_objects"]:
            uuid = resolve(obj.get("stable_id"), obj.get("proteus_id"))
            if uuid:
                scope.append(uuid)
            else:
                lost_scope.append(obj.get("tag") or obj.get("proteus_id"))
        if not scope:
            raise ValueError(
                "方案的检修范围在当前图纸中一个都解析不到；"
                "可能载入了不匹配的图纸")

        plan = cls(topo, rules, scope,
                   title=data.get("title", ""), plan_id=data.get("plan_id", "ISO-DRAFT"),
                   work_type=data.get("work_type"))
        plan.status = data.get("status", "draft")
        plan.release_detail = data.get("release_detail") or {}
        plan.boundary_qra = data.get("boundary_qra") or {}
        if lost_scope:
            plan.load_warnings.append({
                "severity": "blocking", "kind": "scope_unresolved",
                "detail": f"检修范围里的 {'、'.join(map(str, lost_scope))} 在当前图纸中"
                          "找不到。范围已经变小，按它算出的边界不代表原来的检修对象，"
                          "必须人工重新确认",
            })

        saved = (data.get("source_drawings") or [{}])[0]
        changed_sids: set[str] = set()
        if saved.get("file_sha256") and saved["file_sha256"] != topo.drawing.sha256:
            basis = data.get("drawing_basis") or {}
            head = (f"方案是针对 {saved.get('drawing_no')} "
                    f"（SHA256 {saved['file_sha256'][:12]}…）编制的，"
                    f"当前图纸哈希为 {topo.drawing.sha256[:12]}…。")
            if not basis.get("complete"):
                why = "；".join(basis.get("incomplete_because") or []) \
                    or "方案文件里没有改版核对的底稿（旧版方案）"
                plan.load_warnings.append({
                    "severity": "blocking", "kind": "drawing_changed",
                    "detail": head + "图纸已变更，方案引用的元素可能已被删除或改型，"
                              f"必须重新核对。没法逐个核对，因为：{why}",
                })
            else:
                found = _basis_changes(basis, topo, resolve)
                changed_sids = {c["stable_id"] for c in found}
                if found:
                    plan.load_warnings.append({
                        "severity": "blocking", "kind": "drawing_changed",
                        "detail": head + f"方案依据的 {len(basis['objects'])} 个对象里"
                                  f"有 {len(found)} 个变了，必须重新核对：" + "；".join(
                                      c["detail"] for c in found[:10])
                                  + ("……" if len(found) > 10 else ""),
                        "changes": found,
                    })
                else:
                    plan.load_warnings.append({
                        "severity": "warning", "kind": "drawing_changed",
                        "detail": head + f"按 PersistentID 逐个核对，方案依据的 "
                                  f"{len(basis['objects'])} 个对象和它们的直接连接都没变，"
                                  "改动在别处。能量源边界已按新图重新计算",
                    })

        max_seq = 0
        for item in data.get("isolation_points", []):
            ref = item.get("ref", {})
            node_uuid = resolve(ref.get("stable_id"), ref.get("proteus_id"))
            edge = None
            if ref.get("edge"):
                stable_ends = ref.get("edge_stable") or [None] * len(ref["edge"])
                ends = [resolve(st, pid) for st, pid in zip(stable_ends, ref["edge"])]
                if all(ends) and topo.graph.has_edge(*ends):
                    edge = tuple(ends)

            spec = rules.method(item["method"]) or {}
            unresolved = ((spec.get("cuts") == "node"
                           and (ref.get("stable_id") or ref.get("proteus_id"))
                           and not node_uuid)
                          or (spec.get("cuts") == "edge" and ref.get("edge") and not edge))
            if unresolved:
                plan.load_warnings.append({
                    "severity": "blocking", "kind": "reference_unresolved",
                    "point_id": item["point_id"],
                    "detail": f"{item['point_id']}（{ref.get('tag') or ref.get('proteus_id')}）"
                              "在当前图纸中找不到对应元素——该元素可能已被删除或改型，"
                              "此隔离点的有效性必须人工重新确认",
                })

            extra_pids = ref.get("extra_proteus_ids") or []
            extra_stable = ref.get("extra_stable_ids") or [None] * len(extra_pids)
            extra = [u for u in (resolve(st, pid)
                                 for st, pid in zip(extra_stable, extra_pids)) if u]
            if len(extra) < len(extra_pids):
                plan.load_warnings.append({
                    "severity": "blocking", "kind": "reference_unresolved",
                    "point_id": item["point_id"],
                    "detail": f"{item['point_id']} 绑定的附加阀有 "
                              f"{len(extra_pids) - len(extra)} "
                              "台在当前图纸中找不到，该点的隔离等级需重新确认",
                })
            plan.add_point(Point(
                point_id=item["point_id"], method=item["method"],
                origin=item.get("origin", "manual"),
                domain=item.get("domain", "process"),
                component_type=item.get("component_type", ""),
                node_uuid=node_uuid, extra_nodes=extra, edge=edge,
                proteus_id=ref.get("proteus_id"), stable_id=ref.get("stable_id"),
                tag=ref.get("tag"), drawing_no=ref.get("drawing_no"),
                method_detail=item.get("method_detail", {}),
                reason=item.get("reason", ""),
                confidence=item.get("confidence", "medium"),
                field_verified=bool(item.get("field_verified")),
                resolves_issue=item.get("resolves_issue"),
                ref_unresolved=bool(unresolved),
            ), recompute=False)
            num = "".join(ch for ch in item["point_id"] if ch.isdigit())
            max_seq = max(max_seq, int(num) if num else 0)

        if changed_sids:
            for p in plan.points:
                nodes = [*plan.bound_nodes(p), *(p.edge or ())]
                hit = sorted({plan.topo.nodes[u].label() for u in nodes
                              if u in plan.topo.nodes
                              and plan.topo.nodes[u].stable_id in changed_sids})
                if hit and not p.ref_unresolved:
                    plan.load_warnings.append({
                        "severity": "blocking", "kind": "point_affected",
                        "point_id": p.point_id,
                        "detail": f"{p.point_id} 落在改过的 {'、'.join(hit)} 上，"
                                  "这一点是否还有效必须人工重新确认",
                    })

        plan._seq = max_seq
        plan.recompute()
        return plan
