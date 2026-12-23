import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d2lib.wiki.builders import _WEBP_AVAILABLE, ItemIconExporter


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


    @unittest.skipUnless(_WEBP_AVAILABLE, "Pillow with WebP support not installed")
    def test_exporter_writes_webp_by_default_when_pillow_is_available(self):
        import tempfile
        from d2lib.wiki.renderers import WikiOutputWriter

        with tempfile.TemporaryDirectory() as root:
            icons = Path(root, "icons")
            icons.mkdir()
            (icons / "abc.png").write_bytes(ItemIconExporter._png_rgba(160, 300, bytes([9, 8, 7, 255]) * (160 * 300)))
            exporter = ItemIconExporter(
                WikiOutputWriter(str(Path(root, "out"))),
                game_data_dir=str(Path(root, "missing")),
                retail_data_dir=str(Path(root, "missing")),
                repo_icon_dir=str(icons),
            )
            rel = exporter.export_icon(output_key="abc", item_code="abc")
            self.assertEqual(rel, "assets/item-icons/abc.webp")
            data = Path(root, "out", rel).read_bytes()
            self.assertEqual((data[:4], data[8:12]), (b"RIFF", b"WEBP"))


if __name__ == "__main__":
    unittest.main()
