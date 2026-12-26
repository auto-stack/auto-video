# Linux 4K HDR 长片实测与 Vulkan Video 直连

本页保留第一版 Vulkan 直连的测量结果。后续优化和稳定性验证见[多轮同机对比与起播回归](linux-startup-benchmark.md)。

在 NVIDIA GB10 上，Auto Video 使用 Vulkan Video 和自适应控件调度，预热后平均占一个逻辑核的 **9.92%**，比[上轮同片 478 秒](linux-hdr-benchmark.md)的 112.27% 降低 91.2%。同机 mpv 为 **5.53%**，Auto Video 仍高 4.39 个百分点。两者都实现了从解码器到渲染器的 GPU 帧直连。**本机 X11 仅提供 sRGB，三款播放器的测试都不能验证原生 HDR 显示。**

## 同机对比

以下为三次各自从头连续播放至第 478 秒的结果。正式完成顺序为 VLC、Auto Video、mpv。预热分界为媒体时间首次达到 15 秒的样本。CPU 100% 表示占满一个逻辑核。

| 播放器 | 实际解码 | CPU 均值 / P95 | 整卡 GPU | 整卡解码引擎 | 启动 / 预热后丢帧 | 音频减画面中位数 | 绝对偏差 P95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Auto Video release | Vulkan Video | 9.92% / 12.0% | 18.44% | 9.14% | 0 / 0 | −7.94 ms | 17.31 ms |
| mpv 0.37.0 | Vulkan Video | 5.53% / 7.0% | 18.11% | 9.11% | 6 / 0 | −8.21 ms | 17.54 ms |
| VLC 3.0.20 | avcodec 软解 | 160.86% / 205.8% | 16.33% | 0% | 0 / 0 | −31.83 ms | 43.00 ms |

- Auto Video 的媒体采样区间为 15.82 至 478.28 秒，mpv 为 15.15 至 478.78 秒，VLC 为 15 至 478 秒。Auto Video 的视频子窗口为 3840×2398，mpv 与 VLC 记录到的窗口为 3840×2560。三者均能容纳 3840×2160 原比例画面。
- Auto Video 与 mpv 分别有 463 和 464 个稳态样本，解码丢帧、视频输出丢帧及延迟帧计数均无新增。VLC 日志显示 VA-API 初始化失败，HEVC 使用软件解码，整卡解码引擎没有负载。VLC 预热后报告显示 13,876 帧、丢失 0 帧、丢失 0 个音频缓冲。不同播放器的丢帧计数口径有差异，无法由此确认显示面板每次刷新的实际画面。
- Auto Video 与 mpv 的音画偏差 P95 相差 0.23 ms，小于约 11 ms 的采样余量。二者内部时钟绝对偏差 P95 均为 0.04 ms。虚拟音频输出与窗口的实测值更适合比较播放链路。三者最初与最后各 15 对标记的中位数变化均小于采样余量，未观察到明显累积漂移。

| 播放器 | 整卡 GPU 基线 | 进程 SM 均值（读数） | 进程解码引擎均值（读数） | 闪光 / 短音 | 未配对闪光 / 短音 | 剔除首对后 | 最初 / 最后 15 对中位数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Auto Video | 15.17% | 7.26%（286） | 8.20%（436） | 240 / 239 | 1 / 0 | 238 | −8.13 / −6.08 ms |
| mpv | 14.83% | 3.80%（343） | 8.02%（447） | 240 / 239 | 1 / 0 | 238 | −12.07 / −3.61 ms |
| VLC | 15.33% | 6.70%（297） | 无读数 | 240 / 240 | 0 / 0 | 239 | −36.40 / −30.46 ms |

整卡 GPU 包含桌面及其他任务。Auto Video 和 mpv 在整卡均值上的差别与两轮基线差别相近。进程 SM 读数不完整，不能据此判定两者渲染开销相同。

### 与上轮对齐的前 185 秒

以下快照取自上述三次长测，每轮预热后均有 171 个样本。上轮 Auto Video 使用 debug 构建，mpv 和 Auto Video 都使用 OpenGL 与 `nvdec-copy`。两轮窗口策略、后台负载和缓存也有差异。

| 播放器 | 上轮 CPU | 本轮 CPU | 本轮整卡 GPU | 启动 / 预热后丢帧 | 绝对偏差 P95 | 有效标记对 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Auto Video | 107.95% | 10.32% | 18.53% | 0 / 0 | 17.26 ms | 92 |
| mpv | 46.53% | 5.50% | 17.82% | 6 / 0 | 17.38 ms | 91 |
| VLC | 162.61% | 154.31% | 16.14% | 0 / 0 | 46.11 ms | 92 |

## 界面和视频路径各自的开销

保持发布版二进制、影片、控件布局、全屏和音频设置一致，取媒体时间 10 秒至首次达到 45 秒的区间。第一行复用正式长测前段，另两行独立起播。每组只有 36 至 37 个稳态样本。

| Auto Video 配置 | CPU 均值 | 整卡 GPU 均值 | 控件降频样本 | 启动 / 预热后丢帧 |
| --- | ---: | ---: | ---: | ---: |
| Vulkan 直连，自动降频 | 10.11% | 18.31% | 36 / 36 | 0 / 0 |
| Vulkan 直连，固定 50 ms | 30.56% | 22.17% | 0 / 36 | 0 / 0 |
| OpenGL 与 nvdec-copy，自动降频 | 56.92% | 28.19% | 37 / 37 | 8 / 0 |

- [控件调度](../tools/ace-idle.patch)让闲置时的外围控件约每 500 ms 更新，跳过已关闭的选片器定时任务。输入、打开选片器和最后两秒恢复正常调度，视频仍由 libmpv 独立呈现。与固定 50 ms 相比，CPU 均值降低 66.9%。本次未测持续拖动、频繁选片等交互负载。
- 自动降频时，Vulkan 直连比 OpenGL 与帧回传组合的 CPU 均值低 82.2%。这组差异包含图形后端和解码互操作两项变化。两组降幅不能相加。
- 初次长测另有一段约 40 秒的线程 CPU 时间采样，名为 `auto-ui-tool` 的线程合计约占单核 4.07%。该名称可包含多个线程，仍需逐函数分析才能分清布局、事件分发和绘制的成本。

## 解码到显示的路径

[GPU 视频子窗口](../tools/linux/gpu_surface.rs)把视频送给 libmpv 的 `gpu-next`，ACE 保留原来的列表、控制条和主题。启用 `--hwdec vulkan` 后，解码器首先尝试 Vulkan Video，其他编码可以回退至 `auto-copy`。只有实际解码器、输入与输出帧格式均为 Vulkan 且渲染器为 `gpu-next` 时，基准才计为直连。

Auto Video 在预热后的 463 个逐秒样本和 734 条原始状态记录中，均为 Vulkan 解码、P010 底层格式、Vulkan 帧输出及 Vulkan 互操作。结合 mpv 0.37.0 源码中对各平面 VkImage 的封装，可以确认这条路径省去了将解码帧下载到 CPU 再上传给界面的往返。[mpv Vulkan 互操作实现](https://github.com/mpv-player/mpv/blob/v0.37.0/video/out/hwdec/hwdec_vulkan.c#L226-L307) 本次没有 GPU 指令级拷贝追踪，也未验证绕过桌面合成器直接扫描输出。

### 原生 HDR 的验证边界

[显示探针](../tools/linux_hdr_probe.py)确认本机 X11 根窗口为 24 位，唯一活动输出 HDMI-0 未报告 PQ 或 HLG。EDID 的一个非 HDR 扩展块有截断警告。驱动虽提供 `VK_EXT_swapchain_colorspace`，X11 实际枚举仅有 sRGB 色彩空间，没有匹配的高精度 PQ / HLG 格式，设备也未提供 `VK_EXT_hdr_metadata`。本次测试没有改变系统显示模式。

[启动器](../play.py)支持 `--hdr native`。在支持的单屏 X11 环境，直接打开影片还会用 ffprobe 核对 PQ / HLG。符合条件才取消固定 SDR 目标，让 `gpu-next` 尝试按源请求色彩空间。[mpv 0.37.0 色彩空间处理](https://github.com/mpv-player/mpv/blob/v0.37.0/video/out/vo_gpu_next.c#L871-L906) 目录和窗口内换源由 libmpv 协商。选项表示请求，不能据此确认窗口交换链、HDR10 静态元数据或面板状态。Wayland 目前只做诊断。

本机另测了显式原生请求的回退，短片 8 对闪光与短音全部成功配对，报告 `target_hint=no`，实际目标为 SDR。正式长测使用相同的 SDR 目标。原生输出仍需在支持 HDR 的系统检查实际交换链的色彩空间、元数据和显示器模式，再用亮度阶梯及 SDR/HDR 混合队列验证切换。

## 片源与测量方法

- [Apple 公开的地球轨道实拍素材](https://sylvan.apple.com/Aerials/2x/Videos/comp_A351_C001_v06_HDR_PS_FINAL_20180725_HDR_4K_HEVC.mov)原为 480.580 秒无声 Dolby Vision Profile 5 视频。通过 [FFmpeg 制片脚本](../tests/prepare_hdr_benchmark.sh) 应用 Dolby Vision 转换，得到 3840×2160、30000/1001 fps、HEVC Main 10、BT.2020/PQ、约 14.45 Mbit/s 的测量副本。视频轨 14,401 帧，时长 480.513 秒。加入周期闪光及 48 kHz AAC 短音。正式测试读同一个本地文件，与上轮 SHA-256 一致，均为 `8f48b6ac8db9a2cb770742f0b023ee7f6c0a0b17631770a06fee345b289692db`。本次未测 Dolby Vision 直通、对白或网络播放。
- Ubuntu 24.04.3 LTS ARM64，Linux 6.11，20 个逻辑 CPU，NVIDIA GB10，驱动 580.82.09，X11 3840×2560、50 Hz。Auto Video 使用私有 ACE release 构建、系统 libmpv 0.37.0，mpv 0.37.0 和 VLC 3.0.20 使用独立解压的 Ubuntu ARM64 包。保持桌面其他任务运行。三者依次从头播放，1 倍速，向各自的 X11 窗口请求全屏。截止至媒体时间达到 478 秒，留出约 2 秒规避自动切片。另在 185 秒保存同一轮快照。每项正式结果只有一轮。
- Auto Video 收起队列，使用 `--hwdec vulkan`、音频主时钟、`gpu-next` 和 x11vk，禁用独立的异步计算与传输队列。mpv 禁用默认配置和 OSC，使用相同的渲染器、Vulkan 参数、音频主时钟、BT.709 和 sRGB 目标。VLC 禁用用户配置，指定 `--avcodec-hw=any`、OpenGL、Pulse 和 oldrc 统计。三者的界面、日志开销和解码实现存在差异。
- [采样程序](../tests/linux_benchmark.py)每秒记录进程 CPU、整卡 GPU 和解码引擎。以首个媒体时间达到 15 秒的采样为预热分界，计算从该点到最后一次采样的均值及计数增量。进程 CPU 100% 代表一个逻辑核。NVML 整卡数值包含后台任务，每次启动前另采集 6 秒基线。进程 SM 和解码引擎通过 NVIDIA pmon 按 PID 读取，缺失值留空。SM 样本不完整，不能与整卡数值直接相减。
- [音画探针](../tests/sync_probe.py)在独立 Pulse 虚拟输出测量 997 Hz 短音，在播放器 X11 窗口内约每 5 ms 采样中心像素。每 60 帧一对标记，按同一单调时钟配对，保留未配对计数，剔除第一对。音频时间减画面时间，负数表示声音提前。P95 取绝对值后排序。采样余量约 11 ms，未校准合成器、面板及物理音频设备。两款播放器之间几毫秒的差别无法可靠区分。

## 起播风险与回归

- 两轮较早的采集任务提前收到了终止信号。Auto Video 与 mpv 的 185 秒存档分别测得 10.23% 和 5.47% 的 CPU 均值、2 和 7 帧启动丢失。它们只作重复观测。后来各自从头重跑至 478 秒，主表未拼接任何中断片段。
- Auto Video 还出现两次 30 秒内未获得播放时钟和音画标记的失败，原因未确认。此前校准遇过 Vulkan 设备初始化失败和 wgpu 窗口配置错误。正式长测禁用自动重试。普通启动遇到已知的早期窗口错误时可尝试 Mesa 重绘一次，无法保证覆盖其他故障。保留兼容纹理默认值，Vulkan 直连需显式启用。
- 发布版通过 12 组短片播至片尾、9 项 ACE、4 组 4K 硬解回传（H.264、HEVC、VP9、AV1）、4 项 HDR 纹理及 2 项真实 X11 窗口测试。四种编码矩阵验证的是 `nvdec-copy`，本次长片的直连结论限于 HEVC Main 10。
- 并发测试时一次桌面主题用例以信号 11 退出，单独重跑桌面 3 项均通过，原因未定位。调试版 X11 窗口测试也曾遇到窗口配置错误及未能确认第二条播放进度，发布版重跑通过。启动器、统计与探针的 22 项单元测试通过。

[汇总、显示探测与失败记录](benchmarks/linux-vulkan.json) · [逐秒样本](benchmarks/linux-vulkan-samples.csv) · [音画配对](benchmarks/linux-vulkan-sync.csv)

逐秒表按完整运行只保存一份。185 秒及默认 45 秒前缀直接从对应长测读取。`forced50` 和 `copy45` 表示两次独立短测。标记时间以探针启动为原点，包含播放器初始化。快照只统计当时已完整结束的脉冲，边界处的计数可能和后续长测不同。缺测留空。

## 复现

按 [README](../README.md) 准备依赖，另需真实 X11 桌面、窗口管理器、Python psutil 与 python-xlib、Pulse 兼容服务、pactl 和 parec。GPU 计数使用 NVML 与 nvidia-smi。制作测量副本需要支持 libplacebo、Vulkan 和 HEVC Main 10 NVENC 的 FFmpeg。使用本地有权处理的原片，仓库只保存脚本与测量数字。

```sh
python3 tools/build_linux.py --release
python3 tools/linux_hdr_probe.py
mkdir -p tmp/bench
bash tests/prepare_hdr_benchmark.sh /path/to/earth.mov tmp/bench/flight.mp4
export AUTO_UI_TOOL_BIN="$PWD/target/ace/release/auto-ui-tool"
# 本机记录指定 NVIDIA ICD，其他机器应选用匹配的驱动
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/nvidia_icd.json
for player in auto mpv vlc; do
  python3 tests/linux_benchmark.py tmp/bench/flight.mp4 --markers --uhd --fullscreen \
    --direct --warmup 15 --seconds 478 --checkpoint 185 --checkpoint 360 \
    --players "$player" --output "tmp/bench/$player"
done
AUTO_UI_TICK_INTERVAL_MS=50 python3 tests/linux_benchmark.py tmp/bench/flight.mp4 \
  --markers --uhd --fullscreen --direct --warmup 10 --seconds 45 \
  --players auto --output tmp/bench/forced50
python3 tests/linux_benchmark.py tmp/bench/flight.mp4 --markers --uhd --fullscreen \
  --warmup 10 --seconds 45 --players auto --output tmp/bench/copy45
```

播放器可用 `--mpv`、`--vlc` 指定路径。每个目录中的 JSON 含逐秒数据、标记配对和通过条件。`passed` 仅检查进度、时钟跳变、窗口尺寸、标记覆盖率和请求的解码路径，丢帧与音画偏差需单独判断。普通影片应去掉 `--markers` 和 `--fullscreen`，此时不测音画标记。
