#!/usr/bin/env python3
"""初始化案件工作区。

用法：
    python3 init_case.py --name "案件名称" --base "基础路径"

创建案件工作目录结构和初始状态文件。
"""

import argparse
import uuid
import sys
from pathlib import Path

# 将脚本目录加入路径以导入 common
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, save_json, now_iso, SYSTEM_VERSION

logger = setup_logger("init_case")

# 案件工作区子目录
CASE_SUBDIRS = [
    "01_原始案情材料",
    "02_案情分析",
    "03_检索方案",
    "04_候选案例",
    "05_确认案例全文",
    "06_裁判原文摘录",
    "07_最终检索报告",
    "08_归档准备",
]


def init_case(name: str, base: str) -> Path:
    """初始化案件工作区，返回案件路径。"""
    base_path = Path(base).resolve()
    case_path = base_path / name

    if case_path.exists():
        logger.warning(f"案件目录已存在: {case_path}")
        # 不覆盖，检查是否已有状态文件
        state_file = case_path / "00_案件状态.json"
        if state_file.exists():
            logger.info("状态文件已存在，可能为续接场景，不覆盖。")
            return case_path

    # 创建目录
    case_path.mkdir(parents=True, exist_ok=True)
    for subdir in CASE_SUBDIRS:
        (case_path / subdir).mkdir(exist_ok=True)

    logger.info(f"案件工作区已创建: {case_path}")

    # 创建 README
    readme_path = case_path / "00_README.md"
    readme_content = f"""# {name}

## 案件说明

- **案件名称：** {name}
- **创建时间：** {now_iso()}
- **系统版本：** {SYSTEM_VERSION}

## 目录结构

- `01_原始案情材料/` — 放入原始案件材料（只读，不得修改）
- `02_案情分析/` — 案情摘要、法律关系分析、争议焦点
- `03_检索方案/` — 检索方向、关键词、日志
- `04_候选案例/` — 检索结果
- `05_确认案例全文/` — 用户确认的案例全文
- `06_裁判原文摘录/` — 裁判原文摘录成果
- `07_最终检索报告/` — Word 报告
- `08_归档准备/` — 归档材料

## 注意

- 原始材料只读，不得删除、移动或覆盖
- 同名文件采用版本号
- 状态文件 `00_案件状态.json` 记录当前阶段，支持中断续接
"""
    readme_path.write_text(readme_content, encoding="utf-8")
    logger.info(f"README 已创建: {readme_path}")

    # 创建初始状态文件
    state = {
        "案件名称": name,
        "案件唯一标识": str(uuid.uuid4()),
        "当前阶段": "created",
        "材料清单": [],
        "已分析材料": [],
        "已确认争议焦点": [],
        "已确认检索方向": {},
        "已完成检索层级": [],
        "候选案例": [],
        "用户选择案例": [],
        "数据库操作审批状态": {"状态": "未申请"},
        "已批准预算": {},
        "已下载全文": [],
        "已完成原文摘录": [],
        "Word生成审批状态": {"状态": "未申请"},
        "归档审批状态": {"状态": "未申请"},
        "当前未完成事项": ["读取案件材料"],
        "下一步任务": "读取 01_原始案情材料/ 中的案件材料",
        "更新时间": now_iso(),
        "系统版本": SYSTEM_VERSION,
    }

    state_path = case_path / "00_案件状态.json"
    save_json(state_path, state)
    logger.info(f"状态文件已创建: {state_path}")

    return case_path


def main():
    parser = argparse.ArgumentParser(description="初始化案件工作区")
    parser.add_argument("--name", required=True, help="案件名称")
    parser.add_argument("--base", required=True, help="案件工作区基础路径")
    args = parser.parse_args()

    try:
        case_path = init_case(args.name, args.base)
        print(f"\n案件工作区初始化完成：")
        print(f"  路径: {case_path}")
        print(f"  下一步: 将案件材料放入 {case_path}/01_原始案情材料/")
    except Exception as e:
        logger.error(f"初始化失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
