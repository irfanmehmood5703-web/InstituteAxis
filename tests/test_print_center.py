"""All print surfaces share a user-initiated print controller."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"

class PrintCenterTests(unittest.TestCase):
    def test_every_print_surface_loads_shared_controller(self):
        for path in TEMPLATES.glob("*.html"):
            source = path.read_text()
            if not any(marker in source for marker in ("window.print(", "data-finance-print", "data-print>")):
                continue
            if path.name == "ops_macros.html":
                # The macro runs inside the common workspace base.
                self.assertIn("print-center.js",(TEMPLATES/"base.html").read_text())
                continue
            parent=re.search(r"{% extends ['\"]([^'\"]+)",source)
            with self.subTest(template=path.name):
                host=(TEMPLATES/parent.group(1)).read_text() if parent else source
                self.assertIn("print-center.js",host)
    def test_finance_and_inquiry_no_delayed_auto_print(self):
        finance=(ROOT/"static"/"finance.js").read_text()
        inquiry=(TEMPLATES/"register.html").read_text()
        self.assertIn("InstituteAxisPrint?.preview()",finance)
        self.assertNotIn("window.print()",finance)
        self.assertNotIn("popup.print()",inquiry)
        self.assertIn("script.src=new URL",inquiry)
