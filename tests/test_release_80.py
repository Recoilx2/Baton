"""8.0 (MAJOR): the MAJOR contract update needs the owner's OK."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_release_77 import InstalledProject  # noqa: E402
from test_setup_session import TPL  # noqa: E402

AGENTS = TPL / "docs/agents"


class Release(unittest.TestCase):
    def test_the_contract_is_8_0(self):
        self.assertIn("Contract-Version: 8.0\n", (AGENTS / "contract.md").read_text())


class SyncNeedsTheOwnersOk(InstalledProject):
    def sync(self, *extra):
        return self.py(self.proj / "tools/agents/setup.py", "sync", "--master", self.master, *extra, cwd=self.proj)

    def test_a_7_15_project_refuses_8_0_without_accept_major_and_takes_it_with(self):
        contract = self.master / "template/docs/agents/contract.md"
        contract.write_text(contract.read_text().replace("Contract-Version: 8.0", "Contract-Version: 7.15"))
        r = self.install()       # its closing check can fail here (guards not on PATH); the install itself is what matters
        self.assertTrue((self.proj / "docs/agents/.contract-manifest.json").exists(), r.stdout + r.stderr)
        contract.write_text(contract.read_text().replace("Contract-Version: 7.15", "Contract-Version: 8.0"))
        r = self.sync()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Contract 7.15 → 8.0 is a MAJOR update", r.stdout)
        self.assertIn("Contract-Version: 7.15", (self.proj / "docs/agents/contract.md").read_text())
        r = self.sync("--accept-major")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Contract-Version: 8.0", (self.proj / "docs/agents/contract.md").read_text())


if __name__ == "__main__":
    unittest.main()
