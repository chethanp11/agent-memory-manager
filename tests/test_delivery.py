import io
import runpy
import unittest
from contextlib import redirect_stdout
from pathlib import Path


class DeliveryExampleTests(unittest.TestCase):
    def test_handoff_and_published_budgets(self):
        path = Path(__file__).resolve().parents[1] / "examples/delivery.py"
        output = io.StringIO()
        with redirect_stdout(output):
            runpy.run_path(str(path), run_name="__main__")
        lines = output.getvalue().splitlines()
        for budget, used, included in [(2, 2, 0), (256, 241, 1), (512, 512, 2), (1024, 789, 3)]:
            self.assertIn(f"{budget} bytes: {used} used, {included} included, "
                          f"{3 - included} omitted", lines)
        self.assertEqual(lines[-2:], ["Next task: Text for card updates.", "Different owner: []"])
