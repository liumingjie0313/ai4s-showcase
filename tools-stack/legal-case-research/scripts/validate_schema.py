#!/usr/bin/env python3
"""JSON Schema 校验工具。

用法：
    python3 validate_schema.py --data "数据文件" --schema "case_state"
    python3 validate_schema.py --data "数据文件" --schema-file "自定义schema.json"
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, load_json, validate_with_schema, SCHEMA_FILES

logger = setup_logger("validate_schema")


def main():
    parser = argparse.ArgumentParser(description="JSON Schema 校验")
    parser.add_argument("--data", required=True, help="待校验的 JSON 数据文件")
    parser.add_argument("--schema", help="预定义 Schema 名称", choices=list(SCHEMA_FILES.keys()))
    parser.add_argument("--schema-file", help="自定义 Schema 文件路径")
    args = parser.parse_args()

    if not args.schema and not args.schema_file:
        logger.error("必须指定 --schema 或 --schema-file")
        sys.exit(1)

    data_path = Path(args.data).resolve()
    if not data_path.exists():
        logger.error(f"数据文件不存在: {data_path}")
        sys.exit(1)

    try:
        data = load_json(data_path)
    except Exception as e:
        logger.error(f"数据文件加载失败: {e}")
        sys.exit(1)

    if args.schema:
        valid, error = validate_with_schema(data, args.schema)
    else:
        schema_path = Path(args.schema_file).resolve()
        if not schema_path.exists():
            logger.error(f"Schema 文件不存在: {schema_path}")
            sys.exit(1)
        try:
            import jsonschema
            schema = load_json(schema_path)
            jsonschema.validate(instance=data, schema=schema)
            valid, error = True, ""
        except jsonschema.ValidationError as e:
            valid, error = False, f"校验失败: {e.message}"
        except Exception as e:
            valid, error = False, f"异常: {e}"

    if valid:
        print(f"\n✓ 校验通过")
        print(f"  数据文件: {data_path}")
        print(f"  Schema: {args.schema or args.schema_file}")
        sys.exit(0)
    else:
        print(f"\n✗ 校验失败")
        print(f"  数据文件: {data_path}")
        print(f"  Schema: {args.schema or args.schema_file}")
        print(f"  错误: {error}")
        sys.exit(1)


if __name__ == "__main__":
    main()
