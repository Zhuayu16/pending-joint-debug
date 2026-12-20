# 0.1.11 开发说明

启动及使用方法见[仓库首页](../README.md)。

## 控制链路

- `pages.ManualPage._emit_selected` 解析用户动作，`TestsPage._emit_rows` 展开组合工况。
- `control_signals.signal_for_step` 将步骤映射为命令与参数，`packet` 生成报文。
- `start.ControlSession.emit_control` 使用 IPv4 UDP 临时套接字调用 `sendto`，记录完整报文、目标及结果。
- 控制端口默认 8091，8080 用于热管理接收。空地址只生成报文。发送成功表示本机 UDP 发送调用成功，动作确认需设备回传。
- 单动作限时由指令参数传给设备，组合工况连续发送，接收端执行时序及反馈需要联合约定。旧 SDK2 桥接和 SD1 传输代码作为历史实现保留。

## 热管理链路

`saidog/HAL_udp_receive.py` 接收 UDP 8080 三项测量值，`HAL_ut3200_serial.py` 查询串口温度，`HAL_pre203_rtsp.py` 接收视频。`BLL_datahub_v.py` 维护线程安全数据快照，UI 根据快照刷新读数与曲线，并支持 CSV 记录。

`saidog/signals_config.json` 声明测量信号及显示参数。配置编辑器保存后通过热管理页面的「重新启动窗口」重载。IRCam 地址在本次会话配置。

## 三维显示

URDF 与网格在仓库内提供。左键拖动旋转、右键拖动滚转、滚轮缩放、双击复位。点击关节查看当前反馈。缺少反馈时显示空值。

## 联调验收

先验证 UDP 接收三字段和控制端收到的 12 种命令，再核对设备动作、停止、故障和通信中断处理。确认实际运动反馈后才能将工况标记为执行中或已完成。软件急停的本地锁定不能作为设备停稳证明。
