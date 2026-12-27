#!/usr/bin/env python3
"""ui.15 机载 UDP 桥。无适配器时仅检查报文，不执行、不产生反馈。"""
from __future__ import annotations

import argparse
import importlib
import ipaddress
import logging
import math
import re
import select
import socket
import time

COMMAND_PORT, FEEDBACK_PORT = 8091, 8090
JOINTS = tuple(f"{leg}_{joint}_joint" for leg in ("FL", "FR", "RL", "RR")
               for joint in ("hip", "thigh", "calf", "foot"))
NO_ARGS = {"StandUp", "StandDown", "BalanceStand", "RecoveryStand", "StopMove", "Damp"}
ACTIONS = {"stand", "idle", "slow", "cruise", "fast", "reverse", "strafe_left",
           "strafe_right", "turn_left", "turn_right", "yaw_left", "yaw_right",
           "step", "stairs_up", "stairs_down"}
PHASES = {"executing", "completed", "stopped", "failed"}
MOTION = ("vx", "vy", "vyaw", "roll", "pitch", "yaw")
MOTOR = ("torque", "temperature", "current", "angle", "angular_velocity")
MAX_AGE = 0.5  # 本机单调时钟，秒
MOVE_TTL = 0.5  # 单包最长授权时间，底层也必须独立执行超时停止


def parse_command(data):
    if not 0 < len(data) <= 128:
        raise ValueError("指令长度无效")
    name, *args = data.decode("ascii").split(",")
    if name in NO_ARGS and not args:
        return name, ()
    if name == "SwitchGait" and args in (["0"], ["1"]):
        return name, (int(args[0]),)
    if name == "Move" and len(args) == 3:
        if all(re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", x) for x in args):
            values = tuple(float(x) for x in args)
            # ui.15 控制面板一次只发送一个方向，硬件限值另由适配器检查。
            if sum(v != 0 for v in values) <= 1 and all(abs(v) <= 2 for v in values):
                return name, values
    raise ValueError("不支持的命令或参数")


def number(value):
    if value is None:
        return ""
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("无效测量值")
    return str(value)


def encode_sample(sample, seq, now, previous):
    """仅编码同一采样时刻的新数据。缺测值留空，缺测关节不发。"""
    stamp = sample["sample_at"]
    if (type(stamp) not in (int, float) or not 0 <= now - stamp <= MAX_AGE
            or stamp <= previous):
        raise ValueError("过期、重复或未来时间戳")
    frames = []

    def append(kind, *fields):
        frames.append(",".join(("SD1", kind, str(seq + len(frames)),
                                str(int(stamp * 1000)), *fields)).encode("ascii"))

    state = sample.get("state")
    if state is not None:
        if state["action"] not in ACTIONS or state["phase"] not in PHASES:
            raise ValueError("动作或阶段未映射到 ui.15")
        fault = state.get("fault")
        if fault is not None and type(fault) is not int:
            raise ValueError("故障码须为整数")
        append("T", state["action"], state["phase"],
               *(number(state.get(k)) for k in MOTION), number(fault))
    for joint, motor in sample.get("motors", {}).items():
        if joint not in JOINTS:
            raise ValueError(f"未知关节 {joint!r}")
        values = [number(motor.get(k)) for k in MOTOR]
        if any(values):
            append("J", joint, *values)
    return frames


class Bridge:
    def __init__(self, adapter=None, control=False, clock=time.monotonic):
        self.adapter = adapter
        self.control = control
        self.clock = clock
        self.last_sample = self.last_state = -math.inf
        self.ready = self.active = self.latched = False
        self.deadline = math.inf
        self.seq = 1
        self.owner = self.command = None
        self.heartbeat_seq = 0

    def stop(self, reason):
        self.ready = False
        self.latched = True
        self.command = None
        logging.warning("控制锁定：%s", reason)
        if self.control and self.active:
            self.dispatch("StopMove", ())

    def dispatch(self, name, args):
        if name == "Damp":
            self.latched = True
        stopping = name in ("Damp", "StopMove")
        if not stopping or name == "Damp":
            self.active = True
        ttl = MOVE_TTL if name == "Move" else None
        deadline = math.inf if stopping else self.clock() + MOVE_TTL
        if self.adapter.execute(name, args, ttl) is not True:
            raise RuntimeError(f"底层未接受 {name}")
        self.active = not stopping
        self.deadline = deadline
        if stopping:
            self.command = None
        logging.info("底层已受理 %s，执行结果以实测反馈为准", name)

    def watchdog(self):
        now = self.clock()
        if self.active and now - self.last_state > MAX_AGE:
            self.stop("运动状态反馈超时")
        elif now >= self.deadline:
            self.stop("上位机心跳超时")

    def heartbeat(self, data, peer):
        # 仅续期当前来源、当前动作，不能凭心跳启动或解除锁定。
        match = re.fullmatch(rb"HB,([1-9][0-9]{0,17}),([^\r\n]{1,128})", data)
        if not match:
            return None
        seq, body = match.groups()
        self.watchdog()
        status = b"REJECT"
        if peer == self.owner and self.command == body and int(seq) > self.heartbeat_seq:
            self.heartbeat_seq = int(seq)
            if not self.control:
                status = b"CHECK" if self.adapter is None else b"READONLY"
            elif self.active and self.ready and not self.latched:
                now = self.clock()
                name, args = parse_command(body)
                if name == "Move" and self.adapter.execute(name, args, MOVE_TTL) is not True:
                    raise RuntimeError("底层未接受速度续期")
                self.deadline = now + MOVE_TTL
                status = b"ACTIVE"
        return b"HA," + seq + b"," + status

    def receive(self, data, peer=None):
        try:
            name, args = parse_command(data)
        except ValueError as exc:
            logging.warning("丢弃指令 %r：%s", data[:128], exc)
            return
        if not self.control:
            self.owner, self.command = peer, data if name not in ("Damp", "StopMove") else None
            self.heartbeat_seq = 0
            logging.info("仅核对，未执行 %s %s", name, args)
            return
        if name not in ("Damp", "StopMove"):
            self.watchdog()
            if self.latched or not self.ready or self.clock() - self.last_state > MAX_AGE:
                logging.warning("未执行 %s：锁定或缺少新鲜、无故障的运动反馈", name)
                return
            if self.active and self.owner != peer:
                logging.warning("已有其他控制连接")
                return
            if self.active and self.command and self.command.startswith(b"Move,") and name != "Move":
                logging.warning("先停止 Move，再切换姿态或步态")
                return
        self.dispatch(name, args)
        if self.active:
            if peer != self.owner:
                self.heartbeat_seq = 0
            self.owner, self.command = peer, data

    def feedback(self):
        sample = self.adapter.read()
        self.watchdog()  # read 不应阻塞，返回后再次核查上一次授权
        if sample is None:
            return []
        frames = encode_sample(sample, self.seq, self.clock(), self.last_sample)
        self.last_sample = sample["sample_at"]
        self.seq += len(frames)
        state = sample.get("state")
        if state is not None:
            self.last_state = self.last_sample
            self.ready = state.get("fault") == 0 and state["phase"] != "failed"
            if not self.ready and self.active:
                self.stop("设备故障或状态不可确认")
        return frames


def serve(args, adapter):
    bridge = Bridge(adapter, args.control)
    target = (args.windows_ip, args.feedback_port)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((args.bind, args.command_port))
        logging.info("监听 %s；仅接受 %s；模式：%s", sock.getsockname(), args.windows_ip,
                     "控制" if args.control else "只读" if adapter else "仅核对指令，无反馈")
        next_read = 0.0
        try:
            while True:
                bridge.watchdog()
                now = time.monotonic()
                if adapter is not None and now >= next_read:
                    next_read = now + args.interval
                    for frame in bridge.feedback():
                        sock.sendto(frame, target)
                if select.select([sock], [], [], 0.02)[0]:
                    data, peer = sock.recvfrom(65535)
                    if peer[0] == args.windows_ip:
                        if data.startswith(b"HB,"):
                            response = bridge.heartbeat(data, peer)
                            if response:
                                sock.sendto(response, peer)
                        else:
                            bridge.receive(data, peer)
        finally:
            if bridge.active:
                bridge.stop("程序退出")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("windows_ip", type=ipaddress.IPv4Address)
    p.add_argument("--bind", type=ipaddress.IPv4Address, default="0.0.0.0")
    p.add_argument("--command-port", type=int, default=COMMAND_PORT)
    p.add_argument("--feedback-port", type=int, default=FEEDBACK_PORT)
    p.add_argument("--interval", type=float, default=0.05, help="读取周期，秒")
    p.add_argument("--adapter", help="厂商适配模块名，须提供 open_robot(control=...)")
    p.add_argument("--control", action="store_true", help="显式允许调用底层运动接口")
    args = p.parse_args()
    if (args.windows_ip.is_unspecified or args.windows_ip.is_multicast
            or int(args.windows_ip) == 0xffffffff):
        p.error("请指定上位机单播 IPv4 地址")
    args.windows_ip, args.bind = str(args.windows_ip), str(args.bind)
    ports = {args.command_port, args.feedback_port}
    if len(ports) != 2 or not all(1 <= port <= 65535 and port != 8080 for port in ports):
        p.error("指令与反馈须使用不同有效端口，8080 已保留")
    if not 0.02 <= args.interval <= 0.2:
        p.error("读取周期须为 0.02 至 0.2 秒")
    if args.control and not args.adapter:
        p.error("未提供底层适配器，禁止控制")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    adapter = None
    try:
        if args.adapter:
            adapter = importlib.import_module(args.adapter).open_robot(control=args.control)
            if not callable(getattr(adapter, "read", None)) or not callable(getattr(adapter, "close", None)):
                raise RuntimeError("适配器缺少 read 或 close")
            if args.control and (getattr(adapter, "supports_motion_timeout", False) is not True
                                 or not callable(getattr(adapter, "execute", None))):
                raise RuntimeError("缺少控制接口或独立的底层运动超时保护")
        serve(args, adapter)
    except KeyboardInterrupt:
        logging.info("退出桥接")
    finally:
        if callable(getattr(adapter, "close", None)):
            adapter.close()


if __name__ == "__main__":
    main()
