from __future__ import annotations

import subprocess
import sys
import unittest

from picokit import __version__


class ModuleEntrypointTests(unittest.TestCase):
    def test_python_m_picokit_reports_version(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "picokit", "--version"],
            check=True,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.stdout.strip(), f"picokit {__version__}")


if __name__ == "__main__":
    unittest.main()
