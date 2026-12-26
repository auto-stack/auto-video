# Linux 4K HDR 播放与硬解验证

本页保留 OpenGL 与 `nvdec-copy` 的历史基线。使用同一片源进行的 [Vulkan Video 直连与三款播放器全长区间对比](linux-vulkan-benchmark.md)另有记录。

## 同一实拍片源的前 185 秒

**优化版在第 15 秒后的约 170 秒内，视频输出和解码丢帧计数均未增加。** 启动丢帧仍有 7 帧。mpv 的 CPU 占用最低，VLC 在本机回退到软解，三个播放器的硬件路径有差异。这一轮数据不能证明 Auto Video 全面领先。

| 播放器 | 实际解码 | 预热前后丢帧¹ | 进程 CPU 均值 / P95 | 整卡 GPU 均值 | 整卡解码引擎均值 | 音频减视频中位数 | 绝对偏差 P95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Auto Video 优化版 | nvdec-copy | 7 / 0 | 107.95% / 122.9% | 26.06% | 6.40% | −7.60 ms | 18.27 ms |
| mpv 0.37.0 | nvdec-copy | 8 / 0 | 46.53% / 54.0% | 18.99% | 5.82% | −7.72 ms | 17.77 ms |
| VLC 3.0.20 | avcodec 软解 | 0 / 0 | 162.61% / 199.8% | 10.37% | 0% | −21.59 ms | 43.89 ms |
| Auto Video 首轮 | nvdec-copy | 263 / 40 | 128.85% / 143.9% | 23.26% | 5.73% | −8.08 ms | 19.18 ms |

¹ 斜线前为截至预热分界时的累计丢帧，斜线后为分界至结束新增丢帧。首次超过第 15 秒的采样位置依次为 15.02、15.52、15.00、15.68 秒。首轮 303 帧丢失中有 298 帧发生在前 19 秒内。VLC 此次在预热后报告显示了 5,117 帧，音频缓冲丢失为零。VLC 日志显示 VA-API 初始化失败，随后由 HEVC 软件解码器输出画面，全程无 NVDEC 负载。

| 播放器 | 进程 SM 均值（样本数） | 进程解码引擎均值（样本数） | 整卡基线 | 闪光 / 短音 | 未配对闪光 / 短音 | 排除首对后有效对数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Auto Video 优化版 | 12.29%（164） | 5.00%（164） | 11.83% | 93 / 93 | 1 / 1 | 91 |
| mpv | 15.85%（165） | 4.92%（165） | 6.50% | 93 / 93 | 0 / 0 | 92 |
| VLC | 5.50%（115） | 无进程读数 | 4.83% | 93 / 93 | 0 / 0 | 92 |
| Auto Video 首轮 | 5.90%（160） | 5.01%（163） | 6.50% | 88 / 93 | 0 / 5 | 87 |

每组预热后均有 171 个进程 CPU 和整卡样本。同步探针估算的采样误差约 11 ms，Auto Video 与 mpv 之间的 0.50 ms 差距无法据此区分。mpv 和 Auto Video 的内部音画时钟绝对偏差 P95 均为 0.04 ms，比实际窗口观测值小得多。

优化版关闭了私有构建中每帧强制重绘的选项，原生视频子窗口创建成功后，将外围控件默认更新间隔从 16 ms 调至 50 ms。视频仍由 libmpv 独立调度。与首轮相比，进程平均 CPU 降低约 16.2%，整卡负载更高。两轮之间还存在后台负载、窗口模式和缓存差异，单次对照不足以分离每项改动的贡献。后续应优先分析宿主重绘和事件处理的 CPU 成本，并多次测量启动期。

原始数字见[汇总及采样范围](benchmarks/linux-gb10.json)、[逐秒计数](benchmarks/linux-gb10-samples.csv)和[配对时刻](benchmarks/linux-gb10-sync.csv)。`auto_185` 是 `auto_long` 同一次运行在第 185 秒保存的快照，CSV 只保留一份连续记录。无读数的字段留空。

## Auto Video 连续播放 478 秒

本次从开头连续播放到 478.18 秒，距视频轨末尾约 2.34 秒。前 15 秒分界时累计丢失 7 帧，此后 463.31 秒墙钟时间内，视频输出和解码丢帧计数均没有增加。当前只能判断该片源这段时间的稳定性。片尾切换另外用短片回归验证。

- 预热后共 464 个采样点，进程 CPU 均值 112.27%、P95 127.9%。整卡 GPU 均值 26.47%、解码引擎 6.11%。进程 SM 均值 8.37%（432 个有效读数），进程解码引擎 5.03%（445 个有效读数）。
- 收到 240 个闪光、239 个音频脉冲。1 个闪光无法配对，剔除第一对后共 238 对有效标记。声音比画面早 7.19 ms（中位数），绝对偏差 P95 为 19.65 ms，最大值为 29.58 ms。
- 最早和最晚各 15 对标记的偏差中位数分别为 −9.95 ms、−6.44 ms。差值 3.51 ms 小于估算的采样误差 11.18 ms，未观察到明显累积漂移。CSV 中的标记时间从探针启动计起，包含窗口初始化时间。185 秒快照独立计算，靠近边界的脉冲可能在继续播放时才完整配对。

## 试验条件

- Ubuntu 24.04.3 LTS，Linux 6.11，ARM64，20 个逻辑 CPU，NVIDIA GB10，驱动 580.82.09。X11 桌面 3840×2560、50 Hz。视频按原比例放入 3840×2160 的可视区域。Auto Video 首轮视频子窗口为 3840×2260，优化版为 3840×2398，mpv 窗口 3840×2160，VLC 窗口 3840×2422。多出的高度用于黑边，分辨率以 X11 实际窗口及子窗口几何信息核对。
- Auto Video 使用本仓私有调试构建和 libmpv 0.37.0。mpv 0.37.0、VLC 3.0.20 均来自 Ubuntu ARM64 包，解压至独立目录，未替换系统软件。按播放器依次运行，均读本地同一文件、按 1 倍速播放、输出至独立 Pulse 虚拟设备。保留系统后台任务。先后顺序、缓存、系统负载、调试版和控制台统计开销都可能影响结果。
- Auto Video 使用 `--renderer gpu-next --hwdec auto-copy`，收起队列。mpv 关闭用户配置和 OSC，指定相同的解码策略、OpenGL、gpu-next、音频主时钟、BT.709 原色与 sRGB 目标。VLC 关闭用户配置并指定 OpenGL、`--avcodec-hw=any` 和 oldrc。程序默认配置与本次设置可能不同。详细参数见 [执行脚本](../tests/linux_benchmark.py)。
- 从媒体起点连续播到第 185 秒，首个时间戳达到 15 秒的样本为预热分界。资源按每秒一次取均值，预热后丢帧取末值减去分界值。播放器时钟的精度和采样相位不同，实际区间约 170 秒。Auto Video 和 mpv 使用 libmpv 的视频输出丢帧计数，VLC 使用 `frames lost`，统计口径有差异。各计数器都无法直接测量显示面板实际刷新。
- 进程 CPU 以 100% 代表占满一个逻辑核。整卡 GPU 与解码引擎利用率取自 NVML，包含桌面和同机其他任务。每次启动测试脚本先记录 6 秒基线。另用 `nvidia-smi pmon` 按 PID 取计算单元（SM）和解码引擎利用率，驱动返回 `-` 时留空。样本数不同，进程 SM 不能与整卡 GPU 百分比直接相减。

## 片源与校准

[Apple 公开的地球轨道实拍素材](https://sylvan.apple.com/Aerials/2x/Videos/comp_A351_C001_v06_HDR_PS_FINAL_20180725_HDR_4K_HEVC.mov)为 480.580 秒无声影片，3840×2160、30000/1001 fps、HEVC Main 10、Dolby Vision Profile 5。原件 SHA-256 为 `504c6d670557d57c961285cab14688cef3006a9f456d7a6ee252ee439bf2bb23`。本机 libmpv 纹理模式直接读取原件时回报 BT.709、BT.1886，无法据此验证 Dolby Vision 色彩。

用 FFmpeg 6.1.1、libplacebo 和 NVENC 生成一次测量副本。应用 Dolby Vision 转换到 BT.2020/PQ，视频保留 3840×2160、原帧率和 10 位，约 14.45 Mbit/s、14,401 帧、480.513 秒。加入 48 kHz AAC 测试音轨，两个流的起始时间均为零。实测文件 SHA-256 为 `8f48b6ac8db9a2cb770742f0b023ee7f6c0a0b17631770a06fee345b289692db`。重新编码后哈希可能随驱动版本变化。仓库只提供复现脚本和数字记录。

画面中心占宽高各 4% 的标记从第 30 帧开始，每隔 60 帧闪白 5 帧。音轨在相同时间播放 160 ms 的 997 Hz 短音。解码抽检首次闪白和音频起点分别约为 1.001 秒和 1.00106 秒。音画同步测试使用标记，无法代表对白、外接音箱或蓝牙设备的延迟。

[同步探针](../tests/sync_probe.py)约每 5 ms 读取本次播放器 X11 窗口中心一个像素，监听本次虚拟声卡的数字输出。按同一单调时钟配对相距不超过 600 ms 的完整闪光和音频脉冲，每个脉冲只用一次。统计包含启动期，排除第一对并另记缺失。负值表示声音更早。采样间隔只能估计时间分辨率，合成器、面板、声卡的延迟未校准。

### 硬解路径选择

在同机用 mpv 单独校准时，`nvdec` 直连配合 gpu-next 的 14 秒测试读到 7 个短音、0 个闪光，输出丢帧计数仍为零。改用 `nvdec-copy` 的约 9 秒测试读到 4 个短音、4 个闪光，软解对照也读到 4 对。这个结果只说明当前组合的直连输出未通过像素验证。默认使用 `auto-copy`，以便保留硬件解码和帧回传，避免依赖未经验证的直接互操作。[mpv 硬解选项说明](https://mpv.io/manual/stable/#options-hwdec)

### 输出与色调映射

- X11 GPU 窗口交由 libmpv 调度和转换，解码端可读到 P010、PQ、BT.2020。纹理模式经 libmpv 软件渲染得到 8 位 RGB，再由 WGSL 映射至 SDR，保留兼容性但会损失精度。两条路径均未验证 HDR 信令直通或显示器 10 位输出。
- 纹理着色器按 [ITU-R BT.2100](https://www.itu.int/dms_pubrec/itu-r/rec/bt/R-REC-BT.2100-3-202502-I%21%21PDF-E.pdf)处理 PQ 和 HLG，HLG 假设 1000 nit 参考峰值。以 100 nit 归一化后使用 [Reinhard 全局亮度映射](https://www-old.cs.utah.edu/docs/techreports/2002/pdf/UUCS-02-001.pdf)，按 [ITU-R BT.2407](https://www.itu.int/pub/R-REP-BT.2407-2017)转换 BT.2020 至 BT.709，并对越界颜色降低饱和度。灰阶回读测试验证映射计算，彩色准确度仍需校色仪或参考样片。

## 回归与已知问题

| 4K 合成片源 | 请求策略 | 实际解码 | 解码像素格式 | 动态画面、997 Hz 音轨 |
| --- | --- | --- | --- | --- |
| H.264 | auto-copy | nvdec-copy | NV12 | 通过 |
| HEVC Main 10 | auto-copy | nvdec-copy | P010 | 通过 |
| VP9 | auto-copy | nvdec-copy | NV12 | 通过 |
| AV1 | auto-copy | nvdec-copy | NV12 | 通过 |
| HEVC Main 10 | no | no | yuv420p10 | 通过 |

这些短片在独立 Xvfb 中用 ACE 纹理路径解码，检查实际提交、画面变化、音轨频率和渲染错误。它们验证了四类硬解与强制软解，不用于性能排名。

- PQ、HLG、SDR、禁用 HDR 映射四种集成检查均通过。离屏测试通过 Naga 验证，在两种目标纹理上检查三种传递函数的 1,536 个灰阶像素，最大误差为 1 个 8 位码值。
- 9 项 ACE、3 项桌面回归通过。真实 X11 已验证打开文件框时隐藏原生视频子窗口、取消后恢复。早期短时测试有一次未观察到恢复，已延长冷启动等待并检查实际取消事件。
- 12 组格式均曾通过片尾检查。最终版并发回归中 11 组一次通过，M4V（MPEG-4 Part 2 / AAC）进程有一次收到 SIGSEGV，隔离重跑三次均播至片尾。暂未定位该次崩溃，不能视为已修复。
- 有一次测试出现中途跳转和窗口缩小，另有桌面将绘制区域限制到 3708 像素宽的情况，均未纳入表中。已增加时钟跳变和 UHD 尺寸检查。首批 VLC 启动时测试进程收到终止信号，表中取随后完整的独立 VLC 测量。

## 复现

先按 [README](../README.md) 构建 Linux 私有运行时。性能测试还需要 Python psutil、python-xlib、pactl、parec、可用的真实 X11 桌面和 Pulse 兼容服务。NVIDIA 利用率采样使用 NVML 及 nvidia-smi。首次制作副本需支持 Vulkan、libplacebo 和 HEVC Main10 NVENC 的 FFmpeg。请使用有权本地处理的片源。

```sh
mkdir -p tmp/bench
bash tests/prepare_hdr_benchmark.sh /path/to/earth.mov tmp/bench/flight.mp4
python3 tests/linux_benchmark.py tmp/bench/flight.mp4 --markers --uhd \
    --warmup 15 --seconds 185 --players auto mpv vlc --output tmp/bench/compare
python3 tests/linux_benchmark.py tmp/bench/flight.mp4 --markers --uhd --fullscreen \
    --warmup 15 --seconds 478 --checkpoint 185 --players auto --output tmp/bench/extended
python3 tests/linux_hwdec.py --expect nvdec-copy
python3 tests/linux_hwdec.py --hwdec no hevc
python3 tests/linux_gpu_window.py -v
python3 -m unittest discover -s tests -p 'test_linux_*.py'
```

- 三款播放器的正式测量均为测试进程设置了 `VK_DRIVER_FILES=/usr/share/vulkan/icd.d/nvidia_icd.json`。其他设备须使用适配本机的驱动。窗口管理器限制宽度时，`--fullscreen` 会为本次播放器窗口申请一次全屏，不更改输出模式。
- 本机出现过 WGPU 的 `Invalid surface` 启动错误，显式指定 NVIDIA 驱动也曾复现。普通启动时，若检测到 NVIDIA、X11 和 Mesa lavapipe，且未指定驱动，启动器只在前 20 秒遇到对应的初始化崩溃时重试一次，用 Mesa 绘制外围界面。这个回退可能大幅增加 CPU 开销。重试逻辑已做模拟错误测试，未验证真实崩溃后自动恢复的成功率。`--metrics` 模式禁用重试，保留首次失败证据。
- 可用 `--mpv` 和 `--vlc` 指定对应可执行文件。普通无标记影片请去掉 `--markers`，此时只有播放器计数和资源监测。另有 `python3 tests/make_sync_clip.py tmp/bench/sync.mp4` 可生成短标记片进行探针自检。
- 核对 `summary.reached_target`、实际解码器、色彩标记、窗口大小、配对数量和缺失项。脚本检查目标进度、时钟跳变、UHD 绘制尺寸及最低标记覆盖率，成功退出仍可能存在丢帧。
