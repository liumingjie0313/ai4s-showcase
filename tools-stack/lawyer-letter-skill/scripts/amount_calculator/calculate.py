#!/usr/bin/env python3
"""
金额计算与核验模块
使用Python Decimal进行精确金额计算，不使用浮点数。

用法：
    python3 calculate.py --principal 1000000 --annual-rate 0.09 --start-date 2024-01-01 --end-date 2026-11-30 --type interest
    python3 calculate.py --config amount_config.json

支持计算类型：
    - interest: 利息计算（按日利率）
    - penalty: 违约金计算（按日费率）
    - compound: 复合计算（本金+利息+违约金）
"""

import argparse
import json
import os
import sys
from datetime import datetime, date
from decimal import Decimal, ROUND_HALF_UP

# 精度设置
AMOUNT_PRECISION = Decimal("0.01")  # 精确到分
RATE_PRECISION = Decimal("0.00000001")  # 利率精度


def parse_date(date_str):
    """解析日期字符串"""
    if isinstance(date_str, date):
        return date_str
    for fmt in ["%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"]:
        try:
            return datetime.strptime(date_str, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"无法解析日期: {date_str}")


def days_between(start_date, end_date):
    """计算两个日期之间的实际天数（含起始日，不含截止日）"""
    d1 = parse_date(start_date)
    d2 = parse_date(end_date)
    if d2 < d1:
        raise ValueError(f"截止日 {end_date} 早于起始日 {start_date}")
    return (d2 - d1).days


def is_leap_year(year):
    """判断闰年"""
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def days_in_year(year):
    """获取年份天数（考虑闰年）"""
    return 366 if is_leap_year(year) else 365


def calculate_interest(principal, annual_rate, start_date, end_date, day_count_basis="actual"):
    """
    计算利息

    参数：
        principal: 本金（字符串或Decimal）
        annual_rate: 年利率（字符串或Decimal，如"0.09"表示9%）
        start_date: 起始日
        end_date: 截止日
        day_count_basis: 日数计算基准
            "actual": 实际天数/实际天数（按年天数）
            "365": 实际天数/365（不区分闰年）

    返回：
        dict: 计算结果
    """
    principal = Decimal(str(principal))
    annual_rate = Decimal(str(annual_rate))

    d1 = parse_date(start_date)
    d2 = parse_date(end_date)

    if d2 < d1:
        raise ValueError(f"截止日 {end_date} 早于起始日 {start_date}")

    # 计算实际天数
    actual_days = (d2 - d1).days

    # 按年分段计算（考虑闰年天数差异）
    if day_count_basis == "actual":
        interest = Decimal("0")
        current = d1
        while current < d2:
            year = current.year
            year_end = date(year, 12, 31)
            segment_end = min(year_end, d2)
            segment_days = (segment_end - current).days
            year_days = days_in_year(year)
            daily_rate = annual_rate / Decimal(year_days)
            segment_interest = principal * daily_rate * Decimal(segment_days)
            interest += segment_interest
            current = segment_end + datetime.timedelta(days=1) if segment_end < d2 else d2
    else:
        # 简化：实际天数/365
        daily_rate = annual_rate / Decimal(365)
        interest = principal * daily_rate * Decimal(actual_days)

    # 四舍五入到分
    interest = interest.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)

    return {
        "calculation_type": "interest",
        "principal": str(principal.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)),
        "annual_rate": str(annual_rate),
        "start_date": str(d1),
        "end_date": str(d2),
        "actual_days": actual_days,
        "day_count_basis": day_count_basis,
        "is_leap_year_affected": any(is_leap_year(y) for y in range(d1.year, d2.year + 1)),
        "interest": str(interest),
        "calculation_formula": f"{principal} × {annual_rate} × {actual_days}天 / 年天数",
    }


def calculate_penalty(base_amount, daily_rate, start_date, end_date):
    """
    计算违约金（按日费率）

    参数：
        base_amount: 计算基数
        daily_rate: 日费率（如"0.0005"表示0.05%/日）
        start_date: 起始日
        end_date: 截止日

    返回：
        dict: 计算结果
    """
    base = Decimal(str(base_amount))
    daily_rate = Decimal(str(daily_rate))

    d1 = parse_date(start_date)
    d2 = parse_date(end_date)

    actual_days = (d2 - d1).days
    penalty = base * daily_rate * Decimal(actual_days)
    penalty = penalty.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)

    return {
        "calculation_type": "penalty",
        "base_amount": str(base.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)),
        "daily_rate": str(daily_rate),
        "start_date": str(d1),
        "end_date": str(d2),
        "actual_days": actual_days,
        "penalty": str(penalty),
        "calculation_formula": f"{base} × {daily_rate} × {actual_days}天",
    }


def calculate_compound(config):
    """
    复合计算（本金+利息+违约金等）

    参数：
        config: 计算配置dict
            {
                "principal": "1000000",
                "items": [
                    {
                        "type": "interest",
                        "principal": "1000000",
                        "annual_rate": "0.09",
                        "start_date": "2024-01-01",
                        "end_date": "2026-11-30"
                    },
                    {
                        "type": "penalty",
                        "base_amount": "1000000",
                        "daily_rate": "0.0005",
                        "start_date": "2024-06-01",
                        "end_date": "2026-11-30"
                    }
                ],
                "payments": [
                    {"date": "2024-03-15", "amount": "50000"}
                ],
                "cutoff_date": "2026-11-30"
            }

    返回：
        dict: 完整计算结果
    """
    principal = Decimal(str(config.get("principal", "0")))
    items = config.get("items", [])
    payments = config.get("payments", [])
    cutoff_date = config.get("cutoff_date")

    results = []
    total = principal

    # 计算各项
    for item in items:
        if item["type"] == "interest":
            result = calculate_interest(
                item["principal"],
                item["annual_rate"],
                item["start_date"],
                item["end_date"],
                item.get("day_count_basis", "actual"),
            )
            total += Decimal(result["interest"])
        elif item["type"] == "penalty":
            result = calculate_penalty(
                item["base_amount"],
                item["daily_rate"],
                item["start_date"],
                item["end_date"],
            )
            total += Decimal(result["penalty"])
        elif item["type"] == "fixed":
            amount = Decimal(str(item["amount"]))
            result = {
                "calculation_type": "fixed",
                "description": item.get("description", ""),
                "amount": str(amount.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)),
            }
            total += amount
        results.append(result)

    # 扣减已付款
    total_payments = Decimal("0")
    payment_details = []
    for payment in payments:
        pay_amount = Decimal(str(payment["amount"]))
        total_payments += pay_amount
        payment_details.append({
            "date": payment["date"],
            "amount": str(pay_amount.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)),
        })

    total -= total_payments
    total = total.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)

    # 大写金额
    amount_upper = amount_to_chinese(total)

    return {
        "calculation_type": "compound",
        "principal": str(principal.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)),
        "items": results,
        "payments": payment_details,
        "total_payments": str(total_payments.quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)),
        "cutoff_date": cutoff_date,
        "total_amount": str(total),
        "total_amount_upper": amount_upper,
        "calculation_engine": "Python Decimal",
        "precision": "0.01（精确到分）",
        "rounding": "ROUND_HALF_UP（四舍五入）",
    }


def amount_to_chinese(amount):
    """将金额转换为大写中文"""
    amount = Decimal(str(amount))
    if amount == 0:
        return "零元整"

    digits = ["零", "壹", "贰", "叁", "肆", "伍", "陆", "柒", "捌", "玖"]
    units = ["", "拾", "佰", "仟"]
    big_units = ["", "万", "亿", "兆"]

    # 分离整数和小数部分
    integer_part = int(abs(amount))
    decimal_part = abs(amount) - integer_part
    # 精确到分
    cents = int((decimal_part * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    is_negative = amount < 0

    # 转换整数部分
    if integer_part == 0:
        integer_str = ""
    else:
        integer_str = ""
        # 按4位分组
        groups = []
        while integer_part > 0:
            groups.append(integer_part % 10000)
            integer_part //= 10000

        for i, group in enumerate(groups):
            if group == 0:
                continue
            group_str = ""
            for j in range(4):
                digit = (group // (10 ** (3 - j))) % 10
                if digit == 0:
                    if group_str and not group_str.endswith("零"):
                        group_str += "零"
                else:
                    group_str += digits[digit] + units[3 - j]
            # 去掉末尾的零
            group_str = group_str.rstrip("零")
            integer_str = group_str + big_units[i] + integer_str

    # 转换小数部分
    decimal_str = ""
    if cents > 0:
        jiao = cents // 10
        fen = cents % 10
        if jiao > 0:
            decimal_str += digits[jiao] + "角"
        if fen > 0:
            decimal_str += digits[fen] + "分"
    else:
        decimal_str = "整"

    result = ""
    if is_negative:
        result += "负"
    if integer_str:
        result += integer_str + "元"
    result += decimal_str

    return result


def generate_excel_report(calc_result, output_path):
    """生成Excel复核表"""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, Border, Side
    except ImportError:
        print("警告：openpyxl未安装，无法生成Excel复核表", file=sys.stderr)
        return False

    wb = Workbook()
    ws = wb.active
    ws.title = "金额计算明细"

    # 标题
    ws["A1"] = "金额计算明细表"
    ws["A1"].font = Font(size=14, bold=True)
    ws.merge_cells("A1:G1")
    ws["A1"].alignment = Alignment(horizontal="center")

    # 表头
    headers = ["项目", "计算基数", "利率/标准", "起始日", "截止日", "天数", "计算结果"]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=3, column=col, value=header)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")

    # 数据行
    row = 4
    if calc_result.get("principal"):
        ws.cell(row=row, column=1, value="本金")
        ws.cell(row=row, column=7, value=calc_result["principal"])
        row += 1

    for item in calc_result.get("items", []):
        if item.get("calculation_type") == "interest":
            ws.cell(row=row, column=1, value="利息")
            ws.cell(row=row, column=2, value=item["principal"])
            ws.cell(row=row, column=3, value=f"{item['annual_rate']}（年利率）")
            ws.cell(row=row, column=4, value=item["start_date"])
            ws.cell(row=row, column=5, value=item["end_date"])
            ws.cell(row=row, column=6, value=item["actual_days"])
            ws.cell(row=row, column=7, value=item["interest"])
        elif item.get("calculation_type") == "penalty":
            ws.cell(row=row, column=1, value="违约金")
            ws.cell(row=row, column=2, value=item["base_amount"])
            ws.cell(row=row, column=3, value=f"{item['daily_rate']}（日费率）")
            ws.cell(row=row, column=4, value=item["start_date"])
            ws.cell(row=row, column=5, value=item["end_date"])
            ws.cell(row=row, column=6, value=item["actual_days"])
            ws.cell(row=row, column=7, value=item["penalty"])
        elif item.get("calculation_type") == "fixed":
            ws.cell(row=row, column=1, value=item.get("description", "其他"))
            ws.cell(row=row, column=7, value=item["amount"])
        row += 1

    # 已付款
    for payment in calc_result.get("payments", []):
        ws.cell(row=row, column=1, value="已付款")
        ws.cell(row=row, column=4, value=payment["date"])
        ws.cell(row=row, column=7, value=f"-{payment['amount']}")
        row += 1

    # 合计
    ws.cell(row=row, column=1, value="合计")
    ws.cell(row=row, column=1).font = Font(bold=True)
    ws.cell(row=row, column=7, value=calc_result["total_amount"])
    ws.cell(row=row, column=7).font = Font(bold=True)

    # 大写
    ws.cell(row=row + 2, column=1, value="大写金额")
    ws.cell(row=row + 2, column=2, value=calc_result["total_amount_upper"])
    ws.merge_cells(start_row=row + 2, start_column=2, end_row=row + 2, end_column=7)

    # 截止日
    ws.cell(row=row + 3, column=1, value="计算截止日")
    ws.cell(row=row + 3, column=2, value=calc_result.get("cutoff_date", ""))

    # 计算引擎信息
    ws.cell(row=row + 4, column=1, value="计算引擎")
    ws.cell(row=row + 4, column=2, value=calc_result.get("calculation_engine", "Python Decimal"))

    # 调整列宽
    for col in range(1, 8):
        ws.column_dimensions[chr(64 + col)].width = 18

    wb.save(output_path)
    return True


def main():
    parser = argparse.ArgumentParser(description="金额计算与核验")
    parser.add_argument("--config", help="计算配置JSON文件路径")
    parser.add_argument("--principal", help="本金")
    parser.add_argument("--annual-rate", help="年利率")
    parser.add_argument("--start-date", help="起始日")
    parser.add_argument("--end-date", help="截止日")
    parser.add_argument("--type", choices=["interest", "penalty", "compound"], default="interest", help="计算类型")
    parser.add_argument("--daily-rate", help="日费率（违约金计算用）")
    parser.add_argument("--base-amount", help="计算基数（违约金计算用）")
    parser.add_argument("--output", help="输出文件路径（JSON）")
    parser.add_argument("--excel", help="Excel复核表输出路径")

    args = parser.parse_args()

    if args.config:
        with open(args.config, "r", encoding="utf-8") as f:
            config = json.load(f)
        result = calculate_compound(config)
    elif args.type == "interest":
        if not all([args.principal, args.annual_rate, args.start_date, args.end_date]):
            parser.error("利息计算需要 --principal, --annual-rate, --start-date, --end-date")
        result = calculate_interest(args.principal, args.annual_rate, args.start_date, args.end_date)
    elif args.type == "penalty":
        if not all([args.base_amount, args.daily_rate, args.start_date, args.end_date]):
            parser.error("违约金计算需要 --base-amount, --daily-rate, --start-date, --end-date")
        result = calculate_penalty(args.base_amount, args.daily_rate, args.start_date, args.end_date)
    else:
        parser.error("复合计算需要 --config 参数")

    # 输出结果
    output = json.dumps(result, ensure_ascii=False, indent=2)
    print(output)

    # 写入文件
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(output)

    # 生成Excel
    if args.excel:
        generate_excel_report(result, args.excel)
        print(f"\nExcel复核表已生成：{args.excel}", file=sys.stderr)


if __name__ == "__main__":
    main()
