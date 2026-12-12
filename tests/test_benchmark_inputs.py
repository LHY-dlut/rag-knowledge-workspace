"""Only local input validation. No model, database, or HTTP calls."""

import json
import runpy
import sys
from pathlib import Path

import pytest


@pytest.fixture
def runner(tmp_path, monkeypatch):
    prepared = tmp_path / "prepared"
    (prepared / "crud").mkdir(parents=True)
    monkeypatch.setenv("BENCH_PREPARED_DIR", str(prepared))
    script = Path(__file__).resolve().parents[1] / "benchmark/run_crud_benchmark.py"
    return runpy.run_path(str(script)), prepared


def test_ingest_uses_selected_corpus_only(runner, tmp_path):
    module, prepared = runner
    load = module["fetch_allowlist"]
    with pytest.raises(SystemExit, match="缺少入库清单"):
        load()
    manifest = prepared / "crud_ingestion_allowlist.json"
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    manifest.write_text('{"documents":[{"path":"../outside.txt"}]}', encoding="utf-8")
    with pytest.raises(SystemExit, match="指定数据目录"):
        load()
    (prepared / "corpus").mkdir()
    doc = prepared / "corpus/doc1.txt"
    doc.write_text("open", encoding="utf-8")
    manifest.write_text('{"documents":[{"path":"corpus/doc1.txt"}]}', encoding="utf-8")
    assert Path(load()[0]["path"]) == doc.resolve()


@pytest.mark.parametrize("status", [None, "pending", "unknown"])
def test_unreviewed_inputs_stop_before_credentials(runner, monkeypatch, status):
    module, prepared = runner
    (prepared / "crud/cases.json").write_text('[{"case_id":"q1","split":"test"}]', encoding="utf-8")
    path = prepared / "review.json"
    cases = [] if status is None else [{"case_id": "q1", "review_status": status}]
    path.write_text(json.dumps({"cases": cases}), encoding="utf-8")
    args = ["run_crud_benchmark.py", "--review-file", str(path)]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit, match="请先完成"):
        module["main"]()
    monkeypatch.setattr(sys, "argv", [*args, "--check-only"])
    with pytest.raises(SystemExit) as error:
        module["main"]()
    assert error.value.code == 1
