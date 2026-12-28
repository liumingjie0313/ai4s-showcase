"""阶段四《实习实务学习复盘笔记》生成器：全链路资产汇聚与在线/离线复盘。"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, Callable

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.legal_memo_engine import (
        LEGAL_MEMOS_DIR_NAME,
        MemoContext,
        MemoError,
        MemoSection,
        assemble_memo_context,
        validate_document_sections,
    )
    from src.utils import (
        APP_ROOT,
        CASES_ROOT,
        REVIEW_DIR_NAME,
        atomic_write_text,
        is_system_junk_name,
        safe_read_text,
    )
else:
    from .legal_memo_engine import (
        LEGAL_MEMOS_DIR_NAME,
        MemoContext,
        MemoError,
        MemoSection,
        assemble_memo_context,
        validate_document_sections,
    )
    from .utils import (
        APP_ROOT,
        CASES_ROOT,
        REVIEW_DIR_NAME,
        atomic_write_text,
        is_system_junk_name,
        safe_read_text,
    )

STUDY_NOTE_PREFIX = "实务学习复盘笔记"
STUDY_TITLES = (
    "【一、 案件全景与法律关系画像】",
    "【二、 关键“病灶”定位与证据链攻防复盘】",
    "【三、 实体法与程序法风险复盘】",
    "【四、 同类案件“接收材料首日”标准化取证清单（实务 SOP 沉淀）】",
    "【五、 关联法条与学术/类案延伸检索指引】",
)

RELATIONSHIP_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("买卖/货款给付关系线索", ("买卖", "货款", "供货", "交货", "验收")),
    ("服务/承揽合同履行线索", ("服务", "承揽", "项目", "交付", "尾款")),
    ("借款/还款关系线索", ("借款", "借条", "还款", "本金", "利息")),
    ("租赁合同关系线索", ("租赁", "租金", "出租", "承租")),
    ("建设工程施工合同线索", ("工程", "施工", "竣工", "结算", "签证")),
    ("合作/合伙经营线索", ("合作", "合伙", "投资", "分红")),
)

DIMENSION_LESSONS = {
    "contract_conduct_divergence": (
        "书面合同与实际履行是否发生变更",
        "重点复盘合同变更是否采用书面形式、聊天中的口头变更能否构成协商一致、"
        "个人账户或第三方代收代付能否产生清偿效力，以及实际履行与合同文本冲突时的证据优先级。",
    ),
    "temporal_anomalies": (
        "时间轴断点、催告与诉讼时效",
        "重点复盘长静默是否伴随权利不行使、是否存在催告或义务人同意履行、"
        "月度集中沟通是否对应争议升级，并形成“日期—行为—时效效果”的三栏核对法。",
    ),
    "actor_authority_drift": (
        "主体身份、职务代理与表见代理",
        "重点复盘经办人离职后的行为外观、负责人承诺是否超越权限、相对人是否善意，"
        "以及关联公司或个人代收代付是否造成主体混同。",
    ),
    "tone_inflection": (
        "措辞拐点、通知送达与自认风险",
        "重点复盘首次对抗措辞出现前后的通知、抗辩、拒收或律师函，识别可能构成自认、"
        "权利主张、履行催告或争议升级的语句，并核对送达载体。",
    ),
    "missing_evidence_link": (
        "幽灵证据、原件核对与举证责任",
        "重点复盘聊天提及但库内缺失的补充协议、承诺函、寄送和签收凭证，"
        "训练从主张责任、举证责任、证据提出责任三层定位真正缺口。",
    ),
}

LEGAL_RESEARCH_INDEX: tuple[dict[str, Any], ...] = (
    {
        "citation": "《中华人民共和国民法典》第一百七十条",
        "topic": "职务代理：工作人员职权范围内行为的效力，以及职权限制不得对抗善意相对人",
        "dimensions": ("actor_authority_drift",),
    },
    {
        "citation": "《中华人民共和国民法典》第一百七十二条",
        "topic": "表见代理：无代理权、超越代理权或代理权终止后相对人有理由相信有代理权",
        "dimensions": ("actor_authority_drift", "contract_conduct_divergence"),
    },
    {
        "citation": "《中华人民共和国民法典》第一百八十八条",
        "topic": "三年普通诉讼时效、起算点与二十年最长保护期间",
        "dimensions": ("temporal_anomalies",),
    },
    {
        "citation": "《中华人民共和国民法典》第一百九十五条",
        "topic": "诉讼时效中断：提出履行请求、同意履行、起诉或仲裁等情形",
        "dimensions": ("temporal_anomalies",),
    },
    {
        "citation": "《中华人民共和国民法典》第四百六十九条",
        "topic": "合同形式与数据电文视为书面形式",
        "dimensions": ("contract_conduct_divergence", "missing_evidence_link"),
    },
    {
        "citation": "《中华人民共和国民法典》第五百零九条",
        "topic": "全面履行、诚信原则及通知、协助、保密等附随义务",
        "dimensions": ("contract_conduct_divergence", "tone_inflection"),
    },
    {
        "citation": "《中华人民共和国民法典》第五百四十三条",
        "topic": "当事人协商一致可以变更合同",
        "dimensions": ("contract_conduct_divergence",),
    },
    {
        "citation": "《中华人民共和国民法典》第五百七十七条",
        "topic": "不履行合同义务或履行不符合约定的违约责任形态",
        "dimensions": ("contract_conduct_divergence", "tone_inflection"),
    },
)

PROCEDURAL_RESEARCH_INDEX = (
    (
        "《中华人民共和国民事诉讼法》证据章",
        "重点检索证据种类、当事人举证责任、法院调查收集证据、质证与电子数据审查规则。",
    ),
    (
        "《最高人民法院关于适用〈中华人民共和国民事诉讼法〉的解释》",
        "重点检索证据保全、电子数据、举证期限、逾期举证、送达和管辖规则。",
    ),
    (
        "《最高人民法院关于民事诉讼证据的若干规定》",
        "重点检索电子数据范围与原件核对、自认、举证责任分配、鉴定和书证提出命令。",
    ),
    (
        "《最高人民法院关于适用〈中华人民共和国民法典〉合同编通则若干问题的解释》",
        "重点检索合同解释、交易习惯、合同变更、履行抗辩、违约责任和损失认定规则。",
    ),
)

RESEARCH_KEYWORDS_BY_DIMENSION = {
    "contract_conduct_divergence": ("合同变更", "实际履行", "个人账户", "代收代付"),
    "temporal_anomalies": ("诉讼时效中断", "催告", "长期沉默", "履行期限"),
    "actor_authority_drift": ("表见代理", "职务代理", "人格混同", "越权代表"),
    "tone_inflection": ("律师函", "自认", "合同解除通知", "送达"),
    "missing_evidence_link": ("电子数据原件", "书证提出命令", "举证责任", "补充协议"),
}


class StudyNoteError(RuntimeError):
    """复盘资产读取、模型调用或文件输出失败时的中文错误。"""


@dataclass
class StudyAssets:
    case_name: str
    memo_context: MemoContext
    red_flags_report: dict[str, Any]
    latest_memo_path: Path | None
    latest_memo_text: str
    memo_title: str
    memo_mode: str
    memo_headings: list[str]
    memo_insights: list[str]
    warnings: list[str] = field(default_factory=list)


@dataclass
class StudyNoteResult:
    note_path: Path
    mode: str
    mode_label: str
    section_count: int
    citation_count: int
    used_event_ids: list[str]
    latest_memo_path: Path | None
    warnings: list[str]


_DETECTIVE_MODULE: ModuleType | None = None


def _now_local() -> datetime:
    return datetime.now().replace(microsecond=0)


def _load_detective_module() -> ModuleType:
    global _DETECTIVE_MODULE
    if _DETECTIVE_MODULE is not None:
        return _DETECTIVE_MODULE
    module_name = "src.stage4_detective_runtime"
    if module_name in sys.modules:
        _DETECTIVE_MODULE = sys.modules[module_name]
        return _DETECTIVE_MODULE
    script_path = Path(__file__).resolve().parent / "03_anomaly_detective.py"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise StudyNoteError("无法载入阶段二侦查模块，不能读取模型配置。")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    _DETECTIVE_MODULE = module
    return module


def _read_red_flags_report(case_dir: Path) -> tuple[dict[str, Any], list[str]]:
    path = case_dir / "02_structured_data" / "red_flags.json"
    if not path.exists():
        return (
            {
                "flags": [],
                "engine_mode": "not_run",
                "local_radar": {
                    "monthly_counts": [],
                    "bursts": [],
                    "silence_breaks": [],
                    "event_heat": {},
                    "hot_windows": [],
                },
            },
            ["未找到 red_flags.json，本次复盘仅使用事件、星标、批注和法律文书资产。"],
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise StudyNoteError("red_flags.json 无法读取或已损坏，请先重新运行菜单 [3]。") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("flags"), list):
        raise StudyNoteError("red_flags.json 结构不正确，请先重新运行菜单 [3]。")
    return payload, []


def find_latest_legal_memo(case_dir: Path) -> Path | None:
    """按修改时间和文件名选取 04_legal_memos 下最新法律文书。"""

    memo_dir = case_dir / LEGAL_MEMOS_DIR_NAME
    if not memo_dir.is_dir() or memo_dir.is_symlink():
        return None
    candidates: list[Path] = []
    for path in memo_dir.iterdir():
        if (
            path.is_file()
            and not path.is_symlink()
            and not is_system_junk_name(path.name)
            and path.suffix.casefold() in {".md", ".docx"}
        ):
            candidates.append(path)
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda item: (
            item.stat().st_mtime_ns,
            item.stem,
            1 if item.suffix.casefold() == ".md" else 0,
        ),
    )


def read_legal_memo_text(path: Path, max_chars: int = 9000) -> str:
    """读取最新 Markdown/DOCX 法律文书并转为适合复盘摘要的纯文本。"""

    suffix = path.suffix.casefold()
    if suffix == ".md":
        text = safe_read_text(path)
    elif suffix == ".docx":
        try:
            from docx import Document

            document = Document(str(path))
            paragraphs = [
                paragraph for paragraph in document.paragraphs if paragraph.text.strip()
            ]
            first_heading_index = next(
                (
                    index
                    for index, paragraph in enumerate(paragraphs)
                    if str(paragraph.style.name).startswith("Heading")
                ),
                len(paragraphs),
            )
            title_candidates = [
                paragraph.text.strip()
                for paragraph in paragraphs[:first_heading_index]
                if paragraph.text.strip() != "案件法律分析文书"
            ]
            title_text = title_candidates[0] if title_candidates else path.stem
            normalized_lines = [f"# {title_text}", ""]
            for table in document.tables:
                for row in table.rows:
                    if len(row.cells) >= 2:
                        label = row.cells[0].text.strip()
                        value = row.cells[1].text.strip()
                        if label and value:
                            normalized_lines.append(f"> **{label}：** {value}")
            normalized_lines.append("")
            skipped_title = False
            for paragraph in paragraphs:
                paragraph_text = paragraph.text.strip()
                if paragraph_text == "案件法律分析文书":
                    continue
                if paragraph_text == title_text and not skipped_title:
                    skipped_title = True
                    continue
                style_name = str(paragraph.style.name)
                heading_match = re.search(r"(?:Heading|标题)\s*([1-9])", style_name, flags=re.I)
                if heading_match:
                    level = min(6, int(heading_match.group(1)) + 1)
                    normalized_lines.extend(["", f"{'#' * level} {paragraph_text}", ""])
                elif paragraph_text.startswith("文书说明："):
                    normalized_lines.append(f"> {paragraph_text}")
                else:
                    normalized_lines.append(paragraph_text)
            text = "\n".join(normalized_lines)
        except Exception as exc:
            raise StudyNoteError("最新法律分析 DOCX 无法读取，请确认文件完整。") from exc
    else:
        return ""
    compact = re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1].rstrip() + "…"


def _strip_memo_metadata(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        if line.strip().startswith("> **案件：**"):
            continue
        if line.strip().startswith("> **使用模板：**"):
            continue
        if line.strip().startswith("> **生成时间：**"):
            continue
        if line.strip().startswith("> **生成模式：**"):
            continue
        lines.append(line)
    return "\n".join(lines)


def summarize_legal_memo(path: Path | None, text: str) -> tuple[str, str, list[str], list[str]]:
    """提取法律文书标题、模式、章节和可用于复盘提示的观点句。"""

    if path is None or not text:
        return "", "", [], []
    title = ""
    mode = ""
    headings: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and not title:
            title = stripped[2:].strip()
        heading_matched = re.match(r"^#{2,6}\s+(.+)$", stripped)
        if heading_matched:
            heading_text = heading_matched.group(1).strip()
            if not heading_text.startswith("编排与校验提示"):
                headings.append(heading_text)
        if "生成模式" in stripped and not mode:
            mode = re.sub(r"^[>*\s]+|[*#]+", "", stripped)
            mode = re.sub(r"^生成模式[：:]\s*", "", mode).strip()
    cleaned = _strip_memo_metadata(text)
    insights: list[str] = []
    for block in re.split(r"\n\s*\n", cleaned):
        stripped = block.strip()
        if (
            not stripped
            or stripped.startswith(("#", ">", "```"))
            or "编排与校验提示" in stripped
        ):
            continue
        plain = re.sub(r"\[证据索引:[^\]]+\]", "", stripped)
        plain = re.sub(r"[*_`]+", "", plain).strip()
        if 22 <= len(plain) <= 260 and plain not in insights:
            insights.append(plain)
        if len(insights) >= 4:
            break
    return title or path.stem, mode or "未标注", headings, insights


def assemble_study_assets(
    case_dir: Path,
    *,
    log_callback: Callable[[str], None] = print,
) -> StudyAssets:
    """同步最新批注并汇总事件、病灶与最新法律文书。"""

    case_dir = case_dir.resolve()
    warnings: list[str] = []
    try:
        memo_context = assemble_memo_context(
            case_dir,
            app_root=APP_ROOT,
            log_callback=log_callback,
        )
    except MemoError as exc:
        raise StudyNoteError(str(exc)) from exc
    red_flags_report, flag_warnings = _read_red_flags_report(case_dir)
    warnings.extend(flag_warnings)
    latest_memo_path = find_latest_legal_memo(case_dir)
    latest_memo_text = ""
    memo_title = ""
    memo_mode = ""
    memo_headings: list[str] = []
    memo_insights: list[str] = []
    if latest_memo_path is not None:
        latest_memo_text = read_legal_memo_text(latest_memo_path)
        memo_title, memo_mode, memo_headings, memo_insights = summarize_legal_memo(
            latest_memo_path,
            latest_memo_text,
        )
        log_callback(
            f"关联最新法律文书：{latest_memo_path.name}（{memo_mode}，"
            f"识别章节 {len(memo_headings)} 个）。"
        )
    else:
        warnings.append(
            "尚未发现 04_legal_memos 下的法律分析报告，本次复盘不包含文书成果回看。"
        )
        log_callback(f"提示：{warnings[-1]}")
    return StudyAssets(
        case_name=case_dir.name,
        memo_context=memo_context,
        red_flags_report=red_flags_report,
        latest_memo_path=latest_memo_path,
        latest_memo_text=latest_memo_text,
        memo_title=memo_title,
        memo_mode=memo_mode,
        memo_headings=memo_headings,
        memo_insights=memo_insights,
        warnings=warnings,
    )


def _tags_for_ids(context: MemoContext, event_ids: list[str], limit: int = 10) -> str:
    tags: list[str] = []
    for event_id in event_ids:
        tag = context.evidence_tags.get(event_id)
        if tag and tag not in tags:
            tags.append(tag)
        if len(tags) >= limit:
            break
    if not tags:
        tags = [
            context.evidence_tags[event["event_id"]]
            for event in _key_events(context, 2)
        ]
    return " ".join(tags)


def _flag_tags_for(context: MemoContext, flag: dict[str, Any], limit: int = 10) -> str:
    return _tags_for_ids(
        context,
        [
            event_id
            for event_id in flag.get("related_event_ids", [])
            if isinstance(event_id, str) and event_id in context.evidence_tags
        ],
        limit=limit,
    )


def _key_events(context: MemoContext, limit: int = 4) -> list[dict[str, Any]]:
    ordered: list[dict[str, Any]] = []
    ordered_ids: set[str] = set()

    def add(event: dict[str, Any]) -> None:
        if event["event_id"] not in ordered_ids:
            ordered_ids.add(event["event_id"])
            ordered.append(event)

    for event in context.starred_events:
        add(event)
    flag_ids = {
        event_id
        for flag in context.flags
        for event_id in flag.get("related_event_ids", [])
    }
    for event in context.timeline_events:
        if event["event_id"] in flag_ids:
            add(event)
    ranked = sorted(
        context.timeline_events,
        key=lambda item: (
            -float(context.heat_by_event.get(item["event_id"], {}).get("heat_score", 0.0)),
            item["timestamp"],
        ),
    )
    for event in ranked:
        add(event)
    return ordered[:limit] or context.timeline_events[:1]


def _flags_for_dimension(context: MemoContext, dimension_id: str) -> list[dict[str, Any]]:
    return [flag for flag in context.flags if flag.get("dimension") == dimension_id]


def _excerpt(text: str, limit: int = 150) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _relationship_profile(assets: StudyAssets) -> tuple[str, list[dict[str, Any]]]:
    context = assets.memo_context
    best_label = ""
    best_events: list[dict[str, Any]] = []
    best_score = 0
    for label, terms in RELATIONSHIP_KEYWORDS:
        matched = [
            event
            for event in context.events
            if any(term in event["content"] for term in terms)
        ]
        score = len(matched)
        if score > best_score:
            best_label = label
            best_events = matched
            best_score = score
    if best_label:
        return best_label, best_events[:4]
    contract_events = [
        event
        for event in context.timeline_events
        if context.heat_by_event.get(event["event_id"], {}).get("contract_clause")
    ]
    return "民商事合同履行或财产性争议线索（最终案由待结合合同与诉状确认）", (
        contract_events[:4] or _key_events(context, 3)
    )


def _proof_purpose_for_flag(flag: dict[str, Any]) -> str:
    dimension = str(flag.get("dimension", ""))
    return {
        "contract_conduct_divergence": "拆解书面条款、实际履行、口头变更与收付款主体之间的证明冲突。",
        "temporal_anomalies": "固定关键时间节点，评估催告、时效中断、履行宽限和争议升级。",
        "actor_authority_drift": "证明或反驳职务代理、表见代理、越权承诺及主体混同。",
        "tone_inflection": "识别通知、抗辩、自认或拒绝履行的表达，核对形成时间与送达。",
        "missing_evidence_link": "定位仅有转述而无原件的证据缺口，分配主张责任与举证责任。",
    }.get(dimension, "围绕争议构成要件核对事实、形成时间和证明目的。")


def _proof_purpose_for_event(event: dict[str, Any]) -> str:
    content = event["content"]
    if any(term in content for term in ("账户", "转账", "付款", "尾款", "收款", "发票")):
        return "核对付款义务、实际收付款路径及款项性质。"
    if any(term in content for term in ("补充协议", "寄出", "签收", "邮寄", "回执")):
        return "核对书面变更是否形成、原件是否交付及通知送达事实。"
    if any(term in content for term in ("离职", "负责人", "授权", "承诺", "减免")):
        return "核对行为人的身份、授权边界及相对人合理信赖。"
    if any(term in content for term in ("异议", "整改", "律师函", "解除", "违约")):
        return "固定争议升级、权利主张或协商转折的时间点。"
    return "还原合同履行或意思表示形成过程，验证时间轴连续性。"


def _build_section_one(assets: StudyAssets) -> str:
    context = assets.memo_context
    first = context.timeline_events[0]
    last = context.timeline_events[-1]
    relationship_label, relationship_events = _relationship_profile(assets)
    severity_counts = Counter(str(flag.get("severity", "")) for flag in context.flags)
    dimension_counts = Counter(str(flag.get("dimension", "")) for flag in context.flags)
    relationship_tags = _tags_for_ids(
        context,
        [event["event_id"] for event in relationship_events],
        4,
    )
    range_tags = _tags_for_ids(context, [first["event_id"], last["event_id"]], 2)
    blocks = [
        f"- **全链路资产盘点**：复盘覆盖结构化事件 **{len(context.events)}** 条、星标事件 "
        f"**{len(context.starred_events)}** 条、病灶警报 **{len(context.flags)}** 条、"
        f"手动关联 **{len(context.manual_links)}** 条。{range_tags}",
        f"- **法律关系初步画像**：依据事件正文中的高频交易与履行词汇，本案呈现“{relationship_label}”。"
        f"该画像仅用于复盘归档，不等于最终案由或合同定性，仍需结合诉状、合同名称与主体登记确认。{relationship_tags}",
        f"- **时间跨度特征**：关键时间轴从 **{first['timestamp']}** 延伸至 **{last['timestamp']}**；"
        f"当前病灶以高风险 {severity_counts.get('high', 0)} 条、中风险 {severity_counts.get('medium', 0)} 条、"
        f"低风险 {severity_counts.get('low', 0)} 条分布，覆盖 {len(dimension_counts)} 个侦查维度。{range_tags}",
    ]

    claim_hypotheses: list[str] = []
    if _flags_for_dimension(context, "contract_conduct_divergence"):
        claim_hypotheses.append("围绕合同约定、实际履行背离和价款/给付请求审查违约责任")
    if _flags_for_dimension(context, "actor_authority_drift"):
        claim_hypotheses.append("预演授权不足、越权承诺、表见代理或主体混同抗辩")
    if _flags_for_dimension(context, "missing_evidence_link"):
        claim_hypotheses.append("以补充协议与送达/签收原件补强待证事实或质疑对方举证")
    if _flags_for_dimension(context, "temporal_anomalies"):
        claim_hypotheses.append("用催告、同意履行或起诉时间核对诉讼时效及损失止损")
    if not claim_hypotheses:
        claim_hypotheses.append("沿合同成立、履行、违约、损失与因果关系逐项列出请求与抗辩")
    request_tags = _tags_for_ids(
        context,
        [
            event_id
            for flag in context.flags[:4]
            for event_id in flag.get("related_event_ids", [])
            if isinstance(event_id, str)
        ],
        8,
    )
    blocks.append(
        "- **核心请求/抗辩预演**：" + "；".join(claim_hypotheses) + "。以上是复盘用思路树，"
        f"不是最终诉讼请求或抗辩意见。{request_tags}"
    )

    if assets.latest_memo_path is not None:
        memo_headings = "、".join(assets.memo_headings[:6]) or "已生成章节"
        memo_insights = "；".join(
            _excerpt(item, 120).rstrip("。；;.") for item in assets.memo_insights[:2]
        ) or "法律文书未提取到独立观点摘要句"
        blocks.append(
            f"- **法律文书成果回看**：最新法律文书为《{assets.latest_memo_path.name}》，标题为"
            f"“{assets.memo_title}”，生成模式为“{assets.memo_mode}”，文书节选中识别到 {len(assets.memo_headings)} 个章节"
            f"（包括 {memo_headings}）。观点摘要回看：{memo_insights}。"
            "复盘时应检查事件事实如何经索引进入章节，以及哪些事实仍留在待核实区。"
            + _tags_for_ids(context, [first["event_id"]], 1)
        )
    else:
        blocks.append(
            "- **法律文书成果回看**：当前尚未发现 04_legal_memos 下的法律分析报告，"
            f"本次复盘仅覆盖材料清洗、病灶侦查和人工标记阶段。{range_tags}"
        )
    return "\n\n".join(blocks)


def _build_section_two(assets: StudyAssets) -> str:
    context = assets.memo_context
    priority_tag = _tags_for_ids(
        context,
        [event["event_id"] for event in context.starred_events[:4]]
        or [event["event_id"] for event in _key_events(context, 3)],
        6,
    )
    blocks = [
        "- **锁定破局点的方法复盘**：先看律师星标、批注和手动关联，再用五维病灶警报定位冲突，"
        "最后回到合同条款、高热度事件和原始载体验证。人工标记优先于纯词频排序，避免被大量重复聊天淹没。"
        + priority_tag
    ]
    for event in context.starred_events[:10]:
        note = event["manual_note"].strip() or "律师已在工作台标为星标，但未填写进一步说明"
        blocks.append(
            f"- **星标核心证据 {event['event_id']}**：{_excerpt(event['content'], 180)} "
            f"律师批注：“{_excerpt(note, 140)}”；证明目的：{_proof_purpose_for_event(event)}"
            f"{context.evidence_tags[event['event_id']]}"
        )
    for link in context.manual_links:
        event = context.event_by_id.get(link["event_id"])
        if event is None:
            continue
        source_name = PurePosixPath(link["relative_path"]).name
        label = link.get("label") or "补充关联"
        note = link.get("note") or "未填写补充说明"
        blocks.append(
            f"- **手动关联证据｜{source_name}**：律师将《{source_name}》关联至事件 "
            f"{event['event_id']}（标签：{label}；说明：{_excerpt(note, 160)}）。"
            f"证明目的：{_proof_purpose_for_event(event)}"
            f"{context.evidence_tags[event['event_id']]}"
        )
    severity_label = {"high": "高", "medium": "中", "low": "低"}
    for index, flag in enumerate(context.flags[:12], start=1):
        tags_text = _flag_tags_for(context, flag, 8)
        blocks.append(
            f"- **病灶拆解 {index}｜{severity_label.get(flag.get('severity'), '风险')}｜"
            f"{flag.get('title', '未命名病灶')}**：{_excerpt(str(flag.get('summary', '')), 220)} "
            f"证明目的拆解：{_proof_purpose_for_flag(flag)} "
            f"证据落点：{', '.join(flag.get('related_event_ids', [])[:8])}。{tags_text}"
        )
    if not context.flags and not context.starred_events:
        for event in _key_events(context, 4):
            blocks.append(
                f"- **高热/合同证据锚点 {event['event_id']}**：{_excerpt(event['content'], 180)} "
                f"证明目的：{_proof_purpose_for_event(event)} {context.evidence_tags[event['event_id']]}"
            )
    return "\n\n".join(blocks)


def _build_section_three(assets: StudyAssets) -> str:
    context = assets.memo_context
    key_tags = _tags_for_ids(
        context,
        [event["event_id"] for event in _key_events(context, 3)],
        3,
    )
    blocks: list[str] = []
    for dimension_id, (title, lesson) in DIMENSION_LESSONS.items():
        flags = _flags_for_dimension(context, dimension_id)
        if flags:
            flag = flags[0]
            blocks.append(
                f"- **{title}**：本案已触发 {len(flags)} 条相关警报，代表性问题为“{flag.get('title', '')}”。"
                f"{lesson} 复盘时要区分规则警报、证据事实与待核实推测。{_flag_tags_for(context, flag, 8)}"
            )
        else:
            blocks.append(
                f"- **{title}**：本次规则未触发专门警报，但同类案件仍应复核。{lesson} {key_tags}"
            )

    source_counts = Counter(event["source_type"] for event in context.events)
    digital_events = [
        event
        for event in context.events
        if event["source_type"] in {"chat_docx", "image_ocr", "video_ocr", "audio", "other"}
    ]
    electronic_tags = _tags_for_ids(
        context,
        [event["event_id"] for event in digital_events[:4]],
        4,
    )
    blocks.append(
        "- **程序法复盘——电子数据固定**：本案事件来源分布为 "
        + "、".join(f"{key} {value} 条" for key, value in sorted(source_counts.items()))
        + "。聊天、截图、录屏和音频均可能存在真实性、完整性、剪辑及原始载体演示问题，"
        f"应保存原始设备、原始导出文件、哈希与提取流程说明。{electronic_tags}"
    )
    missing_flags = _flags_for_dimension(context, "missing_evidence_link")
    if missing_flags:
        gap_tags = _tags_for_ids(
            context,
            [
                event_id
                for flag in missing_flags[:3]
                for event_id in flag.get("related_event_ids", [])
            ],
            6,
        )
        blocks.append(
            f"- **程序法复盘——举证责任与提出责任**：已识别 {len(missing_flags)} 项幽灵证据线索。"
            "主张积极事实的一方需准备原件，控制书证或电子载体的一方可能需要回应法院要求；"
            f"仅有转述不能替代原件核对，应在举证期限内说明无法提供原件的理由并申请调取。{gap_tags}"
        )
    else:
        blocks.append(
            "- **程序法复盘——举证责任与提出责任**：尚未出现明确幽灵证据警报，但仍应建立"
            f"“待证事实—证据名称—原件持有人—提交期限”台账，防止庭审时临时补证。{key_tags}"
        )
    jurisdiction_events = [
        event
        for event in context.events
        if any(term in event["content"] for term in ("争议解决", "管辖", "仲裁", "法院"))
    ]
    if jurisdiction_events:
        blocks.append(
            "- **程序法复盘——争议解决条款**：材料中出现管辖、仲裁或争议解决约定信号，"
            "接案时应核对条款效力、送达地址、签约主体及是否属于仲裁前置范围，避免在错误的争议解决机构启动程序。"
            + _tags_for_ids(context, [event["event_id"] for event in jurisdiction_events[:3]], 3)
        )
    else:
        blocks.append(
            "- **程序法复盘——争议解决条款**：当前事件文本未识别到明确争议解决条款，"
            f"不得据此推定没有管辖或仲裁约定，必须回看合同原件和补充协议。{key_tags}"
        )
    return "\n\n".join(blocks)


def _build_section_four(assets: StudyAssets) -> str:
    context = assets.memo_context
    key_tags = _tags_for_ids(
        context,
        [event["event_id"] for event in _key_events(context, 3)],
        3,
    )
    missing_flags = _flags_for_dimension(context, "missing_evidence_link")
    authority_flags = _flags_for_dimension(context, "actor_authority_drift")
    conduct_flags = _flags_for_dimension(context, "contract_conduct_divergence")
    temporal_flags = _flags_for_dimension(context, "temporal_anomalies")
    contract_events = [
        event
        for event in context.events
        if context.heat_by_event.get(event["event_id"], {}).get("contract_clause")
    ]
    payment_events = [
        event
        for event in context.events
        if any(term in event["content"] for term in ("付款", "转账", "收款", "账户", "发票", "对账"))
    ]

    def combined_tags(flags: list[dict[str, Any]], events: list[dict[str, Any]]) -> str:
        ids = [
            event_id
            for flag in flags[:5]
            for event_id in flag.get("related_event_ids", [])
            if isinstance(event_id, str)
        ] + [event["event_id"] for event in events[:3]]
        return _tags_for_ids(context, ids, 8)

    blocks = [
        "- [ ] **合同与补充协议原件**：收取完整合同、附件、补充协议、变更单、承诺函及签章页，"
        f"核对签约主体、付款/交付/违约/解除/争议解决条款。本案合同信号 {len(contract_events)} 条。"
        + combined_tags([], contract_events or _key_events(context, 2)),
        "- [ ] **主体与授权材料**：收取营业执照/身份证明、法定代表人身份证明、授权委托书、"
        "经办人任职与离职记录、印章使用记录、关联公司关系图，重点识别个人代收代付和越权承诺。"
        + combined_tags(authority_flags, _key_events(context, 2)),
        "- [ ] **付款、收款与结算材料**：收取银行流水、支付平台原始账单、收据、发票、对账单、"
        "结算确认与退款凭证，逐笔标注付款人、收款人、用途和对应合同义务。"
        + combined_tags(conduct_flags, payment_events or _key_events(context, 2)),
        "- [ ] **交付与履行证据**：收取送货单、验收单、服务成果、工作记录、签收记录、"
        "沟通确认及质量异议材料，建立时间、义务、履行结果对照表。"
        + combined_tags([], payment_events[:2] + _key_events(context, 2)),
        "- [ ] **聊天与电子数据原始载体**：第一天确认微信/企业微信导出方式、原始设备、"
        "账号主体、文件哈希、录屏及语音转写底稿，避免只保存二次截图。"
        + combined_tags([], _key_events(context, 3)),
        "- [ ] **催告、异议与送达凭证**：收取催款函、律师函、解除通知、邮寄单、签收轨迹、"
        "电子邮件退信和对方回执，标记首次对抗措辞与权利主张日期。"
        + combined_tags(temporal_flags + missing_flags, _key_events(context, 2)),
    ]
    radar = assets.red_flags_report.get("local_radar", {})
    if isinstance(radar, dict):
        silence_breaks = radar.get("silence_breaks", [])
        if isinstance(silence_breaks, list):
            for item in silence_breaks[:3]:
                if not isinstance(item, dict):
                    continue
                before_id = item.get("before_event_id")
                after_id = item.get("after_event_id")
                if before_id in context.evidence_tags and after_id in context.evidence_tags:
                    blocks.append(
                        f"- [ ] **重点核查长静默节点**：{item.get('start_time')} 至 {item.get('end_time')}，"
                        f"间隔约 {item.get('gap_days')} 天；首日应追问期间是否有口头催告、对账、"
                        "部分履行、同意履行或更换联系人。"
                        + _tags_for_ids(context, [before_id, after_id], 2)
                    )
        bursts = radar.get("bursts", [])
        if isinstance(bursts, list):
            for item in bursts[:2]:
                if not isinstance(item, dict):
                    continue
                burst_ids = [
                    event_id
                    for event_id in item.get("event_ids", [])
                    if isinstance(event_id, str) and event_id in context.evidence_tags
                ]
                if burst_ids:
                    blocks.append(
                        f"- [ ] **重点核查异常爆发月份 {item.get('month')}**：该月事件 {item.get('count')} 条，"
                        f"约为月均的 {item.get('ratio')} 倍；应集中核对该月附件、会议、通知及撤回/更正消息。"
                        + _tags_for_ids(context, burst_ids, 8)
                    )
    first_tone = _flags_for_dimension(context, "tone_inflection")
    if first_tone:
        blocks.append(
            f"- [ ] **首日标记对抗拐点**：记录首次异议、整改、拒签、律师函或解除措辞的日期、"
            f"发言账号、原始载体与送达方式。{_flag_tags_for(context, first_tone[0], 6)}"
        )
    return "\n\n".join(blocks)


def _build_section_five(assets: StudyAssets) -> str:
    context = assets.memo_context
    triggered_dimensions = {str(flag.get("dimension", "")) for flag in context.flags}
    ordered_dimensions = [
        dimension_id
        for dimension_id in DIMENSION_LESSONS
        if dimension_id in triggered_dimensions
    ]
    key_tags = _tags_for_ids(
        context,
        [event["event_id"] for event in _key_events(context, 3)],
        3,
    )
    blocks = [
        "- **索引使用说明**：下列实体法条文索引已按统一现行文本核验，用于实习复盘和后续检索起点；"
        "正式引用前仍应核对最新沿革、构成要件、司法解释和案件适用时点。"
        + key_tags
    ]
    for item in LEGAL_RESEARCH_INDEX:
        related_dimensions = set(item["dimensions"])
        related_flags = [
            flag
            for flag in context.flags
            if flag.get("dimension") in related_dimensions
        ]
        if related_flags:
            tags_text = _flag_tags_for(context, related_flags[0], 4)
            relevance = f"本案关联度高（已触发 {len(related_flags)} 条相关病灶）"
        else:
            tags_text = key_tags
            relevance = "本案未触发对应病灶，作为同类案件备查"
        blocks.append(
            f"- **{item['citation']}｜{item['topic']}**：{relevance}。{tags_text}"
        )
    for citation, topic in PROCEDURAL_RESEARCH_INDEX:
        blocks.append(f"- **{citation}**：{topic} 结合本案证据载体和举证期限形成检索笔记。{key_tags}")

    relationship_label, relationship_events = _relationship_profile(assets)
    keywords: list[str] = []
    for keyword_index in range(4):
        for dimension_id in ordered_dimensions:
            dimension_keywords = RESEARCH_KEYWORDS_BY_DIMENSION.get(dimension_id, ())
            if keyword_index < len(dimension_keywords):
                keywords.append(dimension_keywords[keyword_index])
    keywords.extend(["民商事合同", "证据链"])
    deduplicated_keywords = list(dict.fromkeys(keywords))[:20]
    relation_tags = _tags_for_ids(
        context,
        [event["event_id"] for event in relationship_events[:3]],
        3,
    )
    blocks.append(
        f"- **类案检索关键词建议**：以“{relationship_label}”为主线，组合使用 "
        + "、".join(deduplicated_keywords)
        + "；建议按案由、争议焦点、裁判层级和审理年度筛选，并记录检索日期与筛选条件。"
        + relation_tags
    )
    doctrine_prompts = [
        (
            "合同变更与禁反言",
            "书面变更要求下，实际履行和双方接受程度何时足以证明合同已变更，个人账户收款是否产生清偿效果",
            "contract_conduct_divergence",
        ),
        (
            "职务代理与表见代理边界",
            "离职或越权经办人的承诺在何种权利外观和合理信赖条件下约束公司，举证责任如何分配",
            "actor_authority_drift",
        ),
        (
            "电子数据真实性与证明力",
            "聊天记录、截图、录屏与语音转写的原始性、完整性、主体归属和篡改风险如何审查",
            "missing_evidence_link",
        ),
        (
            "沉默、催告与时效",
            "长期静默能否与权利放弃相联系，何种履行请求或同意履行表达足以构成诉讼时效中断",
            "temporal_anomalies",
        ),
    ]
    for title, question, dimension_id in doctrine_prompts:
        flags = _flags_for_dimension(context, dimension_id)
        tags_text = _flag_tags_for(context, flags[0], 4) if flags else key_tags
        blocks.append(
            f"- **教义学思考｜{title}**：{question}。建议检索类案裁判要点、指导性案例和权威教科书，"
            f"形成“规范—事实—反例”三段笔记。{tags_text}"
        )
    return "\n\n".join(blocks)


def _build_offline_sections(assets: StudyAssets) -> list[MemoSection]:
    builders = (
        _build_section_one,
        _build_section_two,
        _build_section_three,
        _build_section_four,
        _build_section_five,
    )
    return [
        MemoSection(level=2, title=title, body=builder(assets))
        for title, builder in zip(STUDY_TITLES, builders)
    ]


def _normalized_title(value: str) -> str:
    return re.sub(r"[\s【】、，,。：:“”\"'（）()]+", "", value).casefold()


def _study_event_block(event: dict[str, Any], context: MemoContext, limit: int = 1400) -> str:
    anchor = event["jump_anchor"]
    content = re.sub(r"\s+", " ", event["content"]).strip()
    if len(content) > limit:
        content = content[: limit - 1].rstrip() + "…"
    lines = [
        f"[{event['event_id']}] {event['timestamp']} | 来源={anchor['relative_path']} | "
        f"位置={anchor['location']} | 发言人={event['speaker_or_author']}",
        f"证据标签: {context.evidence_tags[event['event_id']]}",
        f"正文: {content}",
    ]
    if event["manual_star"]:
        lines.append("人工标记: 星标")
    if event["manual_note"].strip():
        lines.append(f"律师批注: {_excerpt(event['manual_note'], 500)}")
    return "\n".join(lines)


def _build_online_messages(
    assets: StudyAssets,
    offline_sections: list[MemoSection],
) -> list[dict[str, str]]:
    context = assets.memo_context
    star_blocks = [
        _study_event_block(event, context, 1800)
        for event in context.starred_events
    ]
    flag_lines = [
        f"[{flag.get('flag_id', '')}] 维度={flag.get('dimension', '')} | 严重度={flag.get('severity', '')} | "
        f"{flag.get('title', '')} | {_excerpt(str(flag.get('summary', '')), 360)} | "
        f"风险={_excerpt(str(flag.get('legal_risk_note', '')), 360)} | 关联={','.join(flag.get('related_event_ids', []))}"
        for flag in context.flags
    ]
    key_blocks = [
        _study_event_block(event, context, 1100)
        for event in _key_events(context, 14)
    ]
    memo_summary = "尚未生成法律分析报告"
    if assets.latest_memo_path is not None:
        memo_summary = (
            f"文件名={assets.latest_memo_path.name}；标题={assets.memo_title}；模式={assets.memo_mode}；"
            f"章节={','.join(assets.memo_headings)}。"
            f"观点摘要={_excerpt('；'.join(assets.memo_insights[:3]), 1200)}。"
            f"正文节选：{assets.latest_memo_text[:6500]}"
        )
    skeleton = json.dumps(list(STUDY_TITLES), ensure_ascii=False, indent=2)
    user_prompt = f"""
请为案件“{assets.case_name}”撰写一篇面向律所实习开发者的《实习实务学习复盘笔记》。

## 一、固定五维标题（必须逐字、按顺序返回）

{skeleton}

## 二、全链路资产

### 1. 人工星标与律师批注
{chr(10).join(star_blocks) if star_blocks else "（无星标事件）"}

### 2. 病灶扫描
{chr(10).join(flag_lines) if flag_lines else "（无病灶警报）"}

### 3. 高优先级时间轴与合同/热度事件
{chr(10).join(key_blocks)}

### 4. 最新法律分析文书摘要与节选
{memo_summary}

## 三、强制写法

1. 这是一篇“如何从案件材料中学习实务方法”的复盘笔记，不是再次复制整篇法律意见。每节都要回答：本案发生了什么、如何发现、下次怎样做得更好。
2. 所有案件事实只能来自给定证据上下文和法律文书；不得编造日期、金额、主体、法律条文、裁判结果或案件经历。
3. 每个事实段落或列表项末尾必须复制规范证据标签，例如：
   [证据索引: EV_20230101_0001 | 来源: 主合同.pdf (第1页)]
   只能复制上下文中真实出现的完整标签，不得改动空格、标点、文件名和位置，不得引用不存在的 event_id。
4. 第二节必须列出关键证据 ID 索引并拆解证明目的；第三节必须覆盖诉讼时效、主体混同/表见代理、书面变更缺失与举证责任；第四节必须是可直接照用的“接收材料首日”检查清单；第五节给出法条主题、类案检索关键词和教义学问题。
5. 不得把本地规则警报写成已成立事实。离线复盘只能使用给定条件，在线模式也不能虚构法条编号；涉及具体法律适用时写明“需核对现行条文与卷宗”。
6. 每节 body 不要再写 Markdown 标题（#）。以清楚的短段落或列表组织，每个列表项末尾必须带证据标签。
7. 只返回 JSON 对象，不要代码围栏：
{{
  "note_title": "实务学习复盘笔记",
  "sections": [
    {{"title": "【一、 案件全景与法律关系画像】", "body": "正文...[证据索引: ...]"}}
  ]
}}
""".strip()
    system_prompt = (
        "你是律所高级律师兼实习带教导师，擅长把案件材料转化为可迁移的实务方法。"
        "你只能基于给定事实复盘，不能虚构事实、法条、案例或金额；"
        "你会为每个事实段落保留可核对的原始证据索引，并明确区分事实、规则提示、推测和执业建议。"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _generate_online_sections(
    *,
    case_dir: Path,
    assets: StudyAssets,
    offline_sections: list[MemoSection],
    log_callback: Callable[[str], None],
) -> tuple[str, list[MemoSection], list[str], bool]:
    detective = _load_detective_module()
    config = detective.load_llm_config(APP_ROOT, case_dir)
    if not config.configured:
        raise StudyNoteError("未配置 LLM_API_KEY")
    messages = _build_online_messages(assets, offline_sections)
    log_callback(
        f"在线 LLM 复盘：模型 {config.model}，固定章节 {len(STUDY_TITLES)} 个，"
        f"星标 {len(assets.memo_context.starred_events)} 条，病灶 {len(assets.memo_context.flags)} 条。"
    )
    try:
        response = detective._call_llm(config, messages)
        parsed = detective._parse_model_json(detective._message_text(response))
    except Exception as exc:
        raise StudyNoteError(f"在线复盘模型调用或 JSON 解析失败：{exc}") from exc
    raw_sections = parsed.get("sections")
    if not isinstance(raw_sections, list):
        raise StudyNoteError("模型返回 JSON 缺少 sections 数组。")
    normalized: list[dict[str, str]] = []
    for item in raw_sections:
        if (
            isinstance(item, dict)
            and isinstance(item.get("title"), str)
            and isinstance(item.get("body", item.get("content")), str)
        ):
            normalized.append(
                {
                    "title": item["title"].strip(),
                    "body": item.get("body", item.get("content", "")).strip(),
                }
            )
    by_title = {_normalized_title(item["title"]): item for item in normalized}
    final_sections: list[MemoSection] = []
    warnings: list[str] = []
    used_online = 0
    for index, expected_title in enumerate(STUDY_TITLES):
        candidate = by_title.get(_normalized_title(expected_title))
        if candidate is None and index < len(normalized):
            candidate = normalized[index]
        if candidate is None or not candidate["body"]:
            final_sections.append(offline_sections[index])
            warnings.append(f"模型缺少“{expected_title}”，该节已使用离线汇编内容。")
            continue
        section = MemoSection(2, expected_title, candidate["body"])
        valid, _count, _ids, reason = validate_document_sections(
            [section],
            assets.memo_context,
        )
        if valid:
            final_sections.append(section)
            used_online += 1
        else:
            final_sections.append(offline_sections[index])
            reason_summary = reason.split("：", 1)[0]
            warnings.append(
                f"模型章节“{expected_title}”未通过证据溯源校验（{reason_summary}），"
                "已替换为离线汇编内容。"
            )
    title = parsed.get("note_title")
    if not isinstance(title, str) or not 4 <= len(title.strip()) <= 80:
        title = "实务学习复盘笔记"
    if used_online == 0:
        return "实务学习复盘笔记（离线汇编版）", offline_sections, warnings, False
    return title.strip(), final_sections, warnings, True


def _timestamped_note_path(case_dir: Path) -> Path:
    output_dir = case_dir / REVIEW_DIR_NAME
    if output_dir.is_symlink():
        raise StudyNoteError("03_study_review 不能是符号链接，为保护案件材料已停止写入。")
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _now_local().strftime("%Y%m%d_%H%M%S")
    base_name = f"{STUDY_NOTE_PREFIX}_{timestamp}"
    candidate = output_dir / f"{base_name}.md"
    index = 2
    while candidate.exists():
        candidate = output_dir / f"{base_name}_{index:02d}.md"
        index += 1
    return candidate


def _render_study_markdown(
    *,
    assets: StudyAssets,
    title: str,
    mode_label: str,
    sections: list[MemoSection],
    citation_count: int,
    used_event_count: int,
    generated_at: str,
    warnings: list[str],
) -> str:
    memo_display = (
        f"{assets.latest_memo_path.name}（{assets.memo_mode}）"
        if assets.latest_memo_path is not None
        else "暂无法律分析报告"
    )
    lines = [
        f"# {title}",
        "",
        f"> **案件：** {assets.case_name}  ",
        f"> **生成时间：** {generated_at}  ",
        f"> **生成模式：** {mode_label}  ",
        f"> **复盘资产：** 事件 {len(assets.memo_context.events)} 条；"
        f"星标 {len(assets.memo_context.starred_events)} 条；"
        f"病灶 {len(assets.memo_context.flags)} 条；"
        f"手动关联 {len(assets.memo_context.manual_links)} 条  ",
        f"> **最新法律文书：** {memo_display}  ",
        f"> **证据锚点：** 标准证据索引 {citation_count} 个，涉及 {used_event_count} 条事件",
        "",
    ]
    if mode_label.startswith("离线"):
        lines.extend(
            [
                "> 本笔记为离线汇编版，依据清洁时间轴、病灶规则、律师批注和既有法律文书生成；"
                "其价值在于复盘方法和取证清单，不替代带教律师的个案指导。",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "> 本笔记由在线大模型辅助生成，并已通过固定五节结构和证据索引校验；"
                "请结合带教律师意见继续修正。",
                "",
            ]
        )
    if warnings:
        lines.append("> **编排与校验提示：**")
        for warning in warnings:
            lines.append(f"> - {warning}")
        lines.append("")
    for section in sections:
        lines.append(f"## {section.title}")
        lines.append("")
        lines.append(section.body.strip())
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def generate_study_note(
    case_dir: Path,
    *,
    allow_llm: bool = True,
    log_callback: Callable[[str], None] = print,
) -> StudyNoteResult:
    """同步全链路资产，生成固定五维实习复盘 Markdown。"""

    case_dir = case_dir.resolve()
    assets = assemble_study_assets(case_dir, log_callback=log_callback)
    offline_sections = _build_offline_sections(assets)
    offline_valid, offline_count, offline_ids, offline_reason = validate_document_sections(
        offline_sections,
        assets.memo_context,
    )
    if not offline_valid:
        raise StudyNoteError(f"离线复盘章节证据校验失败：{offline_reason}")
    sections = offline_sections
    mode = "offline"
    mode_label = "离线汇编版"
    title = "实务学习复盘笔记（离线汇编版）"
    warnings = list(assets.warnings)
    detective = _load_detective_module()
    config = detective.load_llm_config(APP_ROOT, case_dir)

    if allow_llm and config.configured:
        try:
            title, sections, online_warnings, used_online = _generate_online_sections(
                case_dir=case_dir,
                assets=assets,
                offline_sections=offline_sections,
                log_callback=log_callback,
            )
            warnings.extend(online_warnings)
            for warning in online_warnings:
                log_callback(f"校验提示：{warning}")
            if used_online:
                mode = "online_llm"
                mode_label = "在线 LLM 深度复盘版"
            else:
                mode = "offline_fallback"
                mode_label = "离线汇编版（模型输出校验失败回退）"
                title = "实务学习复盘笔记（离线汇编版）"
                warnings.append("在线模型所有章节均未通过证据校验，已整体回退离线汇编。")
        except Exception as exc:
            mode = "offline_fallback"
            mode_label = "离线汇编版（在线调用失败回退）"
            title = "实务学习复盘笔记（离线汇编版）"
            warnings.append(f"在线模型调用失败，已自动回退离线汇编：{exc}")
            log_callback(f"提示：{warnings[-1]}")
    elif allow_llm:
        guidance = (
            "未配置 LLM_API_KEY，已生成离线汇编版；配置 Key 后重新运行可开启在线深度实务复盘。"
        )
        warnings.append(guidance)
        log_callback(f"提示：{guidance}")
    else:
        warnings.append("已按 --offline 指令强制使用离线汇编版。")

    final_valid, citation_count, used_ids, reason = validate_document_sections(
        sections,
        assets.memo_context,
    )
    if not final_valid:
        sections = offline_sections
        mode = "offline_fallback"
        mode_label = "离线汇编版（最终校验回退）"
        title = "实务学习复盘笔记（离线汇编版）"
        warnings.append(f"在线复盘最终校验失败，已整体回退离线版：{reason}")
        final_valid, citation_count, used_ids, reason = validate_document_sections(
            sections,
            assets.memo_context,
        )
        if not final_valid:
            raise StudyNoteError(f"复盘最终证据校验失败：{reason}")

    generated_at = _now_local().strftime("%Y-%m-%d %H:%M:%S")
    markdown = _render_study_markdown(
        assets=assets,
        title=title,
        mode_label=mode_label,
        sections=sections,
        citation_count=citation_count,
        used_event_count=len(used_ids),
        generated_at=generated_at,
        warnings=warnings,
    )
    note_path = _timestamped_note_path(case_dir)
    try:
        atomic_write_text(note_path, markdown)
    except OSError as exc:
        raise StudyNoteError("实务学习复盘笔记写入失败，请检查磁盘空间与目录权限。") from exc
    log_callback(
        f"复盘笔记已生成：{note_path.name}；模式={mode_label}；固定章节={len(sections)}；"
        f"标准证据索引={citation_count}；引用事件={len(used_ids)}。"
    )
    log_callback(f"复盘笔记：{note_path}")
    return StudyNoteResult(
        note_path=note_path,
        mode=mode,
        mode_label=mode_label,
        section_count=len(sections),
        citation_count=citation_count,
        used_event_ids=used_ids,
        latest_memo_path=assets.latest_memo_path,
        warnings=warnings,
    )


def validate_study_generator() -> tuple[int, int, int]:
    """自检入口：返回固定章节数、已核验实体法条数、程序法主题数。"""

    if len(STUDY_TITLES) != 5 or len(set(STUDY_TITLES)) != 5:
        raise StudyNoteError("复盘笔记固定五维标题配置不正确。")
    if len(LEGAL_RESEARCH_INDEX) < 8 or not PROCEDURAL_RESEARCH_INDEX:
        raise StudyNoteError("法条与程序法检索索引不完整。")
    return (
        len(STUDY_TITLES),
        len(LEGAL_RESEARCH_INDEX),
        len(PROCEDURAL_RESEARCH_INDEX),
    )


def _print_help() -> None:
    print("阶段四《实习实务学习复盘笔记》生成器")
    print("用法：python src/06_generate_study_note.py --case 案件名称或路径 [--offline]")
    print("自动汇总事件、星标批注、病灶和 04_legal_memos 下最新法律文书。")


def main(arguments: list[str] | None = None) -> int:
    received = sys.argv[1:] if arguments is None else arguments
    if received in (["-h"], ["--help"]):
        _print_help()
        return 0
    allow_llm = "--offline" not in received
    cleaned = [item for item in received if item != "--offline"]
    if len(cleaned) != 2 or cleaned[0] != "--case":
        print("参数不正确。请使用 --case 指定案件名称或路径，可附加 --offline。", file=sys.stderr)
        return 2
    named_case = CASES_ROOT / cleaned[1]
    case_path = named_case if named_case.exists() else Path(cleaned[1]).expanduser()
    if not case_path.is_dir():
        print(f"未找到案件工作区：{cleaned[1]}", file=sys.stderr)
        return 1
    try:
        result = generate_study_note(
            case_path.resolve(),
            allow_llm=allow_llm,
        )
    except (StudyNoteError, MemoError, OSError) as exc:
        print(f"复盘笔记生成失败：{exc}", file=sys.stderr)
        return 1
    print(f"复盘笔记归档目录：{result.note_path.parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
