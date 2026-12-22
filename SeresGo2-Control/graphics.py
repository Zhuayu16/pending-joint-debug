"""URDF pose preview and sampled speed chart."""

import math
from time import monotonic
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import numpy as np
from qtpy import QtCore as C
from qtpy import QtGui as G
from qtpy import QtWidgets as W

from appearance import PALETTES
from go2_model import ROBOT_MODEL, URDF_PATH, load_model
from localization import display
from go2_render import detail_renderer
from motor_overlay import MotorOverlay
from motion_control import Runner


def camera_axes(azimuth, elevation, roll):
    azimuth, elevation, roll = map(math.radians, (azimuth, elevation, roll))
    c = math.cos(elevation)
    direction = np.array((c * math.cos(azimuth), c * math.sin(azimuth), math.sin(elevation)))
    right = np.array((-math.sin(azimuth), math.cos(azimuth), 0))
    up = np.cross(direction, right)
    return np.column_stack((right * math.cos(roll) + up * math.sin(roll),
                            up * math.cos(roll) - right * math.sin(roll), direction))


CAMERA_TARGET = np.array((0.035, 0, 0.30))
CAMERA_DISTANCE = 3.1
LIGHT = np.array((0.24, -0.38, 0.89))


def view_projection(camera, width, height, zoom, side):
    eye = CAMERA_TARGET + CAMERA_DISTANCE * camera[:, 2]
    view = np.eye(4)
    view[:3, :3] = camera.T
    view[:3, 3] = -(camera.T @ eye)
    scale = min(width / 1.1, height / 0.85) * zoom
    sx, sy = 2 * scale / width, 2 * scale / height
    near, far = 0.1, 5.0
    projection = np.zeros((4, 4))
    if side:
        projection[0, 0], projection[1, 1] = sx, sy
        projection[2, 2], projection[2, 3] = -2 / (far - near), -(far + near) / (far - near)
        projection[3, 3] = 1
    else:
        projection[0, 0], projection[1, 1] = sx * CAMERA_DISTANCE, sy * CAMERA_DISTANCE
        projection[2, 2], projection[2, 3] = -(far + near) / (far - near), -2 * far * near / (far - near)
        projection[3, 2] = -1
    return projection @ view


class RobotView(W.QWidget):
    def __init__(self):
        super().__init__()
        self.colors = PALETTES["dark"]
        self.state = None
        self.last_state = None
        self.motor_samples = ()
        self.pose_motors = None
        self.thermal_values = {}
        self.sampled_at = 0.0
        self.freeze_at = 0.0
        self.side = False
        self.drag_at = None
        self.press_at = None
        self.dragged = False
        self.detail_failed = False
        self.reset_camera()
        self.timer = C.QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.update)
        self.setMinimumSize(420, 280)
        self.setAccessibleName("机器狗运动模拟")
        try:
            self.model = load_model()
        except (OSError, ParseError, ValueError, KeyError, BadZipFile) as exc:
            self.model = None
            self.setToolTip(str(exc))
        else:
            self.setToolTip(f"左键拖动旋转视角，右键拖动滚转，滚轮缩放，双击复位\n{URDF_PATH}")
        self.motor_overlay = MotorOverlay(self)
        self.motor_overlay.set_colors(self.colors)

    def set_side_view(self, side):
        self.side = side
        self.reset_camera()

    def reset_camera(self):
        self.azimuth, self.elevation = (-90, 7) if self.side else (-61, 24)
        self.roll = 0.0
        self.zoom = 1.0
        self.update()

    def mousePressEvent(self, event):
        if event.button() in (C.Qt.LeftButton, C.Qt.RightButton):
            self.drag_at = event.position() if hasattr(event, "position") else event.localPos()
            self.press_at = self.drag_at
            self.dragged = False
            self.setCursor(C.Qt.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_at is None:
            super().mouseMoveEvent(event)
            return
        point = event.position() if hasattr(event, "position") else event.localPos()
        if (point - self.press_at).manhattanLength() > W.QApplication.startDragDistance():
            self.dragged = True
        delta = point - self.drag_at
        self.drag_at = point
        if event.buttons() & C.Qt.RightButton:
            self.roll = (self.roll + delta.x() * 0.5) % 360
        elif event.buttons() & C.Qt.LeftButton:
            self.azimuth = (self.azimuth - delta.x() * 0.45) % 360
            self.elevation = min(89.5, max(-89.5, self.elevation + delta.y() * 0.45))
        else:
            self.drag_at = None
            self.unsetCursor()
            return
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == C.Qt.LeftButton and self.press_at is not None and not self.dragged:
            point = event.position() if hasattr(event, "position") else event.localPos()
            self.motor_overlay.pick(point)
        self.drag_at = None
        self.press_at = None
        self.unsetCursor()
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == C.Qt.LeftButton:
            self.reset_camera()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        self.zoom = min(3.0, max(0.45, self.zoom * 1.15 ** (event.angleDelta().y() / 120)))
        self.update()
        event.accept()

    def set_colors(self, colors):
        self.colors = colors
        self.motor_overlay.set_colors(colors)
        self.update()

    def set_thermal_values(self, values):
        if values != self.thermal_values:
            self.thermal_values = values
            self.motor_overlay.refresh()
            self.update()

    def set_state(self, state, motors=None, now=None):
        now = (state.received_at if state else monotonic()) if now is None else now
        samples = state.motors if motors is None and state else (motors or ())
        fresh = tuple(sample for sample in samples if now - sample.received_at <= Runner.SIGNAL_TIMEOUT)
        if state == self.state and fresh == self.motor_samples:
            return
        old = self.state
        motor_changed = fresh != self.motor_samples
        self.motor_samples = fresh
        if state is not None or fresh:
            self.pose_motors = fresh
        if state is None:
            self.freeze_at = self._elapsed()
        else:
            self.last_state = state
            self.sampled_at = monotonic()
        self.state = state
        self.motor_overlay.refresh()
        self._update_timer()
        if (motor_changed or old is None or state is None or old.mode != state.mode
                or old.attitude != state.attitude or old.position != state.position
                or old.motors != state.motors):
            self.update()

    def _elapsed(self):
        return min(0.12, monotonic() - self.sampled_at) if self.state else self.freeze_at

    def _update_timer(self):
        animated = (self.model is not None and self.state and self.state.telemetry is None
                    and self.state.mode in ("walk", "jump"))
        if animated and self.isVisible():
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_timer()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "motor_overlay"):
            self.motor_overlay.reposition()

    def hideEvent(self, event):
        self.timer.stop()
        self.drag_at = None
        self.unsetCursor()
        super().hideEvent(event)

    def paintEvent(self, _event):
        painter = G.QPainter(self)
        try:
            self._draw(painter)
        finally:
            painter.end()

    def _draw(self, painter):
        p = self.colors
        language = getattr(self.window(), "_ui_language", "zh")
        gradient = G.QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0, G.QColor(p["canvas"]))
        gradient.setColorAt(1, G.QColor(p["inset"]))
        painter.fillRect(self.rect(), gradient)
        painter.setPen(G.QColor(p["line"]))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.model is None:
            painter.setPen(G.QColor(p["red"]))
            painter.drawText(self.rect(), C.Qt.AlignCenter, display("模型加载失败 · 悬停查看原因", language))
            return

        width, height = max(1, self.width()), max(1, self.height())
        camera = camera_axes(self.azimuth, self.elevation, self.roll)
        matrix = view_projection(camera, width, height, self.zoom, self.side)
        half_size = np.array((width / 2, height / 2))

        def project(points):
            clip = points @ matrix[:, :3].T + matrix[:, 3]
            return clip[..., :2] / clip[..., 3, None] * np.array((1, -1)) * half_size + half_size

        self._draw_floor(painter, project)
        frames = self.model.pose(self.last_state, self._elapsed(), self.pose_motors)
        renderer = None if self.detail_failed else detail_renderer()
        if renderer is not None:
            pixel_ratio = self.devicePixelRatioF()
            try:
                image = renderer.render(round(width * pixel_ratio), round(height * pixel_ratio),
                                        matrix, self.model.visuals, frames)
            except (RuntimeError, KeyError):
                self.detail_failed = True
                renderer = None
            else:
                image.setDevicePixelRatio(pixel_ratio)
                painter.drawImage(0, 0, image)
        if renderer is None:
            self._draw_meshes(painter, camera, project, frames)
        self.motor_overlay.draw_markers(painter, frames, project, camera)
        self._draw_axes(painter, camera)
        painter.setPen(G.QColor(p["muted"]))
        painter.drawText(
            self.rect().adjusted(12, 9, -12, -10), C.Qt.AlignTop | C.Qt.AlignLeft,
            f"{ROBOT_MODEL}  /  {display('原始网格' if renderer else '兼容预览', language)}",
        )
        painter.drawText(self.rect().adjusted(12, 9, -12, -10), C.Qt.AlignTop | C.Qt.AlignRight,
                         display("点击关节查看电机 · 拖动旋转", language))
        if self.state is None:
            painter.setPen(G.QColor(p["red"]))
            painter.drawText(self.rect().adjusted(12, 9, -12, -10),
                             C.Qt.AlignBottom | C.Qt.AlignRight,
                             "暂无机身姿态反馈" if self.motor_samples else display("无实时反馈", language))
        if (self.state is not None and self.state.telemetry is not None) or self.motor_samples:
            count = sum(sample.angle is not None for sample in self.motor_samples)
            painter.setPen(G.QColor(p["muted"]))
            painter.drawText(self.rect().adjusted(12, 31, -12, -10),
                             C.Qt.AlignTop | C.Qt.AlignLeft, f"实时关节角 {count} / 16")

    def _draw_axes(self, painter, camera):
        center = C.QPointF(42, self.height() - 40)
        labels = "XYZ"
        colors = (self.colors["red"], self.colors["green"], self.colors["bright"])
        painter.setRenderHint(G.QPainter.Antialiasing, True)
        for i in np.argsort(camera[:, 2]):
            x, y, _ = camera[i]
            direction = C.QPointF(x * 23, -y * 23)
            color = G.QColor(colors[i])
            painter.setPen(G.QPen(color, 2))
            painter.drawLine(center, center + direction)
            label = center + direction * 1.22 + C.QPointF(-5, 5)
            painter.drawText(label, labels[i])
        painter.setRenderHint(G.QPainter.Antialiasing, False)

    def _draw_floor(self, painter, project):
        state = self.last_state
        x, y = state.position[:2] if state else (0, 0)
        if state and state.telemetry is None and state.mode == "walk":
            yaw = math.radians(state.attitude[2])
            distance = state.speed * self._elapsed()
            x += distance * math.cos(yaw)
            y += distance * math.sin(yaw)
        step = 0.12
        column, row = math.floor(x / step), math.floor(y / step)
        x, y = x % step, y % step
        painter.setRenderHint(G.QPainter.Antialiasing, True)
        for index in range(-7, 8):
            a, b = index * step - x, index * step - y
            segments = np.array(((a, -0.8, 0), (a, 0.8, 0), (-0.8, b, 0), (0.8, b, 0)))
            points = [C.QPointF(*point) for point in project(segments)]
            painter.setPen(G.QColor(self.colors["line" if (index + column) % 4 == 0 else "grid"]))
            painter.drawLine(points[0], points[1])
            painter.setPen(G.QColor(self.colors["line" if (index + row) % 4 == 0 else "grid"]))
            painter.drawLine(points[2], points[3])
        painter.setRenderHint(G.QPainter.Antialiasing, False)

    def _draw_meshes(self, painter, camera, project, transforms):
        projected, all_faces, depths, colors = [], [], [], []
        offset = 0
        for visual in self.model.visuals:
            transform = transforms[visual.link]
            points = visual.points @ transform[:3, :3].T + transform[:3, 3]
            triangles = points[visual.faces]
            normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
            centers = triangles.mean(axis=1)
            direction = camera[:, 2] if self.side else CAMERA_TARGET + CAMERA_DISTANCE * camera[:, 2] - centers
            facing = np.sum(normals * direction, axis=1) > 1e-12
            normals = normals[facing]
            brightness = np.clip((normals @ LIGHT) / np.linalg.norm(normals, axis=1), 0, 1)
            rgb = 25 + (60 + 153 * brightness[:, None]) * visual.colors[facing]
            colors.extend(rgb.astype(np.uint8).tolist())
            depths.extend(centers[facing] @ camera[:, 2])
            all_faces.extend((visual.faces[facing] + offset).tolist())
            projected.extend(C.QPointF(*point) for point in project(points))
            offset += len(points)

        painter.setPen(C.Qt.NoPen)
        for face in np.argsort(depths):
            a, b, c = all_faces[face]
            painter.setBrush(G.QColor(*colors[face]))
            painter.drawPolygon(G.QPolygonF([projected[a], projected[b], projected[c]]))


class SpeedPlot(W.QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(132)
        self.setAccessibleName("最近 30 秒的纵向速度")
        self.colors = PALETTES["dark"]
        self.samples = ()
        self.now = 0.0
        self.ui_scale = 1

    def set_ui_scale(self, factor):
        self.ui_scale = factor
        self.update()

    def set_samples(self, samples, now):
        self.samples = samples
        self.now = now
        self.update()

    def paintEvent(self, _event):
        p = self.colors
        scale = self.ui_scale
        draw = G.QPainter(self)
        draw.setRenderHint(G.QPainter.Antialiasing)
        plot = C.QRectF(38 * scale, 13 * scale,
                        max(1, self.width() - 54 * scale), max(1, self.height() - 39 * scale))
        draw.fillRect(self.rect(), G.QColor(p["inset"]))
        font = G.QFont("Bahnschrift")
        font.setPointSizeF(8 * scale)
        draw.setFont(font)
        for tenth in (0, 5, 10, 15, 20):
            y = plot.bottom() - tenth / 20 * plot.height()
            draw.setPen(G.QColor(p["grid"]))
            draw.drawLine(C.QPointF(plot.left(), y), C.QPointF(plot.right(), y))
            draw.setPen(G.QColor(p["muted"]))
            draw.drawText(C.QRectF(1, y - 8 * scale, 31 * scale, 16 * scale),
                          C.Qt.AlignRight, f"{tenth / 10:.1f}")
        for seconds in (-30, -20, -10, 0):
            x = plot.left() + (seconds + 30) / 30 * plot.width()
            draw.setPen(G.QColor(p["grid"]))
            draw.drawLine(C.QPointF(x, plot.top()), C.QPointF(x, plot.bottom()))
            draw.setPen(G.QColor(p["muted"]))
            draw.drawText(C.QRectF(x - 15 * scale, plot.bottom() + 4 * scale, 30 * scale, 15 * scale),
                          C.Qt.AlignHCenter, f"{seconds} s")

        draw.save()
        draw.setClipRect(plot.adjusted(-1, -1, 1, 1))
        path = G.QPainterPath()
        end = None
        for timestamp, speed in self.samples:
            if speed is None:
                end = None
                continue
            point = C.QPointF(plot.right() - (self.now - timestamp) / 30 * plot.width(),
                              plot.bottom() - speed / 2 * plot.height())
            if end is None:
                path.moveTo(point)
            else:
                path.lineTo(point)
            end = point
        draw.setPen(G.QPen(G.QColor(p["bright"]), 2 * scale))
        draw.drawPath(path)
        if end is not None:
            draw.setPen(C.Qt.NoPen)
            draw.setBrush(G.QColor(p["bright"]))
            draw.drawEllipse(end, 3 * scale, 3 * scale)
        draw.restore()
        draw.end()


def chart_surface(widget, draw):
    p, scale = widget.colors, widget.ui_scale
    draw.setRenderHint(G.QPainter.Antialiasing)
    draw.setPen(G.QColor(p["line"]))
    draw.setBrush(G.QColor(p["panel"]))
    draw.drawRoundedRect(C.QRectF(widget.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 14 * scale, 14 * scale)
    draw.setBrush(C.Qt.NoBrush)
    font = G.QFont("Microsoft YaHei UI")
    font.setPixelSize(round(14 * scale))
    font.setBold(True)
    draw.setFont(font)
    draw.setPen(G.QColor(p["ink"]))
    title = display(widget.title, getattr(widget.window(), "_ui_language", "zh"))
    draw.drawText(C.QRectF(14 * scale, 9 * scale, widget.width() - 28 * scale, 22 * scale),
                  C.Qt.AlignLeft, f"{title}   ·   {widget.unit}")
    font.setBold(False)
    font.setPixelSize(round(12 * scale))
    draw.setFont(font)
    draw.setPen(G.QColor(p["muted"]))


class LineChart(W.QWidget):
    def __init__(self, title, unit, series, window=60):
        super().__init__()
        self.setMinimumHeight(168)
        self.title = title
        self.unit = unit
        self.series = series
        self.window_seconds = window
        self.colors = PALETTES["dark"]
        self.history = {key: [] for key, _name, _color in series}
        self.now = 0.0
        self.ui_scale = 1

    def set_ui_scale(self, factor):
        self.ui_scale = factor
        self.update()

    def set_colors(self, colors):
        self.colors = colors
        self.update()

    def add_sample(self, now, values):
        self.now = now
        cutoff = now - self.window_seconds
        for key, _name, _color in self.series:
            points = self.history[key]
            value = values.get(key)
            try:
                number = None if value in (None, "") else float(value)
            except (TypeError, ValueError):
                number = None
            points.append((now, number if number is not None and math.isfinite(number) else None))
            self.history[key] = [(stamp, item) for stamp, item in points if stamp >= cutoff]
        self.update()

    def paintEvent(self, _event):
        p = self.colors
        scale = self.ui_scale
        draw = G.QPainter(self)
        chart_surface(self, draw)
        language = getattr(self.window(), "_ui_language", "zh")
        draw.drawText(self.rect().adjusted(0, round(10 * scale), -round(14 * scale), 0),
                      C.Qt.AlignRight | C.Qt.AlignTop, f"{self.window_seconds} s")
        plot = C.QRectF(48 * scale, 43 * scale, max(1, self.width() - 64 * scale),
                        max(1, self.height() - 78 * scale))
        samples = [item for points in self.history.values() for _stamp, item in points if item is not None]
        low = min(samples) if samples else 0
        high = max(samples) if samples else 1
        if high - low < 1:
            high = low + 1
        pad = (high - low) * 0.12
        low -= pad
        high += pad
        for index in range(5):
            y = plot.top() + index / 4 * plot.height()
            value = high - index / 4 * (high - low)
            draw.setPen(G.QColor(p["grid"]))
            draw.drawLine(C.QPointF(plot.left(), y), C.QPointF(plot.right(), y))
            draw.setPen(G.QColor(p["muted"]))
            if samples:
                draw.drawText(C.QRectF(1, y - 8 * scale, 43 * scale, 16 * scale),
                              C.Qt.AlignRight, f"{value:.1f}")
        if not samples:
            draw.setPen(G.QColor(p["muted"]))
            draw.drawText(plot, C.Qt.AlignCenter, display("等待采集数据", language))
        legend_x = 15 * scale
        light_colors = {"fl_hip_current": "#bc3450", "fl_hip_winding_temp": "#1662bc",
                        "fl_hip_casing_temp": "#087455", "ut3200_ch1": "#996008"}
        for key, name, color in self.series:
            if p == PALETTES["light"]:
                color = light_colors.get(key, color)
            draw.setPen(G.QPen(G.QColor(color), 2 * scale))
            path = G.QPainterPath()
            started = False
            for stamp, item in self.history[key]:
                if item is None:
                    started = False
                    continue
                point = C.QPointF(
                    plot.right() - (self.now - stamp) / self.window_seconds * plot.width(),
                    plot.bottom() - (item - low) / (high - low) * plot.height(),
                )
                if not started:
                    path.moveTo(point)
                    started = True
                else:
                    path.lineTo(point)
            draw.drawPath(path)
            label = display(name, language)
            y = self.height() - 17 * scale
            draw.drawLine(C.QPointF(legend_x, y), C.QPointF(legend_x + 11 * scale, y))
            draw.setPen(G.QColor(p["muted"]))
            draw.drawText(C.QRectF(legend_x + 16 * scale, y - 10 * scale, 100 * scale, 20 * scale),
                          C.Qt.AlignLeft | C.Qt.AlignVCenter, label)
            legend_x += draw.fontMetrics().horizontalAdvance(label) + 30 * scale
        draw.end()


class BarChart(W.QWidget):
    def __init__(self, title, unit):
        super().__init__()
        self.setFixedHeight(110)
        self.title = title
        self.unit = unit
        self.colors = PALETTES["dark"]
        self.bars = []
        self.ui_scale = 1

    def set_ui_scale(self, factor):
        self.ui_scale = factor
        self.update()

    def set_colors(self, colors):
        self.colors = colors
        self.update()

    def set_bars(self, bars):
        self.bars = bars
        self.update()

    def paintEvent(self, _event):
        p = self.colors
        scale = self.ui_scale
        draw = G.QPainter(self)
        chart_surface(self, draw)
        readings = [(name, v if v is not None and math.isfinite(v) else None) for name, v in self.bars]
        values = [v for _, v in readings if v is not None]
        limit = max([abs(v) for v in values] + [1])
        # Report actual configured channels with finite readings, never inferred values.
        ring = C.QRectF(16 * scale, 36 * scale, 47 * scale, 47 * scale)
        draw.setPen(G.QPen(G.QColor(p["grid"]), 4 * scale, C.Qt.SolidLine, C.Qt.RoundCap))
        draw.drawArc(ring, 0, 360 * 16)
        if values and readings:
            draw.setPen(G.QPen(G.QColor(p["green"]), 4 * scale, C.Qt.SolidLine, C.Qt.RoundCap))
            draw.drawArc(ring, 90 * 16, -round(360 * 16 * len(values) / len(readings)))
        draw.setPen(G.QColor(p["ink"]))
        draw.drawText(ring, C.Qt.AlignCenter, f"{len(values)}/{len(readings)}")
        draw.setPen(G.QColor(p["muted"]))
        label = display("有效通道", getattr(self.window(), "_ui_language", "zh"))
        draw.drawText(C.QRectF(4 * scale, 85 * scale, 71 * scale, 19 * scale), C.Qt.AlignCenter, label)
        channel_start = 80 * scale
        slot = (self.width() - channel_start - 8 * scale) / max(1, len(readings))
        for index, (name, value) in enumerate(readings):
            x = channel_start + index * slot
            draw.setPen(G.QColor(p["muted"]))
            draw.drawText(C.QRectF(x, 37 * scale, slot, 20 * scale), C.Qt.AlignCenter, name)
            draw.setPen(G.QColor(p["ink"]))
            draw.drawText(C.QRectF(x, 60 * scale, slot, 20 * scale), C.Qt.AlignCenter,
                          "—" if value is None else f"{value:.1f}")
            track = C.QRectF(x + 7 * scale, 90 * scale, max(1, slot - 14 * scale), 4 * scale)
            draw.fillRect(track, G.QColor(p["grid"]))
            if value is not None:
                # If any channel is negative, keep zero at the centre of each track.
                bipolar = min(values) < 0
                origin = track.center().x() if bipolar else track.left()
                length = value / limit * track.width() / (2 if bipolar else 1)
                draw.fillRect(C.QRectF(origin, track.top(), length, track.height()).normalized(),
                              G.QColor(p["bright"]))
        draw.end()
