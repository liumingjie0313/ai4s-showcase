#!/usr/bin/env python3
"""共享工具模块：路径处理、日志、Schema 加载等。"""

import json
import logging
import sys
from pathlib import Path
from datetime import datetime, timezone, timedelta

# 时区：东八区
TZ = timezone(timedelta(hours=8))

# Schema 目录（相对于本文件向上两级再到 schemas）
SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"

# Schema 文件映射
SCHEMA_FILES = {
    "case_state": SCHEMA_DIR / "case_state.json",
    "case_record": SCHEMA_DIR / "case_record.json",
    "search_log": SCHEMA_DIR / "search_log.json",
    "db_approval": SCHEMA_DIR / "db_approval.json",
}


def setup_logger(name: str) -> logging.Logger:
    """配置日志。"""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def now_iso() -> str:
    """返回当前时间的 ISO 格式字符串（东八区）。"""
    return datetime.now(TZ).isoformat()


def today_str() -> str:
    """返回今天的日期字符串 YYYY-MM-DD。"""
    return datetime.now(TZ).strftime("%Y-%m-%d")


def load_json(path: Path) -> dict:
    """加载 JSON 文件。"""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: dict) -> None:
    """保存 JSON 文件（确保目录存在）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_schema(schema_name: str) -> dict:
    """加载 JSON Schema。"""
    schema_path = SCHEMA_FILES.get(schema_name)
    if schema_path is None or not schema_path.exists():
        raise FileNotFoundError(f"Schema 不存在: {schema_name}")
    return load_json(schema_path)


def validate_with_schema(data: dict, schema_name: str) -> tuple:
    """用 Schema 校验数据，返回 (是否通过, 错误信息)。"""
    try:
        import jsonschema
        schema = load_schema(schema_name)
        jsonschema.validate(instance=data, schema=schema)
        return True, ""
    except jsonschema.ValidationError as e:
        return False, f"Schema 校验失败: {e.message} (路径: {'/'.join(str(p) for p in e.absolute_path)})"
    except jsonschema.SchemaError as e:
        return False, f"Schema 本身有误: {e.message}"
    except Exception as e:
        return False, f"校验异常: {e}"


# 案件状态阶段常量
STAGES = [
    "created",
    "materials_read",
    "analysis_done",
    "focus_confirmed",
    "search_direction_confirmed",
    "searching",
    "candidates_ready",
    "cases_selected",
    "db_approval_pending",
    "db_approved",
    "fulltext_downloaded",
    "excerpts_done",
    "report_review_pending",
    "report_approved",
    "word_generated",
    "archive_pending",
    "archived",
]

# 法律领域
DOMAINS = ["公司法", "合同法", "金融商事", "侵权法", "民事诉讼", "其他"]

# 系统版本
SYSTEM_VERSION = "1.0.0-dev"
