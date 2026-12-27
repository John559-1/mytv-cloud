"""Run synthetic private importer tests in the existing CI, without adding dependencies."""
import os
from pathlib import Path
import shutil
import subprocess
import unittest

class PrivateImportTests(unittest.TestCase):
    def test_parser_and_privacy(self):
        node=shutil.which("node")
        if not node:
            if os.environ.get("GITHUB_ACTIONS")=="true":
                self.fail("Node is required on the GitHub Actions runner")
            self.skipTest("Node is not installed; run tests/private_import.test.js with Node 18+")
        script=Path(__file__).with_name("private_import.test.js")
        result=subprocess.run([node,"--test",str(script)],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+"\n"+result.stderr)
