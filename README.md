<h1 align="center">四足机器狗能量测试管理平台</h1>
<p align="center">SERES Go2 Control · Pending Joint Debug</p>
<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-0.1.11-1565C0">
  <img alt="Windows" src="https://img.shields.io/badge/platform-Windows%20x64-0078D4">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB">
  <img alt="Status" src="https://img.shields.io/badge/status-joint%20debug-orange">
</p>
<p align="center">
  <a href="https://github.com/Zhuayu16/pending-joint-debug/releases/latest">下载 Windows EXE</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#接口约定">接口约定</a> ·
  <a href="#源码运行">源码运行</a>
</p>

![设备总览](docs/images/console-overview.png)

## 项目简介

面向四足机器狗能量与热管理试验的 Windows 上位机，集成设备采集、实时数据展示、单动作控制、组合工况编辑、三维姿态查看和运行记录，为双方接口对齐和联合调试提供控制与测量环境。

| 模块 | 功能 |
| --- | --- |
| 设备总览 | 左前髋绕组温度、壳体温度、电流、UT3200 八通道读数及趋势 |
| 实时遥测 | 运动状态、速度、姿态、电源和关节数据的显示入口 |
| 运动控制 | 直立、待机、前进、快走、后退、侧移、原地旋转及踏步 |
| 测试管理 | 单步及多步用例、参数编辑、循环配置、保存和试跑 |
| 能量测试管理平台 | 机器狗 UDP、UT3200 串口、IRCam RTSP、曲线及 CSV |
| 运行日志 | 本次会话的操作、发送报文、设备反馈及异常，可筛选、导出 |

![热管理监控](docs/images/thermal-monitor.png)

## 快速开始

1. 在 [Releases](https://github.com/Zhuayu16/pending-joint-debug/releases/latest) 下载 `SeresGo2-Control.exe`，双击运行。
2. 点击顶部采集按钮，按实际设备启用机器狗、UT3200 或 IRCam。热像仪地址在「IRCam 设置」中填写。
3. 进入「机器狗控制 / 运动控制」，填写控制端地址和端口，选择动作及参数，点击「发送指令」。
4. 在面板及运行日志核对信号、完整报文和发送结果。接收端同步核对收到的数据。
5. 进入「测试管理」编辑试验步骤，完成接口约定后开展组合工况联调。

## 接口约定

| 数据方向 | 接口 | 当前约定 |
| --- | --- | --- |
| 机器狗 → 上位机 | IPv4 UDP 8080 | UTF-8 逗号分隔文本，依次接收绕组温度、壳体温度、电流 |
| 上位机 → 控制端 | IPv4 UDP 8091（可配置） | SERES-CTRL 命令文本，目标为运动控制页配置的地址 |
| UT3200+ → 上位机 | 串口 9600 8N1 | `FETCH?` 查询温度 |
| PRE203 → 上位机 | RTSP | 热像视频及相机叠加的温度信息 |

### 控制报文

```text
SERES,C,1,CMD_STAND,0
SERES,C,2,CMD_FORWARD,0.30,8
SERES,C,3,CMD_STOP
```

字段依次为固定标识、控制帧标识、序号、命令名及命令参数。速度采用正幅值，两位小数。持续时间单位为秒，0 表示持续执行至停止请求。

| 参数 | 控制命令 |
| --- | --- |
| 持续时间 | `CMD_STAND`、`CMD_IDLE`、`CMD_STEP` |
| 速度、持续时间 | `CMD_FORWARD`、`CMD_FAST`、`CMD_BACK`、`CMD_STRAFE_LEFT`、`CMD_STRAFE_RIGHT`、`CMD_YAW_LEFT`、`CMD_YAW_RIGHT` |
| 无参数 | `CMD_STOP`、`CMD_ESTOP` |

平移速度单位为 m/s，原地转向按 rad/s 对接。接收端动作映射、速度限制、指令受理、执行完成和停稳反馈仍需双方确认。当前组合用例按步骤和循环次数连续发送 UDP 报文，接收端需协商排队与计时机制。软件急停发送停止请求并锁定本机运动操作，设备侧实际停稳需现场确认。

### 热管理接收示例

```text
22.5,21.8,1.25
```

三个字段单位依次为 °C、°C、A。请向上位机实际 IPv4 地址的 8080 端口发送。配置见 [signals_config.json](SeresGo2-Control/saidog/signals_config.json)，组帧见 [control_signals.py](SeresGo2-Control/control_signals.py)。

## 源码运行

建议使用 Python 3.12 x64 和 PySide6，在 PowerShell 中执行。

```powershell
git clone https://github.com/Zhuayu16/pending-joint-debug.git
Set-Location pending-joint-debug
python -m pip install -r .\SeresGo2-Control\requirements.txt
$env:QT_API = 'pyside6'
python .\SeresGo2-Control\start.py
```

### 测试与构建

```powershell
$env:QT_API = 'pyside6'
Push-Location .\SeresGo2-Control
python -m unittest discover -s tests -v
Pop-Location
python -m pip install PyInstaller Pillow
python -m PyInstaller --noconfirm .\SeresGo2-Control\SeresGo2-Control.spec
```

构建产物位于 `dist\SeresGo2-Control.exe`。

## 文件结构

```text
SeresGo2-Control/
├── start.py             # 主窗口、控制会话、UDP 发送
├── pages.py             # 运动控制与测试管理
├── control_signals.py   # 控制命令映射与报文编码
├── motion_control.py    # 动作、试验用例和运行状态
├── appearance.py        # 界面主题
├── graphics.py          # 3D 预览与趋势图
├── saidog/              # 热管理采集、数据中心、监控 UI
├── tests/               # 回归测试
└── SeresGo2-Control.spec
```

详细说明见 [开发文档](SeresGo2-Control/README.md)。

## 联调状态

当前应用版本为 **0.1.11**。源码与 EXE 用于联合调试，实际运动反馈接口及真机动作验收尚待完成。热管理采集模块基于 [SaiDog](https://github.com/ZAGERTECH/SaiDog) 集成，Go2 网格许可见 [LICENSE](SeresGo2-Control/assets/go2/LICENSE)。
