<div align="center">

<img src="SeresGo2-Control/assets/seres-logo.png" width="106" alt="SERES" />

# 四足机器狗能量测试管理平台

**Unitree Go2-W · Motion Control & Thermal Test Workstation**

**ui.15 · Windows x64 · 联合调试版**
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square)](#源码运行)
[![Qt](https://img.shields.io/badge/UI-PySide6-41CD52?style=flat-square)](#源码运行)
[![Tests](https://img.shields.io/badge/Tests-75%20passed-25855B?style=flat-square)](#验证状态)

**[Windows EXE](https://github.com/Zhuayu16/pending-joint-debug/releases/download/ui.15/SeresGo2-Control-ui.15.exe)** · **[机载脚本](dog_udp_bridge.py)** · [机载接口说明](docs/机载运动控制与电机反馈对接说明-ui.15.md) · [源码运行](#源码运行)

</div>

![ui.14 界面参考 · 设备总览](docs/images/ui14-overview.png)

面向轮足机器狗能量与热管理测试的 Windows 上位机。集成运动工况配置、设备姿态和关节反馈、热管理测量、趋势曲线、红外热成像、运行日志和 CSV 数据记录。Windows 与 Ubuntu 仿真或设备控制端可通过同一局域网完成联合调试。

## ui.15 更新内容

本版新增 HB/HA 心跳、按步骤计时和整组循环。请配套使用本目录的 dog_udp_bridge.py。UT3200 支持手动指定端口和刷新列表。自动识别优先尝试上次成功的串口，跳过蓝牙端口。以下界面截图沿用 ui.14。

| 模块 | 功能 |
|---|---|
| **三维模型** | 宇树官方 Go2-W URDF、原始网格、16 关节、旋转 / 滚转 / 缩放、关节拾取 |
| **反馈监测** | 机身 R/P/Y、速度、关节角、角速度、温度、扭矩、电流及有效关节数 |
| **运动控制** | 站立、趴下、待机、恢复、方向速度、停止、软件急停及组合工况管理 |
| **热管理** | 四腿 48 个测点、UT3200+ 八路采集、曲线分组、RTSP 热像及 CSV |
| **工程界面** | 深浅主题、中英文切换、设备状态与执行记录 |

### 界面预览

<table>
<tr>
<td width="50%"><img src="docs/images/ui14-robot.png" alt="运动控制" /><br/><b>运动控制</b></td>
<td width="50%"><img src="docs/images/ui14-tests.png" alt="测试管理" /><br/><b>测试管理</b></td>
</tr>
</table>

![Go2-W 十六关节反馈](docs/images/go2w-feedback-preview.png)

*Go2-W 模型及 16 路回环反馈测试画面。示例读数来自联调测试数据。*

![热管理测量与趋势](docs/images/ui14-thermal.png)

*热管理界面在设备未采集时显示空值，采集后按实际信号更新。*

## 快速开始

1. 从 [ui.15 Release](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui.15) 下载 Windows EXE 和配套机载脚本。
2. Windows 与 Ubuntu / 设备加入同一路由器，确认局域网 IPv4 互通。将 [Ubuntu 联调任务书](docs/Ubuntu端_Go2-W信号联调任务书_ui.15.md) 交给 Ubuntu 端工程师或 AI，实现实际控制器对接。
3. 打开 **机器狗控制 → 运动控制**，填写对方地址、指令端口 8091、反馈端口 8090。单步选择直立和运动工况，发送后观察真实反馈。
4. 如需要热管理数据，开启机器狗采集、UT3200 或 IRCam；在能量测试管理平台查看信号、曲线及 CSV 记录。

软件急停发送 Damp 并锁定本地运动操作，设备端实际停止状态需通过反馈确认。Windows 按步骤时长调度，约每 100 ms 发送 HB。上位机 400 ms 未收到有效回执时取消调度，机载端授权有效期为 500 ms。

## 通信接口

```mermaid
flowchart LR
    subgraph W["Windows · SERES ui.15"]
        A["运动控制 / 测试管理"]
        B["SD1 遥测 / Go2-W URDF"]
        C["热管理 / 曲线 / CSV"]
    end
    subgraph U["Ubuntu · 仿真或设备端"]
        D["UDP 命令桥接"]
        E["Go2-W 运动控制器"]
        F["仿真或设备状态"]
        D --> E
        E --> F
    end
    A -->|"UDP 8091"| D
    F -->|"UDP 8090 · T / J / P"| B
    F -->|"UDP 8080 · 48 fields"| C
    G["UT3200+"] -->|"Serial 9600 · 8N1"| C
    H["IRCam"] -->|"RTSP"| C
```

| 数据方向 | 端口 | 格式 |
|---|---:|---|
| 上位机发送 | UDP 8091（目标） | UTF-8 逗号分隔控制命令 |
| 上位机接收 | UDP 8090（本机） | SD1 周期状态 T、具名电机关节 J、电源 P |
| 上位机接收 | UDP 8080（本机） | 48 项逗号分隔热管理测量 |
| 外部测量 | 串口 / RTSP | UT3200+ FETCH?、热成像视频 |

### 运动命令

| 功能 | 报文示例 |
|---|---|
| 直立 / 趴下 / 待机 | `StandUp` / `StandDown` / `BalanceStand` |
| 恢复站立 | `RecoveryStand` |
| 轮式 / 足式辅助 | `SwitchGait,0` / `SwitchGait,1`（桥接约定） |
| 前进 / 后退 | `Move,0.30,0.00,0.00` / `Move,-0.25,0.00,0.00` |
| 左移 / 左转 | `Move,0.00,0.20,0.00` / `Move,0.00,0.00,0.30` |
| 停止 / 急停 | `StopMove` / `Damp` |

Move 的三个参数依次为机体前向速度 m/s、横向速度 m/s、偏航角速度 rad/s。实际 Go2-W 后端按能力映射。SwitchGait 参数为联合调试约定，需接收端确认。

### 反馈帧

```text
SD1,T,1,1000,cruise,executing,0.30,0,0,0,0,0,0
SD1,J,2,1000,FL_hip_joint,1.2,36.5,0.4,0.40,-0.10
SD1,P,3,1000,29.0,2.1,85
```

T 提供动作、阶段、速度、机身姿态与故障码。J 提供关节名称、力矩、温度、电流、角度和角速度。角和角速度使用 rad、rad/s。热管理按 FL、FR、RL、RR 四腿，每腿髋、大腿、膝、轮毂，每电机绕组温度、壳体温度、电流排序。

完整字段、探测与联调流程参见 [Ubuntu 联调任务书](docs/Ubuntu端_Go2-W信号联调任务书_ui.15.md) 和 [开发接口说明](SeresGo2-Control/README.md)。

## 软件架构

| 层级 | 文件 / 模块 |
|---|---|
| 主界面与任务管理 | `start.py`、`pages.py`、`motion_control.py` |
| 控制与遥测适配 | `control_signals.py`、`seres_udp.py`、`sdk_transport.py` |
| URDF 与渲染 | `go2_model.py`、`go2_render.py`、`graphics.py`、`motor_overlay.py` |
| 热管理业务与 HAL | `saidog/BLL_datahub_v.py`、`saidog/HAL_*.py`、`saidog/UI_main.py` |
| Linux SDK 网关 | `bridge/main.cpp`、`bridge/CMakeLists.txt` |
| 模型及资源 | `go2w_description.urdf`、`go2w_src/dae/`、`SeresGo2-Control/assets/go2w/` |

## 源码运行

Windows · Python 3.12（建议独立 venv 或已有兼容 Conda 环境）。

```powershell
git clone --branch ui.15 https://github.com/Zhuayu16/pending-joint-debug.git
Set-Location pending-joint-debug/SeresGo2-Control
python -m pip install -r requirements.txt
$env:QT_API = 'pyside6'
python start.py
```

构建单文件 EXE。

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --distpath ../dist --workpath ../build/ui15 SeresGo2-Control.spec
```

当前 Go2-W 原始 DAE/STL 来自 [unitree_ros/go2w_description](https://github.com/unitreerobotics/unitree_ros/tree/master/robots/go2w_description)。模型资源及许可证随源码一起提供。资源生成需要 pycollada、trimesh 和 fast-simplification。

## 验证状态

- 75 项源码自动化测试通过，涵盖运动流程、UDP、热采集、窗口与 URDF 运动学。
- 真实 Go2-W 固件控制、网关轮毂索引、热测量及 Windows—Ubuntu 跨机闭环仍需实际联调。SDK 网关 C++ 修改需在目标 Ubuntu 构建验证。
- 当前源码按步骤时长和轮数调度，需配套使用 [机载桥与心跳说明](docs/机载运动控制与电机反馈对接说明-ui.15.md)。旧版 EXE 不支持此心跳。

## 版本记录

| 版本 | 分支 | 发行包 |
|---|---|---|
| **ui.15** | [ui.15](https://github.com/Zhuayu16/pending-joint-debug/tree/ui.15) | [ui.15 Release](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui.15) |
| **ui.14** | [ui.14](https://github.com/Zhuayu16/pending-joint-debug/tree/ui.14) | [Go2-W 联合调试版](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui.14) |
| ui0.6 | [ui0.6](https://github.com/Zhuayu16/pending-joint-debug/tree/ui0.6) | [热管理联合调试版](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui0.6) |
| 0.1.11 | [main](https://github.com/Zhuayu16/pending-joint-debug/tree/main) | [既有版本](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/v0.1.11) |

## 参考项目

- [Unitree SDK2](https://github.com/unitreerobotics/unitree_sdk2)
- [Unitree ROS / Go2-W URDF](https://github.com/unitreerobotics/unitree_ros/tree/master/robots/go2w_description)
- [SaiDog 热管理协作项目](https://github.com/ZAGERTECH/SaiDog)
- [Liquid Glass Design Spec](https://github.com/Duoasa/Liquid-Glass-Design-Spec) · [QuotaView](https://github.com/Duoasa/QuotaView)

---

<div align="center"><sub>SERES · 四足机器狗能量测试管理平台 · ui.15 联合调试</sub></div>
