from __future__ import annotations

import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.domain.vocabulary import aliases_for
from emb1c.infrastructure.indexer import extract_index_entry

runner = CliRunner()


def _spans(source: str, suffix: str) -> dict[str, tuple[str, int, int]]:
    return {s.name: (s.kind, s.start, s.end) for s in extract_index_entry(source, suffix)[1]}


def test_go_symbols_with_receivers_and_ranges() -> None:
    src = (
        "package x\n\n"
        "type Server struct {\n    Port int\n}\n\n"
        "func (s *Server) Start() error {\n    if s.Port == 0 {\n        return nil\n    }\n"
        "    return nil\n}\n\n"
        "func NewServer() *Server {\n    return &Server{}\n}\n"
    )
    spans = _spans(src, ".go")
    assert spans["Server"] == ("class", 3, 5)
    assert spans["Server.Start"] == ("method", 7, 12)
    assert spans["NewServer"] == ("def", 14, 16)


def test_rust_symbols_survive_lifetimes_and_braces_in_strings() -> None:
    src = (
        "impl Config {\n"
        "    pub fn new(name: &str) -> Self {\n        Config { name: name.to_string() }\n    }\n\n"
        "    fn label<'a>(&'a self) -> &'a str {\n        \"}\"\n    }\n}\n\n"
        "pub async fn run() {}\n"
    )
    spans = _spans(src, ".rs")
    assert spans["Config"] == ("class", 1, 9)
    assert spans["Config.new"] == ("method", 2, 4)
    assert spans["Config.label"] == ("method", 6, 8)
    assert spans["run"] == ("def", 11, 11)


def test_java_and_csharp_methods_are_qualified_by_their_class() -> None:
    java = (
        "public class OrderService {\n    private int count;\n\n"
        "    public Order createOrder(String id) {\n        if (id == null) {\n"
        "            throw new IllegalStateException();\n        }\n        return new Order(id);\n"
        "    }\n}\n"
    )
    spans = _spans(java, ".java")
    assert spans["OrderService"] == ("class", 1, 10)
    assert spans["OrderService.createOrder"] == ("method", 4, 9)
    assert "OrderService.if" not in spans

    csharp = (
        "namespace App {\n    public class Billing\n    {\n"
        "        public decimal ComputeTotal(List<int> items)\n        {\n"
        "            return items.Sum();\n        }\n    }\n}\n"
    )
    cs = _spans(csharp, ".cs")
    assert cs["Billing.ComputeTotal"] == ("method", 4, 7)


def test_ruby_php_ts_and_c_symbols() -> None:
    ruby = "class Cart\n  def add_item(item)\n    @items << item\n  end\n\n  def total\n    1\n  end\nend\n"
    spans = _spans(ruby, ".rb")
    assert spans["Cart.add_item"] == ("method", 2, 4)
    assert spans["Cart.total"] == ("method", 6, 8)

    php = "<?php\nclass UserRepo {\n    public function findById($id) {\n        return null;\n    }\n}\n"
    assert _spans(php, ".php")["UserRepo.findById"] == ("method", 3, 5)

    ts = "export class A {\n  go() {}\n}\nexport function load() {\n  return 1;\n}\nexport const fmt = (a: number): string => `${a}`;\n"
    ts_spans = _spans(ts, ".ts")
    assert ts_spans["A"] == ("class", 1, 3)
    assert ts_spans["load"] == ("def", 4, 6)
    assert ts_spans["fmt"] == ("def", 7, 7)

    c = "static int add(int a, int b)\n{\n    return a + b;\n}\n\nint main(void) {\n    return add(1, 2);\n}\n"
    c_spans = _spans(c, ".c")
    assert c_spans["add"] == ("def", 1, 4)
    assert c_spans["main"] == ("def", 6, 8)


def test_rust_new_is_not_treated_as_a_keyword() -> None:
    assert "C.new" in _spans("impl C {\n    pub fn new() -> Self {\n        C\n    }\n}\n", ".rs")


def test_portuguese_verb_forms_and_plurals_map_to_english() -> None:
    for word in ("adicionar", "adicione", "adicionado", "adicionando"):
        assert "add" in aliases_for(word), word
    assert "file" in aliases_for("arquivos")
    assert "config" in aliases_for("configuracoe")
    assert aliases_for("zzzxyz") == []


def _brief(task: str) -> dict:
    res = runner.invoke(app, ["brief", task, "--json"])
    assert res.exit_code == 0, res.output
    return json.loads(res.output)


def _project(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    files = {
        "src/api/auth.py": "def create_jwt_token(user_id):\n    return user_id\n",
        "src/billing/invoice.py": "def compute_invoice_total(items):\n    return sum(items)\n",
        "src/plans/subs.py": "def charge_subscription(customer):\n    return customer\n",
    }
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0


def test_portuguese_task_finds_english_identifiers(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    data = _brief("criar o token jwt para o usuário")
    assert data["files"][0]["path"] == "src/api/auth.py"
    assert data["confidence"] in ("high", "medium")

    totals = _brief("calcular o total da fatura")
    assert totals["files"][0]["path"] == "src/billing/invoice.py"


def test_project_glossary_bridges_domain_terms(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    before = _brief("cobrar a mensalidade")
    assert "mensalidade" in before["unknown_terms"]

    config = tmp_path / ".emb1c" / "config.yaml"
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    data["glossary"] = {"mensalidade": ["subscription", "charge"]}
    config.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    after = _brief("cobrar a mensalidade")
    assert after["files"][0]["path"] == "src/plans/subs.py"
    assert "mensalidade" not in after["unknown_terms"]


def test_unchanged_task_files_are_not_rewritten(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    assert runner.invoke(app, ["plan", "create", "P", "--slug", "p"]).exit_code == 0
    for title in ("First task", "Second task"):
        assert runner.invoke(app, ["plan", "add-task", title, "--plan", "p"]).exit_code == 0

    tasks_dir = tmp_path / ".emb1c" / "plans" / "p" / "tasks"
    first = tasks_dir / "01-first-task.md"
    stamp = first.stat().st_mtime_ns

    assert runner.invoke(app, ["plan", "next", "--plan", "p", "--claim", "a1"]).exit_code == 0
    assert "doing" in first.read_text(encoding="utf-8")

    assert runner.invoke(app, ["plan", "add-task", "Third task", "--plan", "p"]).exit_code == 0
    second = tasks_dir / "02-second-task.md"
    second_stamp = second.stat().st_mtime_ns
    assert runner.invoke(app, ["plan", "add-task", "Fourth task", "--plan", "p"]).exit_code == 0
    assert second.stat().st_mtime_ns == second_stamp
    assert first.stat().st_mtime_ns >= stamp
