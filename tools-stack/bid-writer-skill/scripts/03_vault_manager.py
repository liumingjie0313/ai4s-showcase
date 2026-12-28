#!/usr/bin/env python3
"""管理律所长期素材库，并把某位律师的图文简历独立导出为 DOCX/JSON/Markdown。

素材库以律师姓名建立稳定目录。每次导入 02 脚本的素材包时，原始图片与 XML 片段按文件
复制、不重新采样；manifest.json 记录已登记文件的 SHA-256，便于发现串稿或误覆盖。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VAULT = SKILL_ROOT / "knowledge_base"
PROFILE_FIELDS = (
    "title",
    "firm",
    "office",
    "practice_areas",
    "education",
    "work_experience",
    "contact",
    "phone",
    "email",
    "bar_number",
    "summary",
)
LIST_FIELDS = {"practice_areas", "education", "work_experience"}
ASSET_CATEGORIES = ("business_license", "practice_license", "honor", "qualification", "other")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".writing")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def safe_component(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError(f"名称 {name!r} 不能用作安全目录名。")
    return cleaned[:80]


def canonical(path: Path) -> Path:
    return path.expanduser().resolve()


def ensure_inside(path: Path, root: Path, message: str) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(message) from exc
    return resolved


def empty_manifest() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "updated_at": None,
        "lawyers": [],
        "firm_assets": [],
    }


def load_manifest(vault: Path, required: bool = True) -> dict[str, Any]:
    path = vault / "manifest.json"
    if not path.is_file():
        if required:
            raise ValueError(f"素材库未初始化，缺少 {path}")
        return empty_manifest()
    manifest = read_json(path)
    if manifest.get("schema_version") != 1:
        raise ValueError("不支持的 manifest.json schema_version。")
    manifest.setdefault("lawyers", [])
    manifest.setdefault("firm_assets", [])
    return manifest


def save_manifest(vault: Path, manifest: dict[str, Any]) -> None:
    manifest["updated_at"] = utc_now()
    write_json(vault / "manifest.json", manifest)


def find_lawyer(manifest: dict[str, Any], name: str) -> dict[str, Any] | None:
    for item in manifest.get("lawyers", []):
        if item.get("name") == name:
            return item
    return None


def discoverable_text(profile: dict[str, Any], resume: dict[str, Any]) -> str:
    values: list[str] = [str(profile.get("name", ""))]
    for field in PROFILE_FIELDS:
        value = profile.get(field)
        if isinstance(value, list):
            values.extend(str(item) for item in value)
        elif value:
            values.append(str(value))
    values.extend(str(item.get("text", "")) for item in resume.get("content_flow", []))
    return "\n".join(values)


def initial_profile(name: str, resume: dict[str, Any]) -> dict[str, Any]:
    paragraphs = [
        str(item.get("text", "")).strip()
        for item in resume.get("content_flow", [])
        if item.get("type") == "text" and str(item.get("text", "")).strip()
    ]
    profile: dict[str, Any] = {"name": name}
    for field in PROFILE_FIELDS:
        profile[field] = [] if field in LIST_FIELDS else ""
    combined = "\n".join(paragraphs[:20])
    title_match = re.search(
        r"(高级合伙人|权益合伙人|合伙人|授薪合伙人|高级律师|主办律师|执业律师|律师|主任|实习律师)",
        combined,
    )
    if title_match:
        profile["title"] = title_match.group(1)
    bar_match = re.search(r"执业证号[：:\s]*([A-Za-z0-9\u4e00-\u9fff\-]{6,30})", combined)
    if bar_match:
        profile["bar_number"] = bar_match.group(1)
    phone_match = re.search(r"(?:电话|手机|Tel)[：:\s]*(\+?[0-9][0-9\- ]{6,20})", combined, re.I)
    if phone_match:
        profile["phone"] = phone_match.group(1).strip()
    email_match = re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", combined)
    if email_match:
        profile["email"] = email_match.group(0)
    profile["summary"] = "\n".join(paragraphs[:8])
    return profile


def merge_profile(existing: dict[str, Any], discovered: dict[str, Any]) -> dict[str, Any]:
    merged = dict(existing)
    merged.setdefault("name", discovered.get("name", ""))
    for field in PROFILE_FIELDS:
        current = merged.get(field)
        if not current and discovered.get(field):
            merged[field] = discovered[field]
        elif field not in merged:
            merged[field] = [] if field in LIST_FIELDS else ""
    return merged


def file_digest_map(root: Path) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == ".DS_Store" or path.suffix == ".writing":
            continue
        files.append(
            {
                "path": path.relative_to(root).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    return files


def lawyer_manifest_record(vault: Path, name: str) -> dict[str, Any]:
    folder = vault / "lawyers" / safe_component(name)
    profile = read_json(folder / "profile.json")
    resume = read_json(folder / "resume.json")
    avatar = profile.get("avatar")
    licenses = [
        item for item in resume.get("assets", []) if item.get("category") == "license" and item.get("asset")
    ]
    record = {
        "name": name,
        "folder": f"lawyers/{safe_component(name)}",
        "profile": f"lawyers/{safe_component(name)}/profile.json",
        "resume": f"lawyers/{safe_component(name)}/resume.json",
        "fragment": f"lawyers/{safe_component(name)}/resume_fragment.xml",
        "preview_docx": f"lawyers/{safe_component(name)}/resume_preview.docx",
        "avatar": avatar,
        "licenses": licenses,
        "summary": {
            "title": profile.get("title", ""),
            "firm": profile.get("firm", ""),
            "office": profile.get("office", ""),
            "practice_areas": profile.get("practice_areas", []),
            "block_count": resume.get("summary", {}).get("paragraph_count", 0),
            "image_count": resume.get("summary", {}).get("image_count", 0),
        },
        "updated_at": utc_now(),
        "files": file_digest_map(folder),
    }
    return record


def validate_image_file(path: Path) -> None:
    if not path.is_file():
        raise ValueError(f"图片不存在：{path}")
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        raise ValueError(f"不支持的图片格式：{path.suffix}")
    try:
        from PIL import Image

        with Image.open(path) as image:
            image.verify()
    except Exception as exc:
        raise ValueError(f"图片校验失败：{path}（{exc}）") from exc


def validate_package(package_dir: Path) -> dict[str, Any]:
    package_dir = canonical(package_dir)
    package_json = package_dir / "package.json"
    if not package_json.is_file():
        raise ValueError(f"素材包缺少 package.json：{package_dir}")
    package = read_json(package_json)
    if package.get("schema_version") != 1 or package.get("status", "packaged") != "packaged":
        raise ValueError("素材包版本不支持或状态不是 packaged。")
    name = str(package.get("name", "")).strip()
    if not name:
        raise ValueError("素材包缺少律师姓名。")
    fragment = package_dir / str(package.get("fragment", "resume_fragment.xml"))
    preview = package_dir / str(package.get("preview_docx", "resume_preview.docx"))
    ensure_inside(fragment, package_dir, "XML 片段路径越过素材包目录。")
    ensure_inside(preview, package_dir, "预览文件路径越过素材包目录。")
    if not fragment.is_file() or not preview.is_file():
        raise ValueError("素材包缺少 resume_fragment.xml 或 resume_preview.docx。")
    for asset in package.get("assets", []):
        relative = str(asset.get("asset", ""))
        target = ensure_inside(package_dir / relative, package_dir, f"素材路径不安全：{relative}")
        if not target.is_file():
            raise ValueError(f"素材包引用的原图不存在：{relative}")
        if sha256_file(target) != asset.get("sha256"):
            raise ValueError(f"素材包原图哈希不符：{relative}")
    return package


def atomic_stage(vault: Path, prefix: str) -> Path:
    stage_root = vault / ".staging"
    stage_root.mkdir(parents=True, exist_ok=True)
    return stage_root / f"{prefix}-{uuid.uuid4().hex}"


def commit_directory(stage: Path, target: Path, replace: bool) -> None:
    backup: Path | None = None
    if target.exists():
        if not replace:
            shutil.rmtree(stage, ignore_errors=True)
            raise ValueError(f"目标已存在：{target}。如需替换请显式使用 --replace。")
        backup = target.with_name(f".{target.name}.backup-{uuid.uuid4().hex}")
        os.replace(target, backup)
    try:
        os.replace(stage, target)
    except Exception:
        if backup and backup.exists() and not target.exists():
            os.replace(backup, target)
        raise
    if backup and backup.exists():
        shutil.rmtree(backup, ignore_errors=True)


def setup_vault(vault: Path, force: bool = False) -> dict[str, Any]:
    vault.mkdir(parents=True, exist_ok=True)
    (vault / "lawyers").mkdir(exist_ok=True)
    (vault / "firm_assets").mkdir(exist_ok=True)
    manifest_path = vault / "manifest.json"
    if manifest_path.exists() and not force:
        raise ValueError("素材库已有 manifest.json；未使用 --force，未覆盖。")
    manifest = empty_manifest()
    write_json(manifest_path, manifest)
    return manifest


def initialize_if_needed(vault: Path) -> dict[str, Any]:
    manifest_path = vault / "manifest.json"
    if manifest_path.exists():
        return load_manifest(vault)
    return setup_vault(vault)


def import_lawyer(
    vault: Path,
    package_dir: Path,
    replace: bool = False,
    avatar_override: Path | None = None,
) -> dict[str, Any]:
    manifest = initialize_if_needed(vault)
    package_dir = canonical(package_dir)
    package = validate_package(package_dir)
    name = package["name"].strip()
    slug = safe_component(name)
    target = vault / "lawyers" / slug
    existing_profile: dict[str, Any] = {}
    existing_resume: dict[str, Any] = {}
    if target.is_dir():
        if not replace:
            raise ValueError(f"律师“{name}”已存在。请用 --replace 更新，或先导出备份。")
        existing_profile = read_json(target / "profile.json")
        existing_resume = read_json(target / "resume.json")
    stage = atomic_stage(vault, "lawyer")
    stage.mkdir(parents=True)
    source_id = f"{safe_component(Path(str(package.get('source_docx', 'source'))).stem)}-{utc_now().replace(':', '').replace('+', '_')}"
    source_dir = stage / "sources" / source_id[:100]
    source_dir.mkdir(parents=True)
    for filename in ("package.json", "resume_fragment.xml", "resume_preview.docx"):
        source_file = package_dir / filename
        if source_file.is_file():
            shutil.copyfile(source_file, source_dir / filename)
    assets_root = package_dir / "assets"
    if assets_root.is_dir():
        shutil.copytree(assets_root, source_dir / "assets", dirs_exist_ok=True)
    shutil.copyfile(package_dir / package["fragment"], stage / "resume_fragment.xml")
    shutil.copyfile(package_dir / package["preview_docx"], stage / "resume_preview.docx")
    if assets_root.is_dir():
        shutil.copytree(assets_root, stage / "assets")
    resume = dict(package)
    resume["imported_at"] = utc_now()
    resume["active_source"] = str(source_dir.relative_to(stage))
    write_json(stage / "resume.json", resume)
    discovered = initial_profile(name, resume)
    profile = merge_profile(existing_profile, discovered) if existing_profile else discovered
    if avatar_override:
        avatar_source = canonical(avatar_override)
        validate_image_file(avatar_source)
        avatar_digest = sha256_file(avatar_source)
        avatar_relative = f"assets/avatar/{avatar_digest[:12]}_{safe_component(avatar_source.name)}"
        avatar_target = stage / avatar_relative
        avatar_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(avatar_source, avatar_target)
        profile["avatar"] = avatar_relative
        replaced_paths: set[str] = set()
        for asset in resume.get("assets", []):
            if asset.get("sha256") == avatar_digest and asset.get("asset") != avatar_relative:
                replaced_paths.add(str(asset.get("asset", "")))
                asset["asset"] = avatar_relative
                asset["category"] = "avatar"
        for item in resume.get("content_flow", []):
            if item.get("type") == "image" and item.get("asset") in replaced_paths:
                item["asset"] = avatar_relative
        write_json(stage / "resume.json", resume)
    elif profile.get("avatar") and (stage / str(profile["avatar"])).is_file():
        profile["avatar"] = str(profile["avatar"])
    else:
        avatar_assets = [item for item in resume.get("assets", []) if item.get("category") == "avatar"]
        profile["avatar"] = avatar_assets[0]["asset"] if avatar_assets else ""
    profile.setdefault("name", name)
    source_history = list(existing_profile.get("source_history", [])) if existing_profile else []
    source_history.append(
        {
            "imported_at": resume["imported_at"],
            "source_docx": resume.get("source_docx", ""),
            "package_snapshot": str((Path("sources") / source_id[:100]).as_posix()),
        }
    )
    profile["source_history"] = source_history
    write_json(stage / "profile.json", profile)
    commit_directory(stage, target, replace)
    record = lawyer_manifest_record(vault, name)
    manifest["lawyers"] = [item for item in manifest["lawyers"] if item.get("name") != name]
    manifest["lawyers"].append(record)
    manifest["lawyers"].sort(key=lambda item: item.get("name", ""))
    save_manifest(vault, manifest)
    return record


def parse_field_value(field: str, raw: str) -> Any:
    if field not in PROFILE_FIELDS:
        raise ValueError(f"不允许修改字段 {field}；可修改：{', '.join(PROFILE_FIELDS)}")
    if field in LIST_FIELDS:
        return [item.strip() for item in re.split(r"[,，;；\n]+", raw) if item.strip()]
    return raw.strip()


def refresh_lawyer_record(vault: Path, manifest: dict[str, Any], name: str) -> dict[str, Any]:
    record = lawyer_manifest_record(vault, name)
    manifest["lawyers"] = [item for item in manifest["lawyers"] if item.get("name") != name]
    manifest["lawyers"].append(record)
    manifest["lawyers"].sort(key=lambda item: item.get("name", ""))
    save_manifest(vault, manifest)
    return record


def update_profile(vault: Path, name: str, assignments: list[str]) -> dict[str, Any]:
    manifest = load_manifest(vault)
    record = find_lawyer(manifest, name)
    if record is None:
        raise ValueError(f"素材库中没有律师：{name}")
    if not assignments:
        raise ValueError("至少提供一个 --set 字段=值。")
    profile_path = vault / record["profile"]
    profile = read_json(profile_path)
    for assignment in assignments:
        if "=" not in assignment:
            raise ValueError(f"字段赋值格式错误：{assignment}")
        field, raw = assignment.split("=", 1)
        profile[field.strip()] = parse_field_value(field.strip(), raw)
    write_json(profile_path, profile)
    refresh_lawyer_record(vault, manifest, name)
    return profile


def set_avatar(vault: Path, name: str, image: Path) -> dict[str, Any]:
    manifest = load_manifest(vault)
    record = find_lawyer(manifest, name)
    if record is None:
        raise ValueError(f"素材库中没有律师：{name}")
    image = canonical(image)
    validate_image_file(image)
    profile_path = vault / record["profile"]
    profile = read_json(profile_path)
    digest = sha256_file(image)
    relative = f"assets/avatar/{digest[:12]}_{safe_component(image.name)}"
    target = vault / record["folder"] / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(image, target)
    profile["avatar"] = relative
    write_json(profile_path, profile)
    refresh_lawyer_record(vault, manifest, name)
    return {"avatar": relative, "sha256": digest}


def import_firm_asset(
    vault: Path,
    source: Path,
    title: str,
    category: str,
    asset_id: str | None,
    replace: bool,
) -> dict[str, Any]:
    manifest = load_manifest(vault)
    source = canonical(source)
    validate_image_file(source)
    if category not in ASSET_CATEGORIES:
        raise ValueError(f"素材类别无效；可用：{', '.join(ASSET_CATEGORIES)}")
    identifier = asset_id or sha256_file(source)[:16]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", identifier):
        raise ValueError("asset-id 只能使用 2-64 位小写字母、数字、连字符或下划线。")
    if any(item.get("asset_id") == identifier for item in manifest["firm_assets"]) and not replace:
        raise ValueError(f"asset-id 已存在：{identifier}")
    digest = sha256_file(source)
    relative = f"firm_assets/{identifier}/{safe_component(source.name)}"
    target = vault / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    entry = {
        "asset_id": identifier,
        "title": title.strip() or source.stem,
        "category": category,
        "path": relative,
        "original_name": source.name,
        "bytes": target.stat().st_size,
        "sha256": digest,
        "updated_at": utc_now(),
    }
    manifest["firm_assets"] = [item for item in manifest["firm_assets"] if item.get("asset_id") != identifier]
    manifest["firm_assets"].append(entry)
    manifest["firm_assets"].sort(key=lambda item: item.get("asset_id", ""))
    save_manifest(vault, manifest)
    return entry


def cmd_init(args: argparse.Namespace) -> int:
    vault = canonical(Path(args.vault))
    setup_vault(vault, args.force)
    print(f"素材库已初始化：{vault}")
    return 0


def cmd_import_lawyer(args: argparse.Namespace) -> int:
    vault = canonical(Path(args.vault))
    package = canonical(Path(args.package))
    if package.is_file():
        package = package.parent
    record = import_lawyer(
        vault,
        package,
        replace=args.replace,
        avatar_override=canonical(Path(args.avatar)) if args.avatar else None,
    )
    print(
        f"已导入 {record['name']}：{len(record['files'])} 个登记文件，"
        f"{record['summary']['image_count']} 张原图，"
        f"执业证原图 {len(record['licenses'])} 张。"
    )
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    vault = canonical(Path(args.vault))
    manifest = load_manifest(vault)
    if args.kind in {"all", "lawyers"}:
        print(f"律师（{len(manifest['lawyers'])}）：")
        for item in manifest["lawyers"]:
            summary = item.get("summary", {})
            print(
                f"  - {item['name']}｜{summary.get('title', '')}｜{summary.get('firm', '')}｜"
                f"{summary.get('block_count', 0)} 段 / {summary.get('image_count', 0)} 图"
            )
        if not manifest["lawyers"]:
            print("  （空）")
    if args.kind in {"all", "assets"}:
        print(f"律所素材（{len(manifest['firm_assets'])}）：")
        for item in manifest["firm_assets"]:
            print(f"  - [{item['category']}] {item['asset_id']}｜{item['title']}｜{item['path']}")
        if not manifest["firm_assets"]:
            print("  （空）")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    vault = canonical(Path(args.vault))
    manifest = load_manifest(vault)
    record = find_lawyer(manifest, args.name)
    if record is None:
        raise ValueError(f"素材库中没有律师：{args.name}")
    print(json.dumps({"manifest_record": record, "profile": read_json(vault / record["profile"])}, ensure_ascii=False, indent=2))
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    profile = update_profile(canonical(Path(args.vault)), args.name, args.set or [])
    print(f"已更新 {args.name}；当前可检索文本 {len(discoverable_text(profile, {}))} 字符。")
    return 0


def cmd_set_avatar(args: argparse.Namespace) -> int:
    result = set_avatar(canonical(Path(args.vault)), args.name, Path(args.image))
    print(f"已设置头像：{result['avatar']}（SHA-256 {result['sha256'][:12]}…）")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    vault = canonical(Path(args.vault))
    manifest = load_manifest(vault)
    needle = args.query.casefold()
    hits: list[str] = []
    for record in manifest["lawyers"]:
        profile = read_json(vault / record["profile"])
        resume = read_json(vault / record["resume"])
        if needle in discoverable_text(profile, resume).casefold():
            hits.append(f"{record['name']}｜{profile.get('title', '')}｜{profile.get('firm', '')}")
    for asset in manifest["firm_assets"]:
        haystack = f"{asset.get('asset_id', '')} {asset.get('title', '')} {asset.get('category', '')}".casefold()
        if needle in haystack:
            hits.append(f"[素材] {asset['asset_id']}｜{asset['title']}｜{asset['category']}")
    if hits:
        print("\n".join(hits))
    else:
        print("未找到匹配项。")
    return 0


def cmd_import_asset(args: argparse.Namespace) -> int:
    entry = import_firm_asset(
        canonical(Path(args.vault)),
        Path(args.file),
        args.title,
        args.category,
        args.asset_id,
        args.replace,
    )
    print(f"已登记素材 {entry['asset_id']}：{entry['path']}（SHA-256 {entry['sha256'][:12]}…）")
    return 0


def set_east_asia_font(run: Any, font: str = "宋体") -> None:
    from docx.oxml.ns import qn

    run.font.name = "Times New Roman"
    properties = run._element.get_or_add_rPr()
    fonts = properties.rFonts
    if fonts is None:
        fonts = properties.get_or_add_rFonts()
    fonts.set(qn("w:eastAsia"), font)


def set_cell_borders_invisible(table: Any) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    properties = table._tbl.tblPr
    borders = properties.find(qn("w:tblBorders"))
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        properties.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        node = borders.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            borders.append(node)
        node.set(qn("w:val"), "nil")


def add_heading(document: Any, text: str, level: int = 1) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Pt

    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if level == 0 else WD_ALIGN_PARAGRAPH.LEFT
    run = paragraph.add_run(text)
    run.bold = True
    run.font.size = Pt(18 if level == 0 else 13)
    set_east_asia_font(run, "黑体")
    if level:
        paragraph.paragraph_format.space_before = Pt(10)
        paragraph.paragraph_format.space_after = Pt(6)
        outline = paragraph._p.get_or_add_pPr()
        outline_level = outline.find(qn("w:outlineLvl"))
        if outline_level is not None:
            outline_level.set(qn("w:val"), str(level - 1))


def export_docx(
    vault: Path,
    record: dict[str, Any],
    output: Path,
    include_licenses: bool,
    include_supporting: bool,
    include_avatar: bool,
) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor

    folder = vault / record["folder"]
    profile = read_json(folder / "profile.json")
    resume = read_json(folder / "resume.json")
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(40, 40, 40)
    usable_width = section.page_width - section.left_margin - section.right_margin
    avatar_relative = str(profile.get("avatar", ""))
    avatar_path = folder / avatar_relative if avatar_relative else None
    if include_avatar and avatar_path and avatar_path.is_file():
        table = document.add_table(rows=1, cols=2)
        table.autofit = False
        set_cell_borders_invisible(table)
        table.columns[0].width = Cm(4.2)
        table.columns[1].width = Cm(12.6)
        photo_paragraph = table.cell(0, 0).paragraphs[0]
        photo_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        try:
            photo_paragraph.add_run().add_picture(str(avatar_path), width=Cm(3.2))
        except Exception:
            photo_paragraph.add_run("")
        info_cell = table.cell(0, 1)
        name_paragraph = info_cell.paragraphs[0]
        name_run = name_paragraph.add_run(profile.get("name", record["name"]))
        name_run.bold = True
        name_run.font.size = Pt(22)
        set_east_asia_font(name_run, "黑体")
        identity_lines = [
            profile.get("title", ""),
            profile.get("firm", ""),
            profile.get("phone", ""),
            profile.get("email", ""),
        ]
        for line in [item for item in identity_lines if item]:
            paragraph = info_cell.add_paragraph()
            run = paragraph.add_run(str(line))
            run.font.size = Pt(11)
            set_east_asia_font(run)
    else:
        add_heading(document, profile.get("name", record["name"]), 0)
        identity = "｜".join(
            str(item) for item in (profile.get("title"), profile.get("firm")) if item
        )
        if identity:
            paragraph = document.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_east_asia_font(paragraph.add_run(identity))
    document.add_paragraph()
    content_flow = resume.get("content_flow", [])
    license_paths = {
        str(item.get("asset", ""))
        for item in resume.get("assets", [])
        if item.get("category") == "license"
    }
    for item in content_flow:
        if item.get("type") == "text":
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(5)
            paragraph.paragraph_format.line_spacing = 1.25
            run = paragraph.add_run(text)
            run.font.size = Pt(10.5)
            set_east_asia_font(run)
        elif item.get("type") == "image":
            relative = str(item.get("asset", ""))
            asset_path = folder / relative
            if (
                not asset_path.is_file()
                or relative.startswith("assets/avatar/") and include_avatar
                or include_licenses and relative in license_paths
            ):
                continue
            paragraph = document.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            try:
                paragraph.add_run().add_picture(str(asset_path), width=min(usable_width, Cm(16)))
            except Exception:
                paragraph.add_run(f"[图片读取失败：{relative}]").italic = True
    if include_licenses:
        licenses = [
            item
            for item in resume.get("assets", [])
            if item.get("category") == "license" and (folder / str(item.get("asset", ""))).is_file()
        ]
        if licenses:
            document.add_page_break()
            add_heading(document, "执业资格证明", 1)
            for asset in licenses:
                paragraph = document.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.add_run().add_picture(
                    str(folder / asset["asset"]), width=min(usable_width, Cm(16))
                )
    if include_supporting:
        supporting = [
            item
            for item in resume.get("assets", [])
            if item.get("category") in {"supporting", "social_security"}
            and (folder / str(item.get("asset", ""))).is_file()
        ]
        if supporting:
            document.add_page_break()
            add_heading(document, "其他证明材料", 1)
            for asset in supporting:
                paragraph = document.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.add_run().add_picture(
                    str(folder / asset["asset"]), width=min(usable_width, Cm(16))
                )
    properties = document.core_properties
    properties.title = f"{profile.get('name', record['name'])} 律师简历"
    properties.subject = "律师个人简历与执业材料"
    properties.author = str(profile.get("firm", ""))
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".writing")
    document.save(temporary)
    os.replace(temporary, output)


def markdown_export(profile: dict[str, Any], resume: dict[str, Any]) -> str:
    lines = [f"# {profile.get('name', '')}｜律师简历", ""]
    for field, label in (
        ("title", "职务"),
        ("firm", "执业机构"),
        ("practice_areas", "业务领域"),
        ("education", "教育背景"),
        ("work_experience", "工作经历"),
        ("phone", "电话"),
        ("email", "邮箱"),
        ("bar_number", "执业证号"),
    ):
        value = profile.get(field)
        if isinstance(value, list):
            value = "、".join(str(item) for item in value)
        if value:
            lines.append(f"- {label}：{value}")
    lines.extend(["", "## 简历正文", ""])
    for item in resume.get("content_flow", []):
        if item.get("type") == "text":
            lines.extend([str(item.get("text", "")).strip(), ""])
        elif item.get("type") == "image":
            lines.extend([f"![简历原图]({item.get('asset', '')})", ""])
    return "\n".join(lines).rstrip() + "\n"


def cmd_export_lawyer(args: argparse.Namespace) -> int:
    vault = canonical(Path(args.vault))
    manifest = load_manifest(vault)
    record = find_lawyer(manifest, args.name)
    if record is None:
        raise ValueError(f"素材库中没有律师：{args.name}")
    output = canonical(Path(args.output)) if args.output else canonical(
        Path.cwd() / f"{safe_component(args.name)}-律师简历.{args.format}"
    )
    if output.exists() and not args.overwrite:
        raise ValueError(f"输出文件已存在：{output}。请使用 --overwrite。")
    folder = vault / record["folder"]
    profile = read_json(folder / "profile.json")
    resume = read_json(folder / "resume.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.format == "docx":
        export_docx(
            vault,
            record,
            output,
            args.include_licenses,
            args.include_supporting,
            not args.no_avatar,
        )
    elif args.format == "json":
        payload = {
            "schema_version": 1,
            "exported_at": utc_now(),
            "profile": profile,
            "resume": resume,
            "asset_root": str(folder),
        }
        write_json(output, payload)
    elif args.format == "md":
        temporary = output.with_name(output.name + ".writing")
        temporary.write_text(markdown_export(profile, resume), encoding="utf-8")
        os.replace(temporary, output)
    else:
        raise ValueError(f"不支持的导出格式：{args.format}")
    print(f"已独立导出 {args.name} 的 {args.format.upper()}：{output}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    vault = canonical(Path(args.vault))
    manifest = load_manifest(vault)
    problems: list[str] = []
    for record in manifest["lawyers"]:
        folder = vault / str(record.get("folder", ""))
        if not folder.is_dir():
            problems.append(f"{record.get('name')}：目录缺失 {folder}")
            continue
        actual = {item["path"]: item["sha256"] for item in file_digest_map(folder)}
        recorded = {item["path"]: item["sha256"] for item in record.get("files", [])}
        for path, digest in recorded.items():
            if path not in actual:
                problems.append(f"{record.get('name')}：登记文件缺失 {path}")
            elif actual[path] != digest:
                problems.append(f"{record.get('name')}：文件已变更但 manifest 未刷新 {path}")
    for asset in manifest["firm_assets"]:
        path = vault / str(asset.get("path", ""))
        if not path.is_file():
            problems.append(f"素材 {asset.get('asset_id')}：文件缺失 {path}")
        elif sha256_file(path) != asset.get("sha256"):
            problems.append(f"素材 {asset.get('asset_id')}：SHA-256 不符")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print(
        f"校验通过：{len(manifest['lawyers'])} 位律师，"
        f"{len(manifest['firm_assets'])} 件律所素材，登记哈希全部一致。"
    )
    return 0


def cmd_rebuild(args: argparse.Namespace) -> int:
    vault = canonical(Path(args.vault))
    manifest = load_manifest(vault)
    lawyer_records: list[dict[str, Any]] = []
    for folder in sorted((vault / "lawyers").iterdir()):
        if folder.is_dir() and (folder / "profile.json").is_file() and (folder / "resume.json").is_file():
            name = str(read_json(folder / "profile.json").get("name") or folder.name)
            lawyer_records.append(lawyer_manifest_record(vault, name))
    asset_records: list[dict[str, Any]] = []
    for path in sorted((vault / "firm_assets").rglob("*")):
        if not path.is_file() or path.name == ".DS_Store":
            continue
        asset_records.append(
            {
                "asset_id": path.parent.name,
                "title": path.stem,
                "category": "other",
                "path": path.relative_to(vault).as_posix(),
                "original_name": path.name,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
                "updated_at": utc_now(),
            }
        )
    manifest["lawyers"] = lawyer_records
    manifest["firm_assets"] = asset_records
    save_manifest(vault, manifest)
    print(f"已重建 manifest：{len(lawyer_records)} 位律师，{len(asset_records)} 个素材文件。")
    return 0


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="律所素材库管理与律师简历独立导出工具")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="初始化空的长期素材库")
    init.add_argument("--vault", default=str(DEFAULT_VAULT))
    init.add_argument("--force", action="store_true", help="把 manifest 重置为空；不删除文件")
    init.set_defaults(handler=cmd_init)

    imp = subparsers.add_parser("import-lawyer", help="导入 02 脚本生成的单个律师素材包")
    imp.add_argument("--vault", default=str(DEFAULT_VAULT))
    imp.add_argument("--package", required=True, help="律师素材包目录或其 package.json")
    imp.add_argument("--replace", action="store_true", help="替换素材库中同名律师")
    imp.add_argument("--avatar", help="另行指定高清头像")
    imp.set_defaults(handler=cmd_import_lawyer)

    listing = subparsers.add_parser("list", help="列出律师与律所素材")
    listing.add_argument("--vault", default=str(DEFAULT_VAULT))
    listing.add_argument("--kind", choices=("all", "lawyers", "assets"), default="all")
    listing.set_defaults(handler=cmd_list)

    show = subparsers.add_parser("show", help="查看一位律师的登记记录和 profile")
    show.add_argument("--vault", default=str(DEFAULT_VAULT))
    show.add_argument("--name", required=True)
    show.set_defaults(handler=cmd_show)

    update = subparsers.add_parser("update", help="修改律师 profile 字段，可重复 --set")
    update.add_argument("--vault", default=str(DEFAULT_VAULT))
    update.add_argument("--name", required=True)
    update.add_argument("--set", action="append", metavar="字段=值")
    update.set_defaults(handler=cmd_update)

    avatar = subparsers.add_parser("set-avatar", help="设置律师高清头像")
    avatar.add_argument("--vault", default=str(DEFAULT_VAULT))
    avatar.add_argument("--name", required=True)
    avatar.add_argument("--image", required=True)
    avatar.set_defaults(handler=cmd_set_avatar)

    search = subparsers.add_parser("search", help="检索律师资料与律所素材")
    search.add_argument("--vault", default=str(DEFAULT_VAULT))
    search.add_argument("--query", required=True)
    search.set_defaults(handler=cmd_search)

    asset = subparsers.add_parser("import-asset", help="登记营业执照、执业许可证、荣誉证书原图")
    asset.add_argument("--vault", default=str(DEFAULT_VAULT))
    asset.add_argument("--file", required=True)
    asset.add_argument("--title", default="")
    asset.add_argument("--category", choices=ASSET_CATEGORIES, default="other")
    asset.add_argument("--asset-id", help="稳定英文 ID；默认取文件哈希前 16 位")
    asset.add_argument("--replace", action="store_true")
    asset.set_defaults(handler=cmd_import_asset)

    export = subparsers.add_parser("export-lawyer", help="不依赖标书模板，独立导出某位律师简历")
    export.add_argument("--vault", default=str(DEFAULT_VAULT))
    export.add_argument("--name", required=True)
    export.add_argument("--output", help="输出文件；默认当前目录下的“姓名-律师简历.docx”")
    export.add_argument("--format", choices=("docx", "json", "md"), default="docx")
    export.add_argument("--include-licenses", action="store_true", help="DOCX 末尾附执业证原图")
    export.add_argument(
        "--include-supporting",
        action="store_true",
        help="DOCX 末尾附社保等辅助证明原图",
    )
    export.add_argument("--no-avatar", action="store_true", help="DOCX 不添加头像区")
    export.add_argument("--overwrite", action="store_true")
    export.set_defaults(handler=cmd_export_lawyer)

    validate = subparsers.add_parser("validate", help="核对 manifest 与文件哈希")
    validate.add_argument("--vault", default=str(DEFAULT_VAULT))
    validate.set_defaults(handler=cmd_validate)

    rebuild = subparsers.add_parser("rebuild", help="从现有律师目录重建登记哈希（不推断素材类别）")
    rebuild.add_argument("--vault", default=str(DEFAULT_VAULT))
    rebuild.set_defaults(handler=cmd_rebuild)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
