# ui.14 开发与接口说明

[项目首页](../README.md) · [Ubuntu 联调任务书](../docs/Ubuntu端_Go2-W信号联调任务书_ui.14.md) · [Windows EXE](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui.14)

## 运行入口与数据流

- `start.py` 创建 Qt 主界面，ControlSession 每 100 ms 更新状态，运动页与设备总览共用同一个 RobotState。
- `control_signals.py` 定义当前 UDP 文本报文和参数规则。运动控制及测试用例经 emit_control 向目标 IPv4/UDP 8091 发送。
- `seres_udp.py` 的 Sd1Receiver 在本机 UDP 8090 接收 T、J、P。T 中的速度和姿态驱动机身，J 中的具名关节角驱动 URDF 正运动学。缺值保持空白，关节样本超过 1.5 s 失效。
- `saidog/HAL_udp_receive.py` 接收 8080 CSV 并按信号配置写入数据中心；48 个热管理测点和 UT3200 八通道由 BLL 提供线程安全快照。模型悬浮信息分别显示 SD1 电机反馈和 UDP 8080 绕组/壳体温度、电流。
- `sdk_transport.py` 与 Linux SDK 网关支持扩展的 16 电机低层遥测，兼容旧 12 电机帧。轮毂索引和设备固件返回仍须现场确认。

## 接口定义

所有 UDP 数据报采用 UTF-8，逗号分隔。无值字段留空。运动命令发往 Ubuntu/设备 8091。默认 UDP 路径每次点击发送一包，测试用例按步骤批量发送，报文内不含时间。组合执行时序需要接收端协议支持。

| 程序接口 | 示例 |
|---|---|
| StandUp / StandDown / BalanceStand / RecoveryStand | StandUp |
| SwitchGait（桥接约定） | SwitchGait,0 |
| Move(vx, vy, vyaw) | Move,0.30,0.00,0.00 |
| StopMove / Damp | Damp |

SwitchGait,0/1 为项目双方约定。Go2-W 的官方 SDK 示例中相应调用为注释，桥接端须确认支持的方式。

接收 8090：

```text
SD1,T,seq,t_ms,action,phase,vx,vy,vyaw,roll,pitch,yaw,fault
SD1,J,seq,t_ms,joint,torque,temperature,current,angle,angular_velocity
SD1,P,seq,t_ms,voltage,current,soc
```

速度 m/s、角速度 rad/s、姿态角与关节角 rad、力矩 N·m、温度 °C、电流 A、电压 V、SOC %。T 的 phase 为 executing/completed/stopped/failed。J 的关节名采用 URDF 命名，FL、FR、RL、RR 各有 hip_joint、thigh_joint、calf_joint 和 foot_joint。大小写及 knee/wheel 简写由接收端归一化。

接收 8080：四条腿 FL、FR、RL、RR，每条腿髋、大腿、膝、轮毂，每个电机绕组温度、壳体温度、电流，共 48 个字段。位置与 `saidog/signals_config.json` 对齐。UT3200 8 路经串口 9600 8N1 轮询；IRCam 经 RTSP 取流。

具体对接步骤、字段及测试报文见 [Ubuntu 联调任务书](../docs/Ubuntu端_Go2-W信号联调任务书_ui.14.md)。

## 模型资源

本版本使用 [Unitree 官方 Go2-W URDF](https://github.com/unitreerobotics/unitree_ros/tree/master/robots/go2w_description) 与 8 个 DAE/STL 文件。原始网格在 `../go2w_src/dae`，运行资产位于 `assets/go2w`。预览采用 URDF 父子变换和关节限位，原始网格优先使用 OpenGL 深度缓冲渲染；兼容模式使用简化网格。无绑定材质的 DAE 轮胎采用深色胎面和中性轮毂配色。

资源生成命令（需要 pycollada、trimesh、fast-simplification、numpy）：

```powershell
python tools/prepare_go2_meshes.py ../go2w_src/dae assets/go2w/meshes.npz
python tools/prepare_go2_meshes.py ../go2w_src/dae assets/go2w/detail.npz --full-detail
```

## 运行、测试与打包

```powershell
python -m pip install -r requirements.txt
$env:QT_API='pyside6'
python start.py
python -m unittest discover -s tests
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --distpath ../dist --workpath ../build/ui14 SeresGo2-Control.spec
```

Linux SDK 网关单独在 Ubuntu 构建，并提供实际 SDK2 路径：

```bash
cmake -S bridge -B build-bridge -DUNITREE_SDK2_DIR=/path/to/unitree_sdk2
cmake --build build-bridge -j
```

当前为联合调试版本。64 项自动化测试及 16 路实际 UDP 回环渲染通过。实际设备运动、组合时序和 SDK 网关构建/固件联调尚待现场验证。

历史发行版本仍可通过 [ui0.6](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/ui0.6) 和 [v0.1.11](https://github.com/Zhuayu16/pending-joint-debug/releases/tag/v0.1.11) 获取。
