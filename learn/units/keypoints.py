"""单元：隔离的几个要点（阶段三 能量隔离，依据 HSG 253）。

这类题的答案不是从图上算出来的，是 HSG 253 的原话。每个正确选项都挂着它所依据的原文句子（`quote`）和段号，
测试用 `tools/hsg253.py` 核对这句话确实在那一段里；顺序题按原文的章节目录核对。
"""
from __future__ import annotations

from .common import REVIEW, UNSURE_OPTION, _crop, _sample
from .overlay import note

KEY_CONCEPTS = [
    {"title": "装了隔离，不等于安全了",
     "body": "选好了隔离点和档次，还有几件事决定它靠不靠得住：图对不对、阀关没关严、压力泄干净没有、"
             "作业完怎么复位。HSG 253 第 21–38 页按「隔离的关键阶段」把这些一步步讲了。"},
    {"title": "图是起点",
     "body": "HSG 253 第 72 段把 P&ID 列为计划和实施隔离必需的参考资料之一，要随装置的每次改动更新。"
             "第 74 段说隔离要对照当前的 P&ID 检查；第 142 段说计划里要有「走现场」这一步，核对装置和 P&ID 一致。"
             "前两个阶段学的读图，在这里用上；但图和现场要互相核对，不能只信图。"},
    {"title": "这个单元的题怎么来的",
     "body": "前面的题答案是从图上算出来的；这个单元的答案是 HSG 253 的原话，每题讲解都注明段号。"
             "讲解只说原文说了什么，不把本工具的做法说成原文的规定。"},
]

# 第 21–38 页「隔离的关键阶段」的小节顺序（原文目录）
STAGES = ["识别危害", "评估风险、选隔离方法", "计划和准备设备", "安装隔离", "排放、放空、吹扫和冲洗",
          "测试和监控隔离是否有效", "装置复位"]


def build() -> dict:
    d, svg, full, by_tag = _sample()
    items = []

    def add(kind, tag, window, given, options, answer, why, para, quote):
        it = by_tag[tag]
        items.append({"id": f"k{len(items) + 1}", "kind": kind, "answer": answer, "at": (it.x, it.y),
                      "concepts": ["isolation.practice"], "para": para, "quote": quote,
                      "options": [{"key": k, "label": v} for k, v in options] + [UNSURE_OPTION], "why": why,
                      "svg": note(_crop(svg, full, it.x, it.y, window, 6.0), given, 30)})

    add("fail", "SB-201", (90.0, 60.0), ["设想：检修前在 SB-201 装上了盲板（积极隔离，I 档）。", "问：这样的隔离还会失败吗？"],
        [("never", "不会，装了盲板就万无一失"), ("can", "会，积极隔离也会失败，尤其在安装和复位的时候"),
         ("valve_only", "只有单阀隔离会失败，盲板不会")], "can",
        "HSG 253 第 109 段（第 24 页）原话：所有隔离方法都会失败，即使是积极隔离，尤其是在安装和装置复位的时候。"
        "人的失误是影响隔离可靠性的一个主要因素；隔离靠的不只是硬件，还有识别每个隔离点、锁定、证实和监控、"
        "控制整个作业的安排。", 109, "All isolation methods can fail (even positive isolations")
    add("pid", "V-201A", (90.0, 60.0), ["设想：拿着这张 P&ID 到现场，发现 V-201A 的位置和图上画的不一样。",
                                        "问：隔离方案该怎么办？"],
        [("trust_drawing", "以图为准，照图上的隔离点做"), ("trust_field", "以现场为准，图不用管"),
         ("reassess", "重新评估隔离要求，在更正后的图上确认，图要尽快正式修订")], "reassess",
        "HSG 253 第 74 段（第 18 页）原话：除了最简单的装置，隔离都应对照装置当前的 P&ID 检查，并标在一份合适的 P&ID 复印件上。"
        "如果当前的 P&ID 和现场不符，要重新评估隔离要求并在更正后的 P&ID 上确认，图要尽早正式修订、重新发布；"
        "还要想想别的 P&ID 是不是也要核对。", 74, "If the current P&ID does not match the installation")
    add("gauge", "V-201", (90.0, 60.0), ["设想：泄压后，V-201 上的压力表读数回到零。", "问：这能证明 V-201 里已经没有压力了吗？"],
        [("yes", "能，压力表回零就是泄干净了"),
         ("no", "不能，压力表能说明有压，不能证明完全泄压；打开前要用开口的放空确认")], "no",
        "HSG 253 第 172 段（第 36 页）原话：压力表可靠地指示有压力存在，但不能指示完全泄压；打开系统之前，"
        "要检查一个开着的放空口或针阀，最终确认压力为零。原文还说压力表一般只在量程中段读数准。",
        172, "pressure gauges are reliable indicators of the existence of pressure but not")
    add("confined", "T-201", (110.0, 120.0), ["设想：要进入塔 T-201 内部检修。", "问：能不能用附录 6 的选择工具定隔离档次？"],
        [("ok", "能，照表 D、F、G 查出来就行"),
         ("not", "不能，选择工具不适用于进入受限空间，这种情况应达到很高标准的积极隔离")], "not",
        "HSG 253 第 116 段（第 25 页）原话：选择工具不适用于进入受限空间、管道（pipeline）隔离、长期隔离，"
        "以及隔离失败可能造成灾难性后果的情况。第 97 段说，进入受限空间要通过物理断开（拆短管）或加插板，"
        "达到很高标准的积极隔离。", 116, "The selection tool is not intended to apply to: confined space")
    add("sbb", "V-208", (90.0, 60.0), ["设想：红圈管线里是有毒物料，有人提议只用单阀加排放（SBB）做最终隔离。",
                                       "问：HSG 253 怎么说？"],
        [("never", "绝对不允许用 SBB"), ("ok", "SBB 是 II 档，够用"),
         ("general", "一般不应这样用，只有风险评估证明可以接受时才用")], "general",
        "HSG 253 第 120 段（第 27 页）原话：一般来说，对含有危险物质的在线装置作业，不应把 SBB 作为最终隔离方法，"
        "但某些情况下用 SBB 是有道理的；只有风险评估表明可以接受时才用。注意原文说的是「一般不应」，不是「绝对不允许」。",
        120, "As a general rule you should not use SBB as a final isolation method")
    # 三条顺序直接写出来（词典要整条查），测试核对正确的那条就是 STAGES
    seq = "识别危害→评估风险、选隔离方法→计划和准备设备→安装隔离→排放、放空、吹扫和冲洗→测试和监控隔离是否有效→装置复位"
    wrong1 = "识别危害→评估风险、选隔离方法→计划和准备设备→排放、放空、吹扫和冲洗→安装隔离→测试和监控隔离是否有效→装置复位"
    wrong2 = "安装隔离→识别危害→评估风险、选隔离方法→计划和准备设备→排放、放空、吹扫和冲洗→测试和监控隔离是否有效→装置复位"
    add("stages", "P-201A", (90.0, 60.0), ["设想：要检修泵 P-201A。", "问：隔离的关键阶段按什么顺序？"],
        [("w1", wrong1), ("right", seq), ("w2", wrong2)], "right",
        "HSG 253「隔离的关键阶段」（第 21–38 页）的小节就是这个顺序：识别危害（第 22 页）、评估风险并选隔离方法（第 23 页）、"
        "计划和准备设备（第 31 页）、安装隔离（第 32 页，包括锁定隔离）、排放放空吹扫冲洗（第 34 页）、"
        "测试和监控隔离是否有效（第 35 页）、装置复位（第 38 页）。先关好、锁好，才泄压排放；排完再证实，然后才打开作业。",
        None, None)

    names = {}
    for it in items:
        for o in it["options"]:
            names.setdefault(o["key"], o["label"])
    return {"id": "keypoints", "title": "隔离的几个要点", "review": REVIEW, "concepts": KEY_CONCEPTS,
            "question": "按图上条件框里的情况，下面哪一句符合 HSG 253 的说法？", "options": None, "labels": names,
            "kinds": {"fail": "隔离会失败", "pid": "图和现场不符", "gauge": "压力表", "confined": "受限空间",
                      "sbb": "单阀加排放", "stages": "关键阶段的顺序"},
            "takeaway": "隔离都会失败，所以要一步步做：对照当前的图、关好锁好、泄压排放、用开口的放空证实、作业完复位。"
                        "选择工具有不管的情况，SBB 一般不用于危险物质。",
            "allright": "全部答对。最后一个单元：在图上自己选隔离点，再和算法的方案对比。",
            "items": items}
