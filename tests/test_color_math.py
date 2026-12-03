import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "broken_color_picker"))
from color_math import BLEND_STEPS, HUE_STEPS, Oklch, build_columns, srgb_to_oklch, swatch_for_hue


class PerceptualPaletteTest(unittest.TestCase):
    def test_reference_values_for_srgb_primaries(self):
        examples = (
            ((1, 0, 0), (0.627955, 0.257683, 29.233885)),
            ((0, 1, 0), (0.866440, 0.294827, 142.495339)),
            ((0, 0, 1), (0.452014, 0.313214, 264.052021)),
        )
        for rgb, expected in examples:
            for value, target in zip(srgb_to_oklch(rgb), expected):
                self.assertAlmostEqual(value, target, places=6)

    def test_top_edge_preserves_lightness_and_hue(self):
        rng = random.Random(127)
        examples = [(1, 0, 0), (0, 0, 1), (1, 1, 0), (0, 0.98, 1), (0.02, 0.01, 0.03)]
        examples += [tuple(rng.random() for _ in range(3)) for _ in range(12)]
        for rgb in examples:
            with self.subTest(rgb=rgb):
                reference = srgb_to_oklch(rgb)
                columns = build_columns(reference)
                self.assertEqual(len(columns), HUE_STEPS + 1)
                self.assertEqual(columns[0], columns[-1])
                for degree, column in enumerate(columns):
                    swatch = column.top
                    self.assertTrue(all(0 <= channel <= 1 for channel in swatch.rgb))
                    actual = srgb_to_oklch(swatch.rgb)
                    self.assertAlmostEqual(actual.lightness, reference.lightness, places=6)
                    self.assertAlmostEqual(actual.chroma, swatch.chroma, places=6)
                    self.assertAlmostEqual((actual.hue - degree + 180) % 360 - 180,
                                           0, places=3)
                    if swatch.limited:
                        self.assertLess(swatch.chroma, reference.chroma)
                        self.assertTrue(any(min(v, 1 - v) < 1e-6 for v in swatch.rgb))
                    else:
                        self.assertEqual(swatch.chroma, reference.chroma)

    def test_soft_color_has_identical_top_and_bottom(self):
        columns = build_columns(srgb_to_oklch((0.35, 0.4, 0.43)))
        self.assertTrue(all(c.top == c.bottom and not c.top.limited for c in columns))

    def test_bright_yellow_loses_chroma_only_where_needed(self):
        reference = srgb_to_oklch((1, 1, 0))
        columns = build_columns(reference)
        blue = columns[264].top
        self.assertTrue(blue.limited)
        self.assertLess(blue.chroma, reference.chroma)
        source = swatch_for_hue(reference, reference.hue)
        self.assertFalse(source.limited)
        for value, expected in zip(source.rgb, (1, 1, 0)):
            self.assertAlmostEqual(value, expected, places=6)

    def test_blue_gamut_ray_reenters_at_high_chroma(self):
        hue = srgb_to_oklch((0, 0, 1)).hue
        gap = swatch_for_hue(Oklch(0.425, 0.28, 0), hue)
        high = swatch_for_hue(Oklch(0.425, 0.36, 0), hue)
        self.assertLess(gap.chroma, 0.25)
        self.assertAlmostEqual(high.chroma, 0.29449574, places=7)

    def test_neutral_colors_do_not_gain_chroma(self):
        for gray in (0, 0.032, 0.53, 1):
            samples = {column.sample(t) for column in build_columns(srgb_to_oklch((gray,) * 3))
                       for t in (0, 0.5, 1)}
            self.assertEqual(len(samples), 1)
            swatch = samples.pop()
            self.assertFalse(swatch.limited)
            self.assertAlmostEqual(swatch.rgb[1], gray)
            self.assertEqual(swatch.chroma, 0)

    def test_bottom_matches_chroma_at_closest_lightness_in_either_direction(self):
        examples = (((1, 1, 0), 264, -1), ((0.4, 0.15, 0.003), 110, 1))
        for rgb, hue, sign in examples:
            with self.subTest(hue=hue):
                reference = srgb_to_oklch(rgb)
                column = build_columns(reference)[hue]
                self.assertTrue(column.top.limited)
                self.assertFalse(column.bottom.limited)
                self.assertEqual(column.bottom.chroma, reference.chroma)
                self.assertGreater(sign * (column.bottom.lightness - reference.lightness), 0)
                # The next lightness toward the reference is outside the gamut at target C.
                closer = column.bottom.lightness - sign * 1e-4
                self.assertTrue(swatch_for_hue(Oklch(closer, reference.chroma, hue), hue).limited)

    def test_unreachable_chroma_uses_the_hue_peak(self):
        reference = srgb_to_oklch((1, 0, 0))
        yellow = build_columns(reference)[110]
        bottom = yellow.bottom
        self.assertTrue(bottom.limited)
        self.assertGreater(bottom.chroma, yellow.top.chroma)
        self.assertLess(bottom.chroma, reference.chroma)
        self.assertAlmostEqual(min(bottom.rgb), 0, delta=1e-5)
        self.assertAlmostEqual(max(bottom.rgb), 1, delta=1e-5)
        for i in range(201):
            probe = swatch_for_hue(Oklch(i / 200, reference.chroma, 110), 110)
            self.assertLessEqual(probe.chroma, bottom.chroma + 1e-7)

    def test_transition_uses_same_height_preserving_each_hue(self):
        reference = srgb_to_oklch((1, 1, 0))
        columns = build_columns(reference)
        self.assertGreater(abs(columns[264].bottom.lightness - columns[110].bottom.lightness), 0.3)
        for hue in (0, 29, 110, 150, 264, 265, 360):
            with self.subTest(hue=hue):
                column = columns[hue]
                self.assertEqual(column.sample(0), column.top)
                self.assertEqual(column.sample(1), column.bottom)
                for row in range(BLEND_STEPS + 1):
                    t = row / BLEND_STEPS
                    swatch = column.sample(t)
                    actual = srgb_to_oklch(swatch.rgb)
                    expected_chroma = column.top.chroma + t * (column.bottom.chroma - column.top.chroma)
                    self.assertAlmostEqual(actual.lightness, swatch.lightness, places=6)
                    self.assertAlmostEqual(actual.chroma, expected_chroma, places=6)
                    self.assertAlmostEqual((actual.hue - hue + 180) % 360 - 180, 0, places=3)
