<div align="center">

<img src="SeresGo2-Control/assets/seres-logo.png" alt="SERES" width="110" />

# 四足机器狗能量测试管理平台

**SERES GO2 / Windows 控制与热管理工作站**

[![UI version](https://img.shields.io/badge/UI-ui0.6-5C94FA?style=flat-square)](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui0.6)
[![Windows](https://img.shields.io/badge/Windows-x64-0078D4?style=flat-square)](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui0.6)
[![Python](https://img.shields.io/badge/Python-3.12-3675A9?style=flat-square)](#从源码运行)
[![Qt](https://img.shields.io/badge/GUI-PySide6-41CD52?style=flat-square)](#软件架构)
[![Release](https://img.shields.io/badge/Release-联合调试-orange?style=flat-square)](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui0.6)

**[下载 Windows EXE](https://github.com/Zhuayu16/pending-joint-debug/releases/download/ui0.6/SeresGo2-Control-ui0.6.exe)** ·
[快速开始](#快速开始) · [接口说明](#接口说明) · [源码运行](#从源码运行)

</div>

![ui0.6 设备总览](docs/images/ui06-overview.png)

> **ui0.6 联合调试版**
>
> 面向机器狗能量与热管理试验，集中提供运动控制命令、测量数据采集、趋势分析、三维模型、测试用例管理和运行记录。实际运动执行及反馈接口仍需与设备控制端完成联合调试。

## 版本与下载

| 版本 | 分支 | 发行包 | 用途 |
|---|---|---|---|
| **ui0.6** | [ui0.6](https://github.com/Zhuayu16/pending-joint-debug/tree/ui0.6) | [ui0.6 Release](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui0.6) | 新界面与 48 路机器狗测点联合调试 |
| 0.1.11 | [main](https://github.com/Zhuayu16/pending-joint-debug/tree/main) | [v0.1.11 Release](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/v0.1.11) | 既有联调版本 |

两个版本具有各自的应用数据目录。ui0.6 在 Windows 当前用户目录中使用 `SERES-Go2/ControlDesk-ui0.6` 保存配置、用例及 CSV。

## 功能概览

| 工作区 | 主要能力 |
|---|---|
| **设备总览** | 绕组温度、壳体温度、电流、UT3200 通道趋势、有效读数及三维姿态 |
| **实时遥测** | 速度、姿态、状态、电源及关节反馈显示入口 |
| **运动控制** | 直立、待机、前进、快走、后退、横移、原地转向和自定义速度指令 |
| **测试管理** | 15 个预设工况，支持步骤编辑、速度和计划时间设置、循环及用例持久化 |
| **能量测试管理** | 48 个机器狗测点、8 路 UT3200、PRE203 热像视频、曲线筛选和 CSV |
| **运行日志** | 记录会话、命令报文、结果与异常，支持筛选和 CSV 导出 |
| **全局控制** | 全局停止、软件急停、主题切换与中英界面切换 |

## 界面展示

### 能量测试管理平台

![ui0.6 热管理仪表台](docs/images/ui06-thermal.png)

- 四条腿分别组织髋、大腿、膝及轮毂电机的绕组温度、壳体温度与电流。
- UT3200 八通道独立显示，并统计有效读数。
- 趋势按腿位或 UT3200 切换，支持搜索测点、自定义曲线及 1 / 5 / 10 / 60 分钟时间窗。
- 独立曲线图例、热像视频和设备状态区支持在同一页面观察。

<details>
<summary><strong>运动控制与测试管理</strong></summary>

![运动控制](docs/images/ui06-robot.png)

![测试管理](docs/images/ui06-tests.png)

</details>

<details>
<summary><strong>浅色模式</strong></summary>

![浅色热管理界面](docs/images/ui06-thermal-light.png)

</details>

## 快速开始

1. 从 [ui0.6 Release](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui0.6) 下载 `SeresGo2-Control-ui0.6.exe`。
2. 在 Windows x64 上双击运行。该发行包为单文件应用。
3. 点击顶部「机器狗开始采集」「UT3200开始采集」或「IRCam开始采集」，依实际设备配置启用对应通道。
4. 进入「机器狗控制 → 运动控制」，填写对方控制程序 IP 和端口，选择动作并查看待发报文。
5. 结合接收端日志进行命令、参数、状态回执和执行时序核对。
6. 在能量测试管理界面开启 CSV 记录，按计划进行数据采集。

所有示例截图均为未连接设备的实际程序界面。数据缺测时显示 `—`。

## 接口说明

以下为 ui0.6 默认 UDP 对接路径的实际约定，可供控制端开发人员实现接收与映射。

### 上位机发送控制命令

| 项目 | 约定 |
|---|---|
| 方向 | 上位机 → 赛力斯控制端 |
| 传输 | IPv4 UDP，默认目标端口 **8091**（可配置） |
| 编码 | UTF-8，英文逗号分隔，每条命令独占一个数据报 |
| 接口标识 | `UNITREE-SPORT` |
| 控制函数 | `StandUp`、`BalanceStand`、`Move`、`StopMove`、`Damp` |

```text
StandUp
Move,0.30,0.00,0.00
Move,-0.25,0.00,0.00
StopMove
Damp
```

命令名及三轴速度参数参考 Unitree SportClient。接收端需要将 UDP 文本映射到对应控制函数。

| 参数 | 单位 | 本程序采用的约定 |
|---|---|---|
| `vx` | m/s | 正向前，负向后 |
| `vy` | m/s | 正向左，负向右 |
| `vyaw` | rad/s | 正向左转，负向右转 |

默认发送路径的报文不包含旧版帧头、序号或持续时间字段。组合工况按步骤及循环次数连续发送，设备端执行时序、实机速度限制、受理回执和停稳确认留待联合调试。软件急停发送 Damp 并锁定本机运动操作。

### 上位机接收测量信号

| 数据 | 接入方式 | 配置 |
|---|---|---|
| 机器狗温度与电流 | UDP | 本机监听 `0.0.0.0:8080`，48 个逗号分隔数值字段 |
| UT3200+ | 串口 | 9600 8N1，`FETCH?` 查询 8 通道 |
| PRE203 | RTSP | 热像视频，通过 IRCam 设置配置地址 |

机器狗 UDP 测点按以下下标排列。

| 位置 | 字段下标 | 每条腿的排列 |
|---|---:|---|
| 左前腿 | 0–11 | 髋、大腿、膝、轮毂电机 |
| 右前腿 | 12–23 | 每个电机依次为绕组温度、壳体温度、电流 |
| 左后腿 | 24–35 | 同上 |
| 右后腿 | 36–47 | 同上 |

字段单位依次为 °C、°C、A。完整顺序、信号 ID、启用状态及显示格式见 [signals_config.json](SeresGo2-Control/saidog/signals_config.json)。已配置的 48 路测点与实际可供回传的数据范围需在设备端核对；速度、姿态、力矩和动作反馈需要独立对接。

## 软件架构

```mermaid
flowchart LR
    UI["PySide6 工作区"] --> CTRL["工况与运动控制"]
    CTRL --> ENC["命令映射与编码"]
    ENC --> UDP["UDP 8091 控制端"]
    DOG["UDP 8080 测量数据"] --> HUB["线程安全 DataHub"]
    UT["UT3200 串口"] --> HUB
    CAM["PRE203 RTSP"] --> VIDEO["热像视频"]
    HUB --> DASH["读数与趋势"]
    HUB --> CSV["CSV 记录"]
    DASH --> UI
    VIDEO --> UI
    CTRL --> LOG["会话日志"]
    HUB --> LOG
```

| 层级 | 模块 |
|---|---|
| UI | PySide6 / QtPy，Matplotlib 趋势图，OpenGL 与兼容模型渲染 |
| 业务 | 工况编辑、控制会话、命令编码、日志、设备状态 |
| 数据 | SaiDog DataHub、采样缓存、温度报警、CSV |
| HAL | Python socket、pySerial、OpenCV FFmpeg RTSP |

## 从源码运行

建议使用 Python 3.12 x64。PowerShell 中执行：

```powershell
git clone --branch ui0.6 --single-branch https://github.com/Zhuayu16/pending-joint-debug.git
Set-Location pending-joint-debug
python -m pip install -r .\SeresGo2-Control\requirements.txt
$env:QT_API = 'pyside6'
python .\SeresGo2-Control\start.py
```

### 测试

```powershell
$env:QT_API = 'pyside6'
Push-Location .\SeresGo2-Control
python -m unittest discover -s tests -v
Pop-Location
```

### Windows EXE 构建

```powershell
python -m pip install PyInstaller Pillow
$env:QT_API = 'pyside6'
python -m PyInstaller --noconfirm .\SeresGo2-Control\SeresGo2-Control.spec
```

输出文件 `dist\SeresGo2-Control-ui0.6.exe`。

## 项目结构

```text
SeresGo2-Control/
├── start.py                 # 主窗口、控制会话、发送入口
├── pages.py                 # 设备总览、运动控制、测试管理
├── control_signals.py       # 当前命令映射及文本报文
├── motion_control.py        # 工况、步骤、执行状态
├── appearance.py            # 深浅主题和界面控件
├── graphics.py              # 三维模型与图表
├── saidog/
│   ├── signals_config.json  # 48 路机器狗测点及外设配置
│   ├── HAL_*.py             # UDP、串口、视频及采集管理
│   ├── BLL_datahub_v.py     # 数据中心、报警和存储
│   └── UI_main.py           # 热管理界面
├── tests/                   # 功能与异常路径测试
└── SeresGo2-Control.spec    # Windows 打包配置
```

进一步的接口细节见 [开发与对接说明](SeresGo2-Control/README.md)。

## 版本进度

ui0.6 已完成界面重构、源码回归测试及 Windows EXE 启动验证。真机动作映射、执行时序、设备侧停稳和完整运动反馈待联合调试。

## 项目参考

热管理模块基于 [SaiDog](https://github.com/ZAGERTECH/SaiDog) 集成。界面设计参考 [Liquid Glass Design Spec](https://github.com/Duoasa/Liquid-Glass-Design-Spec) 与 [QuotaView](https://github.com/Duoasa/QuotaView)，采用独立 Qt 实现。Go2 网格许可见 [LICENSE](SeresGo2-Control/assets/go2/LICENSE)。
