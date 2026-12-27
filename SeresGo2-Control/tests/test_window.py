import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from qtpy import QtCore as C
from qtpy import QtGui as G
from qtpy import QtWidgets as W

import start
from motion_control import PRESETS, ScenarioStore, SimulatedTransport


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "scenarios.json"
        self.now = 1.0
        clock = patch("start.monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.window = self.open_window()

    def open_window(self, legacy=None, feedback=False):
        window = start.MainWindow(self.path, SimulatedTransport(feedback=feedback), legacy=legacy)
        window.session.timer.stop()
        window.show()
        self.app.processEvents()
        self.addCleanup(self.dispose, window)
        return window

    def dispose(self, window):
        session = getattr(window, "session", None)
        if session is not None:
            session.timer.stop()
            closer = getattr(session, "close_feedback", None)
            if closer is not None:
                closer()
            elif session.feedback is not None:
                session.feedback.close()
                session.feedback = None
        window.hide()
        window.deleteLater()
        C.QCoreApplication.sendPostedEvents(None, C.QEvent.DeferredDelete)

    def tick(self, elapsed):
        self.now += elapsed
        self.window.session.tick()

    def confirming_window(self):
        self.window = self.open_window(feedback=True)
        return self.window

    def walk(self):
        self.window.navigator["robot"].click()
        self.window.manual.choice_buttons["walk"].click()
        self.window.manual.send.click()
        self.tick(0.4)
        self.assertEqual(self.window.footer_phase.text(), "手动运行中")

    def test_motion_is_not_marked_running_without_feedback(self):
        window = self.window
        window.go_to("robot")
        self.assertFalse(window.manual.send.isEnabled())
        self.assertEqual(window.manual.hint.text(), "没有运动状态反馈，不能把工况标成已运行。")
        window.go_to("tests")
        self.assertFalse(window.tests.run.isEnabled())
        self.assertEqual(window.tests.run_hint.text(), "没有运动状态反馈，不能把工况标成已运行。")
        self.assertEqual(window.footer_phase.text(), "就绪")

    def test_disconnect_during_manual_walk_blocks_motion_until_stop_ack(self):
        self.confirming_window()
        self.walk()
        self.window.session.toggle_simulator()
        self.assertEqual(self.window.footer_phase.text(), "停止未确认")
        with patch("start.ask", return_value=False) as confirm_exit:
            self.assertFalse(self.window.close())
            confirm_exit.assert_called_once()
        self.window.session.toggle_simulator()
        self.assertFalse(self.window.manual.send.isEnabled())
        self.assertFalse(self.window.tests.run.isEnabled())
        self.assertEqual(self.window.stop_btn.text(), "重试停止")
        self.window.stop_btn.click()
        self.assertFalse(self.window.manual.send.isEnabled())
        self.tick(0.3)
        self.assertEqual(self.window.footer_phase.text(), "已停止")
        self.assertTrue(self.window.manual.send.isEnabled())

    def test_close_during_motion_waits_for_confirmed_stop(self):
        self.confirming_window()
        self.walk()
        self.assertFalse(self.window.close())
        self.assertTrue(self.window.isVisible())
        self.tick(0.3)
        self.app.processEvents()
        self.assertFalse(self.window.isVisible())

    def test_timed_manual_turn_stops_after_duration(self):
        self.confirming_window()
        self.window.navigator["robot"].click()
        manual = self.window.manual
        manual.choice_buttons["custom"].click()
        manual.gait.setCurrentIndex(manual.gait.findData("reverse"))
        manual.duration.setValue(5)
        manual.send.click()
        self.assertEqual(self.window.session.runner.phase, "waiting")
        self.tick(0.4)
        self.assertEqual(self.window.session.runner.state.gait, "reverse")
        self.assertEqual(self.window.session.runner.phase, "running")
        self.tick(4.9)
        self.assertEqual(self.window.session.runner.phase, "running")
        self.tick(0.2)
        self.assertEqual(self.window.session.runner.phase, "stopping")
        self.tick(0.3)
        self.assertEqual(self.window.session.runner.phase, "done")

    def test_default_gaits_are_timed_and_unlisted_actions_are_hidden(self):
        self.confirming_window()
        self.window.navigator["robot"].click()
        manual = self.window.manual
        runner = self.window.session.runner
        self.assertNotIn("stairs", manual.choice_buttons)
        self.assertNotIn("turn", manual.choice_buttons)
        self.assertNotIn("euler", manual.choice_buttons)
        self.assertNotIn("in_place", manual.choice_buttons)
        for gait in ("fast", "reverse", "yaw_left"):
            with self.subTest(gait=gait):
                manual.choice_buttons[gait].click()
                self.assertTrue(manual.send.isEnabled())
                self.assertTrue(manual.duration.isEnabled())
                manual.duration.setValue(2)
                manual.send.click()
                self.tick(0.4)
                self.assertEqual(runner.phase, "running")
                self.assertEqual(runner.state.gait, gait)
                if gait == "in_place":
                    self.assertEqual(runner.state.speed, 0)
                self.tick(2.1)
                self.assertEqual(runner.phase, "stopping")
                self.tick(0.3)
                self.assertEqual(runner.phase, "done")

    def test_motion_page_only_offers_udp_signal_actions(self):
        self.window.go_to("robot")
        manual = self.window.manual
        self.assertEqual(
            set(manual.choice_buttons),
            {"stand", "crouch", "idle", "recover", "wheel", "limb", "walk", "custom",
             "fast", "reverse", "left", "right", "yaw_left", "yaw_right"},
        )
        self.assertEqual(manual.choice_buttons["walk"].text(), "前进")

    def test_toolbar_has_capture_buttons_instead_of_platform_button(self):
        window = self.window
        self.assertFalse(hasattr(window, "connect_btn"))
        self.assertIn("thermal", window.navigator)
        self.assertFalse(window.navigator["thermal"].isHidden())
        self.assertEqual(window.navigator["thermal"].text(), "能量测试管理平台")
        self.assertIn("机器狗", window.dog_capture_btn.text())
        self.assertIn("UT3200", window.ut3200_capture_btn.text())
        self.assertIn("IRCam", window.ircam_capture_btn.text())
        window.go_to("thermal")
        self.assertEqual(window.path.text(), "能量测试管理平台")
        if start.API_NAME == "PySide6":
            self.assertIsNotNone(window.thermal_monitor)
            self.assertTrue(window.thermal_monitor.udp_button.isHidden())
        self.assertEqual(window.overview.metrics[0].text(), "—")

    def test_temperature_and_status_follow_the_sd1_fields(self):
        window = self.window
        window.go_to("telemetry")
        headers = [window.telemetry.table.horizontalHeaderItem(i).text()
                   for i in range(window.telemetry.table.columnCount())]
        self.assertEqual(headers, ["关节", "温度 °C", "扭矩 N·m", "电流 A", "角度 rad", "角速度 rad/s"])
        self.assertEqual(window.telemetry.table.rowCount(), 16)
        self.assertTrue(all(item == "—" for item in (
            window.telemetry.table.item(0, 1).text(), window.overview.metrics[1].text(),
            window.overview.metrics[2].text(), window.inspector.speed.text(),
        )))
        self.assertEqual(window.overview.metric_units[0].text(), "°C")
        self.assertEqual(window.overview.metric_units[2].text(), "A")
        window.overview.panel_btn.click()
        self.assertEqual(window.overview.stack.currentIndex(), 1)
        self.assertEqual(window.overview.table.columnCount(), 6)
        self.assertEqual(set(window.inspector.signals), {"action", "phase", "velocity", "attitude", "fault"})
        self.assertEqual(window.inspector.signals["action"].text(), "—")
        self.assertEqual(window.manual.robot.motor_overlay.selector.count(), 16)

    def test_case_editor_offers_only_confirmed_sd1_actions(self):
        page = self.window.tests
        names = [page.presets.itemText(i) for i in range(page.presets.count())]
        self.assertIn("直立 → 行走 → 待机", names)
        self.assertFalse(any(name.startswith(("跳跃", "转弯", "静步", "小跑", "节能", "趴下")) for name in names))
        mode = page.table.cellWidget(0, 1)
        gait = page.table.cellWidget(1, 2)
        self.assertEqual([mode.itemData(i) for i in range(mode.count())], ["stand", "walk", "idle"])
        self.assertEqual([mode.itemText(i) for i in range(mode.count())], ["直立保持", "行走", "待机"])
        self.assertEqual(gait.currentData(), "straight")
        self.assertEqual(gait.currentText(), "常速直行")
        self.assertNotIn("turn", [gait.itemData(i) for i in range(gait.count())])

    def test_language_toggle_preserves_command_ids_and_log_filter(self):
        w = self.window
        w.go_to("robot")
        button = w.manual.choice_buttons["stand"]
        self.assertEqual(button.text(), "直立")
        self.assertIn("机器狗", w.dog_capture_btn.text())
        w.language_btn.click()
        self.assertEqual(button.text(), "Stand")
        self.assertIn("机器狗", w.dog_capture_btn.text())
        w.go_to("logs")
        w.logs.category.setCurrentIndex(w.logs.category.findText("Execution"))
        self.assertEqual(w.logs._filter()[0], "执行")
        self.assertEqual(w.tests.table.cellWidget(0, 1).currentData(), "stand")
        w.language_btn.click()
        self.assertEqual(button.text(), "直立")
        self.assertEqual(w.logs.category.currentText(), "执行")

    def test_execution_records_and_run_log_clear_on_close(self):
        self.assertEqual(self.window.inspector.log.count(), 0)
        self.window.session.record("执行", "本次会话记录")
        self.assertEqual(self.window.inspector.log.count(), 1)
        journal = self.window.session.journal
        self.assertTrue(journal.query("执行", "本次会话记录"))
        self.assertTrue(self.window.close())
        self.assertEqual(self.window.inspector.log.count(), 0)
        self.assertEqual(journal.query("执行", "本次会话记录"), [])
        self.assertEqual(self.open_window().inspector.log.count(), 0)

    def test_sd1_feedback_updates_telemetry_without_changing_command_transport(self):
        import socket
        from time import monotonic as clock

        window = start.MainWindow(self.path)
        window.session.timer.stop()
        window.show()
        self.app.processEvents()
        self.addCleanup(self.dispose, window)
        self.assertIsInstance(window.session.transport, start.DisconnectedTransport)
        self.assertIsNotNone(window.session.feedback)
        self.assertEqual(window.session.feedback.bound_port, window.session.feedback_port)
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(sender.close)
        sender.sendto(
            b"SD1,T,1,1000,cruise,executing,0.30,0.00,0.00,0.10,0.20,0.30,0",
            ("127.0.0.1", window.session.feedback.bound_port),
        )
        sender.sendto(
            b"SD1,J,2,1000,FL_hip_joint,1.2,36.5,0.4,0.40,-0.10",
            ("127.0.0.1", window.session.feedback.bound_port),
        )
        deadline = clock() + 1.0
        state = None
        while clock() < deadline:
            sampled = window.session.feedback.poll(self.now)
            if sampled is not None and any(motor.joint == "FL_hip_joint" for motor in sampled.motors):
                state = sampled
                break
            self.app.processEvents()
        window.session.now = self.now
        state = window.session.state if state is not None else None
        self.assertIsNotNone(state)
        window.go_to("telemetry")
        self.app.processEvents()
        self.assertNotEqual(window.telemetry.source.text(), "等待 SD1 周期帧")
        self.assertAlmostEqual(state.attitude[0], 5.7, places=1)
        self.assertEqual(window.telemetry.table.item(0, 4).text(), "0.400")
        view = window.overview.robot
        self.assertEqual(view.motor_samples[0].angle, 0.4)
        self.assertIn("36.5", view.motor_overlay.readings.text())
        self.assertIn("1.2", view.motor_overlay.readings.text())
        self.assertIn("0.4 rad", view.motor_overlay.readings.text())
        from unittest.mock import patch
        with patch.object(window, "_thermal_readings", return_value=[
            {"id": "fl_hip_winding_temp", "value": "41.2", "device": "四足机器狗"},
            {"id": "fl_hip_casing_temp", "value": "32.3", "device": "四足机器狗"},
            {"id": "fl_hip_current", "value": "2.5", "device": "四足机器狗"},
        ]), patch.object(window.overview, "update_device"):
            window._refresh()
        self.assertIn("41.2", view.motor_overlay.readings.text())
        self.assertIn("32.3", view.motor_overlay.readings.text())
        self.assertIn("2.5", view.motor_overlay.readings.text())

    def test_console_starts_disconnected_until_the_robot_is_connected(self):
        window = start.MainWindow(self.path)
        window.session.timer.stop()
        window.show()
        self.app.processEvents()
        self.addCleanup(self.dispose, window)
        self.assertIsInstance(window.session.transport, start.DisconnectedTransport)
        if start.API_NAME == "PySide6":
            self.assertIsNotNone(window.thermal_monitor)
        window.emergency_btn.click()
        self.assertTrue(window.session.runner.emergency_latched)
        self.assertTrue(window.reset_stop_btn.isEnabled())
        with patch("start.ask", return_value=True):
            window.reset_stop_btn.click()
        self.assertFalse(window.session.runner.emergency_latched)
        window.go_to("robot")
        self.assertIsNotNone(window.session.feedback)
        self.assertIn(":8090", window.manual.feedback_listen.text())
        window.manual.choice_buttons["stand"].click()
        window.manual.send.click()
        self.assertEqual(window.session.last_signal["signal"], "StandUp")
        self.assertEqual(window.session.last_signal["packet"], "StandUp")
        self.assertIn("StandUp", window.manual.signal_name.text())
        self.assertIn("发送目标", window.manual.destination.text())
        self.assertEqual(window.footer_phase.text(), "就绪")
        window.go_to("tests")
        window.tests.run.click()
        # 没有目标时只预览首步，既不抢发末步也不启动计时器。
        self.assertEqual(window.session.last_signal["signal"], "StandUp")
        self.assertFalse(window.session.last_signal["sent"])
        self.assertFalse(window.session.udp.running)
        self.assertFalse(window.session.udp_timer.isActive())
        self.assertEqual(window.footer_phase.text(), "就绪")
        window.session.journal.append("2026-11-18T13:36:41+08:00", "模拟设备", "通信", "模拟设备已断开")
        reopened = start.MainWindow(self.path)
        reopened.session.timer.stop()
        self.addCleanup(self.dispose, reopened)
        self.assertEqual(reopened.session.journal.query("", "模拟设备已断开"), [])

    def test_panel_click_sends_the_docking_signal(self):
        import socket

        window = start.MainWindow(self.path)
        window.session.timer.stop()
        window.show()
        self.app.processEvents()
        self.addCleanup(self.dispose, window)
        receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(1)
        self.addCleanup(receiver.close)
        window.go_to("robot")
        window.manual.control_host.setText("127.0.0.1")
        window.manual.control_port.setText(str(receiver.getsockname()[1]))
        window.manual.choice_buttons["walk"].click()
        window.manual.limit.setChecked(False)
        window.manual.send.click()
        payload, _ = receiver.recvfrom(2048)
        self.assertEqual(window.session.last_signal["signal"], "Move")
        self.assertEqual(payload.decode("utf-8"), window.session.last_signal["packet"])
        self.assertTrue(payload.decode("utf-8").startswith("Move,"))
        self.assertTrue(window.stop_btn.isEnabled())
        window.stop_btn.click()
        stop_payload, _ = receiver.recvfrom(2048)
        self.assertEqual(stop_payload.decode("utf-8"), "StopMove")
        self.assertEqual(window.footer_phase.text(), "就绪")

    def test_global_emergency_stop_requires_stop_confirmation_and_reset(self):
        self.confirming_window()
        self.walk()
        runner = self.window.session.runner
        self.window.go_to("logs")
        self.assertTrue(self.window.emergency_btn.isVisible())
        self.window.emergency_btn.click()
        self.assertTrue(runner.emergency_latched)
        self.assertEqual(runner.phase, "stopping")
        self.assertFalse(self.window.reset_stop_btn.isEnabled())
        self.tick(0.3)
        self.assertEqual(runner.phase, "cancelled")
        self.assertFalse(self.window.manual.send.isEnabled())
        self.assertFalse(self.window.tests.run.isEnabled())
        with patch("start.ask", return_value=True):
            self.window.reset_stop_btn.click()
        self.assertFalse(runner.emergency_latched)
        self.assertTrue(self.window.tests.run.isEnabled())

    def test_duplicate_and_run_single_step(self):
        self.confirming_window()
        self.window.go_to("tests")
        page = self.window.tests
        page.table.selectRow(1)
        original = page._values()
        page.duplicate.click()
        self.assertEqual(page._values(), original[:2] + [original[1]] + original[2:])
        self.assertEqual(page.table.currentRow(), 2)
        page.run_step.click()
        self.tick(0.4)
        runner = self.window.session.runner
        self.assertEqual(runner.total, 1)
        self.assertEqual(runner.state.mode, original[1][0])
        self.assertEqual(runner.phase, "running")

    def test_urdf_views_render_and_share_moving_feedback(self):
        self.confirming_window()
        self.walk()
        manual, overview = self.window.manual.robot, self.window.overview.robot
        self.assertIsNotNone(manual.model, manual.toolTip())
        self.assertIs(manual.model, overview.model)
        self.assertIs(manual.state, overview.state)
        self.assertTrue(manual.timer.isActive())
        self.assertFalse(overview.timer.isActive())
        first = manual.grab().toImage()
        self.tick(0.23)
        second = manual.grab().toImage()
        self.assertNotEqual(first, second)
        self.window.navigator["overview"].click()
        self.assertTrue(overview.timer.isActive())
        self.assertFalse(manual.timer.isActive())
        self.window.session.toggle_simulator()
        self.assertIsNone(overview.state)
        self.assertEqual(overview.last_state.mode, "walk")
        self.assertFalse(overview.timer.isActive())

    def test_mouse_orbit_roll_zoom_and_reset(self):
        view = self.window.overview.robot
        original = (view.azimuth, view.elevation, view.roll, view.zoom)

        def mouse(event_type, x, y, button, buttons):
            position = C.QPointF(x, y)
            screen = C.QPointF(view.mapToGlobal(position.toPoint()))
            event = G.QMouseEvent(event_type, position, screen, button, buttons, C.Qt.NoModifier)
            self.app.sendEvent(view, event)

        for button in (C.Qt.LeftButton, C.Qt.RightButton):
            mouse(C.QEvent.MouseButtonPress, 200, 125, button, button)
            mouse(C.QEvent.MouseMove, 260, 160, C.Qt.NoButton, button)
            mouse(C.QEvent.MouseButtonRelease, 260, 160, button, C.Qt.NoButton)
        self.assertNotEqual((view.azimuth, view.elevation), original[:2])
        self.assertNotEqual(view.roll, original[2])

        position = C.QPointF(200, 125)
        screen = C.QPointF(view.mapToGlobal(position.toPoint()))
        wheel = G.QWheelEvent(position, screen, C.QPoint(), C.QPoint(0, 120), C.Qt.NoButton,
                              C.Qt.NoModifier, C.Qt.NoScrollPhase, False)
        self.app.sendEvent(view, wheel)
        self.assertGreater(view.zoom, original[3])
        mouse(C.QEvent.MouseButtonDblClick, 200, 125, C.Qt.LeftButton, C.Qt.LeftButton)
        self.assertEqual((view.azimuth, view.elevation, view.roll, view.zoom), original)

    def test_preset_edit_save_reload_and_delete(self):
        self.window.navigator["tests"].click()
        page = self.window.tests
        page.name.clear()
        self.assertFalse(page.save.isEnabled())
        self.assertFalse(page.run.isEnabled())
        page.name.setText("回归用例")
        page.repeat.setValue(2)
        page.table.selectRow(0)
        page.down.click()
        page.save.click()
        self.assertTrue(self.path.is_file())

        reopened = self.open_window().tests
        reopened.load_saved.click()
        self.assertEqual(reopened.name.text(), "回归用例")
        self.assertEqual(reopened.repeat.value(), 2)
        self.assertEqual(reopened.table.cellWidget(0, 1).currentData(), "walk")
        with patch("pages.ask", return_value=True):
            reopened.delete_saved.click()
        self.assertEqual(self.open_window().tests.saved.count(), 0)

    def test_invalid_file_disables_writes(self):
        self.path.write_text("{broken", encoding="utf-8")
        page = self.open_window().tests
        self.assertTrue(page.store_error)
        self.assertFalse(page.save.isEnabled())
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{broken")

    def test_saving_legacy_case_migrates_to_current_path(self):
        legacy = self.path.with_name("legacy.json")
        ScenarioStore(legacy).save(PRESETS[0])
        original = legacy.read_bytes()
        page = self.open_window(legacy=legacy).tests
        page.load_saved.click()
        page.name.setText("旧用例迁移")
        page.save.click()
        self.assertEqual(legacy.read_bytes(), original)
        self.assertEqual(self.open_window().tests.saved.currentText(), "旧用例迁移")

    def test_theme_and_layout_scale_round_trip(self):
        self.window.resize(1430, 880)
        self.app.processEvents()
        self.assertEqual(self.window._ui_scale, 1)
        row_height = self.window.tests.table.rowHeight(0)
        self.window.theme_button.click()
        self.assertEqual(self.window._theme_name, "light")
        self.window.resize(2145, 1320)
        self.app.processEvents()
        fit = min(self.window.width() / 1430, self.window.height() / 880)
        expected_scale = max(1, round(fit * 20) / 20)
        self.assertEqual(self.window._ui_scale, expected_scale)
        self.assertEqual(self.window.tests.table.rowHeight(0), round(row_height * expected_scale))
        self.window.resize(1430, 880)
        self.app.processEvents()
        self.assertEqual(self.window._ui_scale, 1)
        self.assertEqual(self.window.tests.table.rowHeight(0), row_height)
