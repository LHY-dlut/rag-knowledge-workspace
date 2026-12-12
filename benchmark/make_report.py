"""读取 CRUD-RAG 评测 JSON，在同一目录生成同名 Markdown 报告。"""

import argparse
import json
from pathlib import Path

METRIC_LABELS = [
    ("valid_cases", "有效题数"),
    ("missing_cases", "缺失题数"),
    ("context_recall", "Context Recall"),
    ("context_precision", "Context Precision"),
    ("faithfulness", "Faithfulness"),
    ("answer_relevancy", "Answer Relevancy"),
    ("document_recall", "Document Recall"),
    ("refusal_rate", "拒答率"),
]


def fmt(value) -> str:
    if value is None:
        return "缺失"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="run_crud_benchmark.py 导出的 JSON 文件")
    path = parser.parse_args().report
    data = json.loads(path.read_text(encoding="utf-8"))
    strategies = list(data["strategies"].keys())
    lines = [
        "# CRUD-RAG 检索策略评测",
        "",
        f"报告生成于 {data['generated_at']}。人工确认文件 SHA-256 为 `{data['review_file_sha256']}`。",
        "",
        "> 结果仅适用于本次语料、标注与检索配置。缺失值单列，不补零。",
        "",
        "## 总体指标",
        "",
        "| 指标 | " + " | ".join(strategies) + " |",
        "|---|" + "---|" * len(strategies),
    ]
    for key, label in METRIC_LABELS:
        row = [fmt(data["strategies"][s]["aggregate"].get(key)) for s in strategies]
        lines.append(f"| {label} | " + " | ".join(row) + " |")

    lines += [
        "",
        "## 索引快照",
        "",
        f"- 知识库 `{data['freeze']['kb_id']}`，版本 {data['freeze']['kb_revision']}",
        f"- 快照记录于 {data['freeze']['frozen_at']}，包含 {len(data['freeze']['documents'])} 份文档",
        "",
    ]

    dropped = sum(len(f["dropped"]) for f in data["fact_report"])
    lines += [
        "## 标注与绑定",
        "",
        f"- 分解了 {len(data['fact_report'])} 道题的答案，剔除无法逐字定位的事实 {dropped} 条",
        f"- 发现 {len(data['bind_problems'])} 条证据区间绑定问题",
        f"- 人工核对时标记了 {len(data['cases_noev'])} 道无证据题和 {len(data['cases_flagged'])} 道存疑题",
        "",
    ]
    if data["bind_problems"]:
        lines += ["### 绑定问题明细（最多 20 条）", ""]
        lines += [f"- {p}" for p in data["bind_problems"][:20]]
        lines += [""]

    lines += [
        "## 逐题结果",
        "",
        "| 题号 | 策略 | 状态 | CR | CP | Faith | AR | 拒答 | 耗时ms |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for s in strategies:
        for i, r in enumerate(data["strategies"][s]["results"], 1):
            m = r.get("metrics", {})
            lines.append(
                f"| {i} | {s} | {r['status']} | {fmt(m.get('context_recall'))} | "
                f"{fmt(m.get('context_precision'))} | {fmt(m.get('faithfulness'))} | "
                f"{fmt(m.get('answer_relevancy'))} | {fmt(m.get('rejected'))} | {fmt(m.get('elapsed_ms'))} |"
            )
    lines += [
        "",
        "## 口径说明",
        "",
        "- Context Recall 衡量检索证据覆盖了多少参考事实。",
        "- Context Precision 表示相关证据在检索结果中的平均精度（AP）。",
        "- Faithfulness 衡量回答中的陈述有多少得到引用证据支持。",
        "- Answer Relevancy 衡量回答对问题的回应程度，取值范围为 0 到 1。",
    ]
    out = path.with_suffix(".md")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
