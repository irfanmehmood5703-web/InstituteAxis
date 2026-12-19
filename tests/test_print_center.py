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
    def test_direct_print_without_extra_preview_or_refresh_autoprint(self):
        finance=(ROOT/"static"/"finance.js").read_text()
        inquiry=(TEMPLATES/"register.html").read_text()
        self.assertNotIn("InstituteAxisPrint?.preview()",finance)
        self.assertNotIn("window.print()",finance)
        self.assertIn("popup.print()",inquiry)
        self.assertIn("script.src=new URL",inquiry)


        controller=(ROOT/"static"/"print-center.js").read_text()
        self.assertNotIn("ia-print-assistant",controller)
        self.assertNotIn("screenStyle",controller)
        self.assertIn("window.print()",controller)
        self.assertIn("sessionStorage.removeItem(navigationKey)",controller)
        self.assertIn("white-space:nowrap!important",controller)
