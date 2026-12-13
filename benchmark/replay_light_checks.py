"""离线重放历史 Light 核验节点。复用当时的模型判断，结果只反映核验规则变化。"""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.check_protocol import answer_citation_coverage, answer_year_binding, bind_check
from app.evidence_protocol import MARKER, prepare_citations
from app.light_check import LightCheckDecision, model_payload, number_binding

ROOT = Path(__file__).resolve().parents[1]
ARM = "agentic_light"
# Freeze the literal rule from e5cbb32 independently of the candidate's tokenizer.
LEGACY_NUMBER = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[%％])?")


class ReplayError(ValueError):
    """Inconsistent history. Never include model text or source content in diagnostics."""


def require(condition, message):
    if not condition:
        raise ReplayError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def legacy_binding(judgment):
    failures = []
    for claim in judgment.evidence_protocol["claims"]:
        answer = claim["answer_binding"]
        text = MARKER.sub("", answer.get("original_quote", ""))
        evidence = "\n".join(e.get("original_quote", "") for e in claim["evidence"])
        available = set(LEGACY_NUMBER.findall(evidence))
        failures.extend(
            {"answer_span_id": answer.get("selected_span_id"), "number": token}
            for token in LEGACY_NUMBER.findall(text)
            if token not in available
        )
    return {
        "passed": not failures,
        "unsupported_numbers": failures,
        "semantic_support_checked": False,
        "rule": "numeric token must occur in the selected literal evidence of this claim",
    }


def preflight(audit, sources, label):
    rendered, expected = prepare_citations(audit["raw_answer"], sources)
    if not any(s["content"].strip() for s in sources):
        expected.update(passed=False, failure_types=["context_evidence_missing"])
    citation_ok = expected["passed"]
    coverage, years = {}, {}
    if citation_ok:
        coverage = answer_citation_coverage(rendered)
        years = answer_year_binding(rendered, sources)
        expected.update(
            answer_citation_coverage=coverage,
            answer_year_binding=years,
            passed=coverage["passed"] and years["passed"],
            failure_types=coverage["failure_types"] + years["failure_types"],
        )
    for key, value in expected.items():
        require(audit.get(key) == value, f"{label}: inconsistent {key}")
    return {
        "passed": expected["passed"],
        "citation_passed": citation_ok,
        "coverage_passed": coverage.get("passed"),
        "year_passed": years.get("passed"),
        "failure_types": expected["failure_types"],
    }


def replay_node(qid, step, sources, traces):
    ordinal = step["ordinal"]
    label = f"{qid} #{ordinal}"
    output = step["output_summary"]
    audit = output["citation_protocol"]
    require(audit["policy"] == "light-v1", f"{label}: unexpected check policy")
    checks = preflight(audit, sources, label)
    node = {
        "qid": qid,
        "ordinal": ordinal,
        "draft_sha256": sha256(audit["raw_answer"].encode()),
        "preflight": checks,
        "semantic_passed": None,
        "evidence_binding_passed": None,
        "legacy_binding": None,
        "current_binding": None,
        "legacy_check_passed": False,
        "current_check_passed": False,
    }
    if checks["passed"] and traces is not None:
        trace = next(traces, None)
        require(trace is not None, f"{label}: missing check trace")
        payload = model_payload(audit["rendered_answer"], sources, trace["input"]["query"])
        require(trace["input"] == payload, f"{label}: inconsistent trace draft or sources")
        require(trace.get("output") == audit.get("semantic_decision"), f"{label}: trace decision")

    if not checks["passed"]:
        if not checks["citation_passed"]:
            node["status"] = "citation_preflight"
        elif not checks["coverage_passed"]:
            node["status"] = "coverage_preflight"
        else:
            node["status"] = "year_preflight"
        require("invalid_output" not in audit, f"{label}: invalid preflight history")
    elif "invalid_output" in audit:
        # No parseable decision was preserved for these historical calls.
        node["status"] = "schema_invalid"
        node["invalid_output_type"] = audit["invalid_output"]["type"]
    else:
        try:
            decision = LightCheckDecision.model_validate(audit["semantic_decision"])
        except ValidationError:
            raise ReplayError(f"{label}: recorded decision no longer validates") from None
        judgment = bind_check(decision, audit["rendered_answer"], sources)
        evidence = judgment.model_dump(mode="json")["evidence_protocol"]
        require(evidence == audit["evidence_protocol"], f"{label}: inconsistent evidence binding")
        legacy = legacy_binding(judgment)
        require(legacy == audit["number_binding"], f"{label}: inconsistent legacy number binding")
        current = number_binding(judgment)
        node.update(
            status="valid",
            semantic_passed=all(c.verdict == "supported" for c in decision.checks),
            evidence_binding_passed=evidence["passed"],
            legacy_binding=legacy,
            current_binding=current,
            legacy_check_passed=judgment.passed and legacy["passed"],
            current_check_passed=judgment.passed and current["passed"],
        )
    if node["status"] != "valid":
        require(
            not {"semantic_decision", "evidence_protocol", "number_binding"}.intersection(audit),
            f"{label}: unexpected decision on skipped binding",
        )
    require(output["check"]["passed"] is node["legacy_check_passed"], f"{label}: legacy verdict")
    return node


def replay_record(record, material, step_ids):
    qid = record["qid"]
    sources = material["sources"]
    extra = record["extra"]
    require(isinstance(sources, list) and sources, f"{qid}: missing sources")
    ids = [s["source_id"] for s in sources]
    require(all(ids) and len(ids) == len(set(ids)), f"{qid}: duplicate or empty source_id")
    if "retrieval_attempts" in extra:
        require(extra["retrieval_attempts"][-1]["sources"] == sources, f"{qid}: sources mismatch")
    if "contexts" in record:
        require(record["contexts"] == [s["content"] for s in sources], f"{qid}: contexts mismatch")
    traces = None
    if "model_trace" in extra:
        traces = (t for t in extra["model_trace"] if t["task"] == "check_light")
    nodes, final_audit = [], None
    previous = 0
    draft_chars = None
    for step in extra["steps"]:
        ordinal = step["ordinal"]
        require(type(ordinal) is int and ordinal > previous, f"{qid}: duplicate or unordered node")
        previous = ordinal
        if step["node"] == "generate":
            draft_chars = step["output_summary"]["draft_chars"]
        if step["node"] != "check":
            continue
        if "id" in step:
            require(step["id"] not in step_ids, f"{qid}: duplicate check id")
            step_ids.add(step["id"])
        final_audit = step["output_summary"]["citation_protocol"]
        if draft_chars is not None:
            require(len(final_audit["raw_answer"]) == draft_chars, f"{qid}: draft length mismatch")
        nodes.append(replay_node(qid, step, sources, traces))
    require(traces is None or next(traces, None) is None, f"{qid}: unused check trace")
    if "citation_protocol" in extra:
        require(extra["citation_protocol"] == final_audit, f"{qid}: final audit mismatch")
    if "final_draft" in material:
        raw_answer = final_audit["raw_answer"] if final_audit else None
        require(material["final_draft"] == raw_answer, f"{qid}: final draft mismatch")
    return nodes


def replay(records_path: Path, sources_path: Path):
    records_data, sources_data = records_path.read_bytes(), sources_path.read_bytes()
    index = {}
    for row in json.loads(sources_data):
        if row["arm"] == ARM:
            qid = row["qid"]
            require(qid not in index, f"{qid}: duplicate source row")
            index[qid] = row

    nodes, skipped, digests, step_ids = [], [], {}, set()
    recorded_sources = set()
    for line in records_data.decode("utf-8-sig").splitlines():
        record = json.loads(line)
        qid = record["qid"]
        require(record["arm"] == ARM, f"{qid}: unexpected arm")
        require(qid and qid not in digests, f"{qid}: duplicate or empty record qid")
        require(qid in index, f"{qid}: no matching source row")
        original_sha = record.get("run_meta", {}).get("arm_info", {}).get("actual_source_sha")
        if original_sha:
            recorded_sources.add(original_sha)
        material = index[qid]
        rows = replay_record(record, material, step_ids)
        if not rows:
            skipped.append(qid)
        nodes.extend(rows)
        serialized = json.dumps(
            material["sources"], sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        digests[qid] = sha256(serialized.encode())
    require(digests, "empty records file")

    valid = [n for n in nodes if n["status"] == "valid"]
    summary = {
        "records": len(digests),
        "records_without_check": len(skipped),
        "sources_without_record": len(index) - len(digests),
        "check_nodes": len(nodes),
        "status_counts": dict(Counter(n["status"] for n in nodes)),
        "binding_changed": sum(
            n["legacy_binding"]["passed"] != n["current_binding"]["passed"] for n in valid
        ),
        "check_changed": sum(n["legacy_check_passed"] != n["current_check_passed"] for n in nodes),
    }
    for version in ("legacy", "current"):
        passed = sum(n[f"{version}_binding"]["passed"] for n in valid)
        summary[f"{version}_binding_passed"] = passed
        summary[f"{version}_binding_failed"] = len(valid) - passed
        summary[f"{version}_check_passed"] = sum(n[f"{version}_check_passed"] for n in nodes)

    modules = [
        "benchmark/replay_light_checks.py",
        "app/check_protocol.py",
        "app/evidence_protocol.py",
        "app/light_check.py",
        "app/schemas.py",
    ]
    manifest = {
        "scope": "仅比较历史核验节点的规则变化。复用历史模型决策，未调用模型，未重跑后续分支，不能推算端到端答对率。",
        "arm": ARM,
        "legacy_rule_revision": "e5cbb320b1e45aba2741aa1cdbb2e6084f688a06",
        "records_sha256": sha256(records_data),
        "sources_sha256": sha256(sources_data),
        "historical_code_sha256": sorted(recorded_sources),
        "module_sha256": {path: sha256((ROOT / path).read_bytes()) for path in modules},
        "matched_sources_sha256": digests,
        "qids_without_check": skipped,
        "source_qids_without_record": sorted(index.keys() - digests.keys()),
    }
    return {"manifest": manifest, "summary": summary, "nodes": nodes}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", required=True, type=Path, help="Light 历史生成记录 JSONL")
    parser.add_argument(
        "--sources", required=True, type=Path, help="含 qid、arm、sources 的审阅材料 JSON"
    )
    parser.add_argument(
        "--output", required=True, type=Path, help="新建 JSON 报告，拒绝覆盖已有文件"
    )
    args = parser.parse_args(argv)
    try:
        report = replay(args.records, args.sources)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except (OSError, ReplayError) as exc:
        parser.error(str(exc))
    except (KeyError, TypeError, IndexError, AttributeError, ValueError) as exc:
        parser.error(f"输入结构无效 ({type(exc).__name__})")
    print(json.dumps(report["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
