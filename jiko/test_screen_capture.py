import unittest

from PIL import Image

from screen_capture import _crop_image, _move_rect, _resize_rect


class RegionSelectionGeometryTests(unittest.TestCase):
    def test_resize_handle_preserves_minimum_size_at_boundary(self):
        rect = _resize_rect((100, 100, 200, 200), "w", 300, 100, (400, 300))

        self.assertEqual(rect, (176, 100, 200, 200))

    def test_resize_clamps_selection_to_screen(self):
        rect = _resize_rect((100, 100, 200, 200), "se", 400, 300, (300, 250))

        self.assertEqual(rect, (100, 100, 300, 250))

    def test_move_keeps_selection_inside_screen(self):
        rect = _move_rect((20, 30, 120, 130), -80, 200, (300, 200))

        self.assertEqual(rect, (0, 100, 100, 200))

    def test_crop_scales_view_coordinates_to_screenshot_pixels(self):
        screenshot = Image.new("RGB", (200, 100))

        cropped = _crop_image(screenshot, (10, 5, 30, 25), (100, 50))

        self.assertEqual(cropped.size, (40, 40))


if __name__ == "__main__":
    unittest.main()
