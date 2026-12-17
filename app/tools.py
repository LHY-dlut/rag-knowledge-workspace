import ast
import math
import operator
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from app.schemas import StrictModel

SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "search_knowledge",
        "description": "在当前用户已授权的知识库检索事实依据",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}
CALCULATOR_TOOL = {
    "type": "function",
    "function": {
        "name": "calculator",
        "description": "计算简单算术，禁止执行代码",
        "parameters": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
            "additionalProperties": False,
        },
    },
}


class SearchArguments(StrictModel):
    query: str = Field(min_length=1, max_length=2000)


class CalculatorArguments(StrictModel):
    expression: str = Field(min_length=1, max_length=200)


class ClockArguments(StrictModel):
    timezone: Literal["Asia/Shanghai", "UTC"] = "Asia/Shanghai"


CLOCK_TOOL = {
    "type": "function",
    "function": {
        "name": "current_time",
        "description": "读取系统当前时间，仅限上海或 UTC 时区",
        "parameters": ClockArguments.model_json_schema(),
    },
}


class DateGapArguments(StrictModel):
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class ConvertArguments(StrictModel):
    value: str = Field(pattern=r"^-?\d{1,12}(\.\d{1,9})?$")
    source: Literal["元", "万元", "亿元", "克", "千克", "吨", "米", "千米"]
    target: Literal["元", "万元", "亿元", "克", "千克", "吨", "米", "千米"]


def days_between(start: str, end: str) -> str:
    return f"{(date.fromisoformat(end) - date.fromisoformat(start)).days} 天"


_UNITS = {
    "元": ("money", 0),
    "万元": ("money", 4),
    "亿元": ("money", 8),
    "克": ("mass", 0),
    "千克": ("mass", 3),
    "吨": ("mass", 6),
    "米": ("length", 0),
    "千米": ("length", 3),
}


def convert_unit(value: str, source: str, target: str) -> str:
    category, power = _UNITS[source]
    other, target_power = _UNITS[target]
    if category != other:
        raise ValueError("仅支持同一类别的单位换算")
    result = Decimal(value).scaleb(power - target_power)
    return f"{result.normalize():f} {target}"


def current_time(timezone: str = "Asia/Shanghai") -> str:
    return datetime.now(ZoneInfo(timezone)).isoformat(timespec="seconds")


def calculate(expression: str) -> str:
    tree = ast.parse(expression, mode="eval")
    if len(list(ast.walk(tree))) > 40:
        raise ValueError("计算式过长")
    binary = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }
    unary = {ast.UAdd: operator.pos, ast.USub: operator.neg}

    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            result = node.value
        elif isinstance(node, ast.UnaryOp) and type(node.op) in unary:
            result = unary[type(node.op)](visit(node.operand))
        elif isinstance(node, ast.BinOp) and type(node.op) in binary:
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 8:
                raise ValueError("指数过大")
            result = binary[type(node.op)](left, right)
        else:
            raise ValueError("只支持数字、括号及算术运算")
        if isinstance(result, complex) or not math.isfinite(result) or abs(result) > 1e12:
            raise ValueError("计算结果超出范围")
        return result

    return str(visit(tree))


def _spec(name, description, schema):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": schema.model_json_schema(),
        },
    }


TOOL_SPECS = [
    CALCULATOR_TOOL,
    CLOCK_TOOL,
    _spec(
        "days_between",
        "计算两个明确日期的相隔天数，结束减开始。如：相隔 2024-02-28 2024-03-01",
        DateGapArguments,
    ),
    _spec(
        "convert_unit",
        "同类单位换算，限金额、质量、长度。如：换算 1.25 亿元 到 万元",
        ConvertArguments,
    ),
]
ARGUMENTS = {
    "calculator": CalculatorArguments,
    "current_time": ClockArguments,
    "days_between": DateGapArguments,
    "convert_unit": ConvertArguments,
}
HANDLERS = {
    "calculator": calculate,
    "current_time": current_time,
    "days_between": days_between,
    "convert_unit": convert_unit,
}
PREFIXES = {
    "current_time": "当前系统时间：",
    "calculator": "计算结果：",
    "days_between": "相隔天数：",
    "convert_unit": "换算结果：",
}
