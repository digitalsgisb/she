"""Chrome 109 (Windows 7/8) gets stylesheets it can parse; modern browsers keep oklch()."""
import unittest
from pathlib import Path
from urllib.request import Request

import legacy_css
from test_server import AccountFlowTests
from test_http_memory import urlopen

WEB = Path(__file__).resolve().parent.parent / "web"
WIN7_CHROME = "Mozilla/5.0 (Windows NT 6.1; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36"
MODERN_EDGE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"


class DetectionTests(unittest.TestCase):
    def test_old_engines_need_legacy_css(self):
        self.assertTrue(legacy_css.needs_legacy(WIN7_CHROME))
        self.assertTrue(legacy_css.needs_legacy("Mozilla/5.0 (Windows NT 6.1; rv:102.0) Gecko/20100101 Firefox/102.0"))
        self.assertTrue(legacy_css.needs_legacy("Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/15.3 Safari/605.1.15"))

    def test_current_and_unknown_browsers_keep_modern_css(self):
        self.assertFalse(legacy_css.needs_legacy(MODERN_EDGE))
        self.assertFalse(legacy_css.needs_legacy("Mozilla/5.0 (Windows NT 6.1; rv:115.0) Gecko/20100101 Firefox/115.0"))
        self.assertFalse(legacy_css.needs_legacy("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"))
        self.assertFalse(legacy_css.needs_legacy(None))


class DowngradeTests(unittest.TestCase):
    def test_oklch_becomes_srgb(self):
        self.assertEqual(legacy_css.downgrade("a{color:oklch(1 0 0)}"), "a{color:#ffffff}")
        self.assertEqual(legacy_css.downgrade("a{color:oklch(0.628 0.2577 29.23)}"), "a{color:#ff0000}")
        self.assertEqual(legacy_css.downgrade("a{color:oklch(0% 0 0deg / 50%)}"), "a{color:rgba(0,0,0,0.5)}")

    def test_color_mix_with_a_variable_falls_back_to_the_dominant_side(self):
        self.assertEqual(legacy_css.downgrade("a{color:color-mix(in oklch,var(--c) 75%,black)}"), "a{color:var(--c)}")
        self.assertEqual(legacy_css.downgrade("a{background:color-mix(in oklch,var(--c) 11%,white)}"), "a{background:white}")

    def test_every_stylesheet_is_free_of_oklch_and_color_mix(self):
        for sheet in WEB.glob("*.css"):
            out = legacy_css.downgrade(sheet.read_text(encoding="utf-8"))
            self.assertNotIn("oklch(", out, sheet.name)
            self.assertNotIn("color-mix(", out, sheet.name)


class ServedStylesheetTests(unittest.TestCase):
    setUp = AccountFlowTests.setUp
    tearDown = AccountFlowTests.tearDown

    def fetch(self, path, user_agent):
        with urlopen(Request(self.base + path, headers={"User-Agent": user_agent})) as response:
            return response.read().decode("utf-8"), response.headers

    def test_windows7_chrome_receives_srgb_stylesheet(self):
        body, headers = self.fetch("/styles.css?v=1", WIN7_CHROME)
        self.assertNotIn("oklch(", body)
        self.assertIn("#ffffff", body)
        self.assertEqual(headers["Vary"], "User-Agent")

    def test_modern_browser_receives_original_stylesheet(self):
        body, _ = self.fetch("/styles.css?v=1", MODERN_EDGE)
        self.assertEqual(body.encode("utf-8"), (WEB / "styles.css").read_bytes())


if __name__ == "__main__":
    unittest.main()
