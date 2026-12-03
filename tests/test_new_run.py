import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from contextcanary.cli import main
from contextcanary.places import PLACES
from contextcanary.runs import load_run


class NewRunCommandTests(unittest.TestCase):
    def test_makes_a_run_folder_and_prints_every_canary(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["new-run", "--out", tmp, "--note", "context on"])

            self.assertEqual(code, 0)
            run_dirs = list(Path(tmp).iterdir())
            self.assertEqual(len(run_dirs), 1)

            data = load_run(run_dirs[0])
            self.assertEqual(data["note"], "context on")
            for row in data["canaries"]:
                self.assertIn(row["value"], out.getvalue())
            self.assertEqual(len(data["canaries"]), len(PLACES))

    def test_out_path_that_is_a_file_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            not_a_folder = Path(tmp, "runs")
            not_a_folder.write_text("oops\n")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main(["new-run", "--out", str(not_a_folder)]), 2)


if __name__ == "__main__":
    unittest.main()
