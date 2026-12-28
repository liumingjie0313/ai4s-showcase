#!/usr/bin/env python3
"""更新案件状态文件。

用法：
    python3 update_state.py --case "案件路径" --stage "新阶段"
    python3 update_state.py --case "案件路径" --field "字段名" --value "值"
    python3 update_state.py --case "案件路径" --stage "新阶段" --field "字段名" --value "值"
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, save_json, load_json, now_iso, validate_with_schema

logger = setup_logger("update_state")


def update_stage(state: dict, new_stage: str) -> dict:
    """更新案件阶段。"""
    old_stage = state.get("当前阶段", "")
    state["当前阶段"] = new_stage
    logger.info(f"阶段更新: {old_stage} → {new_stage}")
    return state


def update_field(state: dict, field: str, value) -> dict:
    """更新状态文件中的指定字段。

    支持 JSON 值（字符串、数字、列表、对象）。
    """
    if field not in state:
        logger.warning(f"字段 '{field}' 不在标准状态文件中，将新增。")

    # 尝试解析 JSON 值
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            state[field] = parsed
        except json.JSONDecodeError:
            state[field] = value
    else:
        state[field] = value

    logger.info(f"字段更新: {field}")
    return state


def main():
    parser = argparse.ArgumentParser(description="更新案件状态文件")
    parser.add_argument("--case", required=True, help="案件工作区路径")
    parser.add_argument("--stage", help="新的案件阶段")
    parser.add_argument("--field", help="要更新的字段名")
    parser.add_argument("--value", help="字段值（支持 JSON）")
    args = parser.parse_args()

    case_path = Path(args.case).resolve()
    state_path = case_path / "00_案件状态.json"

    if not state_path.exists():
        logger.error(f"状态文件不存在: {state_path}")
        sys.exit(1)

    try:
        state = load_json(state_path)

        if args.stage:
            state = update_stage(state, args.stage)

        if args.field:
            if args.value is None:
                logger.error("--field 需要 --value 参数")
                sys.exit(1)
            state = update_field(state, args.field, args.value)

        state["更新时间"] = now_iso()

        # Schema 校验
        valid, error = validate_with_schema(state, "case_state")
        if not valid:
            logger.warning(f"状态文件 Schema 校验未通过: {error}")
            logger.warning("仍将保存，但请检查数据格式。")

        save_json(state_path, state)
        print(f"\n状态文件已更新: {state_path}")
        print(f"  当前阶段: {state.get('当前阶段')}")
        print(f"  更新时间: {state.get('更新时间')}")

    except Exception as e:
        logger.error(f"更新失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
