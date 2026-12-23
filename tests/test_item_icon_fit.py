import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.wiki.builders import ItemIconExporter


class ItemIconFitTest(unittest.TestCase):
    def test_large_icons_shrink_to_twice_their_display_box(self):
        # 160x300 -> factor 3 (300 / (50 * 2)) -> 53x100
        width, height = 160, 300
        png = ItemIconExporter._png_rgba(width, height, bytes([200, 100, 50, 255]) * (width * height))
        fitted = ItemIconExporter._fit_icon_png(png)
        w, h, rgba = ItemIconExporter._decode_rgba_png(fitted)
        self.assertEqual((w, h), (53, 100))
        self.assertEqual(rgba[:4], bytes([200, 100, 50, 255]))
        self.assertLess(len(fitted), len(png))

    def test_small_icons_and_foreign_pngs_pass_through(self):
        small = ItemIconExporter._png_rgba(76, 100, bytes([1, 2, 3, 255]) * (76 * 100))
        self.assertIs(ItemIconExporter._fit_icon_png(small), small)
        self.assertEqual(ItemIconExporter._fit_icon_png(b"not a png"), b"not a png")

    def test_colour_is_alpha_weighted_so_edges_do_not_darken(self):
        # One opaque red pixel next to three fully transparent black ones -> red at 1/4 alpha.
        rgba = bytes([255, 0, 0, 255, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
        w, h, out = ItemIconExporter._box_downscale_rgba(2, 2, rgba, 2)
        self.assertEqual((w, h), (1, 1))
        self.assertEqual(out, bytes([255, 0, 0, 64]))


if __name__ == "__main__":
    unittest.main()
