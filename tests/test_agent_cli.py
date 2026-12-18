"""Exercise the agent CLI from a product checkout, a clone of Atlas and a portable kit."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "AtlasKit"
PYTHON = [sys.executable, "-S", "-B"]


def objects(answer):
    return {(row["kind"], row["id"]): row for row in answer["items"]}


class AgentCliTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="Atlas CLI ")
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "my project"
        shutil.copytree(KIT / "examples/quantity", self.project)
        self.model = self.project / "atlas"

    def invoke(self, *args, cwd=None, launcher=None, fail=False, env=None):
        cmd = launcher or [*PYTHON, ROOT / "tools/agent.py"]
        result = subprocess.run(
            [*cmd, *args], cwd=cwd or self.project, env=env, capture_output=True,
            text=True, encoding="utf-8", timeout=15,
        )
        if fail:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertTrue(result.stderr.strip())
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        limit = int(args[args.index("--max-chars") + 1]) if "--max-chars" in args else 8000
        self.assertLessEqual(len(result.stdout), limit)
        return result.stdout

    def query(self, command, *args, **options):
        answer = json.loads(self.invoke(command, *args, "--json", **options))
        self.assertEqual(answer["command"], command)
        self.assertIsInstance(answer["items"], list)
        self.assertIsInstance(answer["truncated"], bool)
        return answer

    def test_overview(self):
        options = {"cwd": ROOT, "launcher": [*PYTHON, "-m", "tools.agent"]}
        args = ("overview", "--model", "AtlasKit/examples/helpdesk/atlas")
        overview = self.query(*args, **options)
        self.assertEqual(overview["product"], "Helpdesk")
        counts = {"requirements": 5, "modules": 4, "transitions": 15, "scenarios": 6, "tests": 6}
        for key, value in counts.items():
            self.assertEqual(overview["counts"][key], value)
        cards = objects(overview)
        self.assertEqual(set(cards), {("module", name) for name in ("Intake", "Triage", "Work", "Notice")})
        self.assertEqual(cards["module", "Work"]["transitions"], 8)
        self.assertEqual(cards["module", "Work"]["title"], "Обработка заявки")
        self.assertEqual(overview, self.query(*args, **options))
        text = self.invoke(*args, **options)
        self.assertIn("Work", text)
        self.assertFalse(text.lstrip().startswith("{"))

    def test_pagination(self):
        path = self.model / "many.atlas"
        ids = [f"Chunk{i:02}" for i in range(35)]

        def generate(title):
            rows = [f'requirement {key} "{title if key == ids[0] else key}" '
                    '{ priority normal text "Проверка" }' for key in ids]
            path.write_text('atlas "0.1"\n' + "\n".join(rows), encoding="utf-8")

        generate("Начало")
        first = self.query("search", "Chunk", "--limit", "3")
        self.assertEqual((first["total"], first["offset"], first["next_offset"]), (35, 0, 3))
        self.assertEqual(len(first["items"]), 3)
        self.assertTrue(first["truncated"])
        last = self.query("search", "Chunk", "--offset", "3", "--limit", "32")
        self.assertEqual(last["offset"], 3)
        self.assertIsNone(last["next_offset"])
        self.assertFalse(last["truncated"])
        self.assertCountEqual([r["id"] for r in first["items"] + last["items"]], ids)
        generate("Я" * 2000)
        short = self.query("search", "Chunk00", "--max-chars", "512")
        self.assertTrue(short["truncated"])
        self.assertTrue(short["items"][0]["shortened"])
        self.assertEqual(short["items"][0]["id"], ids[0])
        self.assertIsNone(short["next_offset"])
        page = self.query("search", "Chunk", "--max-chars", "512")
        self.assertEqual(page["next_offset"], len(page["items"]))
        self.assertGreater(page["next_offset"], 0)
        more = self.query("search", "Chunk", "--offset", str(page["next_offset"]), "--limit", "35")
        self.assertCountEqual([r["id"] for r in page["items"] + more["items"]], ids)
        self.invoke("search", "Chunk", "--max-chars", "511", fail=True)

    def test_search(self):
        (self.model / "another.atlas").write_text(
            'atlas "0.1"\nrequirement Q10 "Дополнение" { priority normal text "Q1" }',
            encoding="utf-8",
        )
        hits = self.query("search", "q1")["items"]
        self.assertEqual([row["id"] for row in hits[:2]], ["Q1", "Q10"])
        for query, kind, key in (
            ("ВЕРНУТЬ ОТКАЗ", "requirement", "Q1"),
            ("validate_QUANTITY", "implement", "Quantity.rejectZero"),
            ("quantity.py", "artifact", "Validator"),
            ("test_quantity.py::test_zero", "test", "zeroRejected"),
        ):
            with self.subTest(query=query):
                self.assertIn((kind, key), objects(self.query("search", query)))

    def test_context(self):
        nested = self.model / "rules"
        nested.mkdir()
        (self.model / "requirements.atlas").rename(nested / "analysis.atlas")
        result = objects(self.query("context", "Q1"))
        self.assertEqual(result["requirement", "Q1"]["location"], "rules/analysis.atlas:2")
        scenario = result["scenario", "zeroQuantity"]
        self.assertEqual(scenario["steps"][0]["transition"], "Quantity.rejectZero")
        self.assertEqual(set(scenario["expects"]), {"rejected", "reason"})
        self.assertEqual(scenario["uncovered"], ["reason"])
        self.assertIn(("transition", "Quantity.rejectZero"), result)
        self.assertIn(("implement", "Quantity.rejectZero"), result)
        self.assertEqual(result["test", "zeroRejected"]["target"], "tests/test_quantity.py::test_zero - 4:6")
        self.assertEqual(result["test", "zeroRejected"]["covers"], ["rejected"])
        # The catalogue and the first step are shared with the sold-out branch.
        focus = objects(self.query("context", "scenario:shopping", "--model", "examples/storefront", cwd=ROOT))
        self.assertIn(("scenario", "shopping"), focus)
        self.assertIn(("test", "add_to_korzina"), focus)
        self.assertNotIn(("scenario", "sold_out"), focus)
        page = self.query("context", "test:qa_commit", "--limit", "2", "--model", "examples/atlas", cwd=ROOT)
        self.assertEqual([(r["kind"], r["id"]) for r in page["items"]],
                         [("test", "qa_commit"), ("scenario", "save_tests")])

    def test_disambiguation(self):
        (self.model / "names.atlas").write_text(
            'atlas "0.1"\nrequirement Quantity "Другое значение" { priority high text "Проверка" }',
            encoding="utf-8",
        )
        error = self.invoke("context", "Quantity", fail=True)
        for kind in ("module", "requirement"):
            self.assertIn(f"{kind}:Quantity", error)
            row = self.query("context", f"{kind}:Quantity")["items"][0]
            self.assertEqual((row["kind"], row["id"]), (kind, "Quantity"))
        row = self.query("context", "Quantity.rejectZero")["items"][0]
        self.assertEqual((row["kind"], row["id"]), ("transition", "Quantity.rejectZero"))

    def test_impact(self):
        # Source and artifact must be tested independently even though both use quantity.py in the kit.
        file = self.model / "implementation.atlas"
        file.write_text(file.read_text(encoding="utf-8").replace('file "quantity.py"', 'file "form.css"'),
                        encoding="utf-8")
        for path, kind, key in (
            ("quantity.py", "implement", "Quantity.rejectZero"),
            ("tests/test_quantity.py", "test", "zeroRejected"),
            ("form.css", "component", "Validator"),
            ("atlas/requirements.atlas", "requirement", "Q1"),
        ):
            with self.subTest(path=path):
                self.assertIn((kind, key), objects(self.query("impact", path)))
        combined = objects(self.query("impact", "other/quantity.py", "quantity.py", "tests/test_quantity.py"))
        self.assertIn(("unmatched", "other/quantity.py"), combined)
        self.assertEqual(combined["implement", "Quantity.rejectZero"]["matched_files"], ["quantity.py"])
        self.assertEqual(combined["test", "zeroRejected"]["matched_files"], ["tests/test_quantity.py"])
        self.assertFalse(combined["scenario", "zeroQuantity"].get("matched_files"))

    def test_diff(self):
        env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

        def git(*args):
            return subprocess.check_output(
                ["git", "-c", "user.name=Agent", "-c", "user.email=agent@example.invalid", *args],
                cwd=self.project, env=env, text=True,
            ).strip()

        def write(name, content):
            (self.project / name).write_text(content, encoding="utf-8")

        git("init", "-q")
        write(".gitignore", "ignored.txt\n")
        for name in ("staged.txt", "unstaged.txt", "old name.txt", "removed.txt", "history.txt"):
            write(name, name)
        git("add", ".")
        git("commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        write("history.txt", "committed")
        git("commit", "-qam", "later")
        write("staged.txt", "staged")
        git("add", "staged.txt")
        write("unstaged.txt", "working tree")
        git("mv", "old name.txt", "новый путь.txt")
        (self.project / "removed.txt").unlink()
        write("new file.txt", "new")
        write("ignored.txt", "ignored")
        write("quantity.py", "# changed source\n")
        expected = {"staged.txt", "unstaged.txt", "old name.txt", "новый путь.txt", "removed.txt", "new file.txt"}
        for args, unmatched in (([], expected), (["--base", base], expected | {"history.txt"})):
            rows = objects(self.query("impact", "--diff", *args, env=env))
            self.assertIn(("implement", "Quantity.rejectZero"), rows)
            self.assertEqual({key for kind, key in rows if kind == "unmatched"}, unmatched)
        self.invoke("impact", "--diff", "--base", "missing-revision", env=env, fail=True)

    def test_gaps(self):
        (self.model / "extra.atlas").write_text(
            '''atlas "0.1"
module Backup "Резерв" {
  initial Idle "Ожидание"
  final Ready "Готово"
  transition plannedCopy Idle -> Ready on Check
  transition missingCopy Idle -> Ready on Check
}
implement Backup.plannedCopy { status planned }
requirement backup "Копия" { priority normal text "Сделать копию" transitions Backup.plannedCopy }
''', encoding="utf-8")
        rows = self.query("gaps")["items"]
        self.assertTrue(all(row["kind"] == "gap" for row in rows))
        self.assertEqual({(row["id"], row["reason"]) for row in rows}, {
            ("zeroQuantity.reason", "uncovered"), ("backup", "no_scenario"),
            ("Backup.plannedCopy", "not_done"), ("Backup.plannedCopy", "no_path"),
            ("Backup.missingCopy", "no_implementation"), ("Backup.missingCopy", "no_path"),
        })
        rows = self.query("gaps", "--module", "Quantity")["items"]
        self.assertEqual([(r["id"], r["reason"]) for r in rows], [("zeroQuantity.reason", "uncovered")])
        self.invoke("gaps", "--module", "Absent", fail=True)

    def test_validate(self):
        result = self.query("validate")
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["links_checked"])
        self.assertEqual(result["counts"]["tests"], 1)
        self.assertTrue(self.query("validate", "--check-links", ".")["links_checked"])
        path = self.model / "tests.atlas"
        valid = path.read_text(encoding="utf-8")
        path.write_text(valid.replace("4:6", "4:7"), encoding="utf-8")
        self.assertEqual(self.query("validate")["status"], "ok")
        self.assertIn("test_quantity.py", self.invoke("validate", "--check-links", ".", fail=True))
        path.write_text(valid.replace("covers rejected", "covers unmapped"), encoding="utf-8")
        error = self.invoke("validate", fail=True)
        self.assertIn("unmapped", error)
        self.assertIn("tests.atlas", error)

    def test_portable(self):
        kit = self.project.parent / "AtlasKit"
        shutil.copytree(KIT, kit)
        for name in ("agent.py", "atlas.py", "links.py"):
            self.assertEqual((kit / "tools" / name).read_bytes(), (ROOT / "tools" / name).read_bytes())

        def snapshot():
            return {p.relative_to(self.project): p.read_bytes() for p in self.project.rglob("*") if p.is_file()}

        # No installed packages, parent repository imports or Git on PATH.
        env = dict(os.environ, PYTHONPATH="", PATH="")
        launcher = [*PYTHON, "../AtlasKit/tools/agent.py"]
        before = snapshot()
        first = self.query("overview", launcher=launcher, env=env)
        self.assertEqual(first["items"][0]["title"], "Количество товара")
        if os.name == "posix":
            self.assertEqual(self.query("overview", launcher=["../AtlasKit/atlas"]), first)
        self.assertEqual(snapshot(), before)
        path = self.model / "domain.atlas"
        path.write_text(path.read_text(encoding="utf-8").replace("Количество товара", "Остаток"), encoding="utf-8")
        changed = snapshot()
        second = self.query("overview", launcher=launcher, env=env)
        self.assertEqual(second["items"][0]["title"], "Остаток")
        self.assertEqual(snapshot(), changed)
