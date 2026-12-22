# Unitree Go2-W · Ubuntu 信号处理与反馈联调任务书

适用上位机 **SERES 能量管理平台 ui.14 / Windows x64**。对应项目 [Zhuayu16/pending-joint-debug · ui.14](https://github.com/Zhuayu16/pending-joint-debug/tree/ui.14)。

## 1. 交给 Ubuntu 端 AI 的执行指令

将本文放到 Ubuntu 工程目录，交给有本机终端权限的 AI，要求实际执行以下任务。

> 先检测当前 Ubuntu 已有的 Go2-W 仿真环境、SDK、控制器、网络和 Python 解释器。复用现有环境，在独立目录补齐 Windows UDP 控制信号接收、仿真控制适配和反馈发送程序。完成本机运行、异常测试和日志记录。Windows 尚未上线时先完成回环测试。输出实际 IP、端口、启动命令和验收证据。仿真运行、指令解析和反馈数据来源均需实测确认。在仿真域内执行，避免与实物控制服务混接。若现场缺少可运行的 Go2-W 控制器，定位缺项并补齐兼容组件，报告实际未完成部分。

## 2. 系统架构和端口

```text
Windows ui.14                           Ubuntu / Go2-W 仿真
运动控制 ── UTF-8 UDP 指令 ───────────► 8091 监听
                                         │ 解析、调度
                                         ▼
                                     Go2-W 控制器
                                         ↕
                                     物理仿真状态
实时遥测 / URDF ◄── SD1 T/J/P ───────── 本机反馈采集
Windows UDP 8090                         │
热管理采集 ◄── 48 项 CSV ────────────── 热测量适配
Windows UDP 8080
```

| 方向 | 目的端口 | 内容 |
|---|---:|---|
| Windows → Ubuntu | UDP 8091 | 动作与速度指令，目的地址填 Ubuntu IPv4 |
| Ubuntu → Windows | UDP 8090 | SD1 姿态、关节、电源帧，反馈端口可改 |
| Ubuntu → Windows | UDP 8080 | 热管理 48 字段 CSV，Windows 需开启机器狗采集 |

两台机器连接同一路由器。虚拟机优先使用桥接网卡，使用 Ubuntu 来宾机实际 IPv4。若使用 NAT，需在宿主机建立 UDP 8091 到来宾机的端口转发，并核对返回 Windows 的路径。Windows 反馈地址须明确配置，控制报文源端口是临时端口，反馈不可发回该临时端口。

## 3. Ubuntu 环境自动检测

在 Bash 中执行并记录结果。此步骤不修改系统网络、ROS、CUDA 或 Python 全局环境。

```bash
export SERES_BRIDGE_DIR="$HOME/seres-go2w-bridge"
mkdir -p "$SERES_BRIDGE_DIR/logs"
(
  date -Is
  cat /etc/os-release
  uname -m
  systemd-detect-virt || true
  ip -br -4 addr
  ip -4 route
  ss -lunp | grep -E ':(8091|8090|8080)\b' || true
  for x in python3 conda micromamba ros2 colcon gz gazebo; do
    command -v "$x" || true
  done
  command -v conda >/dev/null && conda env list
  ls -d /opt/ros/* 2>/dev/null
  ps -eo pid,comm | grep -Ei 'unitree|go2|mujoco|isaac|gazebo|gzserver|controller' || true
  find "$HOME" /opt /workspace /mnt -maxdepth 5 \
    \( -name .git -o -name .cache -o -name node_modules \) -prune -o \
    \( -iname '*go2w*' -o -iname '*go2-w*' -o -iname '*unitree*' -o -iname '*mujoco*' -o -name pyvenv.cfg -o -name '*.onnx' -o -name '*.pt' \) -print 2>/dev/null | head -150
  python3 - <<'PY'
import sys, importlib.util
print(sys.executable, sys.version)
for name in ('unitree_sdk2py','mujoco','cyclonedds','rclpy','torch','onnxruntime','isaaclab'):
    try:
        spec = importlib.util.find_spec(name)
        print(name, spec.origin if spec else 'missing')
    except Exception as exc:
        print(name, type(exc).__name__)
PY
) 2>&1 | tee "$SERES_BRIDGE_DIR/logs/detect.txt"
```

对候选 Conda/venv 环境使用其实际解释器重复模块探测，读取仿真项目 README、模型文件、控制器配置、策略权重和依赖锁。复用能运行的环境。查到 ROS 2 时在隔离仿真域下执行 `ros2 topic list -t`、`ros2 service list -t`、`ros2 topic info -v <实际话题>`，确认订阅者和类型。查到 DDS 时记录 domain、网卡、话题、消息类型和实际控制进程。

取得 Windows IPv4 后运行 `ip -4 route get <Windows_IP>`，取输出的 src、dev。可用 `ping` 检查基础连通性，但 UDP 以实际收发为准。若 Ubuntu ufw 已开启并阻止报文，按现场地址设置规则，例如 `sudo ufw allow from 192.168.1.20 to any port 8091 proto udp`。在 Windows 防火墙允许 Ubuntu 来源的 UDP 8090、8080 入站。

### 仿真接口选择

- 优先接入现场已经能驱动 Go2-W 的键盘控制、ROS 2 速度/服务或进程内控制器。根据实际接口转换机体速度、姿态、停止、阻尼。
- 如仿真确有 SportClient 高层服务，核对 SDK 初始化网卡与域、服务返回及物理运动。官方 [Go2-W SportClient 示例](https://github.com/unitreerobotics/unitree_sdk2/blob/main/example/go2w/go2w_sport_client.cpp) 可参考。
- [官方 unitree_mujoco](https://github.com/unitreerobotics/unitree_mujoco) 主要支持低层消息。仅有 LowCmd/LowState 时，需要已有与 Go2-W 16 电机匹配的运动控制器（轮足策略或相应控制算法）。普通 12 电机 Go2 策略不能直接作为 Go2-W 16 电机控制器使用。若现场暂时使用 Go2 仿真，明确仅有 12 个腿关节，轮毂反馈留空，并报告差异。
- 核对 URDF/MJCF、关节名称、角度零位、方向、限位、控制频率和实测位姿。仿真内部通信限定在本机或独立 DDS 域，Windows 的 UDP 网卡与仿真控制域可以不同。

## 4. 控制报文（Ubuntu 接收）

IPv4 UDP，一条报文为 UTF-8 字符串，英文逗号分隔，无结束符要求。上位机协议标识 UNITREE-SPORT 不在线上传输。

| 操作 | 报文 | 后端含义 |
|---|---|---|
| 直立 | StandUp | 进入站立 |
| 趴下 | StandDown | 进入趴下 |
| 待机 | BalanceStand | 平衡站立 |
| 恢复 | RecoveryStand | 恢复站立 |
| 轮式 | SwitchGait,0 | 桥接双方约定的轮式选择 |
| 足式辅助 | SwitchGait,1 | 桥接双方约定的足式选择 |
| 前进 | Move,0.30,0.00,0.00 | vx=0.30 m/s |
| 后退 | Move,-0.25,0.00,0.00 | vx<0 |
| 左移 | Move,0.00,0.20,0.00 | vy>0 |
| 右移 | Move,0.00,-0.20,0.00 | vy<0 |
| 左转 | Move,0.00,0.00,0.30 | vyaw>0，rad/s |
| 右转 | Move,0.00,0.00,-0.30 | vyaw<0 |
| 停止 | StopMove | 清除运动目标并停稳 |
| 急停 | Damp | 清除运动目标并转入实际阻尼/停止状态 |

SwitchGait,0/1 是本软件的桥接约定，需要仿真端按实际实现映射。官方 Go2-W 示例中 SwitchGait 调用被注释，不能未经验证宣称设备支持二者。

上位机每次点击发送一次，报文不含时长、序号、心跳。组合工况当前按步批量发送，未传输步骤间隔。首轮联调使用单步点击操作。Ubuntu 应按后端需要周期更新目标速度，并采用本地有限有效期（建议首轮仿真为 1 s）。超时、断连或退出时清零；StopMove/Damp 优先取消速度刷新。Damp 后由 Ubuntu 明确复位，Windows 本地解除急停没有独立复位报文。后续若要持续行走，双方增加心跳或有效期协议。

严格校验报文、来源、参数数量、有限数值和范围。记录原文、时间、来源、后端返回和实际状态。不支持的命令记录失败，不伪造执行反馈。

## 5. SD1 反馈（Ubuntu 发往 Windows UDP 8090）

每帧独立 UDP 数据报，UTF-8 逗号分隔，无字节序或二进制结构要求。所有未获取数值使用空字段，禁止用零冒充缺失读数。序号和时间戳由 Ubuntu 递增记录，Windows 目前主要按本机接收时刻判定有效性。建议 T 帧 10–20 Hz、16 路 J 帧每关节 10–20 Hz、P 帧 1–5 Hz，根据实际控制周期调整。

### T · 周期姿态帧（13 字段）

```text
SD1,T,seq,t_ms,action,phase,vx,vy,vyaw,roll,pitch,yaw,fault
SD1,T,1,1000,cruise,executing,0.30,0,0,0.01,0.02,0.10,0
```

| 字段 | 定义 |
|---|---|
| seq, t_ms | 递增序号、采集时间 ms |
| action | stand、idle、slow、cruise、fast、reverse、strafe_left、strafe_right、turn_left、turn_right、yaw_left、yaw_right、step、stairs_up、stairs_down |
| phase | executing / completed / stopped / failed |
| vx,vy | 机体坐标速度，m/s |
| vyaw | 偏航角速度，rad/s |
| roll,pitch,yaw | 横滚、俯仰、偏航，rad；Windows 自动转为度 |
| fault | 实际故障码，0 表示确认无故障；无法获取则留空 |

T 帧驱动机身姿态与速度显示。连续约 1 秒未收到周期帧后，Windows 判定状态过期。未知动作名称虽可显示，但预览可能采用待机姿态。不要把已发目标速度当作真实速度。

### J · 具名关节帧（10 字段）

```text
SD1,J,2,1000,FL_hip_joint,1.2,36.5,0.4,0.40,-0.10
```

字段顺序为 SD1、J、seq、t_ms、joint、torque、temperature、current、angle、angular_velocity。力矩 N·m，温度 °C，电流 A，角度 rad，角速度 rad/s。温度测点性质与实际设备来源核对。

四腿 FL 左前、FR 右前、RL 左后、RR 右后。每腿四个名称如下，替换 FL 得到其余三个腿，共 16 个，避免按数组下标误映射。

| 关节 | 标准 URDF 名称 |
|---|---|
| 髋关节 | FL_hip_joint |
| 大腿关节 | FL_thigh_joint |
| 膝关节 | FL_calf_joint |
| 轮毂 | FL_foot_joint |

接收端也接受 fl_hip、fl_thigh、fl_knee、fl_wheel 等别名。对于只有角度与角速度的仿真，可发送 `SD1,J,3,1000,FL_hip_joint,,,,0.40,-0.10`。连续 1.5 秒未更新的关节读数视为过期。界面“实时关节角 n / 16”应随有效数据更新；未提供角度的关节用于预览的中性姿态，数值显示空白。仅 J 帧可更新关节，T 帧提供机身姿态。

### P · 电源帧（7 字段）

```text
SD1,P,4,1000,29.0,2.1,85
```

seq、t_ms 后依次为总电压 V、总电流 A、电量 SOC %。仿真无电池模型时留空或暂停 P 帧。不要把估算机械功率直接当作电池电流。

默认 UDP 指令通道不以 A 帧确认执行，接收端允许 A 帧但不会将其作为动作完成依据。联调以 T/J 的实测数据和仿真状态为准。

## 6. 热管理反馈（另一路 UDP 8080）

Windows 点击“机器狗开始采集”后监听本机 8080。每包恰好 48 个逗号分隔字段，索引从零开始。禁止添加帧头、序号、单位或时间戳。

| 腿位 | 字段范围 | 内部顺序 |
|---|---|---|
| FL | 0–11 | 髋、大腿、膝、轮毂 |
| FR | 12–23 | 同上 |
| RL | 24–35 | 同上 |
| RR | 36–47 | 同上 |

每个电机占三个字段，依次为绕组温度 °C、壳体温度 °C、电流 A。应按 Windows 的 `saidog/signals_config.json` 实际配置确认字段顺序。仿真缺少热模型时可暂不发送此通道，实际存在的字段可按原位置发送；空字段保留占位。如果最后一项缺失，可附加一个尾逗号使空字段保留下来（接收端会剔除一个尾部空项）。不得用力矩代替电流或者用假温度作为实测结果。独立的合成数据测试模式必须明确标注，使用完成后退出。

## 7. 实际补全的 Ubuntu 工程

在 `~/seres-go2w-bridge/` 创建并运行以下内容。AI 根据第 3 节查到的实际接口完成后端；使用已有项目时可调用其入口。

| 文件 | 用途 |
|---|---|
| detect.sh | 环境、网络、模型、依赖检测 |
| config.toml | Windows IP、UDP 端口、仿真后端、控制周期、指令限时 |
| bridge.py | UDP 8091 接收，白名单、严格解析、指令队列、停止调度 |
| adapter.py | 对接实际 Go2-W 仿真控制器，从真实状态获得机身和关节读数 |
| feedback.py | 周期发送 T/J/P、可选 48 字段热数据 |
| start.sh / stop.sh | 启动、检查就绪、正常停止本工程 |
| tests/ | 解析、映射、超时、异常输入、反馈字段检查 |
| logs/联调结果.md | 实测结果、状态日志、截图及使用说明 |

先实现只收包模式，再实现仿真模式。接收线程和可能阻塞的后端调用分离。反馈使用仿真实际采集状态而非发送命令推导值。序号、接收和执行时间按日志记录。失败时停止更新速度并保持可诊断。

### 本机只收包探针

关闭正式桥接器后运行以下探针，记录 Windows 发来的报文。Ctrl+C 后启动正式程序。

```bash
python3 -u - <<'PY'
import socket,datetime
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
    s.bind(('0.0.0.0',8091))
    print('UDP 8091 ready')
    while True:
        data,peer=s.recvfrom(65535)
        print(datetime.datetime.now().isoformat(),peer,repr(data[:128]))
PY
```

### 独立反馈通路检查（测试数据）

在 Windows 尚未控制实物时，可用以下测试发包器验证三维模型和读数显示。将命令中的 IP 换成 Windows 地址。脚本只发送明确的合成数据，不发送运动控制。真实运行必须换为仿真状态采集。

```bash
python3 - 192.168.1.20 <<'PY'
import sys,socket,time,math
host=sys.argv[1]
seq=0
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
    start=time.monotonic()
    while time.monotonic()-start < 10:
        elapsed=time.monotonic()-start
        stamp=int(time.time()*1000)
        seq+=1
        t=f'SD1,T,{seq},{stamp},stand,completed,0,0,0,0,0,{0.06*math.sin(elapsed):.4f},0'
        s.sendto(t.encode(),(host,8090))
        for leg in ('FL','FR','RL','RR'):
            for axis,angle in [('hip',0.0),('thigh',0.67+0.06*math.sin(elapsed)),('calf',-1.30),('foot',0.0)]:
                seq+=1
                line=f'SD1,J,{seq},{stamp},{leg}_{axis}_joint,,,,{angle:.4f},0'
                s.sendto(line.encode(),(host,8090))
        time.sleep(.1)
print('SYNTHETIC TEST FINISHED')
PY
```

预期 Windows 中出现实时关节角 16/16，模型轻微转动并改变大腿角度，温度/扭矩/电流保持空白。脚本结束后反馈超时，读数失效。若显示 12/16 或个别方向反常，核对关节名称与仿真零位方向。

## 8. 联调验收

1. Windows 与 Ubuntu 接入同一路由器。Windows 打开 ui.14，“机器狗控制 → 运动控制”填写 Ubuntu 地址、指令端口 8091、反馈端口 8090，确认本机反馈监听已启动。
2. Ubuntu 先绕过桥接器直接调用本机仿真控制器，完成站立、0.15 m/s 短时前进和停止。记录真实机体位姿变化。
3. Windows 点直立，再点前进，确认 Ubuntu 收包和真实仿真前进，点停止后记录速度归零。继续验证后退、左右转及侧移。
4. Ubuntu 发真实 T/J 帧，检查 Windows 姿态、速度、关节角和角速度。轮毂转动应对应 wheel/foot 关节。验证关节角 16/16 和超时失效。
5. 若具备热测量来源，Windows 开启机器狗采集，检查温度、电流、正确腿位和 CSV；没有热模型则记录“不支持”。
6. 验证非法值、非授权来源、断连限时停止、Damp 锁定与程序退出停止。验证过程仅在仿真域运行。

在 `logs/联调结果.md` 记录 Windows IP、Ubuntu IP、监听端口、仿真名称和版本、实际解释器、启动命令、接口与控制器名称及每项结果（通过/失败/未测）。交付真实收包日志、仿真运动记录和上位机截图。

## 9. 上位机源码入口

- [control_signals.py（发送命令）](https://github.com/Zhuayu16/pending-joint-debug/blob/ui.14/SeresGo2-Control/control_signals.py)
- [seres_udp.py（SD1 反馈解析）](https://github.com/Zhuayu16/pending-joint-debug/blob/ui.14/SeresGo2-Control/seres_udp.py)
- [go2_model.py（URDF 姿态与关节映射）](https://github.com/Zhuayu16/pending-joint-debug/blob/ui.14/SeresGo2-Control/go2_model.py)
- [signals_config.json（热管理测点次序）](https://github.com/Zhuayu16/pending-joint-debug/blob/ui.14/SeresGo2-Control/saidog/signals_config.json)
