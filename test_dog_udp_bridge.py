"""本机回归。指令仅送 127.0.0.1 的核对进程。字段测试在内存中完成，不向网络注入测量值。"""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "SeresGo2-Control"))
import dog_udp_bridge as b
import start
from control_signals import SIGNAL_NAMES, WALK_LABELS, signal_for_step
from motion_control import Step, DisconnectedTransport
from seres_udp import Sd1Receiver, ACTION_STATE, PROTOCOL_JOINTS, PHASES


class Checks(unittest.TestCase):
    def test_desktop_to_bridge(self):
        app = start.C.QCoreApplication.instance() or start.C.QCoreApplication([])
        session = start.ControlSession(DisconnectedTransport())
        host = "127.0.0.1"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((host, 0))
            port = probe.getsockname()[1]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as feedback:
            feedback.bind((host, 0))
            feedback.settimeout(.25)
            proc = subprocess.Popen([sys.executable, "-B", "-u", str(ROOT / "dog_udp_bridge.py"),
                    host, "--bind", host, "--command-port", str(port),
                    "--feedback-port", str(feedback.getsockname()[1])],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                    env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            try:
                self.assertIn("监听", proc.stdout.readline())
                ops = [signal_for_step(Step("walk", .3, 3, gait), True) for gait in WALK_LABELS]
                ops += [(name, ()) for name in sorted(b.NO_ARGS)]
                ops += [("SwitchGait", (x,)) for x in ("0", "1")]
                self.assertEqual(set(SIGNAL_NAMES), {x[0] for x in ops})
                for name, fields in ops:
                    self.assertTrue(session.emit_control(name, fields, host, port)["sent"])
                with self.assertRaises(socket.timeout):
                    feedback.recvfrom(2048)
                self.assertIsNone(proc.poll())
            finally:
                proc.terminate()
                log = proc.communicate(timeout=3)[0]
            lines = log.splitlines()
            self.assertEqual(len(lines), len(ops), log)
            for line, (name, fields) in zip(lines, ops):
                self.assertIn("未执行 " + name + " " + str(b.parse_command(start.packet(name,fields).encode())[1]), line)

    def test_compatibility(self):
        self.assertEqual(set(b.JOINTS), {x[0] for x in PROTOCOL_JOINTS})
        self.assertEqual(b.ACTIONS, set(ACTION_STATE))
        self.assertEqual(b.PHASES, PHASES)
        receiver = Sd1Receiver(0, "127.0.0.1")
        self.addCleanup(receiver.close)
        # 单元测试哨兵只用于验证字段次序，不连接适配器。
        for idx, action in enumerate(sorted(b.ACTIONS)):
            t = time.monotonic()
            state = dict(action=action, phase="executing", fault=0, **dict(zip(b.MOTION, range(1,7))))
            motors = {name:dict(zip(b.MOTOR, range(i,i+5))) for i,name in enumerate(b.JOINTS)}
            frames = b.encode_sample(dict(sample_at=t, state=state, motors=motors), 1, t, t-1)
            self.assertEqual(len(frames),17)
            for frame in frames:
                receiver._ingest(frame, t)
            self.assertEqual(receiver._sample, state)
            self.assertEqual(len(receiver.motor_snapshot()),16)
            for motor in receiver.motor_snapshot():
                self.assertEqual({k:getattr(motor,k) for k in b.MOTOR},motors[motor.joint])
        frames=b.encode_sample(dict(sample_at=1,motors={b.JOINTS[0]:{"angle":0}}),1,1,0)
        self.assertEqual(frames,[b"SD1,J,1,1000,FL_hip_joint,,,,0,"])
        self.assertEqual(b.encode_sample({"sample_at":1},1,1,0),[])

    def test_adapter_boundary(self):
        adapter = Mock()
        adapter.read.side_effect = [
            {"sample_at": 1, "motors": {b.JOINTS[0]: {"torque": -1.25}}},
            {"sample_at": 1.1, "state": {"action":"yaw_left","phase":"executing","vyaw":0.2}},
            None,
        ]
        bridge = b.Bridge(adapter, False, lambda: 1.2)
        self.assertEqual(bridge.feedback(), [b"SD1,J,1,1000,FL_hip_joint,-1.25,,,,"])
        self.assertEqual(bridge.feedback(), [b"SD1,T,2,1100,yaw_left,executing,,,0.2,,,,"])
        self.assertFalse(bridge.ready)
        self.assertEqual(bridge.feedback(), [])
        bridge.receive(b"StandUp")
        adapter.execute.assert_not_called()

    def test_heartbeat_lease(self):
        driver = Mock()
        driver.execute.return_value = True
        clock = Mock(return_value=1.)
        bridge = b.Bridge(driver, True, clock)
        bridge.ready, bridge.last_state = True, 1.
        peer = ("127.0.0.1", 12345)
        body = b"Move,0.30,0.00,0.00"
        bridge.receive(body, peer)
        clock.return_value = 1.3
        hb = b"HB,1," + body
        self.assertEqual(bridge.heartbeat(hb,peer), b"HA,1,ACTIVE")
        self.assertEqual(driver.execute.call_count, 2)
        self.assertEqual(bridge.deadline, 1.8)
        self.assertEqual(bridge.heartbeat(hb,peer), b"HA,1,REJECT")
        self.assertEqual(bridge.heartbeat(b"HB,2,StandUp",peer), b"HA,2,REJECT")
        self.assertEqual(bridge.heartbeat(b"HB,2,"+body,None), b"HA,2,REJECT")
        self.assertEqual(driver.execute.call_count, 2)
        bridge.last_state = 1.7
        clock.return_value = 1.81
        bridge.watchdog()
        driver.execute.assert_called_with("StopMove",(),None)
        self.assertTrue(bridge.latched)
        self.assertEqual(bridge.heartbeat(b"HB,3,"+body,peer), b"HA,3,REJECT")
        self.assertEqual(driver.execute.call_count, 3)

    def session(self, port):
        self.app = start.C.QCoreApplication.instance() or start.C.QCoreApplication([])
        session = start.ControlSession(DisconnectedTransport())
        session.control_host = "127.0.0.1"
        session.control_port = port
        self.addCleanup(session.udp_timer.stop)
        return session

    def spin(self, seconds, session):
        until = time.monotonic()+seconds
        while session.udp.running and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(.003)

    def test_timed_loop(self):
        from datetime import datetime
        host = "127.0.0.1"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((host,0))
            port = probe.getsockname()[1]
        session = self.session(port)
        proc = subprocess.Popen([sys.executable, "-B", "-u", str(ROOT/"dog_udp_bridge.py"),
            host,"--bind",host,"--command-port",str(port)], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, encoding="utf-8",env=dict(os.environ,PYTHONIOENCODING="utf-8"))
        try:
            self.assertIn("监听",proc.stdout.readline())
            start.TestsPage._emit_rows(type("Page",(),{"session":session})(),
                (("stand",0,1),("walk",.3,1),("idle",0,1)),2)
            self.spin(7,session)
            self.assertFalse(session.udp.running)
            self.assertEqual(session.udp.mode,"CHECK")
            time.sleep(.1)
        finally:
            proc.terminate()
            log = proc.communicate(timeout=3)[0].splitlines()
        names = [row.split("未执行 ")[-1].split()[0] for row in log]
        self.assertEqual(names,["StandUp","Move","StopMove","BalanceStand"]*2+["StopMove"])
        stamps = [datetime.strptime(row[:23],"%Y-%m-%d %H:%M:%S,%f") for i,row in enumerate(log) if i not in (2,6)]
        durations = [(y-x).total_seconds() for x,y in zip(stamps,stamps[1:])]
        print("UDP step seconds",durations)
        for duration in durations:
            self.assertAlmostEqual(duration,1,delta=.18)

    def test_control_requires_fresh_feedback(self):
        # 只注入控制层回执，不生成设备数据。
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
            peer.bind(("127.0.0.1",0))
            peer.settimeout(.5)
            for status in ("ACTIVE","READONLY","REJECT"):
                session = self.session(peer.getsockname()[1])
                session.schedule_udp((Step("stand",0,1),Step("walk",.3,1)))
                self.assertEqual(peer.recv(256),b"StandUp")
                self.spin(.15,session)
                hb,addr = peer.recvfrom(256)
                seq = hb.decode().split(",")[1]
                peer.sendto(f"HA,{seq},{status}".encode(),addr)
                self.spin(.10,session)
                self.assertFalse(session.udp.running)
                self.assertEqual(session.last_signal["signal"], "StopMove")
                self.assertEqual(peer.recv(256), b"StopMove")

    def test_silence_cancel_and_estop(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
            peer.bind(("127.0.0.1",0))
            peer.settimeout(.1)
            for end in ("timeout","stop","emergency_stop"):
                session = self.session(peer.getsockname()[1])
                session.schedule_udp((Step("walk",.3,1),Step("stand",0,1)))
                self.spin(.65 if end=="timeout" else .16,session)
                if end!="timeout":
                    getattr(session,end)()
                self.assertFalse(session.udp.running)
                msgs=[]
                while True:
                    try:
                        msgs.append(peer.recv(1024))
                    except socket.timeout:
                        break
                self.assertEqual(msgs[0],b"Move,0.30,0.00,0.00")
                self.assertTrue(msgs[1].startswith(b"HB,"))
                self.assertEqual(msgs[-1],b"Damp" if end=="emergency_stop" else b"StopMove")
                self.assertNotIn(b"StandUp",msgs)
                if end=="emergency_stop":
                    with self.assertRaises(ValueError):
                        session.schedule_udp((Step("stand",0,1),))

    def test_rejection(self):
        for data in (b"Move,nan,0,0", b"Move,0,0,inf", b"Move,3,0,0", b"Move,1,1,0",
                     b"StandUp,1", b"SwitchGait,2", b"Move", b"\xff", b"Damp\nMove"):
            with self.assertRaises(ValueError):
                b.parse_command(data)
        for stamp in (-1, 0, 1.1, float("nan")):
            with self.assertRaises(ValueError):
                b.encode_sample({"sample_at":stamp},1,1,0)
        with self.assertRaises(ValueError):
            b.encode_sample({"sample_at":1,"motors":{b.JOINTS[0]:{"current":float("inf")}}},1,1,0)

    def test_interlocks(self):
        adapter = Mock()
        adapter.execute.return_value = True
        adapter.read.return_value = None
        clock = Mock(return_value=1.)
        bridge = b.Bridge(adapter, True, clock)
        move = b"Move,0.30,0.00,0.00"
        bridge.receive(move)
        adapter.execute.assert_not_called()
        self.assertEqual(bridge.feedback(),[])
        bridge.ready, bridge.last_state = True, 1.
        bridge.receive(move)
        adapter.execute.assert_called_with("Move",(.3,0.,0.),b.MOVE_TTL)
        clock.return_value = 1.5
        bridge.watchdog()
        adapter.execute.assert_called_with("StopMove",(),None)
        bridge.receive(b"Damp")
        bridge.receive(move)
        adapter.execute.assert_called_with("Damp",(),None)
        self.assertEqual(adapter.execute.call_count,3)
        bridge = b.Bridge(adapter, True, clock)
        bridge.ready, bridge.last_state = True, 1.5
        bridge.receive(move)
        clock.return_value = 2.1
        bridge.watchdog()
        self.assertTrue(bridge.latched)
        adapter.execute.assert_called_with("StopMove",(),None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
