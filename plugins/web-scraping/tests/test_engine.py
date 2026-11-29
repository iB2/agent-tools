"""Offline tests for the web-scraping engine. Each case is a behavior that broke on a real site."""
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))

from wscrape import detect, extract, monitor  # noqa: E402

AKAMAI_BEHAVIORAL = """<!DOCTYPE html><html><body><script src="/abc/def?v=1"></script>
<div id="sec-if-cpt-container" role="main" style="display: none"><div class="behavioral-content">
<p class="scf-akamai-protected-by">Powered and protected by</p><a href="https://www.akamai.com/privacy">Privacy</a>
</div></div></body></html>"""

EDGE_DENIED = """<HTML><HEAD><TITLE>Access Denied</TITLE></HEAD><BODY><H1>Access Denied</H1>
You don't have permission to access "http://www.example.com/" on this server.<P>
Reference #18.1a2b3c4d.1700000000.5e6f7a8b</BODY></HTML>"""

NEXT_SHELL = ("<html><head><title>Shop</title></head><body><div id='__next'></div>"
              "<script id=\"__NEXT_DATA__\" type=\"application/json\">"
              + json.dumps({"props": {"pageProps": {"data": json.dumps({"catalog": {"items": [
                  {"code": 1, "name": "Laptop Alpha 14 inch", "price": 1000.0, "priceWithDiscount": 900.0},
                  {"code": 2, "name": "Laptop Beta 15 inch", "price": 2000.0, "priceWithDiscount": 1800.0},
                  {"code": 3, "name": "Laptop Gamma 16 inch", "price": 3000.0, "priceWithDiscount": 2700.0}]}})}}})
              + "</script> access forbidden in some footer text</body></html>")


class Detect(unittest.TestCase):
    def test_behavioral_challenge_with_200_is_not_content(self):
        v, vendors, _ = detect.classify(200, {}, [], AKAMAI_BEHAVIORAL)
        self.assertEqual(v, "challenge")
        self.assertIn("akamai", vendors)

    def test_edge_access_denied_is_a_block(self):
        v, _, marks = detect.classify(403, {"Server": "AkamaiGHost"}, [], EDGE_DENIED)
        self.assertEqual(v, "blocked")
        self.assertIn("reference #", marks)

    def test_next_shell_with_data_is_ok_even_with_little_visible_text(self):
        v, _, _ = detect.classify(200, {}, ["_abck"], NEXT_SHELL)
        self.assertEqual(v, "ok")

    def test_rate_limit(self):
        self.assertEqual(detect.classify(429, {}, [], "Too many requests")[0], "rate_limited")

    def test_expect_guards_soft_blocks(self):
        self.assertEqual(detect.classify(200, {}, [], NEXT_SHELL, expect="tablet")[0], "unexpected")


class Extract(unittest.TestCase):
    def test_json_inside_json_string_is_decoded(self):
        nd = extract.decode_nested(extract.next_data(NEXT_SHELL))
        recs = extract.find_records(nd)
        self.assertEqual([r["code"] for r in recs], [1, 2, 3])

    def test_graphql_edges_are_unwrapped(self):
        doc = {"data": {"search": {"products": {"edges": [
            {"node": {"sku": str(i), "name": f"Product number {i}", "offers": {"lowPrice": 10.0 * i}}} for i in range(1, 5)]}}}}
        recs = extract.find_records(doc)
        self.assertEqual(len(recs), 4)
        self.assertEqual(extract.normalize(recs[1])["price"], 20.0)

    def test_script_assignment_state(self):
        state = {"items": [{"title": "x" * 10, "n": i} for i in range(200)]}
        html = f"<script id='ctx'>_n.ctx.r={json.dumps(state)}</script><script src='/a.js'></script>"
        self.assertIn("_n.ctx.r", extract.script_assignments(html))

    def test_get_path_fan_out_and_fallback(self):
        d = {"a": {"b": [{"c": 1}, {"c": 2}]}, "offer": None, "price": 5}
        self.assertEqual(extract.get_path(d, "a.b[*].c"), [1, 2])
        self.assertEqual(extract.get_path(d, "a.b[-1].c"), [2])
        self.assertIsNone(extract.first_path(d, "offer.price"))

    def test_price_parsing(self):
        self.assertEqual(extract._num("1.234,56"), 1234.56)
        self.assertEqual(extract._num("1,234.56"), 1234.56)
        self.assertEqual(extract._num({"value": 99}), 99.0)


class PriceOnScreen(unittest.TestCase):
    TEXT = "was 8.299 now 3.999 51% OFF or 4.443 in 10x of 444 , 33 total 9.750,24 then 1,234.50"

    def test_matches_what_a_person_reads(self):
        for v in (3999, 444.33, 9750.24, 1234.5, 4443):
            self.assertTrue(monitor._price_on_screen(v, self.TEXT), v)

    def test_rejects_a_price_not_shown(self):
        for v in (4443.33, 999, 97.5):
            self.assertFalse(monitor._price_on_screen(v, self.TEXT), v)


class Diff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = {"name": "t", "_state": pathlib.Path(self.tmp.name), "_dir": pathlib.Path(self.tmp.name),
                    "rules": {"price_drop_pct": 5}}
        self.con = monitor.db(self.cfg)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def items(self, prices):
        return [{"id": k, "name": f"item {k}", "price": v, "url": None, "data": {}} for k, v in prices.items()]

    def kinds(self, events):
        return sorted((k, rid) for k, rid, _ in events)

    def test_lifecycle(self):
        base = {str(i): 100.0 for i in range(10)}
        self.assertEqual(monitor.diff_source(self.con, 1, "s", self.items(base), self.cfg, baseline=True), [])
        nxt = dict(base, **{"0": 90.0, "1": 98.0, "new": 50.0})
        del nxt["9"]
        ev = self.kinds(monitor.diff_source(self.con, 2, "s", self.items(nxt), self.cfg, baseline=False))
        self.assertIn(("price_drop", "0"), ev)          # 10% drop passes the 5% rule
        self.assertNotIn(("price_drop", "1"), ev)       # 2% does not
        self.assertIn(("new", "new"), ev)
        self.assertIn(("removed", "9"), ev)
        back = dict(nxt, **{"9": 100.0})
        ev = self.kinds(monitor.diff_source(self.con, 3, "s", self.items(back), self.cfg, baseline=False))
        self.assertIn(("returned", "9"), ev)

    def test_partial_page_does_not_fake_removals(self):
        base = {str(i): 10.0 for i in range(10)}
        monitor.diff_source(self.con, 1, "s", self.items(base), self.cfg, baseline=True)
        partial = {str(i): 10.0 for i in range(3)}
        ev = monitor.diff_source(self.con, 2, "s", self.items(partial), self.cfg, baseline=False)
        self.assertFalse([e for e in ev if e[0] == "removed"])


if __name__ == "__main__":
    unittest.main()
