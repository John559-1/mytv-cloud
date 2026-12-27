"""Run serverless private-service contract tests using only synthetic fixtures."""
import os
from pathlib import Path
import shutil
import subprocess
import unittest


class PrivateWorkerTests(unittest.TestCase):
    def test_worker_contract(self):
        node = shutil.which("node")
        if not node:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("Node is required on the GitHub Actions runner")
            self.skipTest("Node 20+ is required for Worker Web APIs")
        script = Path(__file__).with_name("private_worker.test.mjs")
        result = subprocess.run([node, "--test", str(script)], capture_output=True, text=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
