import ast
import unittest
from pathlib import Path


class YearEndButtonPlacementTests(unittest.TestCase):
    def test_render_method_belongs_to_main_app_not_database(self):
        source = Path(__file__).resolve().parents[1] / "app.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        classes = {
            node.name: {item.name for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
            for node in tree.body if isinstance(node, ast.ClassDef)
        }
        self.assertIn("render_year_end_action", classes.get("App", set()))
        self.assertNotIn("render_year_end_action", classes.get("Database", set()))
        self.assertIn("finalize_school_year", classes.get("App", set()))


if __name__ == "__main__":
    unittest.main()
