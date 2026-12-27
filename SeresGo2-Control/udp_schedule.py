"""ui.15 UDP 工况时钟。由 Qt 主线程驱动，独立于 SDK Runner。"""
import ipaddress
import socket
from time import monotonic

from control_signals import packet, signal_for_step

HEARTBEAT = 0.1
TIMEOUT = 0.4


class UdpSchedule:
    def __init__(self, report, feedback_ok, clock=monotonic):
        self.report, self.feedback_ok, self.clock = report, feedback_ok, clock
        self.sock = None
        self.message = ""
        self.serial = 0

    @property
    def running(self):
        return self.sock is not None

    def start(self, steps, repeat, host, port, limited=True):
        if self.running:
            raise ValueError("请先停止当前工况")
        try:
            ip = ipaddress.IPv4Address(host)
        except ValueError:
            raise ValueError("请填写机器狗的 IPv4 地址") from None
        if ip.is_unspecified or ip.is_multicast or int(ip) == 0xffffffff or not 1 <= port <= 65535 or port == 8080:
            raise ValueError("指令地址或端口无效")
        if not 1 <= len(steps) <= 30 or not 1 <= repeat <= 20:
            raise ValueError("工况步数或循环次数无效")
        plan = []
        for i, step in enumerate(steps, 1):
            mapped = signal_for_step(step, True)
            if not mapped:
                raise ValueError(f"第 {i} 步没有对应的 UDP 指令")
            plan.append((packet(*mapped), step.duration if limited else float("inf")))
        self.plan, self.repeat, self.index = plan, repeat, 0
        self.target = (str(ip), port)
        self.mode = None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setblocking(False)
            self.sock.connect(self.target)
            self._begin(self.clock())
        except OSError as exc:
            self.finish("启动失败")
            raise ValueError(f"UDP 启动失败：{exc}") from exc

    def _write(self, body):
        self.sock.send(body.encode("ascii"))
        self.report(body, self.target, True, "UDP 已发送，设备执行待确认")

    def _begin(self, now):
        self.body, duration = self.plan[self.index % len(self.plan)]
        self._write(self.body)
        self.end = now + duration
        self.last_reply = now
        self.next_beat = now + HEARTBEAT
        self.pending = {}
        self.acked = 0
        self.message = self.progress(now)

    def progress(self, now):
        size = len(self.plan)
        mode = {None: "等待心跳", "CHECK": "仅核对，未执行", "ACTIVE": "底层已受理"}[self.mode]
        left = f"剩余 {max(0, self.end-now):.1f} s" if self.end != float("inf") else "手动停止"
        return f"{mode} · 第 {self.index//size+1}/{self.repeat} 轮 · 第 {self.index%size+1}/{size} 步 · {self.body} · {left}"

    def finish(self, reason, stop="StopMove"):
        if not self.running:
            return
        self.message = reason
        try:
            self._write(stop)
        except OSError as exc:
            self.message += f" · {stop} 发送失败：{exc}"
            self.report(stop, self.target, False, self.message)
        finally:
            self.sock.close()
            self.sock = None

    def tick(self):
        if not self.running:
            return
        now = self.clock()
        try:
            if now - self.last_reply >= TIMEOUT:
                return self.finish("心跳超时，已取消后续步骤")
            for _ in range(16):
                try:
                    response = self.sock.recv(256)
                except BlockingIOError:
                    break
                fields = response.decode("ascii", "replace").split(",")
                if len(fields) != 3 or fields[0] != "HA":
                    continue
                item = self.pending.pop(fields[1], None)
                if item is None or item[0] <= self.acked or now - item[1] >= TIMEOUT:
                    continue
                self.acked, self.last_reply = item
                mode = fields[2]
                if mode not in ("ACTIVE", "CHECK") or self.mode not in (None, mode):
                    return self.finish("机载端只读、拒绝指令或模式改变，调度终止")
                self.mode = mode
            if self.mode == "ACTIVE" and not self.feedback_ok(self.target[0], now):
                return self.finish("运动反馈缺失、超时或故障，调度终止")
            if now >= self.end:
                if not self.acked:
                    return self.finish("本步没有收到回执，调度终止")
                self.index += 1
                if self.index >= len(self.plan) * self.repeat:
                    return self.finish("仅核对结束，未执行" if self.mode == "CHECK" else "调度结束，停止待确认")
                if self.body.startswith("Move,"):
                    self._write("StopMove")
                self._begin(now)
                return
            if now >= self.next_beat:
                self.serial += 1
                self.pending[str(self.serial)] = (self.serial, now)
                self.pending = {k:v for k,v in self.pending.items() if now-v[1] < TIMEOUT}
                self.sock.send(f"HB,{self.serial},{self.body}".encode("ascii"))
                self.next_beat = now + HEARTBEAT
            self.message = self.progress(now)
        except OSError as exc:
            self.finish(f"UDP 通信中断：{exc}")
