"""Panel control signals.

Receive measurements follow the official SERES repository: UDP 8080 and
signals_config.json. The official repository does not define motion commands,
so motion command names follow the Go2-W SportClient example. SwitchGait
is an application bridge convention; its mode values require peer agreement.
"""

from motion_control import Step

PROTOCOL = "UNITREE-SPORT"
COMMAND_PORT = 8091
THERMAL_PORT = 8080

WALK_LABELS = {
    "straight": "前进",
    "fast": "快走",
    "reverse": "后退",
    "left": "左移",
    "right": "右移",
    "yaw_left": "原地左转",
    "yaw_right": "原地右转",
}
SIGNAL_NAMES = {
    "StandUp": "直立",
    "StandDown": "趴下",
    "BalanceStand": "待机",
    "RecoveryStand": "恢复站立",
    "SwitchGait": "切换步态",
    "Move": "速度控制",
    "StopMove": "停止",
    "Damp": "急停",
}


def signal_for_step(step: Step, limited: bool):
    """Return (Unitree API name, fields). None means this click has no mapped command."""
    del limited
    if step.mode == "stand":
        return "StandUp", ()
    if step.mode == "crouch":
        return "StandDown", ()
    if step.mode == "idle":
        return "BalanceStand", ()
    if step.mode == "recover":
        return "RecoveryStand", ()
    if step.mode == "wheel":
        return "SwitchGait", ("0",)
    if step.mode == "limb":
        return "SwitchGait", ("1",)
    if step.mode != "walk" or step.gait not in WALK_LABELS:
        return None
    speed = float(step.speed)
    vx = vy = vyaw = 0.0
    if step.gait in ("straight", "fast"):
        vx = speed
    elif step.gait == "reverse":
        vx = -speed
    elif step.gait == "left":
        vy = speed
    elif step.gait == "right":
        vy = -speed
    elif step.gait == "yaw_left":
        vyaw = speed
    elif step.gait == "yaw_right":
        vyaw = -speed
    return "Move", (f"{vx:.2f}", f"{vy:.2f}", f"{vyaw:.2f}")


def packet(signal: str, fields=()):
    if signal not in SIGNAL_NAMES:
        raise ValueError("未知控制信号")
    if signal == "Move" and len(fields) != 3:
        raise ValueError("Move 需要 vx、vy、vyaw")
    if signal == "SwitchGait" and (len(fields) != 1 or fields[0] not in ("0", "1")):
        raise ValueError("SwitchGait 需要 0 或 1")
    if signal not in ("Move", "SwitchGait") and fields:
        raise ValueError("该指令没有参数")
    return ",".join((signal, *fields))


def interface_text(host: str, port: int) -> str:
    target = host.strip() or "机器狗地址"
    return f"{PROTOCOL} · UDP · 指令发往 {target}:{port}"
