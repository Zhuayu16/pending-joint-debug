"""Device connection settings and live diagnostics."""

from qtpy import QtCore as C
from qtpy import QtWidgets as W

from appearance import action, card, controls, text
from control_signals import THERMAL_PORT
from motion_control import MOTOR_NAMES
from pages import heading, warn
from project_inputs import InputReader
from seres_udp import PROTOCOL_JOINTS, SeresUdpTransport, interface_fields


def number(value, places=2, suffix=""):
    return "—" if value is None else f"{value:.{places}f}{suffix}"


def table(headers):
    result = W.QTableWidget(0, len(headers))
    result.setHorizontalHeaderLabels(headers)
    result.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
    result.verticalHeader().setSectionResizeMode(W.QHeaderView.Fixed)
    result.verticalHeader().setDefaultSectionSize(25)
    result.verticalHeader().hide()
    result.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
    result.setAlternatingRowColors(True)
    return result


def set_rows(table, rows):
    table.setRowCount(len(rows))
    for index, row in enumerate(rows):
        for column, value in enumerate(row):
            item = table.item(index, column)
            if item is None:
                table.setItem(index, column, W.QTableWidgetItem(value))
            elif item.text() != value:
                item.setText(value)


def metrics(labels):
    grid = W.QGridLayout()
    values = []
    for index, name in enumerate(labels):
        panel, body = card("inset", spacing=4)
        body.addWidget(text(name, "muted"))
        value = text("—", "value")
        value.setWordWrap(True)
        body.addWidget(value)
        grid.addWidget(panel, index // 4, index % 4)
        values.append(value)
    return grid, values


class TelemetryPage(W.QWidget):
    def __init__(self):
        super().__init__()
        root = W.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addLayout(heading("实时遥测", "查看 SD1 动作、速度、姿态、电源和关节帧。"))
        summary, layout = card()
        self.source = text("等待 SD1 周期帧", "accent")
        layout.addWidget(self.source)
        grid, self.values = metrics(("动作", "阶段", "纵向速度", "侧向速度", "偏航角速度",
                                     "姿态 R/P/Y · °", "故障", "电量 / 电压 / 电流"))
        layout.addLayout(grid)
        root.addWidget(summary)
        joints, layout = card()
        layout.addWidget(text("关节电机", "section"))
        self.motor_note = text("关节温度、扭矩、电流、角度和角速度按 SD1 关节帧显示。未收到的测点保持空白。", "muted")
        layout.addWidget(self.motor_note)
        self.table = table(("关节", "温度 °C", "扭矩 N·m", "电流 A", "角度 rad", "角速度 rad/s"))
        self.table.horizontalHeader().setSectionResizeMode(0, W.QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(520)
        layout.addWidget(self.table)
        root.addWidget(joints)
        root.addStretch(1)

    def update_data(self, state, transport, now):
        fields = interface_fields(state)
        if fields is None:
            self.source.setText("等待 SD1 周期帧")
            details = ("—",) * 8
            readings = {}
        else:
            self.source.setText(f"{transport.label}   ·   {max(0, (now - state.received_at) * 1000):.0f} ms")
            attitude = " / ".join(number(value, 1) for value in fields["attitude"])
            power = " / ".join((number(fields["soc"], 0, "%"), number(fields["voltage"], 1, " V"),
                                number(fields["current"], 2, " A")))
            details = (fields["action"] or "—", fields["phase"] or "—",
                       number(fields["vx"], 2, " m/s"), number(fields["vy"], 2, " m/s"),
                       number(fields["vyaw"], 3, " rad/s"), attitude, fields["fault"] or "—", power)
            readings = fields["motors"]
        for label, value in zip(self.values, details):
            label.setText(value)
        rows = []
        for key, _name in PROTOCOL_JOINTS:
            motor = readings.get(key)
            label = MOTOR_NAMES[key]
            if motor is None:
                rows.append((label, *("—",) * 5))
            else:
                rows.append((label, number(motor.temperature, 1), number(motor.torque), number(motor.current),
                             number(motor.angle, 3), number(motor.angular_velocity, 3)))
        set_rows(self.table, rows)


class DevicesPage(W.QWidget):
    def __init__(self, session, input_guard=None, capture_status=None):
        super().__init__()
        self.session = session
        self.input_guard = input_guard
        self.capture_status = capture_status
        self.settings = C.QSettings()
        self.readers = {}
        self.input_status = {}
        root = W.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        root.addLayout(heading("设备连接", "连接处理使用热管理程序的采集逻辑。本机监听 UDP 8080，接收温度和电流。"))
        panel, body = card()
        body.addWidget(text("机器狗 UDP 8080", "section"))
        self.link_state = text("未采集", "accent")
        self.link_state.setWordWrap(True)
        body.addWidget(self.link_state)
        self.dog_button = action("开始采集", self._toggle_dog, "primary")
        body.addLayout(controls(text("本机监听"), text("0.0.0.0:8080"), self.dog_button, None))
        note = text("机器狗把逗号分隔的测量值发到这台电脑的 8080。位置 0 是绕组温度，位置 1 是壳体温度，位置 2 是电流。", "muted")
        note.setWordWrap(True)
        body.addWidget(note)
        root.addWidget(panel)

        panel, body = card()
        body.addWidget(text("UT3200 · 串口温度采集", "section"))
        self.serial_status = text("未采集", "muted")
        self.serial_status.setWordWrap(True)
        body.addWidget(self.serial_status)
        self.serial_button = action("开始采集", self._toggle_serial, "primary")
        body.addWidget(self.serial_button, 0, C.Qt.AlignLeft)
        note = text("串口识别和温度查询使用热管理程序的 UT3200 采集逻辑。", "muted")
        note.setWordWrap(True)
        body.addWidget(note)
        root.addWidget(panel)

        panel, body = card()
        body.addWidget(text("IRCam · 热成像", "section"))
        self.camera_status = text("未配置", "muted")
        self.camera_status.setWordWrap(True)
        body.addWidget(self.camera_status)
        self.camera_button = action("开始采集", self._toggle_camera, "primary")
        body.addLayout(controls(self.camera_button, action("IRCam 设置", self._camera_settings), None))
        root.addWidget(panel)
        root.addStretch(1)

    def _field(self, key, default, placeholder=""):
        field = W.QLineEdit(self.settings.value(f"devices/{key}", default, type=str))
        field.setPlaceholderText(placeholder)
        field.editingFinished.connect(lambda: self.settings.setValue(f"devices/{key}", field.text().strip()))
        return field

    def _monitor(self):
        window = self.window()
        if window is None:
            return None
        window._load_thermal()
        return window.thermal_monitor

    def _toggle_dog(self):
        self._click_monitor("udp_button")

    def _toggle_serial(self):
        self._click_monitor("ut3200_button")

    def _toggle_camera(self):
        self._click_monitor("IRCam_button")

    def _camera_settings(self):
        monitor = self._monitor()
        if monitor is not None:
            monitor.configure_camera()

    def _click_monitor(self, name):
        monitor = self._monitor()
        if monitor is None:
            warn(self, "设备连接", "热管理采集逻辑尚未加载。")
            return
        getattr(monitor, name).click()
        self.update_data(self.session.now)

    def input_active(self, kind):
        return False

    def _toggle_reader(self, kind, *args):
        reader = self.readers.get(kind)
        if reader and reader.thread.is_alive():
            reader.stop.set()
            self.session.record("设备", "停止采集请求", kind)
            return
        if (kind != "UDP" or args[1] == 8080) and self.input_guard and self.input_guard(kind):
            warn(self, "设备连接", "热管理监控正在采集同一资源。请先在该页停止采集。")
            return
        self.readers[kind] = InputReader(kind, *args)
        self.input_status.pop(kind, None)
        self.session.record("设备", "开始连接", kind)

    def update_data(self, now):
        monitor = None
        window = self.window()
        if window is not None:
            monitor = window.thermal_monitor
        if monitor is None:
            self.link_state.setText("未采集")
            self.serial_status.setText("未采集")
            self.camera_status.setText("未配置")
            return
        self.link_state.setText(self._capture_text(monitor, monitor.udp_button, "机器狗"))
        self.serial_status.setText(self._capture_text(monitor, monitor.ut3200_button, "UT3200"))
        self.camera_status.setText(self._capture_text(monitor, monitor.IRCam_button, "IRCam"))
        self.dog_button.setText("结束采集" if monitor.udp_button.isChecked() else "开始采集")
        self.serial_button.setText("结束采集" if monitor.ut3200_button.isChecked() else "开始采集")
        self.camera_button.setText("结束采集" if monitor.IRCam_button.isChecked() else "开始采集")

    @staticmethod
    def _capture_text(monitor, button, name):
        if button in monitor.operations:
            return monitor.operation_status(button)
        if button.isChecked():
            return f"{name} 采集中"
        return "未采集"

    def close_readers(self):
        for reader in self.readers.values():
            reader.stop.set()
