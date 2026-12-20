"""Panel-click control signals sent over UDP.

The control path is UDP. Thermal measurements stay on UDP 8080 and are receive-only.
Command datagrams go to the dog address and command port, default 8091.
"""

from motion_control import Step

PROTOCOL = "SERES-CTRL"
COMMAND_PORT = 8091
THERMAL_PORT = 8080

WALK_SIGNALS = {
    "straight": "CMD_FORWARD",
    "fast": "CMD_FAST",
    "reverse": "CMD_BACK",
    "left": "CMD_STRAFE_LEFT",
    "right": "CMD_STRAFE_RIGHT",
    "yaw_left": "CMD_YAW_LEFT",
    "yaw_right": "CMD_YAW_RIGHT",
    "in_place": "CMD_STEP",
}
MODE_SIGNALS = {
    "stand": "CMD_STAND",
    "idle": "CMD_IDLE",
}
SIGNAL_NAMES = {
    "CMD_STAND": "直立",
    "CMD_IDLE": "待机",
    "CMD_FORWARD": "前进",
    "CMD_FAST": "快走",
    "CMD_BACK": "后退",
    "CMD_STRAFE_LEFT": "左移",
    "CMD_STRAFE_RIGHT": "右移",
    "CMD_YAW_LEFT": "原地左转",
    "CMD_YAW_RIGHT": "原地右转",
    "CMD_STEP": "原地踏步",
    "CMD_STOP": "停止",
    "CMD_ESTOP": "急停",
}


def signal_for_step(step: Step, limited: bool):
    """Return (signal name, fields) for one panel action. None means this click has no docking signal."""
    duration = str(step.duration if limited else 0)
    if step.mode in MODE_SIGNALS:
        return MODE_SIGNALS[step.mode], (duration,)
    if step.mode == "walk" and step.gait in WALK_SIGNALS:
        speed = f"{step.speed:.2f}"
        if step.gait == "in_place":
            return WALK_SIGNALS[step.gait], (duration,)
        return WALK_SIGNALS[step.gait], (speed, duration)
    return None


def packet(seq: int, signal: str, fields=()):
    if type(seq) is not int or not 1 <= seq <= 0xFFFFFFFF:
        raise ValueError("指令序号无效")
    if signal not in SIGNAL_NAMES:
        raise ValueError("未知控制信号")
    return ",".join(("SERES", "C", str(seq), signal, *fields))


def interface_text(host: str, port: int) -> str:
    target = host.strip() or "机器狗地址"
    return f"{PROTOCOL} · UDP · 上位机发往 {target}:{port}"
