from __future__ import annotations

import unittest

from helpers import RepoTestCase, pr_event
from lib import Status
from checks import gate_change

DECLARED = "## 1. 目的と背景\n\n品質ゲートの変更: あり\n"


class ClassifyTests(unittest.TestCase):
    def test_classification(self):
        gate, docs, other = gate_change.classify([
            ".github/workflows/gate0.yml", "tools/gate0/lib.py", ".gitattributes", ".claude/settings.json",
            "docs/harness/gate0.md", "README.md", "Assets/a.cs", "tools/other.py", "sub/README.md",
        ])
        self.assertEqual(gate, [".github/workflows/gate0.yml", "tools/gate0/lib.py", ".gitattributes", ".claude/settings.json"])
        self.assertEqual(docs, ["docs/harness/gate0.md", "README.md"])
        self.assertEqual(other, ["Assets/a.cs", "tools/other.py", "sub/README.md"])

    def test_prefix_lookalikes_are_not_gate(self):
        self.assertFalse(gate_change.is_gate("tools/gate0x/a.py"))
        self.assertFalse(gate_change.is_gate(".githubx/a"))


class RunTests(RepoTestCase):
    def setUp(self):
        super().setUp()
        self.repo.write("README.md", "base\n")
        self.base = self.repo.commit("base")

    def ctx(self, head, body, mode="ci"):
        return self.repo.context(self.base, head, mode=mode, event=pr_event(body))

    def test_no_gate_change_passes(self):
        self.repo.write("Assets/a.cs", "x\n")
        head = self.repo.commit()
        self.assertEqual(gate_change.run(self.ctx(head, "")).status, Status.PASS)

    def test_gate_only_with_declaration_passes(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        self.repo.write("docs/harness/gate0.md", "x\n")
        head = self.repo.commit()
        self.assertEqual(gate_change.run(self.ctx(head, DECLARED)).status, Status.PASS)

    def test_gate_without_declaration_fails(self):
        self.repo.write(".github/workflows/w.yml", "x\n")
        head = self.repo.commit()
        self.assertEqual(gate_change.run(self.ctx(head, "品質ゲートの変更: なし")).status, Status.FAIL)

    def test_mixed_gate_and_code_fails(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        self.repo.write("Assets/a.cs", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.ctx(head, DECLARED))
        self.assertEqual(r.status, Status.FAIL)
        self.assertEqual([f.path for f in r.findings], ["Assets/a.cs"])

    def test_gate_file_deleted_counts(self):
        self.repo.write(".gitattributes", "* text=auto\n")
        base2 = self.repo.commit()
        self.repo.remove(".gitattributes")
        self.repo.write("Assets/a.cs", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.repo.context(base2, head, mode="ci", event=pr_event(DECLARED)))
        self.assertEqual(r.status, Status.FAIL)

    def test_rename_out_of_gate_counts(self):
        self.repo.write("tools/gate0/x.py", "print(1)\n" * 20)
        base2 = self.repo.commit()
        (self.repo.path / "Assets").mkdir()
        self.repo.git("mv", "tools/gate0/x.py", "Assets/x.py")
        head = self.repo.commit()
        r = gate_change.run(self.repo.context(base2, head, mode="ci", event=pr_event(DECLARED)))
        self.assertEqual(r.status, Status.FAIL)

    def test_ci_without_body_fails(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.repo.context(self.base, head, mode="ci", event=None))
        self.assertEqual(r.status, Status.FAIL)

    def test_declaration_must_be_own_line(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.ctx(head, "（例: 品質ゲートの変更: あり と書く）"))
        self.assertEqual(r.status, Status.FAIL)

    def test_no_base_is_skipped(self):
        self.assertEqual(gate_change.run(self.repo.context(None, self.base)).status, Status.SKIP)


if __name__ == "__main__":
    unittest.main()
