"""Run with kritarunner -s krita_smoke from the runner's script search path."""

import unittest

from krita import ManagedColor
from broken_color_picker.color_math import BLEND_STEPS, HUE_STEPS
from broken_color_picker.docker import BrokenColorPicker, QtCore, QtGui, QtWidgets, _SRGB


def send_mouse(field, name, point):
    qt = QtCore.Qt
    left = qt.MouseButton.LeftButton
    none = qt.MouseButton.NoButton
    QtWidgets.QApplication.sendEvent(field, QtGui.QMouseEvent(
        getattr(QtCore.QEvent.Type, name), point,
        none if name == "MouseMove" else left,
        none if name == "MouseButtonRelease" else left,
        qt.KeyboardModifier.NoModifier,
    ))


def wait(milliseconds):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(milliseconds, loop.quit)
    if QtCore.QT_VERSION_STR.startswith("5."):
        loop.exec_()
    else:
        loop.exec()


class TestView:
    """Keep real ManagedColors without opening a main window in kritarunner."""

    def __init__(self):
        self._native_space = (_SRGB[0], "U8", _SRGB[2])
        self._color = ManagedColor(*self._native_space)
        self.foreground_writes = 0

    def view(self):
        return self

    def canvas(self):
        return None

    def foregroundColor(self):
        copy = ManagedColor(self._color.colorModel(), self._color.colorDepth(),
                            self._color.colorProfile())
        copy.setComponents(self._color.components())
        return copy

    def setForeGroundColor(self, color):
        self._color = color
        self.foreground_writes += 1


class PluginSmokeTest(unittest.TestCase):
    def test_docker_with_real_managed_colors_and_a_test_view(self):
        docker = BrokenColorPicker()
        self.addCleanup(docker.close)
        docker.resize(280, 330)
        view = TestView()
        docker.show()
        QtWidgets.QApplication.processEvents()
        self.assertFalse(docker.field.isEnabled())
        self.assertTrue(docker._timer.isActive())
        docker.canvasChanged(view)

        def set_foreground(rgb, alpha=1, depth=_SRGB[1]):
            color = ManagedColor(_SRGB[0], depth, _SRGB[2])
            self.assertEqual(color.colorProfile(), _SRGB[2])
            docker._set_rgb(color, rgb, alpha)
            self.assertEqual(tuple(color.components()[:3]), rgb[::-1])
            view.setForeGroundColor(color)

        set_foreground((1, 1, 0), alpha=0.75, depth="U8")
        initial_alpha = view.foregroundColor().components()[-1]
        wait(240)
        self.assertTrue(docker.field.isEnabled())
        self.assertEqual(docker._reference_rgb, (1, 1, 0))
        before = docker._reference
        field = docker.field
        rect = field._geometry()
        self.assertEqual(field._index_at(rect.topLeft()), (0, 0))
        self.assertEqual(field._index_at(rect.bottomRight()), (HUE_STEPS, BLEND_STEPS))
        self.assertEqual(field.preview_color(0, 16), field.preview_color(HUE_STEPS, 16))
        self.assertNotEqual(field.preview_color(264, 0), field.preview_color(264, BLEND_STEPS))
        point = rect.center()
        index = (HUE_STEPS // 2, BLEND_STEPS // 2)
        self.assertEqual(field._index_at(point), index)
        send_mouse(field, "MouseButtonPress", point)
        self.assertEqual(view.foreground_writes, 1)
        send_mouse(field, "MouseButtonRelease", point)
        self.assertEqual(view.foreground_writes, 2)
        wait(240)
        self.assertEqual(docker._reference, before)
        self.assertEqual(docker._selected, index)
        selected = view.foregroundColor()
        self.assertTrue(selected.setColorSpace(*_SRGB))
        b, g, r, a = selected.components()
        for channel, expected in zip((r, g, b), docker._sample(*index).rgb):
            self.assertAlmostEqual(channel, expected, delta=2 / 65535)
        self.assertAlmostEqual(a, initial_alpha, delta=2 / 65535)
        self.assertEqual(docker.comparison.preview, field.preview_color(*index))
        self.assertFalse(field.grab().isNull())

        qt = QtCore.Qt
        for key in (qt.Key.Key_Right, qt.Key.Key_Down, qt.Key.Key_Return):
            QtWidgets.QApplication.sendEvent(field, QtGui.QKeyEvent(
                QtCore.QEvent.Type.KeyPress, key, qt.KeyboardModifier.NoModifier,
            ))
        self.assertEqual(docker._selected, (index[0] + 1, index[1] + 1))
        self.assertEqual(docker._reference, before)

        docker.lock.setChecked(True)
        set_foreground((1, 0, 0))
        wait(240)
        self.assertEqual(docker._reference, before)
        docker.capture.click()
        self.assertEqual(docker._reference_rgb, (1, 0, 0))
        set_foreground((0, 0, 1))
        docker.lock.setChecked(False)
        self.assertEqual(docker._reference_rgb, (0, 0, 1))

        # A known patch must paint at the corresponding hit-test coordinates.
        neutral = QtGui.QColor("#007500")
        marker = QtGui.QColor("#b41522")
        image = QtGui.QImage(HUE_STEPS + 1, BLEND_STEPS + 1, QtGui.QImage.Format.Format_RGB888)
        image.fill(neutral)
        for hue in range(85, 96):
            for row in range(22, 27):
                image.setPixelColor(hue, row, marker)
        field.set_colors(image, (0, 0))
        QtWidgets.QApplication.processEvents()
        rect = field._geometry()
        point = rect.topLeft() + QtCore.QPointF(rect.width() / 4, rect.height() * 0.75)
        self.assertEqual(field._index_at(point), (90, 24))
        pixmap = field.grab()
        sample = pixmap.toImage().pixelColor(
            round(point.x() * pixmap.devicePixelRatio()),
            round(point.y() * pixmap.devicePixelRatio()),
        )
        self.assertEqual(sample.name(), marker.name())
        docker.canvasChanged(None)
        self.assertFalse(docker.field.isEnabled())
        docker.hide()
        self.assertFalse(docker._timer.isActive())

    def test_drag_previews_and_commits_the_release_or_last_exit(self):
        docker = BrokenColorPicker()
        self.addCleanup(docker.close)
        docker.resize(340, 380)
        view = TestView()
        reference = ManagedColor(*_SRGB)
        docker._set_rgb(reference, (0.8, 0.4, 0.2))
        view.setForeGroundColor(reference)
        docker.show()
        docker.canvasChanged(view)
        QtWidgets.QApplication.processEvents()
        field = docker.field
        rect = field._geometry()

        def mouse(name, x, y):
            point = rect.topLeft() + QtCore.QPointF(rect.width() * x, rect.height() * y)
            send_mouse(field, name, point)

        def assert_committed(index, writes):
            self.assertEqual(docker._selected, index)
            self.assertEqual(view.foreground_writes, writes)
            b, g, r, _ = view.foregroundColor().components()
            for value, expected in zip((r, g, b), docker._sample(*index).rgb):
                self.assertAlmostEqual(value, expected, delta=2 / 65535)

        mouse("MouseButtonPress", 0.25, 0.25)
        mouse("MouseMove", 0.5, 0.5)
        self.assertEqual(docker.comparison.preview, field.preview_color(180, 16))
        self.assertEqual(view.foreground_writes, 1)
        mouse("MouseButtonRelease", 0.75, 0.75)
        assert_committed((270, 24), 2)

        mouse("MouseButtonPress", 0.25, 0.25)
        mouse("MouseMove", 0.5, 0.5)
        mouse("MouseMove", 1.5, 0.75)
        QtWidgets.QApplication.sendEvent(field, QtCore.QEvent(QtCore.QEvent.Type.Leave))
        mouse("MouseMove", 1.2, 0.125)
        self.assertEqual(docker.comparison.preview, field.preview_color(360, 20))
        self.assertEqual(view.foreground_writes, 2)
        mouse("MouseButtonRelease", 1.2, 0.125)
        assert_committed((360, 20), 3)

        mouse("MouseButtonPress", 0.25, 0.25)
        mouse("MouseMove", -0.5, 0.25)
        mouse("MouseMove", 0.125, 0.75)
        self.assertEqual(docker.comparison.preview, field.preview_color(45, 24))
        mouse("MouseButtonRelease", 0.125, 1.5)
        assert_committed((45, 32), 4)

        mouse("MouseButtonPress", 0.25, 0.25)
        qt = QtCore.Qt
        QtWidgets.QApplication.sendEvent(field, QtGui.QKeyEvent(
            QtCore.QEvent.Type.KeyPress, qt.Key.Key_Escape, qt.KeyboardModifier.NoModifier,
        ))
        mouse("MouseButtonRelease", 0.5, 0.5)
        assert_committed((45, 32), 4)


def __main__(args):
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(PluginSmokeTest)
    )
    if result.wasSuccessful():
        print("KRITA_SMOKE_OK", flush=True)
