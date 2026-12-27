"""Desktop entry point for the SERES Go2 control application."""

import math
from go2_model import ROBOT_MODEL
import sqlite3
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from qtpy import API_NAME
from qtpy import QtCore as C
from qtpy import QtGui as G
from qtpy import QtWidgets as W

from appearance import (
    PALETTES,
    LayoutScale,
    PanelSplit,
    action,
    card,
    controls,
    icon,
    line,
    recolor,
    text,
    theme,
)
from diagnostics import TelemetryPage
from journal import Journal, LogPage
from localization import display, translate_widgets
from control_signals import COMMAND_PORT, THERMAL_PORT, interface_text, packet, signal_for_step
from motion_control import DisconnectedTransport, Runner, ScenarioStore, SimulatedTransport
from pages import ManualPage, Overview, TestsPage, ask, warn
from sdk_transport import SDKTransport
from seres_udp import Sd1Receiver, SeresUdpTransport, interface_fields
from version import DISPLAY_VERSION
from udp_schedule import UdpSchedule

PAGES = {
    "overview": "设备总览", "telemetry": "实时遥测", "robot": "机器狗控制",
    "tests": "测试管理", "logs": "运行日志", "thermal": "能量测试管理平台",
}
ROBOT_PAGES = {"robot": "运动控制", "tests": PAGES["tests"]}
PHASES = {
    "ready": "就绪", "waiting": "等待工况反馈", "running": "用例执行中", "stopping": "等待停止反馈",
    "switched": "工况已确认", "done": "用例已完成", "cancelled": "已停止", "failed": "执行异常",
    "accepted": "SDK 已应答", "observing": "等待现场确认",
}


def phase_label(runner):
    if runner.phase == "observing":
        return PHASES["observing"]
    if runner.manual_motion:
        return "手动运行中"
    if runner.phase == "failed" and runner.stop_unconfirmed:
        return "停止未确认"
    return PHASES[runner.phase]


class ControlSession(C.QObject):
    updated = C.Signal()
    event_added = C.Signal(str, str, str)

    def __init__(self, transport, parent=None, journal=None):
        super().__init__(parent)
        self.transport = transport
        self.runner = Runner(transport)
        self.journal = journal
        self.journal_error = ""
        self.control_seq = 0
        self.last_signal = None
        self.control_open = False
        self.control_host = ""
        self.control_port = COMMAND_PORT
        self.feedback_port = 8090
        self.feedback = None
        self.feedback_clock = monotonic
        self._link_status = None
        self.now = monotonic()
        self.samples = deque(maxlen=156)
        self.next_sample = self.now
        self.timer = C.QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.tick)
        self.udp = UdpSchedule(self._udp_report, self._udp_healthy)
        self.udp_timer = C.QTimer(self)
        self.udp_timer.setTimerType(C.Qt.PreciseTimer)
        self.udp_timer.setInterval(20)
        self.udp_timer.timeout.connect(self._udp_tick)

    def _udp_healthy(self, host, now):
        return self.feedback is not None and self.feedback.healthy_from(host, now)

    def _udp_report(self, body, target, sent, detail):
        self.control_seq += 1
        name = body.split(",")[0]
        self.control_open = name not in ("StopMove", "Damp")
        self.last_signal = dict(signal=name, packet=body, interface=interface_text(*target),
                                detail=detail, sent=sent)
        self.record("指令", f"{body} · {detail}")

    def schedule_udp(self, steps, repeat=1, limited=True):
        if self.runner.emergency_latched or self.udp.running or not isinstance(self.transport, DisconnectedTransport):
            raise ValueError("请先解除急停或停止当前任务")
        if not self.control_host:
            # 未配置地址时仅展示首个报文，不生成后台任务。
            from control_signals import signal_for_step
            mapped = signal_for_step(steps[0], limited)
            if not mapped:
                raise ValueError("此步骤没有 UDP 指令")
            self.udp.message = "未填写地址，仅预览第一步"
            return self.emit_control(*mapped)
        if self.control_port == self.feedback_port:
            raise ValueError("反馈与指令端口须不同")
        self.udp.start(steps, repeat, self.control_host, self.control_port, limited)
        self.udp_timer.start()
        self.tick()
        return self.last_signal

    def _udp_tick(self):
        self.udp.tick()
        if not self.udp.running:
            self.udp_timer.stop()
            self.record("通信", self.udp.message)
            self.tick()

    def _end_udp(self, emergency=False):
        self.udp_timer.stop()
        self.udp.finish("软件急停，机载锁定需现场确认" if emergency else "已取消调度，停止待确认",
                        "Damp" if emergency else "StopMove")
        self.record("通信", self.udp.message)
        self.tick()

    @property
    def state(self):
        state = self.runner.state
        if state is None and self.feedback is not None:
            state = self.feedback.poll(self.now)
        if state is None:
            return None
        if self.now - state.received_at > Runner.SIGNAL_TIMEOUT:
            return None
        return state

    def close_feedback(self):
        feedback = self.feedback
        self.feedback = None
        if feedback is not None:
            feedback.close()

    def listen_feedback(self, port=None):
        if port is None:
            port = self.feedback_port
        try:
            port = int(port)
        except (TypeError, ValueError) as exc:
            raise ValueError("反馈端口须为 1–65535。") from exc
        if port == THERMAL_PORT:
            raise ValueError("8080 留给热管理接收，姿态反馈请使用其他 UDP 端口。")
        if not 1 <= port <= 65535:
            raise ValueError("反馈端口须为 1–65535。")
        current = self.feedback
        if (current is not None and not current.closed
                and current.listen_port == port and current.bound_port is not None):
            self.feedback_port = port
            return current
        self.close_feedback()
        self.feedback_port = port
        if not isinstance(self.transport, DisconnectedTransport):
            return None
        self.feedback = Sd1Receiver(listen_port=port, clock=self.feedback_clock)
        return self.feedback

    def can_start(self):
        return self.runner.can_start(self.now)

    def can_switch(self):
        return self.runner.can_switch(self.now)

    def tick(self):
        self.now = monotonic()
        self.runner.tick(self.now)
        state = self.state
        if isinstance(self.transport, SDKTransport):
            low = bool(self.transport.low_snapshot(self.now)[1])
            status = (state is not None, low, state.fault if state else "")
            if status != self._link_status:
                self._link_status = status
                fault = f"，{status[2]}" if status[2] else ""
                self.record("异常" if fault else "通信",
                            f"运动 DDS {'在线' if state else '离线'} · 低层 DDS {'在线' if low else '离线'}{fault}")
        elif isinstance(self.transport, SeresUdpTransport):
            linked = self.transport.linked(self.now)
            fault = state.fault if state else ""
            status = (linked, self.transport.closed, fault)
            if status != self._link_status:
                self._link_status = status
                if self.transport.closed:
                    text = "自研机器狗 UDP 已断开"
                elif fault:
                    text = f"SD1 周期帧{'在线' if linked else '中断'}，{fault}"
                elif linked:
                    text = "SD1 周期帧在线"
                else:
                    text = "正在等待 SD1 周期帧"
                self.record("异常" if fault or self.transport.closed else "通信", text)
        events = getattr(self.transport, "events", None)
        if events is not None:
            for category, detail in events():
                self.record(category, detail)
        if self.feedback is not None:
            for category, detail in self.feedback.events():
                self.record(category, detail)
        if self.now >= self.next_sample:
            fields = interface_fields(state)
            self.samples.append((self.now, None if fields is None else fields["vx"]))
            self.next_sample = self.now + 0.19
        for category, detail in self.runner.events:
            self.record(category, detail)
        self.runner.events.clear()
        self.updated.emit()

    def switch_mode(self, step):
        self.runner.switch(step, monotonic())
        self.tick()

    def start_case(self, case):
        self.runner.start(case, monotonic())
        self.tick()

    def stop(self):
        if self.udp.running:
            return self._end_udp()
        if isinstance(self.transport, DisconnectedTransport):
            self.emit_control("StopMove", host=self.control_host, port=self.control_port)
            return
        self.runner.cancel(monotonic())
        self.tick()

    def emergency_stop(self):
        if self.udp.running:
            self.runner.emergency_latched = True
            return self._end_udp(True)
        if isinstance(self.transport, DisconnectedTransport):
            self.emit_control("Damp", host=self.control_host, port=self.control_port)
            self.runner.emergency_latched = True
            self.tick()
            return
        self.runner.emergency_stop(monotonic())
        self.tick()

    def emit_control(self, signal, fields=(), host="", port=COMMAND_PORT):
        import socket

        self.control_seq += 1
        body = packet(signal, fields)
        host = str(host).strip()
        self.control_host = host
        self.control_port = int(port)
        sent = False
        detail = "未填写机器狗地址，UDP 报文已生成但未发送"
        if int(port) == 8080:
            detail = "8080 留给热管理接收，控制指令请使用其他 UDP 端口"
        elif host:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.sendto(body.encode("utf-8"), (host, int(port)))
                sent = True
                detail = f"UDP 已发往 {host}:{int(port)}"
            except (OSError, ValueError) as exc:
                detail = f"UDP 发送失败：{exc}"
        self.control_open = sent and signal not in ("StopMove", "Damp")
        self.last_signal = {
            "signal": signal, "packet": body, "interface": interface_text(host, int(port)),
            "detail": detail, "sent": sent,
        }
        self.record("指令", f"{signal} · {body} · {detail}")
        self.tick()
        return self.last_signal

    def reset_emergency(self):
        self.runner.reset_emergency(monotonic())
        self.tick()

    def select_sdk(self, argv, control):
        self._check_switch(argv if control else None)
        self.select_transport(SDKTransport(argv, control))

    def _switch_token(self, transport):
        if isinstance(transport, SDKTransport) and transport.control:
            return transport.argv
        if isinstance(transport, SeresUdpTransport):
            return transport.endpoint
        return None

    def _check_switch(self, token=None):
        runner = self.runner
        if self.udp.running or runner.active or runner.manual_motion:
            raise ValueError("请先停止当前运行。")
        if runner.stop_unconfirmed:
            if token != self._switch_token(self.transport):
                raise ValueError("停止状态未确认。请使用相同的控制连接重连后重试停止。")
        elif self.state and not self.state.stopped and getattr(self.transport, "enabled", True):
            raise ValueError("请先停止当前设备。")

    def select_transport(self, transport):
        try:
            self._check_switch(self._switch_token(transport))
        except ValueError:
            if isinstance(transport, (SDKTransport, SeresUdpTransport)):
                transport.close()
            raise
        if isinstance(self.transport, (SDKTransport, SeresUdpTransport)):
            self.transport.shutdown()
        if not isinstance(transport, DisconnectedTransport):
            self.close_feedback()
        self.transport = transport
        if self.runner.stop_unconfirmed:
            self.runner.transport = transport
            self.runner.state = None
        else:
            latched = self.runner.emergency_latched
            self.runner = Runner(transport)
            self.runner.emergency_latched = latched
        self.samples.clear()
        self._link_status = None
        self.record("通信", f"切换数据源 · {transport.label}")
        self.tick()

    def toggle_simulator(self):
        self.transport.connected = not self.transport.connected
        self.record("通信", "模拟设备已连接" if self.transport.connected else "模拟设备已断开")
        self.tick()

    def record(self, category, detail, source=None):
        stamp = datetime.now(timezone.utc).astimezone()
        if self.journal is not None and not self.journal_error:
            try:
                self.journal.append(stamp.isoformat(timespec="milliseconds"), source or self.transport.label, category, detail)
            except sqlite3.Error as exc:
                self.journal_error = f"日志写入失败：{exc}"
                self.event_added.emit(stamp.strftime("%H:%M:%S"), "异常", self.journal_error)
        self.event_added.emit(stamp.strftime("%H:%M:%S"), category, detail)


class Inspector(W.QWidget):
    def __init__(self):
        super().__init__()
        self._ui_scale = 1
        self.setMinimumWidth(282)
        self.setMaximumWidth(650)
        root = W.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(11)

        status, layout = card()
        status.setObjectName("deviceFeedback")
        self.badge = text("等待反馈", "bad")
        layout.addLayout(controls(text("设备反馈", "section"), None, self.badge))
        self.speed = text("—", "readout")
        layout.addWidget(text("纵向速度  m/s", "small"))
        layout.addWidget(self.speed)
        layout.addWidget(line())
        grid = W.QGridLayout()
        grid.setHorizontalSpacing(11)
        grid.setVerticalSpacing(6)
        self.signals = {}
        for i, (key, name) in enumerate((("action", "动作"), ("phase", "阶段"),
                                         ("velocity", "速度 vx / vy / vyaw"), ("attitude", "姿态 R/P/Y · °"),
                                         ("fault", "故障"))):
            grid.addWidget(text(name, "muted"), i, 0)
            readout = text("—")
            readout.setAlignment(C.Qt.AlignRight | C.Qt.AlignVCenter)
            self.signals[key] = readout
            grid.addWidget(readout, i, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        root.addWidget(status)

        execution, layout = card()
        layout.addWidget(text("运行状态", "section"))
        self.phase = text("就绪", "accent")
        self.stage = text("尚未运行用例", "small")
        layout.addLayout(controls(self.phase, None, self.stage))
        self.progress = W.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        self.progress.setAccessibleName("用例执行进度")
        layout.addWidget(self.progress)
        self.message = text("等待指令", "muted")
        self.message.setWordWrap(True)
        self.message.setMinimumHeight(32)
        self.message.setMaximumHeight(49)
        layout.addWidget(self.message)
        root.addWidget(execution)

        log, layout = card()
        self.log = W.QListWidget()
        self.empty_log = text("暂无执行记录", "muted")
        self.empty_log.setAlignment(C.Qt.AlignCenter)
        self.log.setMinimumHeight(110)
        self.log.setWordWrap(True)
        self.log.setAccessibleName("操作与设备反馈记录")
        layout.addLayout(controls(text("执行记录", "section")))
        self.log.hide()
        layout.addWidget(self.empty_log, 1)
        layout.addWidget(self.log, 1)
        root.addWidget(log, 1)

    def record(self, stamp, category, detail):
        if category == "系统":
            return
        if not self.log.count():
            self.empty_log.hide()
            self.log.show()
        if self.log.count() >= 250:
            self.log.takeItem(0)
        item = W.QListWidgetItem()
        item.setData(C.Qt.AccessibleTextRole, f"{stamp} {category} {detail}")
        item.setToolTip(detail)
        entry, layout = card("record", spacing=2, margins=(8, 6, 8, 6))
        layout.addWidget(text(f"{stamp}   {category}", "small"))
        message = text(detail)
        message.setWordWrap(True)
        layout.addWidget(message)
        entry.setAttribute(C.Qt.WA_TransparentForMouseEvents)
        self.log.addItem(item)
        self.log.setItemWidget(item, entry)
        self._fit_record(item, entry)
        self.log.scrollToBottom()

    def _fit_record(self, item, entry):
        layout = entry.layout()
        factor = self._ui_scale
        layout.setContentsMargins(round(8 * factor), round(6 * factor), round(8 * factor), round(6 * factor))
        layout.setSpacing(round(2 * factor))
        height = layout.totalHeightForWidth(max(1, self.log.viewport().width() - round(8 * factor)))
        item.setSizeHint(C.QSize(0, max(round(48 * factor), height)))

    def _fit_records(self):
        for index in range(self.log.count()):
            item = self.log.item(index)
            self._fit_record(item, self.log.itemWidget(item))

    def set_ui_scale(self, factor):
        self._ui_scale = factor
        self._fit_records()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._fit_records()

    def update_device(self, state, runner, now):
        fields = interface_fields(state)
        ok = fields is not None and not fields["fault"]
        self.badge.setText("反馈正常" if ok else "设备故障" if fields else "等待周期帧")
        recolor(self.badge, "good" if ok else "bad")
        if fields is None:
            values = dict.fromkeys(self.signals, "—")
            self.speed.setText("—")
        else:
            velocity = (fields["vx"], fields["vy"], fields["vyaw"])
            values = {
                "action": fields["action"] or "—",
                "phase": fields["phase"] or "—",
                "velocity": " / ".join("—" if value is None else f"{value:.2f}" for value in velocity),
                "attitude": " / ".join("—" if value is None else f"{value:.1f}" for value in fields["attitude"]),
                "fault": fields["fault"] or "—",
            }
            self.speed.setText("—" if fields["vx"] is None else f"{fields['vx']:.2f}")
        for key, field in self.signals.items():
            field.setText(values[key])
        self.phase.setText(phase_label(runner))
        self.stage.setText(f"{runner.completed} / {runner.total} 步" if runner.total else "尚未运行")
        self.progress.setRange(0, 100)
        self.progress.setValue(runner.progress(now))
        message = "等待指令" if runner.phase == "ready" else runner.message
        self.message.setText(message)
        self.message.setToolTip(message)


class MainWindow(W.QMainWindow):
    DESIGN_WIDTH = 1430
    DESIGN_HEIGHT = 880

    def __init__(self, store_path, transport=None, legacy=None):
        super().__init__()
        self.setWindowTitle(f"赛力斯 · {ROBOT_MODEL} 能量管理平台  {DISPLAY_VERSION}")
        self.resize(self.DESIGN_WIDTH, self.DESIGN_HEIGHT)
        self.setMinimumSize(1080, 700)
        self._leave = False
        self._close_dialog_open = False
        self._theme_name = "dark"
        self._ui_language = "zh"
        self._active_page = None
        self._ui_scale = 1
        self.data_directory = store_path.parent
        self.thermal_monitor = None
        journal = None
        journal_error = ""
        try:
            journal = Journal(store_path.parent / "events.sqlite3")
            journal.clear()
        except sqlite3.Error as exc:
            journal = None
            journal_error = f"本地日志不可用：{exc}"
        self.session = ControlSession(
            transport if transport is not None else DisconnectedTransport(), self, journal)
        store = ScenarioStore(store_path)
        store_error = ""
        try:
            source = ScenarioStore(legacy) if legacy and legacy.is_file() and not store_path.exists() else store
            source.load()
            store.items = dict(source.items)
        except (ValueError, OSError) as exc:
            store_error = str(exc)
        self.overview = Overview(self.go_to)
        self.manual = ManualPage(self.session)
        self.tests = TestsPage(self.session, store, store_error)
        self.inspector = Inspector()
        self.telemetry = TelemetryPage()
        self.logs = LogPage(journal, journal_error)
        self.thermal_page = W.QWidget(self)
        self.thermal_layout = W.QVBoxLayout(self.thermal_page)
        self.thermal_layout.setContentsMargins(0, 0, 0, 0)
        self.thermal_hint = text("正在加载热管理监控…", "muted")
        self.thermal_hint.setWordWrap(True)
        self.thermal_layout.addWidget(self.thermal_hint)
        self.thermal_retry = action("重新加载", self._load_thermal)
        self.thermal_layout.addWidget(self.thermal_retry, 0, C.Qt.AlignLeft)
        self.thermal_retry.hide()
        self._log_dirty = True
        self.pages = {"overview": self.overview, "telemetry": self.telemetry, "robot": self.manual,
                      "tests": self.tests, "logs": self.logs, "thermal": self.thermal_page}
        self.stack = W.QStackedWidget()
        self.stack.setMinimumWidth(482)
        for page in self.pages.values():
            self.stack.addWidget(self._scroll_page(page))
        self._build_layout()
        self._layout_scale = LayoutScale(self.centralWidget())
        self._resize_workspace()
        self._set_theme("dark")
        self._load_thermal()
        self.go_to("overview")
        self.session.event_added.connect(self.inspector.record)
        self.session.event_added.connect(self._mark_logs_dirty)
        self.session.updated.connect(self._refresh)
        if isinstance(self.session.transport, DisconnectedTransport):
            self.session.record("系统", "控制台已启动，机器狗未连接")
            try:
                self.session.listen_feedback()
            except OSError as exc:
                self.session.record("异常", f"SD1 姿态反馈监听失败：{exc}")
        else:
            self.session.record("系统", f"{self.session.transport.label}已就绪")
        self.session.tick()
        self.session.timer.start()

    def _scroll_page(self, page):
        body = W.QWidget()
        body.setObjectName("scrollBody")
        body.setMinimumWidth(457)
        layout = W.QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.addWidget(page)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        scroll.viewport().setObjectName("pageViewport")
        scroll.viewport().setAutoFillBackground(False)
        return scroll

    def _thermal_readings(self):
        if self.thermal_monitor is None:
            return {}
        try:
            from saidog.BLL_datahub_v import BLL_GetDevicesSnapshot
            snapshot = BLL_GetDevicesSnapshot()
        except (ImportError, RuntimeError):
            return {}
        readings = []
        for device in snapshot["devices"]:
            for signal in device["signals"]:
                if signal.get("enabled") is False:
                    continue
                row = dict(signal)
                row["device"] = device["name"]
                readings.append(row)
        return readings

    def _load_thermal(self):
        if self.thermal_monitor is not None:
            return
        try:
            if API_NAME != "PySide6":
                raise RuntimeError("热管理监控需要 PySide6，请使用项目的 PySide6 环境启动。")
            from matplotlib import style as mpl_style
            from saidog.UI_main import ThermalMonitor

            mpl_style.use("dark_background")
            monitor = ThermalMonitor.from_config(self.data_directory, lambda _kind: False)
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            self.thermal_hint.setText(f"热管理监控加载失败\n{exc}")
            self.thermal_retry.show()
            self.session.record("热管理", "模块加载失败", str(exc))
            return
        monitor.apply_colors(PALETTES[self._theme_name])
        self.thermal_monitor = monitor
        for button in (monitor.udp_button, monitor.ut3200_button, monitor.IRCam_button):
            button.hide()
        self.thermal_hint.hide()
        self.thermal_retry.hide()
        self.thermal_layout.addWidget(monitor)
        self._refresh_capture_buttons()
        monitor.status_message.connect(lambda message: self.session.record("热管理", message))
        monitor.shutdown_finished.connect(self.close, C.Qt.QueuedConnection)

    def _build_layout(self):
        shell = W.QWidget()
        shell.setObjectName("content")
        top = W.QVBoxLayout(shell)
        top.setContentsMargins(12, 10, 12, 6)
        top.setSpacing(10)
        self.toolbar = self._toolbar()
        top.addWidget(self.toolbar)
        workspace = W.QHBoxLayout()
        workspace.setSpacing(12)
        self.sidebar = self._navigation()
        workspace.addWidget(self.sidebar)
        center = W.QHBoxLayout()
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(0)
        self.work_area = PanelSplit(
            C.Qt.Horizontal, self._workspace_split,
            "调整右侧反馈区宽度",
        )
        self.work_area.addWidget(self.stack)
        self.work_area.addWidget(self.inspector)
        center.addWidget(self.work_area, 1)
        workspace.addLayout(center, 1)
        top.addLayout(workspace, 1)
        self.footer = self._footer()
        top.addWidget(self.footer)
        self.setCentralWidget(shell)

    def _workspace_split(self, width):
        return width - max(round(282 * self._ui_scale), min(round(510 * self._ui_scale), round(width * 0.25)))

    def _resize_workspace(self):
        fit = min(self.width() / self.DESIGN_WIDTH, self.height() / self.DESIGN_HEIGHT)
        factor = max(1, round(fit * 20) / 20)
        if factor != self._ui_scale:
            self._ui_scale = factor
            self._layout_scale.apply(factor)
            self.work_area.set_ui_scale(factor)
            self.overview.set_ui_scale(factor)
            self.tests.set_ui_scale(factor)
            self.manual.set_ui_scale(factor)
            self._set_theme(self._theme_name)
            self.inspector.set_ui_scale(factor)
        self.path.setVisible(self.width() >= 1250 * factor)
        self.sidebar.setFixedWidth(max(170, min(round(184 * factor), round(self.width() * 0.145))))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_layout_scale"):
            self._resize_workspace()

    def _toolbar(self):
        bar = W.QFrame()
        bar.setObjectName("top")
        layout = W.QHBoxLayout(bar)
        layout.setContentsMargins(14, 7, 13, 7)
        layout.setSpacing(8)
        bar.setFixedHeight(64)
        self.brand_mark = text()
        self.brand_mark.setObjectName("seresLogo")
        self.brand_mark.setAlignment(C.Qt.AlignCenter)
        self.brand_mark.setFixedSize(58, 44)
        self.brand = G.QIcon(str(Path(__file__).resolve().parent / "assets" / "seres-logo.png"))
        self.setWindowIcon(self.brand)
        layout.addWidget(self.brand_mark)
        title = W.QVBoxLayout()
        title.setSpacing(0)
        title.addWidget(text("四足机器狗测试控制台", "brand"))
        version = text(DISPLAY_VERSION, "small")
        version.setObjectName("versionChip")
        title.addWidget(version, 0, C.Qt.AlignLeft)
        layout.addLayout(title)
        layout.addSpacing(8)
        self.path = text("设备总览", "muted")
        self.path.setObjectName("linkChip")
        self.path.setMinimumWidth(0)
        self.path.setSizePolicy(W.QSizePolicy.Preferred, W.QSizePolicy.Preferred)
        layout.addWidget(self.path)
        layout.addStretch(1)
        self.dog_capture_btn = action("机器狗开始采集", lambda: self._toggle_capture("udp_button"))
        self.ut3200_capture_btn = action("UT3200开始采集", lambda: self._toggle_capture("ut3200_button"))
        self.ircam_capture_btn = action("IRCam开始采集", lambda: self._toggle_capture("IRCam_button"))
        capture_strip = W.QFrame()
        capture_strip.setObjectName("captureStrip")
        capture_layout = W.QHBoxLayout(capture_strip)
        capture_layout.setContentsMargins(4, 4, 4, 4)
        capture_layout.setSpacing(4)
        for button in (self.dog_capture_btn, self.ut3200_capture_btn, self.ircam_capture_btn):
            button.setProperty("role", "capture")
            capture_layout.addWidget(button)
        layout.addWidget(capture_strip)
        self.language_btn = action("English", self._toggle_language)
        layout.addWidget(self.language_btn)
        self.theme_button = action("切换浅色", self._toggle_theme)
        layout.addWidget(self.theme_button)
        self.stop_btn = action("停止运行", self.session.stop, "stop")
        layout.addWidget(self.stop_btn)
        self.emergency_btn = action("软件急停", self.session.emergency_stop, "emergency")
        self.emergency_btn.setToolTip("锁定上位机运动操作，并通过当前控制链路请求停止。")
        layout.addWidget(self.emergency_btn)
        self.reset_stop_btn = action("解除急停", self._reset_emergency)
        layout.addWidget(self.reset_stop_btn)
        return bar

    def _reset_emergency(self):
        if not self.session.runner.can_reset_emergency(monotonic()):
            warn(self, "解除急停", "当前还不能解除急停。请先确认运动已经停止。")
            return
        if ask(self, display("解除软件急停", self._ui_language),
               display("确认设备已停稳、现场条件允许后解除急停。是否解除？", self._ui_language)):
            self.session.reset_emergency()

    def _toggle_capture(self, button_name):
        self._load_thermal()
        monitor = self.thermal_monitor
        if monitor is None:
            warn(self, "采集", "热管理程序尚未加载。")
            return
        getattr(monitor, button_name).click()
        self._refresh_capture_buttons()

    def _refresh_capture_buttons(self):
        monitor = self.thermal_monitor
        if monitor is None:
            return
        for button in (monitor.udp_button, monitor.ut3200_button, monitor.IRCam_button):
            button.hide()
        for target, source in ((self.dog_capture_btn, monitor.udp_button),
                               (self.ut3200_capture_btn, monitor.ut3200_button),
                               (self.ircam_capture_btn, monitor.IRCam_button),
                               (self.overview.csv_btn, monitor.csv_button)):
            target.setText(source.text())
            target.setEnabled(source.isEnabled())
            if target.property("engaged") != source.isChecked():
                target.setProperty("engaged", source.isChecked())
                target.style().unpolish(target)
                target.style().polish(target)

    def _navigation(self):
        side = W.QFrame()
        side.setObjectName("side")
        layout = W.QVBoxLayout(side)
        layout.setContentsMargins(10, 16, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(text("工作区", "small"))
        self.navigator = {}
        self.navigation_group = W.QButtonGroup(self)
        self.robot_menu = W.QWidget()
        children = W.QVBoxLayout(self.robot_menu)
        children.setContentsMargins(14, 0, 0, 0)
        children.setSpacing(4)
        for key, title in PAGES.items():
            if key == "robot":
                self.robot_section = action(title, self._toggle_robot_menu, "nav")
                self.robot_section.setCheckable(True)
                self.robot_section.setMinimumHeight(36)
                self.robot_section.setAccessibleName(title)
                layout.addWidget(self.robot_section)
                layout.addWidget(self.robot_menu)
                self.robot_menu.hide()
            if key in ROBOT_PAGES:
                destination, title = children, ROBOT_PAGES[key]
            else:
                destination = layout
            item = action(title, lambda _, page=key: self.go_to(page), "nav")
            item.setCheckable(True)
            item.setMinimumHeight(36)
            destination.addWidget(item)
            self.navigation_group.addButton(item)
            self.navigator[key] = item
        layout.addStretch(1)
        return side

    def _toggle_robot_menu(self, expanded):
        self.robot_menu.setVisible(expanded)
        self._update_nav_icons()
        if expanded and self._active_page not in ROBOT_PAGES:
            self.go_to("robot")

    def _footer(self):
        bar = W.QFrame()
        bar.setObjectName("foot")
        bar.setFixedHeight(30)
        layout = W.QHBoxLayout(bar)
        layout.setContentsMargins(14, 0, 14, 0)
        self.footer_phase = text("就绪", "small")
        layout.addStretch(1)
        layout.addWidget(self.footer_phase)
        return bar

    def _set_theme(self, name):
        self._theme_name = name
        colors = PALETTES[name]
        self.setStyleSheet(theme(colors, self._ui_scale))
        self.manual.set_ui_scale(self._ui_scale)
        self.overview.apply_colors(colors)
        if self.thermal_monitor is not None:
            self.thermal_monitor.apply_colors(colors)
        self.manual.robot.set_colors(colors)
        self.work_area.set_handle_colors(colors)
        self.brand_mark.setPixmap(self.brand.pixmap(round(50 * self._ui_scale), round(38 * self._ui_scale)))
        self._update_nav_icons()
        self.theme_button.setText("切换浅色" if name == "dark" else "切换深色")
        theme_size = round(17 * self._ui_scale)
        self.theme_button.setIconSize(C.QSize(theme_size, theme_size))
        self.theme_button.setIcon(icon("sun" if name == "dark" else "moon", colors["muted"], theme_size))

    def _update_nav_icons(self):
        colors = PALETTES[self._theme_name]
        size = round(19 * self._ui_scale)
        for key, item in self.navigator.items():
            item.setIconSize(C.QSize(size, size))
            item.setIcon(icon(key,
                              colors["bright"] if key == self._active_page else colors["muted"], size))
        arrow = "collapse" if self.robot_section.isChecked() else "expand"
        self.robot_section.setIcon(icon(arrow, colors["muted"], size))
        self.robot_section.setIconSize(C.QSize(size, size))
    def _connection_action(self):
        transport = self.session.transport
        if isinstance(transport, (DisconnectedTransport, SimulatedTransport)):
            self.go_to("overview")
        elif isinstance(transport, SDKTransport):
            try:
                if transport.closed:
                    self.session.select_sdk(transport.argv, transport.control)
                else:
                    self.session._check_switch()
                    transport.shutdown()
                    self.session.record("通信", "已断开连接")
                    self.session.tick()
            except ValueError as exc:
                warn(self, "设备连接", str(exc))
        elif isinstance(transport, SeresUdpTransport):
            try:
                if transport.closed:
                    self.session.select_transport(SeresUdpTransport(*transport.endpoint))
                else:
                    self.session._check_switch()
                    transport.shutdown()
                    self.session.record("通信", "已断开连接")
                    self.session.tick()
            except ValueError as exc:
                warn(self, "设备连接", str(exc))

    def _toggle_language(self):
        self._ui_language = "en" if self._ui_language == "zh" else "zh"
        self.language_btn.setText("中文" if self._ui_language == "en" else "English")
        translate_widgets(self, self._ui_language)
        self._update_page_path()
        self._refresh()

    def _mark_logs_dirty(self, *_):
        self._log_dirty = True

    def _toggle_theme(self):
        self._set_theme("light" if self._theme_name == "dark" else "dark")
        translate_widgets(self, self._ui_language)

    def go_to(self, key):
        if key in ("csv", "camera"):
            self._load_thermal()
            monitor = self.thermal_monitor
            if monitor is None:
                warn(self, "采集", "热管理程序尚未加载。")
                return
            if key == "csv":
                monitor.csv_button.click()
                self._refresh_capture_buttons()
            else:
                monitor.configure_camera()
            return
        self._active_page = key
        if key in ROBOT_PAGES:
            self.robot_section.setChecked(True)
            self.robot_menu.show()
        self.navigator[key].setChecked(True)
        self._update_page_path()
        if key == "logs":
            self._log_dirty = True
        if key == "thermal":
            self._load_thermal()
        self.stack.setCurrentIndex(tuple(self.pages).index(key))
        self.inspector.setVisible(key in ("overview", "robot", "tests"))
        self._update_nav_icons()
        self._refresh()

    def _update_page_path(self):
        key = self._active_page
        if key in ROBOT_PAGES:
            titles = ("机器狗控制", ROBOT_PAGES[key])
        else:
            titles = (PAGES[key],)
        self.path.setText(" / ".join(display(title, self._ui_language) for title in titles))

    def _refresh(self):
        state = self.session.state
        runner = self.session.runner
        preview_motors = state.motors if state is not None else (
            self.session.feedback.motor_snapshot() if self.session.feedback is not None else ())
        self.overview.robot.set_state(state, preview_motors, self.session.now)
        self.manual.robot.set_state(state, preview_motors, self.session.now)
        thermal = self._thermal_readings()
        thermal_values = {}
        for row in thermal:
            try:
                value = float(row.get("value"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(value):
                thermal_values[row["id"]] = value
        self.overview.robot.set_thermal_values(thermal_values)
        self.manual.robot.set_thermal_values(thermal_values)
        self.overview.update_device(state, tuple(self.session.samples), self.session.now, self.session.transport,
                                    thermal)
        self._refresh_capture_buttons()
        if self._active_page == "telemetry":
            feedback = self.session.feedback
            shown = feedback if feedback is not None and interface_fields(state) else self.session.transport
            self.telemetry.update_data(state, shown, self.session.now)
        if self._active_page == "logs" and self._log_dirty:
            self.logs.refresh()
            self._log_dirty = False
        if self.session.journal_error:
            self.logs.status.setText(self.session.journal_error)
        self.inspector.update_device(state, runner, self.session.now)
        self.manual.refresh()
        self.tests.refresh()
        docking = isinstance(self.session.transport, DisconnectedTransport)
        self.stop_btn.setEnabled(self.session.control_open if docking else runner.can_stop(self.session.now))
        retry_stop = runner.phase == "failed" and runner.stop_unconfirmed
        self.stop_btn.setText("重试停止" if retry_stop else "停止运行")
        self.emergency_btn.setText("急停已锁定" if runner.emergency_latched else "软件急停")
        self.reset_stop_btn.setVisible(runner.emergency_latched)
        self.reset_stop_btn.setEnabled(runner.can_reset_emergency(self.session.now))
        phase = self.session.udp.message if self.session.udp.running else phase_label(runner)
        self.footer_phase.setText(f"急停锁定 · {phase}" if runner.emergency_latched else phase)
        if self._ui_language == "en":
            translate_widgets(self, "en", active_page=self.pages[self._active_page])
        if self._leave and not runner.active:
            if not runner.stop_unconfirmed and state is not None and state.stopped:
                C.QTimer.singleShot(0, self.close)
            else:
                self._leave = False

    def closeEvent(self, event):
        if self.session.udp.running:
            self.session.stop()
        if self.thermal_monitor is not None and self.thermal_monitor.closing:
            if not self.thermal_monitor.shutdown_complete:
                event.ignore()
                return
            self._finish_close(event)
            return
        if self._close_dialog_open:
            event.ignore()
            return
        runner = self.session.runner
        if not self._leave:
            self._close_dialog_open = True
            try:
                if not self.tests.can_discard():
                    event.ignore()
                    return
                if runner.stop_unconfirmed and not runner.active and not ask(
                    self, "停止状态未确认", "请在设备端确认已停止。是否仍要退出上位机？",
                ):
                    event.ignore()
                    return
            finally:
                self._close_dialog_open = False
        if runner.active or (not runner.stop_unconfirmed and runner.can_stop(self.session.now)):
            self._leave = True
            self.session.stop()
            event.ignore()
            return
        self.session.timer.stop()
        self.session.close_feedback()
        self.session.record("系统", "关闭控制台")
        self.inspector.log.clear()
        if self.thermal_monitor is not None and not self.thermal_monitor.stop_on_quit():
            # 运动停止确认已完成，禁止清理期间下发新任务。
            self.centralWidget().setEnabled(False)
            self.footer_phase.setText("正在停止热管理采集…")
            event.ignore()
            return
        self._finish_close(event)

    def _finish_close(self, event):
        transport = self.session.transport
        if isinstance(transport, SDKTransport):
            self.footer_phase.setText("正在确认桥接停止…")
            transport.shutdown()
        elif isinstance(transport, SeresUdpTransport):
            self.footer_phase.setText("正在确认机器狗停止…")
            transport.shutdown()
        journal = self.session.journal
        if journal is not None:
            try:
                journal.clear()
            except sqlite3.Error:
                pass
        super().closeEvent(event)


def main():
    app = W.QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setOrganizationName("SERES-Go2")
    app.setApplicationName("ControlDesk-ui0.6")
    data = Path(C.QStandardPaths.writableLocation(C.QStandardPaths.AppLocalDataLocation))
    try:
        data.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        warn(None, "无法打开应用数据目录", str(exc))
        return 1
    lock = C.QLockFile(str(data / "ControlDesk.lock"))
    # A live process keeps the lock. After a crash, allow a new window once the lock is 30 seconds old.
    lock.setStaleLockTime(30_000)
    if not lock.tryLock(0):
        message = ("控制台已启动，请切回现有窗口。" if lock.error() == C.QLockFile.LockFailedError
                   else f"无法锁定应用数据目录：{data}")
        warn(None, "无法启动控制台", message)
        return 1
    try:
        window = MainWindow(data / "motion_scenarios.json",
                            legacy=data.parent / "MotionControl" / "motion_scenarios.json")
        window.show()
        return app.exec_()
    finally:
        lock.unlock()


if __name__ == "__main__":
    raise SystemExit(main())
