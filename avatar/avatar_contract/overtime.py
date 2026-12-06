"""Shared validation for the HR overtime submission payload."""
from __future__ import annotations

from datetime import date

OVERTIME_TYPES = {"workday": "工作日延时", "rest_day": "休息日", "statutory_holiday": "法定休假日"}
COMPENSATIONS = {"compensatory": "补休", "pay": "加班工资"}
HOLIDAY_ERROR = "依据《工资支付暂行规定》第十三条，法定休假日加班应依法支付 300% 工资，不能仅以补休替代。"


def validate_overtime(params):
    keys = {"workDate", "hours", "overtimeType", "compensation", "reason"}
    if not isinstance(params, dict) or set(params) != keys:
        raise ValueError("请提供加班日期、时长、日期类型、补偿方式和事由")
    work_date = params["workDate"]
    try:
        if not isinstance(work_date, str) or date.fromisoformat(work_date).isoformat() != work_date:
            raise ValueError
    except ValueError:
        raise ValueError("加班日期必须是有效的 YYYY-MM-DD 日期") from None
    hours = params["hours"]
    if type(hours) not in (int, float) or not 0.5 <= hours <= 16.0:
        raise ValueError("加班时长须为 0.5 至 16 小时")
    kind, compensation = params["overtimeType"], params["compensation"]
    if kind not in tuple(OVERTIME_TYPES) or compensation not in tuple(COMPENSATIONS):
        raise ValueError("加班类型或补偿方式无效")
    if kind == "statutory_holiday" and compensation == "compensatory":
        raise ValueError(HOLIDAY_ERROR)
    if kind == "workday" and compensation == "compensatory":
        raise ValueError("工作日延时加班应依法支付加班工资，请选择加班工资")
    reason = params["reason"]
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 2000:
        raise ValueError("加班事由须为 1–2000 字")
    return {**params, "hours": float(hours), "reason": reason.strip()}

