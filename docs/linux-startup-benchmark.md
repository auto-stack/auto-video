# Linux 4K HDR 多轮对比与起播回归

## 当前进度与后续实屏对比

**实屏多轮对比尚未完成。** 解锁后第一轮 Auto Video 的媒体时钟从 15.55 秒跳到 275.34 秒，基准按规则终止并排除。下次从头测，播放中不要操作进度条。先前的两轮关屏测试中，第一轮三款播放器全部完成，第二轮只有 VLC 完成，mpv 在显示器唤醒时中止。下表仅统计第一轮完整的关屏结果。数据不足以证明常规亮屏下 Auto Video 的 CPU 低于 mpv。

| 关屏组，478 秒 | CPU 均值 / P95 | 整卡 GPU | 整卡解码引擎 | 起播 / 稳态丢帧 | 音画绝对偏差 P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Auto Video，Vulkan Video | 6.04% / 7.0% | 10.12% | 8.69% | 0 / 0 | 6.76 ms |
| mpv，Vulkan Video | 6.13% / 8.0% | 10.31% | 8.77% | 0 / 0 | 6.78 ms |
| VLC，avcodec 软解 | 151.00% / 209.7% | 7.95% | 0% | 0 / 0 | 24.54 ms |

本轮 Auto Video 起播遇到一次真实的 Vulkan 输出初始化失败，自动重建后恢复直连，463 个稳态采样均确认直连，正常关窗退出。三者各有 238 对有效标记。VLC 的 VA-API 初始化失败。CPU 差距只有 0.09 个百分点，不能据此区分 Auto Video 和 mpv 的性能。见[关屏汇总](benchmarks/linux-off.json)、[逐秒采样](benchmarks/linux-off-samples.csv)和[音画标记](benchmarks/linux-off-sync.csv)。

此前另有一次关屏采集在 45 秒后停止收到闪光标记，独立连接仍能读到标记。该次已剔除，采集器已将 DPMS 和像素采样分配到不同的 X11 连接，并增加停滞检查。

### 在本机继续实屏测试

在项目根目录使用已解锁的 4K X11 桌面。本机的影片 `tmp/next/flight.mp4`、播放器 `tmp/players/`、原始日志 `tmp/rounds/` 和 `target/ace/` 均未提交。换机器时参照[片源说明](linux-vulkan-benchmark.md#片源与测量方法)准备同一测量文件，并调整播放器和驱动路径。下列命令使用默认亮屏呈现。两轮顺序相反，每个播放器单独运行，约需 49 分钟。

```bash
python3 tools/build_linux.py --offline --release --test-theme
export AUTO_UI_TOOL_BIN="$PWD/target/ace/release/auto-ui-tool"
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/nvidia_icd.json
unset AUTO_VIDEO_SCREEN_OFF ICED_PRESENT_MODE __GL_SYNC_TO_VBLANK AUTO_UI_TICK_INTERVAL_MS
out="tmp/rounds/desktop-$(date +%Y%m%d-%H%M%S)"
for run in r1-auto r1-mpv r1-vlc r2-vlc r2-mpv r2-auto; do
  AUTO_VIDEO_UI_STATS=1 python3 -u tests/linux_benchmark.py tmp/next/flight.mp4 \
    --direct --markers --check-close --uhd --fullscreen --seconds 478 --warmup 15 \
    --checkpoint 185 --checkpoint 300 --checkpoint 360 --checkpoint 420 --checkpoint 460 \
    --players "${run#*-}" --mpv tmp/players/mpv --vlc tmp/players/vlc --output "$out/$run" || break
done
python3 tests/linux_rounds.py "$out" --rounds 2 --seconds 478 --warmup 15 --output "$out/comparison"
```

核对 `complete_rounds` 为两轮且 `rejected` 为空后，再把汇总 JSON 和两份 CSV 保存到 `docs/benchmarks/`。单项失败需从头重跑到独立目录，并用 `--retry r1-auto=r1-auto-retry` 等参数显式选择。重复起播可运行 `python3 tests/linux_startup.py tmp/next/flight.mp4 --cycles 12 --timeout 26 --output "$out/startup"`。仍需关注极端负载下的驱动初始化错误及缺少崩溃栈的历史 SIGSEGV。

## 显示状态与测量范围

同一台 Ubuntu 24.04 ARM64 主机，NVIDIA GB10、580.82.09 驱动、X11 3840×2560、50 Hz。使用 Auto Video 私有 release 构建和系统 libmpv 0.37.0，对照组为 mpv 0.37.0 与 VLC 3.0.20。测试沿用[上一轮的航拍长片及制片方法](linux-vulkan-benchmark.md#片源与测量方法)，3840×2160、30000/1001 fps、HEVC Main 10、BT.2020 PQ。实拍源本身无声，测量副本每 60 帧插入一次闪光和一个 997 Hz 短音。文件 SHA-256 为 `8f48b6ac8db9a2cb770742f0b023ee7f6c0a0b17631770a06fee345b289692db`。

桌面进入锁屏、显示器休眠后，默认呈现发生阻塞。两次短测虽然都记录到 Vulkan 硬解和正常退出，但前 4.67 秒各丢 133 帧，均未收到成对的音画标记。mpv 在相同环境下使用 mailbox 也无法按正常速度播放。显式切到即时呈现后恢复。未解除锁屏、改变电源计划或修改系统刷新率。

**关屏组**使用同一 X11 桌面，逐秒读取 DPMS。Auto Video 与 mpv 都使用 Vulkan Video、gpu-next、x11vk、immediate、音频时钟和相同的 Vulkan 队列配置。VLC 选择 GL 和自动硬解，进程内关闭垂直同步等待。窗口保留 4K 输出。测的是播放器向 X11 窗口提供的图像和虚拟音频。**无法由此验证物理面板的流畅度、撕裂、原生 HDR 或音箱延迟。** 当前显示链路仅有 sRGB，Auto Video 和 mpv 对 HDR 输入执行 SDR 映射。

- 每次独立起播到媒体时间 478 秒，预留约 2 秒防止自动切片。按媒体时间最先达到 15 秒的样本区分起播和稳态丢帧。CPU 为播放器进程占用，100% 代表一个逻辑核。NVML 是整卡读数，包含后台任务，启动前另采 6 秒基线。pmon 进程数据只计算非空读数。
- [音画探针](../tests/sync_probe.py)仅采集本次播放器窗口的标记点和专用静音输出的监测流。音频减画面为负表示声音先到。剔除第一对，按绝对值计算每轮 P95，计时余量约 11 ms。丢帧依赖各播放器的计数口径。轮间均值对每轮等权，保留每轮结果。
- [测量程序](../tests/linux_benchmark.py)记录媒体时间、窗口尺寸和实际解码格式。[汇总程序](../tests/linux_rounds.py)校验时钟连续性、直连格式、标记覆盖率、各轮完整性和显示状态。关屏组要求每次读取均确认显示器休眠，和常规桌面测量分开汇总。Auto Video 还需在收到自己窗口的 WM_DELETE_WINDOW 后 7 秒内以 0 退出。

## AutoUI 的开销

- [控件调度](../tools/ace-idle.patch)在稳定播放时以 950 ms 为周期，在本轮构建视图前读取一次进度。合并同一媒体的连续时间通知，保留播放状态、元数据、错误及片尾事件的顺序。输入、已打开的对话框、最后 3 秒和未知时长使用原调度。视频由 libmpv 单独呈现。
- [进度分发](../tools/ace-progress.patch)让本地 OnTime 在没有积压操作或未完成请求时同步更新。保留媒体来源、绑定、世代和事件处理检查。其余事件沿用原来的分发逻辑。没有请求导出证据时，跳过长片进度历史的整份播放列表格式化。
- [语义色缓存](../tools/ace-theme-cache.patch)只保留当前线程、主题作用域、版本和明暗模式解析过的颜色，强调色仍实时读取。保持 AutoOS 主题、已有设计稿、布局和操作方式。
- `AUTO_VIDEO_UI_STATS=1` 统计宿主事件、视图构建、视频控件布局和绘制访问、轮询与同步进度数。视图耗时为墙钟时间。绘制访问只表示 AutoUI 控件经过绘制流程，不能推算视频帧率。

## 起播和退出

1. [窗口补丁](../tools/ace-wgpu-recover.patch)只发布配置成功的交换链。遇到无效表面时丢弃并重建，分别等待 30、120 ms，最多尝试三次。持续失败时明确报错并以 78 退出。普通启动可在满足条件时用 lavapipe 重启一次。测量期间关闭进程级重启。
2. [X11 子窗口](../tools/linux/gpu_surface.rs)直接绑定实际的 ACE 父窗口，在加载视频前同步位置和映射，避免等候窗口管理器发布进程列表。保持父窗口直到 libmpv 释放。Vulkan 固定使用 gpu-next，避免旧 gpu 输出卡在首帧。
3. [播放生命周期补丁](../tools/ace-video-lifecycle.patch)对已匹配媒体的输出初始化错误执行有限恢复。mpv 0.37 的输出初始化错误码可能被后续加载流程覆盖，因此还识别播放器核心对应的特定致命日志。[客户端错误码](https://github.com/mpv-player/mpv/blob/v0.37.0/libmpv/client.h#L339-L346) · [输出初始化](https://github.com/mpv-player/mpv/blob/v0.37.0/player/video.c#L218-L223) · [媒体加载流程](https://github.com/mpv-player/mpv/blob/v0.37.0/player/loadfile.c#L1643-L1771)
4. 仅在首次成功取得视频输出格式之前重建一次 Vulkan 输出，再失败则转到 OpenGL 与 auto-copy，撤销原生 HDR 请求。损坏媒体、用户停止或播放中途的错误不触发自动重播。基准把解码回退作为直连失败记录。
5. 纹理模式关闭由同一线程同时执行同步客户端调用时不合适的高级渲染控制，进程内保留 libmpv 动态库引用。每次播放仍释放引擎和渲染上下文。[libmpv 渲染线程要求](https://github.com/mpv-player/mpv/blob/v0.37.0/libmpv/render.h#L67-L91) · [渲染更新实现](https://github.com/mpv-player/mpv/blob/v0.37.0/video/out/vo_libmpv.c#L401-L412)

[逐次起播记录和中间版性能](benchmarks/linux-startup.json)按不同构建分开保存。直连通过要求至少收到两对音画标记、媒体时钟达到 3.6 秒、Vulkan 直连、正常关窗且退出码为 0。

| 阶段 | Vulkan 直连 | 满足全部条件 | 正常关窗 | 备注 |
| --- | ---: | ---: | ---: | --- |
| 修改前 | 7/8 | 7/8 | 8/8 | 一次未找到父窗口，转为纹理 |
| 修正窗口与输出选择 | 12/12 | 12/12 | 12/12 | 早期候选曾卡在旧 gpu 输出的首帧，此处已禁用该回退 |
| 中间版，部分与构建及回归并发 | 14/16 | 13/16 | 16/16 | 一次早期大量丢帧，两次转到 OpenGL |
| 最终版，显示器休眠、即时呈现 | 8/8 | 8/8 | 8/8 | 无重建或解码回退，起播丢帧均为 0 |

另一次中间版测试跨越显示器状态变化，8 次均直连且正常退出，只有 2 次满足两对标记要求。当时尚未逐次记录 DPMS，无法断定所有失败都有同一原因。该组没有并入上表。

[隔离故障构建](../tests/linux_fault_build.py)通过真实的 wgpu 错误作用域和 libmpv 输出初始化路径注入故障，正式二进制不含注入开关。窗口和 Vulkan 输出各失败一次后恢复直连。连续两次输出失败后切到 OpenGL、nvdec-copy。两种恢复都配对两次并正常关闭。连续三次窗口配置失败时按预期退出 78，未出现 panic。

早期并发回归中，损坏文件切换用例曾在引擎释放日志后收到 SIGSEGV。调试器下重复 12 次未复现，缺少该次崩溃栈，无法确认唯一根因。调整库和引擎生命周期后，同一用例并发重跑 12 次通过。加入语义色缓存后，12 组短片、9 项 ACE、3 项桌面交互、4 项 HDR 纹理和 4 组 4K 硬解回传均通过。四种编码回传使用 nvdec-copy，Vulkan Video 长测结论限于本片。
