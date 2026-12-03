from krita import DockWidget, ManagedColor

try:
    from PyQt5 import QtCore, QtGui, QtWidgets
except ModuleNotFoundError as error:
    if error.name != "PyQt5":
        raise
    from PyQt6 import QtCore, QtGui, QtWidgets

from .color_math import BLEND_STEPS, HUE_STEPS, build_columns, srgb_to_oklch


_SRGB = ("RGBA", "U16", "sRGB-elle-V2-srgbtrc.icc")
_Qt = QtCore.Qt


class ColorField(QtWidgets.QWidget):
    previewed = QtCore.pyqtSignal(int, int)
    picked = QtCore.pyqtSignal(int, int)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(_Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(150, 100)
        self.setAccessibleName("藏色色板")
        self.setAccessibleDescription("按住左键拖动预览，松开取色。左右键改变色相，上下键改变过渡位置，按 Enter 或空格应用。")
        self._image = QtGui.QImage()
        self._selected = self._preview = (0, 0)
        self._dragging = False
        self._drag_point = None

    def sizeHint(self):
        return QtCore.QSize(340, 170)

    def set_colors(self, image, selected):
        self._end_drag()
        self._image = image
        self._selected = self._preview = selected
        self.update()

    def is_dragging(self):
        return self._dragging

    def _geometry(self):
        return QtCore.QRectF(self.rect().adjusted(6, 6, -7, -7))

    def _index_at(self, position):
        rect = self._geometry()
        if self._image.isNull() or not rect.contains(position):
            return None
        x = (position.x() - rect.left()) / rect.width()
        y = (position.y() - rect.top()) / rect.height()
        return round(x * HUE_STEPS), round(y * BLEND_STEPS)

    @staticmethod
    def _mouse_position(event):
        return event.position() if hasattr(event, "position") else event.localPos()

    def preview_color(self, hue, row):
        return self._image.pixelColor(hue, row)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        rect = self._geometry()
        if not self._image.isNull():
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(rect, self._image, QtCore.QRectF(0.5, 0.5, HUE_STEPS, BLEND_STEPS))
            hue, row = self._preview
            point = QtCore.QPointF(rect.left() + rect.width() * hue / HUE_STEPS,
                                   rect.top() + rect.height() * row / BLEND_STEPS)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setBrush(_Qt.BrushStyle.NoBrush)
            for color, width in (("#161616", 3.5), ("#ffffff", 1.4)):
                painter.setPen(QtGui.QPen(QtGui.QColor(color), width))
                painter.drawEllipse(point, 3.5, 3.5)
        else:
            painter.fillRect(rect, self.palette().mid())

        if self.hasFocus():
            painter.setBrush(_Qt.BrushStyle.NoBrush)
            painter.setPen(QtGui.QPen(self.palette().color(QtGui.QPalette.ColorRole.Highlight), 2))
            painter.drawRect(rect.adjusted(-2, -2, 2, 2))

    def _show_preview(self, index):
        if index != self._preview:
            self._preview = index
            self.previewed.emit(*index)
            self.update()

    def _end_drag(self):
        self._dragging = False
        self._drag_point = None

    def _cancel_drag(self):
        if self._dragging:
            self._end_drag()
            self._show_preview(self._selected)

    def _track_drag(self, position):
        index = self._index_at(position)
        if index is not None:
            self._drag_point = position
        elif self._drag_point is not None:
            # A fast move can jump over the edge; sample where the segment exits.
            rect = self._geometry()
            start = self._drag_point
            self._drag_point = None
            if rect.contains(start):
                fraction = 1.0
                for previous, current, low, high in (
                    (start.x(), position.x(), rect.left(), rect.right()),
                    (start.y(), position.y(), rect.top(), rect.bottom()),
                ):
                    if current < low:
                        fraction = min(fraction, (low - previous) / (current - previous))
                    elif current > high:
                        fraction = min(fraction, (high - previous) / (current - previous))
                exit_point = start + (position - start) * fraction
                exit_point.setX(min(rect.right(), max(rect.left(), exit_point.x())))
                exit_point.setY(min(rect.bottom(), max(rect.top(), exit_point.y())))
                index = self._index_at(exit_point)
        if index is not None:
            self._show_preview(index)

    def mouseMoveEvent(self, event):
        position = self._mouse_position(event)
        if self._dragging:
            if event.buttons() & _Qt.MouseButton.LeftButton:
                self._track_drag(position)
                event.accept()
                return
            self._cancel_drag()
        index = self._index_at(position)
        self.setCursor(_Qt.CursorShape.CrossCursor if index is not None
                       else _Qt.CursorShape.ArrowCursor)
        self._show_preview(self._selected if index is None else index)

    def leaveEvent(self, event):
        if not self._dragging:
            self._show_preview(self._selected)
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._cancel_drag()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        position = self._mouse_position(event)
        index = self._index_at(position)
        if event.button() == _Qt.MouseButton.LeftButton and index is not None:
            self._dragging = True
            self._drag_point = position
            self.setCursor(_Qt.CursorShape.CrossCursor)
            self._show_preview(index)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == _Qt.MouseButton.LeftButton and self._dragging:
            self._track_drag(self._mouse_position(event))
            self._end_drag()
            self._choose(self._preview)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        keys = _Qt.Key
        if self._dragging:
            if key == keys.Key_Escape:
                self._cancel_drag()
                event.accept()
            else:
                super().keyPressEvent(event)
            return
        if self._image.isNull():
            super().keyPressEvent(event)
            return
        if key in (keys.Key_Return, keys.Key_Enter, keys.Key_Space):
            self._choose(self._preview)
        elif key in (keys.Key_Left, keys.Key_Right, keys.Key_Up, keys.Key_Down):
            hue, row = self._preview
            fast = event.modifiers() & _Qt.KeyboardModifier.ShiftModifier
            if key in (keys.Key_Left, keys.Key_Right):
                step = (10 if fast else 1) * (1 if key == keys.Key_Right else -1)
                hue = min(HUE_STEPS, max(0, hue + step))
            else:
                step = (4 if fast else 1) * (1 if key == keys.Key_Down else -1)
                row = min(BLEND_STEPS, max(0, row + step))
            self._show_preview((hue, row))
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _choose(self, index):
        self._selected = index
        self._show_preview(index)
        self.picked.emit(*index)


class ColorComparison(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(18)
        self.setAccessibleName("左：参考色，右：预览色")
        self.reference = QtGui.QColor()
        self.preview = QtGui.QColor()

    def paintEvent(self, event):
        if not self.reference.isValid():
            return
        painter = QtGui.QPainter(self)
        half = self.width() // 2
        painter.fillRect(0, 0, half, self.height(), self.reference)
        painter.fillRect(half, 0, self.width() - half, self.height(), self.preview)


class BrokenColorPicker(DockWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("藏色环")
        self._view = None
        self._reference = None
        self._reference_rgb = None
        self._last_rgb = None
        self._selected = (0, 0)
        self._columns = ()

        widget = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(widget)
        self.lock = QtWidgets.QCheckBox("锁定参考色")
        self.lock.setToolTip("保留这组明度和彩度，吸取其他颜色时也不更新色板。")
        self.lock.toggled.connect(self._lock_changed)
        self.capture = QtWidgets.QPushButton("取当前前景色")
        self.capture.setToolTip("即使锁定，也可用当前前景色重新生成色板。")
        self.capture.clicked.connect(self._capture_current)
        controls = QtWidgets.QHBoxLayout()
        controls.addWidget(self.lock)
        controls.addWidget(self.capture, 1)
        layout.addLayout(controls)

        legend = QtWidgets.QHBoxLayout()
        legend.addWidget(QtWidgets.QLabel("0°"))
        legend.addStretch()
        legend.addWidget(QtWidgets.QLabel("等明度"))
        legend.addStretch()
        legend.addWidget(QtWidgets.QLabel("360°"))
        layout.addLayout(legend)
        self.field = ColorField()
        self.field.previewed.connect(self._show_details)
        self.field.picked.connect(self._apply)
        layout.addWidget(self.field, 1)
        bottom_legend = QtWidgets.QLabel("等彩度优先")
        bottom_legend.setAlignment(_Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(bottom_legend)
        self.comparison = ColorComparison()
        layout.addWidget(self.comparison)
        self.caption = QtWidgets.QLabel("左：参考色　右：预览色")
        self.caption.setAlignment(_Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.caption)
        self.details = QtWidgets.QLabel()
        self.details.setWordWrap(True)
        self.details.setMinimumHeight(2 * self.details.fontMetrics().lineSpacing())
        layout.addWidget(self.details)
        self.setWidget(widget)

        # PyKrita does not expose a foreground-color changed signal.
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self._sync)
        self.visibilityChanged.connect(self._visibility_changed)
        self._unavailable("打开画布后即可使用。")

    def canvasChanged(self, canvas):
        view = canvas.view() if canvas is not None else None
        if view is None or self._view is None or view != self._view:
            self._last_rgb = None
        self._view = view
        if self.isVisible():
            self._sync(redraw=True)

    def _visibility_changed(self, visible):
        if visible:
            self._sync(redraw=True)
            self._timer.start()
        else:
            self._timer.stop()

    def _capture_current(self):
        self._sync(force=True)

    def _lock_changed(self, locked):
        if not locked:
            self._sync(force=True)

    def _unavailable(self, message):
        if not self.field.isEnabled() and self.details.text() == message:
            return
        self._last_rgb = None
        self._columns = ()
        self.field.set_colors(QtGui.QImage(), (0, 0))
        self.field.setEnabled(False)
        self.comparison.reference = QtGui.QColor()
        self.comparison.update()
        self.capture.setEnabled(False)
        self.lock.setEnabled(False)
        self.details.setText(message)

    def _sync(self, force=False, redraw=False):
        if not (force or redraw) and self.field.is_dragging():
            return
        foreground = self._view.foregroundColor() if self._view is not None else None
        if foreground is None:
            self._unavailable("打开画布后即可使用。")
            return
        if not foreground.setColorSpace(*_SRGB):
            self._unavailable("Krita 缺少所需的 sRGB ICC 色彩空间。")
            return

        blue, green, red, _ = foreground.components()
        rgb = (red, green, blue)
        if (force or self._reference is None
                or (not self.lock.isChecked() and rgb != self._last_rgb)):
            self._reference = srgb_to_oklch(rgb)
            self._reference_rgb = rgb
            self._selected = (round(self._reference.hue), 0)
            redraw = True
        self._last_rgb = rgb

        if redraw or not self._columns:
            self._render_palette()

    @staticmethod
    def _set_rgb(color, rgb, alpha=1.0):
        red, green, blue = rgb
        # Krita's RGBA U16 normalized components are stored in BGRA order.
        color.setComponents([blue, green, red, alpha])

    def _render_palette(self):
        canvas = self._view.canvas()
        preview = ManagedColor(*_SRGB)
        self._set_rgb(preview, self._reference_rgb)
        self.comparison.reference = preview.colorForCanvas(canvas)
        self._columns = build_columns(self._reference)
        pixels = bytearray()
        cache = {}
        for row in range(BLEND_STEPS + 1):
            blend = row / BLEND_STEPS
            for column in self._columns:
                rgb = column.sample(blend).rgb
                if rgb not in cache:
                    self._set_rgb(preview, rgb)
                    display = preview.colorForCanvas(canvas)
                    cache[rgb] = (display.red(), display.green(), display.blue())
                pixels.extend(cache[rgb])
        width = len(self._columns)
        image = QtGui.QImage(bytes(pixels), width, BLEND_STEPS + 1, width * 3,
                             QtGui.QImage.Format.Format_RGB888).copy()
        self.field.set_colors(image, self._selected)
        self.field.setEnabled(True)
        self.capture.setEnabled(True)
        self.lock.setEnabled(True)
        self._show_details(*self._selected)

    def _sample(self, hue, row):
        return self._columns[hue].sample(row / BLEND_STEPS)

    def _show_details(self, hue, row):
        if not self._columns:
            return
        self.comparison.preview = self.field.preview_color(hue, row)
        self.comparison.update()
        swatch = self._sample(hue, row)
        if not self._reference.chroma:
            self.details.setText(f"明度 {self._reference.lightness:.1%} · 无彩度\n先取一个带颜色的参考色。")
        else:
            if row == 0:
                stage = "等明度" if not swatch.limited else "等明度 · sRGB 降彩"
            elif row == BLEND_STEPS:
                stage = "等彩度" if not swatch.limited else "未达参考彩度 · sRGB 上限"
            else:
                stage = f"过渡 {row / BLEND_STEPS:.0%}"
            self.details.setText(f"色相 {hue}° · 明度 {swatch.lightness:.1%} · 彩度 {swatch.chroma:.3f}\n{stage}")

    def _apply(self, hue, row):
        if not self._columns or self._view is None:
            self._unavailable("打开画布后即可使用。")
            return
        foreground = self._view.foregroundColor()
        if foreground is None:
            self._unavailable("打开画布后即可使用。")
            return
        color = ManagedColor(*_SRGB)
        self._set_rgb(color, self._sample(hue, row).rgb, foreground.components()[-1])
        self._view.setForeGroundColor(color)
        # Remember our own write so successive picks keep the original palette.
        blue, green, red, _ = color.components()
        self._last_rgb = (red, green, blue)
        self._selected = (hue, row)
