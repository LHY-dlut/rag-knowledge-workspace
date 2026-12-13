"""Synthetic frozen Light checks. No private evaluation text or model calls."""

import copy
import hashlib
import json

import pytest

from app.check_protocol import answer_citation_coverage, answer_year_binding, bind_check
from app.evidence_protocol import prepare_citations
from app.light_check import LightCheckDecision, model_payload
from benchmark.replay_light_checks import ARM, ReplayError, main, replay


def example(qid, kind):
    sources = [{"source_id": "S1", "content": "示例预算为8,760万元，已核准。"}]
    number = "8,760" if kind == "literal" else "8760"
    draft = ("2024年" if kind == "year" else "") + f"示例预算为{number}万元[S1]。"
    rendered, audit = prepare_citations(draft, sources)
    years = answer_year_binding(rendered, sources)
    audit.update(
        policy="light-v1",
        answer_citation_coverage=answer_citation_coverage(rendered),
        answer_year_binding=years,
        passed=years["passed"],
        failure_types=years["failure_types"],
    )
    traces = []
    if years["passed"]:
        traces.append({"task": "check_light", "input": model_payload(rendered, sources, "预算")})
        if kind == "invalid":
            audit["invalid_output"] = {"type": "CheckProtocolError", "count": 1}
        else:
            claim = {
                "answer_span_id": "A:E1",
                "verdict": "unsupported" if kind == "unsupported" else "supported",
                "evidence": [{"source_id": "S1", "span_id": "S1:E1"}],
                "reason": "测试",
                "subject_supported": kind != "unsupported",
                "time_supported": True,
                "conditions_supported": True,
                "polarity_supported": True,
            }
            decision = {"checks": [claim]}
            judgment = bind_check(LightCheckDecision.model_validate(decision), rendered, sources)
            traces[0]["output"] = copy.deepcopy(decision)
            audit.update(
                semantic_decision=decision,
                evidence_protocol=judgment.model_dump(mode="json")["evidence_protocol"],
                number_binding={
                    "passed": kind == "literal",
                    "unsupported_numbers": []
                    if kind == "literal"
                    else [{"answer_span_id": "A:E1", "number": number}],
                    "semantic_support_checked": False,
                    "rule": "numeric token must occur in the selected literal evidence of this claim",
                },
            )
    step = {
        "node": "check",
        "ordinal": 1,
        "id": qid + "-first",
        "output_summary": {"citation_protocol": audit, "check": {"passed": kind == "literal"}},
    }
    extra = {
        "steps": [step],
        "model_trace": traces,
        "retrieval_attempts": [{"sources": copy.deepcopy(sources)}],
    }
    return (
        {"qid": qid, "arm": ARM, "extra": extra},
        {"qid": qid, "arm": ARM, "sources": sources, "final_draft": draft},
    )


def write_inputs(tmp_path, records, sources):
    logs = tmp_path / "records.jsonl"
    frozen = tmp_path / "sources.json"
    logs.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
    frozen.write_text(json.dumps(sources), encoding="utf-8")
    return logs, frozen


def test_replay_preserves_retries_and_skipped_checks(tmp_path, capsys):
    records, rows = map(
        list, zip(*(example(k, k) for k in ["group", "unsupported", "year", "invalid"]))
    )
    retry, last = example("group", "literal")
    retry["extra"]["steps"][0].update(ordinal=2, id="retry")
    for key in ("steps", "model_trace"):
        records[0]["extra"][key].extend(retry["extra"][key])
    rows[0] = last
    records.append({"qid": "skip", "arm": ARM, "extra": {"steps": []}})
    rows.extend(
        [
            {"qid": "skip", "arm": ARM, "sources": rows[0]["sources"]},
            {"qid": "group", "arm": "other", "sources": None},
            {"qid": "extra", "arm": ARM, "sources": rows[0]["sources"]},
        ]
    )
    logs, frozen = write_inputs(tmp_path, records, rows)
    output = tmp_path / "report.json"
    args = ["--records", str(logs), "--sources", str(frozen), "--output", str(output)]
    main(args)
    data = output.read_bytes()
    assert "示例预算" not in data.decode() + capsys.readouterr().out
    report = json.loads(data)
    summary = report["summary"]
    assert summary["status_counts"] == {"valid": 3, "schema_invalid": 1, "year_preflight": 1}
    assert (summary["binding_changed"], summary["check_changed"]) == (2, 1)
    assert (summary["legacy_binding_passed"], summary["legacy_binding_failed"]) == (1, 2)
    first, second, unsupported, year, invalid = report["nodes"]
    assert [(n["qid"], n["ordinal"]) for n in (first, second)] == [("group", 1), ("group", 2)]
    assert not first["legacy_check_passed"] and first["current_check_passed"]
    assert second["legacy_check_passed"] and second["current_check_passed"]
    assert not unsupported["semantic_passed"] and not unsupported["current_check_passed"]
    assert unsupported["evidence_binding_passed"] and unsupported["current_binding"]["passed"]
    assert not year["preflight"]["year_passed"] and invalid["preflight"]["passed"]
    for node in (year, invalid):
        assert node["legacy_binding"] is node["current_binding"] is node["semantic_passed"] is None
        assert not node["current_check_passed"]
    manifest = report["manifest"]
    assert manifest["qids_without_check"] == ["skip"]
    assert manifest["source_qids_without_record"] == ["extra"]
    assert manifest["records_sha256"] == hashlib.sha256(logs.read_bytes()).hexdigest()
    assert manifest["sources_sha256"] == hashlib.sha256(frozen.read_bytes()).hexdigest()
    assert "app/light_check.py" in manifest["module_sha256"]
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2 and output.read_bytes() == data


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        ("record", "duplicate or empty record"),
        ("row", "duplicate source row"),
        ("id", "duplicate or empty source_id"),
        ("missing", "no matching source row"),
        ("node", "duplicate or unordered node"),
        ("source", "sources mismatch"),
        ("trace", "inconsistent trace draft"),
        ("draft", "inconsistent rendered_answer"),
        ("final", "final draft mismatch"),
        ("audit", "inconsistent legacy number binding"),
        ("original", "legacy verdict"),
    ],
)
def test_inconsistent_history_fails_closed(tmp_path, damage, message):
    record, row = example("q1", "group")
    records, rows = [record], [row]
    extra = record["extra"]
    output = extra["steps"][0]["output_summary"]
    match damage:
        case "record":
            records.append(record)
        case "row":
            rows.append(row)
        case "id":
            row["sources"] *= 2
        case "missing":
            rows.clear()
        case "node":
            extra["steps"] *= 2
        case "source":
            row["sources"][0]["content"] += "改"
        case "trace":
            extra["model_trace"][0]["input"]["answer"] += "改"
        case "draft":
            output["citation_protocol"]["rendered_answer"] += "改"
        case "final":
            row["final_draft"] += "改"
        case "audit":
            output["citation_protocol"]["number_binding"]["unsupported_numbers"] = []
        case "original":
            output["check"]["passed"] = True
    with pytest.raises(ReplayError, match=message):
        replay(*write_inputs(tmp_path, records, rows))
