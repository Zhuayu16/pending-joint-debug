"""Overview, manual control and automated test editor."""

from dataclasses import replace

from qtpy import QtCore as C
from qtpy import QtWidgets as W

from appearance import PanelSplit, action, card, controls, text
from graphics import BarChart, LineChart, RobotView
from localization import display
from control_signals import COMMAND_PORT, SIGNAL_NAMES, THERMAL_PORT, WALK_LABELS, interface_text, packet, signal_for_step
from motion_control import (
    GAIT_PRESETS, GAITS, GO2_ACTIONS, GO2_BOOLEAN_ACTIONS, GO2_SETTING_ACTIONS, MAX_DEMO_SPEED, MODES,
    PENDING_MODES, POSTURE_PRESETS, PRESETS, TURN_IN_PLACE, DisconnectedTransport, Scenario, Step,
    validate_runnable_step,
)
from sdk_transport import ACROBATIC_MODES, MAX_GO2_SPEED, SDKTransport
from seres_udp import (
    INTERFACE_GAITS, INTERFACE_MODES, SeresUdpTransport, interface_fields, interface_step_error,
)


ENDPOINT_HINT = (
    "地址可留空，本机仍在反馈端口收 SD1。"
    "发送和接收不是同一个端口：指令发往对方地址的指令端口（默认 8091），姿态从本机反馈端口收（默认 8090）。"
    "8080 留给热管理。"
)


class EndpointBar(W.QWidget):
    """Shared UDP endpoint: peer IP + command port for send, local feedback port for SD1 receive."""

    def __init__(self, session, parent=None, packets=False):
        super().__init__(parent)
        self.session = session
        self.packets = packets
        self._loading = False
        root = W.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        box, layout = card(spacing=6, margins=(12, 9, 12, 9))
        layout.addWidget(text("UDP 控制信号", "section"))
        self.control_host = W.QLineEdit(session.control_host)
        self.control_host.setPlaceholderText("机器狗地址，例如 192.168.1.50，可留空")
        self.control_port = W.QLineEdit(str(session.control_port or COMMAND_PORT))
        self.control_port.setMaximumWidth(80)
        self.feedback_port = W.QLineEdit(str(session.feedback_port or 8090))
        self.feedback_port.setMaximumWidth(80)
        self.control_host.editingFinished.connect(self.store)
        self.control_port.editingFinished.connect(self.store)
        self.feedback_port.editingFinished.connect(self.store)
        self.control_host.textChanged.connect(self.refresh_targets)
        self.control_port.textChanged.connect(self.refresh_targets)
        self.feedback_port.textChanged.connect(self.refresh_targets)
        layout.addLayout(controls(
            text("对方地址"), self.control_host,
            text("指令端口"), self.control_port,
            text("反馈端口"), self.feedback_port,
            None,
        ))
        self.destination = text("发送目标  —", "value")
        self.feedback_listen = text("本机反馈  —", "value")
        self.signal_name = text("待发信号  —", "accent")
        self.signal_interface = text("接口  —", "muted")
        self.signal_packet = text("待发报文  —", "value")
        self.signal_status = text(ENDPOINT_HINT, "muted")
        labels = [self.destination, self.feedback_listen]
        if packets:
            labels.extend((self.signal_name, self.signal_interface, self.signal_packet))
        labels.append(self.signal_status)
        if not packets:
            self.signal_name.hide()
            self.signal_interface.hide()
            self.signal_packet.hide()
        for label in labels:
            label.setWordWrap(True)
            layout.addWidget(label)
        root.addWidget(box)
        self.refresh()

    def _editing(self):
        return any(widget.hasFocus() for widget in (self.control_host, self.control_port, self.feedback_port))

    def load(self):
        if self._editing():
            self.refresh_targets()
            return
        self._loading = True
        host = self.session.control_host
        command_port = str(self.session.control_port or COMMAND_PORT)
        feedback_port = str(self.session.feedback_port or 8090)
        if self.control_host.text() != host:
            self.control_host.setText(host)
        if self.control_port.text() != command_port:
            self.control_port.setText(command_port)
        if self.feedback_port.text() != feedback_port:
            self.feedback_port.setText(feedback_port)
        self._loading = False
        self.refresh_targets()

    def store(self):
        if self._loading:
            return
        self.session.control_host = self.control_host.text().strip()
        try:
            command_port = int(self.control_port.text().strip() or COMMAND_PORT)
        except ValueError:
            command_port = COMMAND_PORT
        if command_port == THERMAL_PORT:
            command_port = COMMAND_PORT
            self.control_port.setText(str(command_port))
        self.session.control_port = command_port
        try:
            self.session.listen_feedback(self.feedback_port.text().strip() or 8090)
        except (ValueError, OSError) as exc:
            self.feedback_port.setText(str(self.session.feedback_port or 8090))
            warn(self, "反馈端口", str(exc))
        self.refresh_targets()

    def refresh_targets(self):
        host = self.control_host.text().strip()
        try:
            port = int(self.control_port.text().strip() or COMMAND_PORT)
        except ValueError:
            port = COMMAND_PORT
        target = f"{host}:{port}" if host else f"未填写地址:{port}（可先收反馈）"
        self.destination.setText(f"发送目标  {target}")
        feedback = self.session.feedback
        if feedback is not None and feedback.bound_port:
            listen = f"{feedback.listen_host}:{feedback.bound_port}"
        else:
            listen = f"未监听 · {self.session.feedback_port}"
        self.feedback_listen.setText(f"本机反馈  {listen}")
        self.signal_interface.setText(f"接口  {interface_text(host, port)}")
        result = self.session.last_signal
        if result:
            sent = "已发送" if result.get("sent") else "未发送"
            self.signal_status.setText(f"最近一次{sent}  {result['packet']}  ·  {result['detail']}")
        else:
            self.signal_status.setText(ENDPOINT_HINT)

    def refresh(self, mapped=None):
        self.refresh_targets()
        if not self.packets:
            return
        if mapped is None:
            self.signal_name.setText("待发信号  —")
            self.signal_packet.setText("待发报文  —")
            return
        signal, fields = mapped
        title = SIGNAL_NAMES.get(signal, signal)
        self.signal_name.setText(f"待发信号  {signal}  ·  {title}")
        self.signal_packet.setText(f"待发报文  {packet(signal, fields)}")


def heading(title, subtitle):
    layout = W.QVBoxLayout()
    layout.setSpacing(4)
    layout.addWidget(text(title, "title"))
    layout.addWidget(text(subtitle, "muted"))
    return layout


def combo(options):
    result = W.QComboBox()
    for key, title in options.items():
        result.addItem(title, key)
    return result


def integer(low, high, value, suffix=""):
    result = W.QSpinBox()
    result.setRange(low, high)
    result.setValue(value)
    result.setSuffix(suffix)
    return result


def speed_box(value):
    result = W.QDoubleSpinBox()
    result.setRange(0.01, MAX_DEMO_SPEED)
    result.setDecimals(2)
    result.setSingleStep(0.05)
    result.setValue(value)
    return result


def ask(parent, title, message):
    language = getattr(parent.window(), "_ui_language", "zh") if parent else "zh"
    return W.QMessageBox.question(
        parent, display(title, language), display(message, language),
        W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No,
    ) == W.QMessageBox.Yes


def warn(parent, title, message):
    language = getattr(parent.window(), "_ui_language", "zh") if parent else "zh"
    dialog = W.QMessageBox(W.QMessageBox.Warning, display(title, language), display(message, language), parent=parent)
    dialog.setTextFormat(C.Qt.PlainText)
    dialog.exec_()


KEY_SIGNALS = (
    ("fl_hip_winding_temp", "左前腿髋关节绕组温度", "°C", "{:.1f}"),
    ("fl_hip_casing_temp", "左前腿髋关节壳体温度", "°C", "{:.1f}"),
    ("fl_hip_current", "左前腿髋关节电流", "A", "{:.2f}"),
    ("ut3200_ch1", "UT3200+ 通道1 温度", "°C", "{:.1f}"),
)


def format_signal(value, unit, fmt):
    if value in (None, ""):
        return "—"
    try:
        text_value = fmt.format(float(value)) if fmt else str(value)
    except (TypeError, ValueError, IndexError, KeyError):
        text_value = str(value)
    return f"{text_value} {unit}".strip()


class Overview(W.QWidget):
    def __init__(self, go_to):
        super().__init__()
        root = W.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        self.panel_btn = action("温度总表", self._toggle_panel)
        self.csv_btn = action("CSV开始存储", lambda: go_to("csv"))
        self.camera_btn = action("IRCam 设置", lambda: go_to("camera"))
        root.addLayout(controls(text("设备总览", "title"), None, self.panel_btn, self.csv_btn, self.camera_btn))
        summary = W.QHBoxLayout()
        self.metrics = []
        self.metric_units = []
        short_titles = ("最高绕组温度", "最高壳体温度", "最大电流", "UT3200 · CH1")
        for short, (_signal_id, title, unit, _fmt) in zip(short_titles, KEY_SIGNALS):
            panel, body = card(spacing=4, margins=(14, 10, 14, 10))
            panel.setToolTip(title)
            body.addWidget(text(short, "muted"))
            value = text("—", "metric")
            unit_label = text(unit, "muted")
            body.addLayout(controls(value, None, unit_label))
            summary.addWidget(panel, 1)
            self.metrics.append(value)
            self.metric_units.append(unit_label)
        root.addLayout(summary)

        self.stack = W.QStackedWidget()
        dashboard = W.QWidget()
        dash = W.QVBoxLayout(dashboard)
        dash.setContentsMargins(0, 0, 0, 0)
        dash.setSpacing(10)
        charts = W.QHBoxLayout()
        self.temp_plot = LineChart("温度趋势", "°C", (
            ("motor_winding_peak", "最高绕组", "#5c94fa"),
            ("motor_casing_peak", "最高壳体", "#4cdb90"),
            ("ut3200_ch1", "UT3200-1", "#fabe52"),
        ))
        self.current_plot = LineChart("电流趋势", "A", (
            ("motor_current_peak", "最大电流", "#ff7a75"),
        ))
        charts.addWidget(self.temp_plot, 3)
        charts.addWidget(self.current_plot, 2)
        dash.addLayout(charts, 1)
        self.bar_plot = BarChart("UT3200 各通道温度", "°C")
        dash.addWidget(self.bar_plot)
        pose, pose_layout = card(spacing=7)
        self.robot = RobotView()
        self.robot.setMinimumHeight(212)
        self.view_status = text("等待设备反馈", "muted")
        pose_layout.addLayout(controls(text("机器狗姿态", "section"), None, self.view_status))
        pose_layout.addWidget(self.robot, 1)
        dash.addWidget(pose, 1)
        self.stack.addWidget(dashboard)

        table_page = W.QWidget()
        table_layout = W.QVBoxLayout(table_page)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(10)
        stats = W.QHBoxLayout()
        self.stat_labels = []
        for title in ("最高温度", "最低温度", "平均温度", "有效测点"):
            panel, body = card("inset", spacing=4, margins=(10, 7, 10, 7))
            body.addWidget(text(title, "small"))
            value = text("—", "value")
            body.addWidget(value)
            stats.addWidget(panel, 1)
            self.stat_labels.append(value)
        table_layout.addLayout(stats)
        self.table = W.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["设备", "信号", "读数", "单位", "下限", "上限"])
        self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(280)
        table_layout.addWidget(self.table, 1)
        self.stack.addWidget(table_page)
        root.addWidget(self.stack, 1)

        root.addLayout(controls(None, action("进入机器狗控制", lambda: go_to("robot")),
                                action("打开测试管理", lambda: go_to("tests"), "primary")))
        self.plot = self.temp_plot
        self.panels = self.stack

    def _toggle_panel(self):
        showing_table = self.stack.currentIndex() == 1
        self.stack.setCurrentIndex(0 if showing_table else 1)
        self.panel_btn.setText("返回总览" if not showing_table else "温度总表")

    def set_ui_scale(self, factor):
        self.temp_plot.set_ui_scale(factor)
        self.current_plot.set_ui_scale(factor)
        self.bar_plot.set_ui_scale(factor)

    def update_device(self, state, samples, now, transport=None, readings=None):
        rows = readings or []
        by_id = {row["id"]: row for row in rows}
        values = {}
        def peak(suffix):
            numbers = []
            for row in rows:
                if not str(row.get("id", "")).endswith(suffix):
                    continue
                try:
                    if row.get("value") not in (None, ""):
                        numbers.append(float(row["value"]))
                except (TypeError, ValueError):
                    continue
            return max(numbers) if numbers else None

        peaks = (peak("_winding_temp"), peak("_casing_temp"), peak("_current"))
        for index, (number, unit, fmt) in enumerate((
            (peaks[0], "°C", "{:.1f}"),
            (peaks[1], "°C", "{:.1f}"),
            (peaks[2], "A", "{:.2f}"),
        )):
            self.metrics[index].setText("—" if number is None else fmt.format(number))
            self.metric_units[index].setText(unit)
        ut_row = by_id.get("ut3200_ch1", {})
        self.metrics[3].setText(format_signal(ut_row.get("value"), "", ut_row.get("fmt") or "{:.1f}"))
        self.metric_units[3].setText(ut_row.get("unit") or "°C")
        for row in rows:
            values[row["id"]] = row.get("value")
        values["motor_winding_peak"] = peaks[0]
        values["motor_casing_peak"] = peaks[1]
        values["motor_current_peak"] = peaks[2]
        self.temp_plot.add_sample(now, values)
        self.current_plot.add_sample(now, values)
        bars = []
        temps = []
        for row in rows:
            if row.get("unit") != "°C":
                if not str(row["id"]).startswith("ut3200_ch"):
                    continue
            try:
                number = None if row.get("value") in (None, "") else float(row["value"])
            except (TypeError, ValueError):
                number = None
            if str(row["id"]).startswith("ut3200_ch"):
                bars.append((f"CH{row.get('ch') or row['id'][-1]}", number))
            if row.get("unit") == "°C" and number is not None:
                temps.append(number)
        self.bar_plot.set_bars(bars)
        if temps:
            self.stat_labels[0].setText(f"{max(temps):.1f} °C")
            self.stat_labels[1].setText(f"{min(temps):.1f} °C")
            self.stat_labels[2].setText(f"{sum(temps) / len(temps):.1f} °C")
            self.stat_labels[3].setText(str(len(temps)))
        else:
            for label in self.stat_labels:
                label.setText("—")
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            cells = (
                row.get("device", ""),
                row.get("name", ""),
                format_signal(row.get("value"), "", row.get("fmt")),
                row.get("unit") or "—",
                "—" if row.get("min") is None else str(row.get("min")),
                "—" if row.get("max") is None else str(row.get("max")),
            )
            for column, cell in enumerate(cells):
                item = self.table.item(index, column)
                if item is None:
                    self.table.setItem(index, column, W.QTableWidgetItem(cell))
                elif item.text() != cell:
                    item.setText(cell)
        fields = interface_fields(state)
        if fields and fields["action"]:
            self.view_status.setText(f"{fields['action']}   /   {fields['phase'] or '—'}")
        else:
            self.view_status.setText("等待设备反馈")

    def apply_colors(self, colors):
        self.robot.set_colors(colors)
        self.temp_plot.set_colors(colors)
        self.current_plot.set_colors(colors)
        self.bar_plot.set_colors(colors)


class ManualPage(W.QWidget):
    def __init__(self, session):
        super().__init__()
        self.session = session
        self.choices = W.QButtonGroup(self)
        self.choice_buttons = {}
        self._manual_ready = None
        self._timings = {}
        self._previous_selection = None
        root = W.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(9)
        self.send = action("发送指令", self._send, "primary")
        self.send.setMinimumWidth(110)
        title = W.QHBoxLayout()
        title.addLayout(heading("机器狗控制", "一个 UDP 接口：对方地址发指令，本机在反馈端口收 SD1 姿态。地址可留空。"), 1)
        title.addWidget(self.send, 0, C.Qt.AlignTop)
        root.addLayout(title)
        self.endpoint = EndpointBar(session, packets=True)
        self.control_host = self.endpoint.control_host
        self.control_port = self.endpoint.control_port
        self.feedback_port = self.endpoint.feedback_port
        self.destination = self.endpoint.destination
        self.feedback_listen = self.endpoint.feedback_listen
        self.signal_name = self.endpoint.signal_name
        self.signal_interface = self.endpoint.signal_interface
        self.signal_packet = self.endpoint.signal_packet
        self.signal_status = self.endpoint.signal_status
        root.addWidget(self.endpoint)
        box, layout = card(spacing=6, margins=(12, 9, 12, 9))
        layout.addWidget(text("目标工况", "section"))
        self.mode_tabs = W.QTabWidget()
        self.mode_tabs.setObjectName("workConditions")
        self.mode_tabs.setUsesScrollButtons(True)
        common = (
            ("stand", "直立", "StandUp"),
            ("crouch", "趴下", "StandDown"),
            ("idle", "待机", "BalanceStand"),
            ("recover", "恢复站立", "RecoveryStand"),
            ("wheel", "轮式", "SwitchGait,0 · 桥接约定"),
            ("limb", "足式辅助", "SwitchGait,1 · 桥接约定"),
            ("walk", "前进", "Move"),
            ("custom", "自定义行走", "按所选方向发出 Move"),
        )
        walking = tuple((key, WALK_LABELS[key], "Move")
                        for key in WALK_LABELS if key != "straight")
        self._add_choices("常用", common)
        self._add_choices("其他行走", walking)
        self.mode_tabs.currentChanged.connect(self._select_tab_choice)
        layout.addWidget(self.mode_tabs)
        self._build_parameters(layout)
        root.addWidget(box)

        self._build_preview(root)
        self.choice_buttons["stand"].setChecked(True)
        self._select_tab_choice(self.mode_tabs.currentIndex())
        self._selection_changed()

    def _add_choices(self, name, items):
        tab = W.QWidget()
        modes = W.QGridLayout(tab)
        modes.setContentsMargins(7, 7, 7, 7)
        modes.setHorizontalSpacing(6)
        modes.setVerticalSpacing(5)
        modes.setAlignment(C.Qt.AlignTop)
        for index, (key, title, detail) in enumerate(items):
            button = action(title, role="mode")
            if key not in PENDING_MODES and detail:
                button.setToolTip(detail)
            button.setCheckable(True)
            button.setFixedHeight(34)
            button.clicked.connect(self._selection_changed)
            self.choices.addButton(button)
            self.choice_buttons[key] = button
            modes.addWidget(button, index // 3, index % 3)
        self.mode_tabs.addTab(tab, name)

    def _select_tab_choice(self, index):
        tab = self.mode_tabs.widget(index)
        self._fit_mode_tabs()
        buttons = tab.findChildren(W.QPushButton)
        if any(button.isChecked() for button in buttons):
            return
        for button in buttons:
            if button.isEnabled():
                button.click()
                return

    def _fit_mode_tabs(self):
        if self.mode_tabs.currentWidget() is not None:
            height = self.mode_tabs.currentWidget().sizeHint().height() + self.mode_tabs.tabBar().sizeHint().height()
            self.mode_tabs.setFixedHeight(height + 4)

    def set_ui_scale(self, _factor):
        self._fit_mode_tabs()

    def _build_parameters(self, layout):
        self.custom, form = card("inset", spacing=5, margins=(8, 5, 8, 5))
        self.gait = combo(WALK_LABELS)
        self.speed = speed_box(0.4)
        self.speed.setSuffix(" m/s")
        self.duration = integer(1, 600, 30, " s")
        self.duration.setAccessibleName("持续时间")
        self.custom_gait = W.QWidget()
        row = W.QHBoxLayout(self.custom_gait)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(text("步态", "muted"))
        row.addWidget(self.gait)
        row.addWidget(text("速度", "muted"))
        row.addWidget(self.speed)
        self.limit = W.QCheckBox("限时")
        self.limit.toggled.connect(self.refresh)
        form.addLayout(controls(self.custom_gait, self.limit, text("持续时间", "muted"), self.duration, None))
        layout.addWidget(self.custom)
        self.sdk_options, option_layout = card("inset", spacing=5, margins=(8, 5, 8, 5))
        self.sdk_options_stack = W.QStackedWidget()
        angles = W.QWidget()
        angle_layout = W.QHBoxLayout(angles)
        angle_layout.setContentsMargins(0, 0, 0, 0)
        self.euler_angles = []
        for label in ("横滚", "俯仰", "偏航"):
            field = W.QDoubleSpinBox()
            field.setRange(-0.30, 0.30)
            field.setSingleStep(0.05)
            field.setSuffix(" rad")
            field.setAccessibleName(label)
            self.euler_angles.append(field)
            angle_layout.addWidget(text(label, "muted"))
            angle_layout.addWidget(field)
        self.sdk_options_stack.addWidget(angles)
        self.sdk_level = combo({-1: "低速档", 0: "标准档", 1: "高速档"})
        self.sdk_level.setCurrentIndex(1)
        self.sdk_options_stack.addWidget(self.sdk_level)
        self.sdk_flag = combo({0: "关闭", 1: "开启"})
        self.sdk_flag.setCurrentIndex(1)
        self.sdk_options_stack.addWidget(self.sdk_flag)
        option_layout.addWidget(self.sdk_options_stack)
        layout.addWidget(self.sdk_options)
        self.hint = text("", "muted")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

    def _build_preview(self, root):
        pose, layout = card()
        layout.addWidget(text("姿态响应", "section"))
        self.robot = RobotView()
        self.robot.setMinimumHeight(168)
        self.robot.set_side_view(True)
        layout.addWidget(self.robot, 1)
        root.addWidget(pose, 1)

    def _selected(self):
        return next(key for key, button in self.choice_buttons.items() if button.isChecked())

    def _selection_changed(self):
        selected = self._selected()
        if selected != self._previous_selection:
            if self._previous_selection is not None:
                self._timings[self._previous_selection] = (self.limit.isChecked(), self.duration.value())
            preset = GAIT_PRESETS.get(selected) or POSTURE_PRESETS.get(selected)
            default = (True, preset.steps[0].duration) if preset else (selected == "custom", 30)
            limited, duration = self._timings.get(selected, default)
            with C.QSignalBlocker(self.limit):
                self.limit.setChecked(limited)
            self.duration.setValue(duration)
            self._previous_selection = selected
        self.custom_gait.setVisible(selected == "custom")
        self.limit.setVisible(selected in ("stand", "walk", "idle"))
        self.custom.setVisible(selected not in PENDING_MODES and selected not in GO2_ACTIONS and selected != "damp")
        options_index = {"euler": 0, "speed_level": 1}.get(selected, 2)
        self.sdk_options_stack.setCurrentIndex(options_index)
        self.sdk_options.setVisible(selected in ("euler", "speed_level") or selected in GO2_BOOLEAN_ACTIONS)
        self.refresh()

    def _sdk_args(self, mode):
        if mode == "euler":
            return tuple(field.value() for field in self.euler_angles)
        if mode == "speed_level":
            return (self.sdk_level.currentData(),)
        if mode in GO2_BOOLEAN_ACTIONS:
            return (self.sdk_flag.currentData(),)
        return ()

    def _selected_step(self):
        mode = self._selected()
        if mode == "custom":
            return Step("walk", self.speed.value(), self.duration.value(), self.gait.currentData())
        preset = GAIT_PRESETS.get(mode) or POSTURE_PRESETS.get(mode)
        if preset is not None:
            speed = min(preset.steps[0].speed, MAX_GO2_SPEED) if isinstance(self.session.transport, SDKTransport) else preset.steps[0].speed
            return replace(preset.steps[0], duration=self.duration.value(), speed=speed)
        return Step(mode, 0.30 if mode == "walk" else 0, self.duration.value(), sdk_args=self._sdk_args(mode))

    def _docking(self):
        return isinstance(self.session.transport, DisconnectedTransport)

    def _store_endpoint(self):
        self.endpoint.store()

    def _limited(self, mode):
        return mode in GAIT_PRESETS or mode in POSTURE_PRESETS or mode == "custom" or self.limit.isChecked()

    def _emit_selected(self):
        mode = self._selected()
        if mode in PENDING_MODES:
            raise ValueError(PENDING_MODES[mode])
        step = self._selected_step()
        mapped = signal_for_step(step, self._limited(mode))
        if mapped is None:
            raise ValueError("该按钮尚未列入本次对接信号。")
        signal, fields = mapped
        self._store_endpoint()
        result = self.session.emit_control(
            signal, fields, self.session.control_host, self.session.control_port)
        self._show_signal(result)

    def _endpoint(self):
        host = self.control_host.text().strip()
        try:
            port = int(self.control_port.text().strip() or COMMAND_PORT)
        except ValueError:
            port = COMMAND_PORT
        return host, port

    def _pending_mapping(self):
        try:
            mode = self._selected() if self.choice_buttons else None
        except StopIteration:
            mode = None
        if not mode or mode in PENDING_MODES:
            return None
        try:
            return signal_for_step(self._selected_step(), self._limited(mode))
        except (ValueError, StopIteration):
            return None

    def _refresh_signal_panel(self):
        self.endpoint.refresh(self._pending_mapping())

    def _show_signal(self, result):
        self._refresh_signal_panel()

    def _send(self):
        if self._docking():
            try:
                self._emit_selected()
            except ValueError as exc:
                warn(self, "指令未发送", str(exc))
            return
        mode = self._selected()
        preset = GAIT_PRESETS.get(mode) or POSTURE_PRESETS.get(mode)
        try:
            step = self._selected_step()
            if mode == "custom":
                case = Scenario(f"自定义 · {GAITS[step.gait]}", (step,))
                self.session.start_case(case)
            elif preset is not None:
                self.session.start_case(replace(preset, steps=(step,)))
            elif mode in PENDING_MODES:
                raise ValueError(PENDING_MODES[mode])
            elif self.limit.isChecked() and mode in ("stand", "walk", "idle"):
                self.session.start_case(Scenario(MODES[mode], (step,)))
            else:
                self.session.switch_mode(step)
        except ValueError as exc:
            warn(self, "指令未发送", str(exc))

    def showEvent(self, event):
        self.endpoint.load()
        super().showEvent(event)

    def refresh(self):
        runner = self.session.runner
        self._refresh_signal_panel()
        if self._docking():
            mode = self._selected()
            mapped = None
            if mode not in PENDING_MODES:
                try:
                    mapped = signal_for_step(self._selected_step(), self._limited(mode))
                except ValueError:
                    mapped = None
            self.send.setEnabled(mapped is not None and not runner.emergency_latched)
            self.hint.setText("点击发送后生成对接信号。没有运动反馈时，不把工况标成已运行。")
            self._refresh_signal_panel()
            return
        if not getattr(self.session.transport, "provides_motion_feedback", False):
            self.send.setEnabled(False)
            self.hint.setText("没有运动状态反馈，不能把工况标成已运行。")
            return
        active = runner.active
        real = isinstance(self.session.transport, SDKTransport)
        key = (active, real, real and self.session.transport.supports_sport)
        if self._manual_ready != key:
            self._manual_ready = key
            self.mode_tabs.setEnabled(not active)
            for button in self.choice_buttons.values():
                button.setEnabled(not active)
            self.speed.setMaximum(MAX_GO2_SPEED if real else MAX_DEMO_SPEED)
            if real and not self.session.transport.supports_sport:
                self.gait.setCurrentIndex(0)
            self.gait.setEnabled(not real or self.session.transport.supports_sport)
            self.custom.setEnabled(not active)
            self.sdk_options.setEnabled(not active)
        if runner.stop_unconfirmed and not active:
            self.send.setEnabled(False)
            self.hint.setText("停止状态未确认。设备在线后可点击「重试停止」。")
            return
        selected = self._selected()
        timed = selected in ("custom", *GAIT_PRESETS, *POSTURE_PRESETS) or self.limit.isChecked()
        self.duration.setEnabled(not active and timed)
        if runner.emergency_latched:
            self.send.setEnabled(False)
            self.hint.setText("软件急停锁定中。确认停止后，在顶部解除急停。")
            return
        if selected in PENDING_MODES:
            self.send.setEnabled(False)
            self.hint.setText(PENDING_MODES[selected])
            return
        if selected == "damp":
            try:
                validate_runnable_step(self.session.transport, Step("damp", 0, 1))
            except ValueError as exc:
                self.send.setEnabled(False)
                self.hint.setText(str(exc))
                return
            self.send.setEnabled(self.session.can_start())
            self.hint.setText("阻尼会解除主动站立支撑，请先确认设备静止并留足空间。")
            return
        try:
            chosen_step = self._selected_step()
            validate_runnable_step(self.session.transport, chosen_step)
        except ValueError as exc:
            self.send.setEnabled(False)
            self.hint.setText(str(exc))
            return
        if real and not self.session.transport.enabled:
            self.send.setEnabled(False)
            self.hint.setText("在「设备连接」中确认双路 DDS 反馈并授权运动控制。")
            return
        if isinstance(self.session.transport, SeresUdpTransport) and not self.session.transport.enabled:
            self.send.setEnabled(False)
            self.hint.setText("在「设备连接」中确认 SD1 周期帧并授权运动控制。")
            return
        if selected in GO2_ACTIONS:
            self.send.setEnabled(self.session.can_start())
            if selected in ACROBATIC_MODES:
                self.hint.setText("翻滚、倒立或前扑将单独执行。动作结束请核对设备状态并点击「停止运行」。")
            else:
                self.hint.setText("设备设置和查询的返回结果显示在执行记录中。" if selected in GO2_SETTING_ACTIONS
                                  else "单独下发，返回 SDK 应答。动作结束请核对设备状态并点击「停止运行」。")
            return
        if timed:
            ready = self.session.can_start()
            self.send.setEnabled(ready)
            preset = GAIT_PRESETS.get(selected)
            description = "限时运行，时间结束后等待设备确认停止。"
            if preset is not None:
                step = chosen_step
                unit = "rad/s" if selected in TURN_IN_PLACE else "m/s"
                speed_label = "无平移" if selected == "in_place" else f"目标速度 {step.speed:.2f} {unit}"
                description = f"{speed_label}。到时等待停止反馈。"
            elif selected in POSTURE_PRESETS:
                description = "保持所选姿态。到时等待停止反馈。"
            self.hint.setText(
                description if ready or active
                else "设备静止且反馈正常后，可以开始限时测试。"
            )
        else:
            self.send.setEnabled(self.session.can_switch())
            self.hint.setText("收到状态反馈后确认切换。使用上方「停止运行」结束行走。")


class TestsPage(W.QWidget):
    def __init__(self, session, store, store_error=""):
        super().__init__()
        self.session = session
        self.store = store
        self.store_error = store_error
        self.saved_name = None
        self.baseline = None
        self._locked = None
        self._ui_scale = 1
        root = W.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        root.addLayout(heading("测试管理", "Unitree Go2-W · StandUp、StandDown、BalanceStand、Move；步态切换使用桥接约定。"))

        library, layout = card()
        self.cases = tuple(
            case for case in PRESETS
            if all(not interface_step_error(step) and signal_for_step(step, True) for step in case.steps)
        )
        self.presets = combo({i: case.name for i, case in enumerate(self.cases)})
        self.presets.setAccessibleName("预设工况")
        self.load_preset = action("载入预设", self._open_preset)
        self.new = action("新建", self._new_case)
        layout.addLayout(controls(
            text("1  选择用例", "section"), None, self.presets, self.load_preset, self.new,
        ))
        self.saved = W.QComboBox()
        self.saved.setMinimumWidth(134)
        self.saved.setAccessibleName("已保存用例")
        self.load_saved = action("打开", self._open_saved)
        self.delete_saved = action("删除", self._delete, "stop")
        layout.addLayout(controls(text("已保存用例", "muted"), self.saved,
                                  self.load_saved, self.delete_saved, None))
        self.saved.currentIndexChanged.connect(lambda: self.refresh())
        if store_error:
            warning = text(store_error, "bad")
            warning.setWordWrap(True)
            layout.addWidget(warning)
        root.addWidget(library)

        editor, layout = card()
        layout.addWidget(text("2  编排步骤", "section"))
        self.name = W.QLineEdit()
        self.name.setMaxLength(60)
        self.name.setPlaceholderText("输入用例名称")
        self.name.setAccessibleName("用例名称")
        self.name.textChanged.connect(self.refresh)
        self.repeat = integer(1, 20, 1, " 次")
        self.repeat.setAccessibleName("循环次数")
        self.repeat.valueChanged.connect(self.refresh)
        form = W.QHBoxLayout()
        form.setSpacing(7)
        form.addWidget(text("用例名称", "muted"))
        form.addWidget(self.name, 1)
        form.addWidget(text("循环次数", "muted"))
        form.addWidget(self.repeat)
        layout.addLayout(form)
        self.table = W.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(("步骤", "动作", "步态", "速度 (m/s)", "持续 (s)"))
        self.table.verticalHeader().hide()
        # Row heights follow the window scale. Qt's font-based minimum can retain the larger height on restore.
        self.table.verticalHeader().setMinimumSectionSize(1)
        self.table.setMinimumHeight(172)
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setAccessibleName("工况步骤")
        sizes = self.table.horizontalHeader()
        sizes.setSectionResizeMode(W.QHeaderView.Stretch)
        sizes.setSectionResizeMode(0, W.QHeaderView.Fixed)
        sizes.resizeSection(0, 54)
        layout.addWidget(self.table, 1)
        self.table.currentCellChanged.connect(lambda: self.refresh())
        self.add = action("添加步骤", self._add)
        self.duplicate = action("复制步骤", self._duplicate_step)
        self.up = action("↑ 上移", lambda: self._move(-1))
        self.down = action("↓ 下移", lambda: self._move(1))
        self.remove = action("删除步骤", self._remove)
        layout.addLayout(controls(self.add, self.duplicate, self.up, self.down, self.remove, None))
        root.addWidget(editor, 1)

        execution, layout = card()
        self.totals = text("", "muted")
        layout.addLayout(controls(text("3  保存与运行", "section"), None, self.totals))
        self.run_hint = text("", "muted")
        self.run_hint.setWordWrap(True)
        layout.addWidget(self.run_hint)
        self.save = action("保存用例", self._save)
        self.save_copy = action("另存为", self._save_copy)
        self.run_step = action("试跑选中步", self._run_selected)
        self.run = action("运行完整用例", self._run, "primary")
        layout.addLayout(controls(self.save, self.save_copy, None, self.run_step, self.run))
        root.addWidget(execution)
        self.presets.setCurrentIndex(self.cases.index(PRESETS[-1]))
        self._reload_saved()
        self._load(PRESETS[-1])

    def _values(self):
        result = []
        for row in range(self.table.rowCount()):
            mode, gait, speed, duration = (self.table.cellWidget(row, i) for i in range(1, 5))
            key = mode.currentData()
            entry = (key, speed.value() if key == "walk" else 0.0,
                     duration.value(), gait.currentData() if key == "walk" else "straight")
            args = mode.property("sdkArgs") if key == mode.property("sdkMode") else None
            result.append(entry + (tuple(args),) if args else entry)
        return result

    def _snapshot(self):
        return self.name.text().strip(), tuple(self._values()), self.repeat.value()

    def _scenario(self):
        name, rows, repeat = self._snapshot()
        return Scenario(name, tuple(Step(*row) for row in rows), repeat)

    def can_discard(self):
        return self._snapshot() == self.baseline or ask(
            self, "用例有未保存的修改", "放弃当前用例的修改？",
        )

    def _set_rows(self, rows, selected=0):
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(0)
            for i, (key, speed, duration, gait, *sdk_args) in enumerate(rows):
                self.table.insertRow(i)
                self.table.setRowHeight(i, round(36 * self._ui_scale))
                index = W.QTableWidgetItem(str(i + 1))
                index.setTextAlignment(C.Qt.AlignCenter)
                self.table.setItem(i, 0, index)
                mode, gait_field = combo(dict(INTERFACE_MODES)), combo({None: "—", **INTERFACE_GAITS})
                if mode.findData(key) < 0:
                    mode.addItem(MODES.get(key, key), key)
                if gait not in (None, "straight") and gait_field.findData(gait) < 0:
                    gait_field.addItem(GAITS.get(gait, gait), gait)
                if sdk_args:
                    mode.setProperty("sdkMode", key)
                    mode.setProperty("sdkArgs", tuple(sdk_args[0]))
                gait_field.model().item(0).setEnabled(False)
                mode.setCurrentIndex(mode.findData(key))
                gait_field.setCurrentIndex(gait_field.findData(gait) if key == "walk" else 0)
                rate = speed_box(speed)
                self._mode_changed(mode, gait_field, rate)
                mode.currentIndexChanged.connect(
                    lambda _, field=mode, ga=gait_field, sp=rate: self._mode_changed(field, ga, sp)
                )
                mode.currentIndexChanged.connect(self.refresh)
                gait_field.currentIndexChanged.connect(self.refresh)
                rate.setToolTip("平移速度用 m/s，原地转向角速度用 rad/s。")
                for col, (title, widget) in enumerate((
                    ("动作", mode), ("步态", gait_field), ("速度", rate),
                    ("持续时间", integer(1, 600, duration)),
                ), 1):
                    widget.setAccessibleName(f"第 {i + 1} 步{title}")
                    self.table.setCellWidget(i, col, widget)
                    if isinstance(widget, W.QAbstractSpinBox):
                        widget.valueChanged.connect(self.refresh)
                self.table.item(i, 0).setToolTip("选中步骤后可上移、下移或删除")
            if rows:
                self.table.selectRow(max(0, min(selected, len(rows) - 1)))
        finally:
            self.table.blockSignals(False)
        self.refresh()

    def set_ui_scale(self, factor):
        self._ui_scale = factor
        self.table.horizontalHeader().resizeSection(0, round(54 * factor))
        for index in range(self.table.rowCount()):
            self.table.setRowHeight(index, round(36 * factor))

    def _mode_changed(self, mode, gait, speed):
        walking = mode.currentData() == "walk"
        gait.setEnabled(walking)
        speed.setEnabled(walking)
        if walking:
            if not gait.currentData():
                gait.setCurrentIndex(1)
            if speed.value() <= 0:
                speed.setValue(0.30)
            speed.setMinimum(0.01)
            speed.setSpecialValueText("")
        else:
            gait.setCurrentIndex(0)
            speed.setMinimum(0)
            speed.setValue(0)
            speed.setSpecialValueText("—")

    def _load(self, case, saved=False):
        self.saved_name = case.name if saved else None
        self.name.setText(case.name)
        self.repeat.setValue(case.repeat)
        self._set_rows([(s.mode, s.speed, s.duration, s.gait, s.sdk_args) for s in case.steps])
        self.baseline = self._snapshot()

    def _reload_saved(self, select=None):
        self.saved.blockSignals(True)
        self.saved.clear()
        self.saved.addItems(sorted(self.store.items))
        if select is not None:
            self.saved.setCurrentText(select)
        self.saved.blockSignals(False)
        self.refresh()

    def _open_preset(self):
        if self.can_discard():
            self._load(self.cases[self.presets.currentData()])

    def _open_saved(self):
        name = self.saved.currentText()
        if name and self.can_discard():
            self._load(self.store.items[name], saved=True)

    def _new_case(self):
        if self.can_discard():
            self._load(Scenario("新用例", (Step("stand", 0, 3),)))
            self.name.selectAll()
            self.name.setFocus()

    def _add(self):
        rows = self._values()
        self._set_rows(rows + [("stand", 0, 3, "straight")], len(rows))
        self.table.scrollToBottom()

    def _duplicate_step(self):
        row = self.table.currentRow()
        rows = self._values()
        if 0 <= row < len(rows) < 30:
            rows.insert(row + 1, rows[row])
            self._set_rows(rows, row + 1)

    def _move(self, offset):
        row = self.table.currentRow()
        dest = row + offset
        rows = self._values()
        if 0 <= row < len(rows) and 0 <= dest < len(rows):
            rows[row], rows[dest] = rows[dest], rows[row]
            self._set_rows(rows, dest)

    def _remove(self):
        row = self.table.currentRow()
        rows = self._values()
        if row >= 0:
            rows.pop(row)
            self._set_rows(rows, row)

    def _save(self):
        self._save_case(self.saved_name)

    def _save_copy(self):
        name, accepted = W.QInputDialog.getText(self, "另存为", "新用例名称", text=self.name.text().strip() + " 副本")
        if accepted:
            self._save_case(None, name.strip())

    def _save_case(self, previous_name, name=None):
        try:
            current, rows, repeat = self._snapshot()
            case = Scenario(current if name is None else name, tuple(Step(*row) for row in rows), repeat)
            self.store.save(case, previous_name)
        except (ValueError, OSError) as exc:
            warn(self, "保存失败", str(exc))
            return
        self.saved_name = case.name
        self.name.setText(case.name)
        self.baseline = self._snapshot()
        self._reload_saved(case.name)
        self.session.record("用例", f"已保存「{case.name}」")

    def _delete(self):
        name = self.saved.currentText()
        if not name or not ask(self, "删除用例", f"删除已保存用例「{name}」？"):
            return
        try:
            self.store.delete(name)
        except OSError as exc:
            warn(self, "删除失败", str(exc))
            return
        if name == self.saved_name:
            self.saved_name = None
        self._reload_saved()
        self.session.record("用例", f"已删除「{name}」")

    def _docking(self):
        return isinstance(self.session.transport, DisconnectedTransport)

    def _emit_rows(self, rows, repeat):
        sent = []
        for _ in range(repeat):
            for row in rows:
                step = Step(*row)
                mapped = signal_for_step(step, True)
                if mapped is None:
                    raise ValueError("该步骤没有对应的 UDP 信号。")
                signal, fields = mapped
                self.session.emit_control(signal, fields, self.session.control_host, self.session.control_port)
                sent.append(signal)
        return sent

    def _run(self):
        try:
            if self._docking():
                _name, rows, repeat = self._snapshot()
                sent = self._emit_rows(rows, repeat)
                self.run_hint.setText(f"已按 UDP 发出 {len(sent)} 条信号。没有运动反馈时，不把用例标成已运行。")
                return
            self.session.start_case(self._scenario())
        except ValueError as exc:
            warn(self, "无法运行用例", str(exc))

    def _run_selected(self):
        row = self.table.currentRow()
        if row < 0:
            return
        try:
            if self._docking():
                sent = self._emit_rows((self._values()[row],), 1)
                self.run_hint.setText(f"已按 UDP 发出 {sent[0]}。没有运动反馈时，不把步骤标成已运行。")
                return
            step = Step(*self._values()[row])
            self.session.start_case(Scenario(f"试跑第 {row + 1} 步", (step,)))
        except ValueError as exc:
            warn(self, "无法试跑步骤", str(exc))

    def _compatibility_error(self, rows):
        for i, row in enumerate(rows, 1):
            try:
                step = Step(*row)
                error = interface_step_error(step)
                if error:
                    raise ValueError(error)
                if not self.session.runner.can_sequence(step):
                    raise ValueError("此动作仅提供 SDK 应答，请在控制页单独发送。")
            except ValueError as exc:
                return f"第 {i} 步：{exc}"
        return ""

    def refresh(self):
        if not hasattr(self, "run") or self.table.signalsBlocked():
            return
        runner = self.session.runner
        active = runner.active
        if self._locked != active:
            self._locked = active
            for widget in (self.presets, self.saved, self.name, self.repeat, self.table,
                           self.load_preset, self.new):
                widget.setEnabled(not active)
        count = self.table.rowCount()
        row = self.table.currentRow()
        self.load_saved.setEnabled(not active and self.saved.count() > 0)
        self.delete_saved.setEnabled(not active and self.saved.count() > 0 and not self.store_error)
        self.add.setEnabled(not active and count < 30)
        self.duplicate.setEnabled(not active and 0 <= row < count < 30)
        self.remove.setEnabled(not active and row >= 0 and count > 1)
        self.up.setEnabled(not active and row > 0)
        self.down.setEnabled(not active and 0 <= row < count - 1)
        name_ready = bool(self.name.text().strip())
        self.save.setEnabled(not active and name_ready and not self.store_error)
        self.save.setText("保存修改" if self.saved_name else "保存用例")
        self.save_copy.setEnabled(not active and count > 0 and not self.store_error)
        rows = self._values()
        repeat = self.repeat.value()
        self.totals.setText(f"{count} 步 × {repeat} 轮 · 净运行 {sum(step[2] for step in rows) * repeat} s")
        incompatibility = self._compatibility_error(rows)
        selected_ok = 0 <= row < count and not self._compatibility_error((rows[row],))
        if self._docking():
            may_run = not incompatibility and not runner.emergency_latched
            self.run_step.setEnabled(may_run and selected_ok)
            self.run.setEnabled(name_ready and may_run and count > 0)
            if runner.emergency_latched:
                hint = "急停锁定中。确认停止后，在顶部解除急停。"
            elif incompatibility:
                hint = incompatibility
            elif not name_ready:
                hint = "请输入用例名称"
            else:
                hint = "运行后按步骤发出 UDP 信号。没有运动反馈时，不把用例标成已运行。"
            self.run_hint.setText(hint)
            return
        may_run = self.session.can_start()
        self.run_step.setEnabled(may_run and selected_ok)
        ready = name_ready and may_run and not incompatibility
        self.run.setEnabled(ready)
        if active:
            hint = "执行中"
        elif runner.stop_unconfirmed:
            hint = "停止状态未确认"
        elif runner.emergency_latched:
            hint = "急停锁定中。确认停止后，在顶部解除急停。"
        elif incompatibility:
            hint = incompatibility
        elif not getattr(self.session.transport, "provides_motion_feedback", False):
            hint = "没有运动状态反馈，不能把工况标成已运行。"
        elif isinstance(self.session.transport, SeresUdpTransport) and not self.session.transport.enabled:
            hint = "在「设备连接」中确认 SD1 周期帧并授权运动控制。"
        elif not name_ready:
            hint = "请输入用例名称"
        elif ready:
            hint = "可运行当前用例"
        else:
            hint = "等待设备静止且反馈正常"
        self.run_hint.setText(hint)
