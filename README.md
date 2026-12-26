# Auto Video

AutoLang / AutoUI 视频播放器。Linux 桌面使用 ACE 和 libmpv，Web 使用浏览器的 HTML 视频元素。两端共享队列与播放状态。[Linux 播放验证与竞品调研](docs/linux-playback.md)列出了各格式结果、测试边界和下一阶段目标。

## Linux 桌面

本机有带 `mpv-widget` 的 AutoUI 运行时和 `libmpv.so.2` 时，可从本仓根目录直接启动。使用 Python 3.10 或更高版本。

```sh
python3 play.py                         # 打开窗口，用“打开文件”选片
python3 play.py "/path/to/影片.mkv"       # 直接打开单个文件
python3 play.py "/path/to/video-folder"  # 递归加载队列
AUTO_UI_THEME=light python3 play.py
python3 play.py --renderer gpu-next --metrics "/path/to/4K.mp4"
python3 play.py --hwdec vulkan --metrics "/path/to/4K.mp4"
python3 play.py --hwdec vulkan --hdr native --metrics "/path/to/HDR.mkv"
python3 play.py --hwdec no "/path/to/影片.mkv"
```

参数优先于环境变量。无参数时依次读取 `AUTO_OPEN_PATH`、`AUTO_MEDIA_ROOT`。均未设置时从空库启动。目录扫描的候选视频扩展名有 MP4、M4V、MKV、WebM、MOV、AVI。TS、FLV、WMV 可直接打开。

### Linux 硬解与 HDR

下列能力需要本仓私有构建。默认 `texture` 将画面交给 AutoUI，`auto-copy` 优先使用可回传帧的硬解，实际结果以 `--metrics` 的 `hwdec` 为准。可指定 `--hwdec nvdec-copy`、`vaapi-copy` 或 `no`。BT.2020 PQ 与 HLG 默认映射到 SDR，使用 `--hdr off` 可关闭纹理映射。

有窗口管理器的 Linux X11 桌面可用 `--hwdec vulkan` 启用 Vulkan Video 和 `gpu-next`。视频由 libmpv 在子窗口独立呈现，外围控件在无交互时降低刷新频率，保留 AutoOS 主题。检查 `--metrics` 中的 `vulkan_direct`、`interop` 和 `out_format`，区分实际直连与解码回退。驱动不支持 Vulkan 视频输出时可改用 `--renderer gpu-next`，走 OpenGL 和 `auto-copy`。见 [Vulkan 实测与 mpv、VLC 对比](docs/linux-vulkan-benchmark.md)和[上一轮回传路径](docs/linux-hdr-benchmark.md)。

默认输出至 SDR。运行 `python3 tools/linux_hdr_probe.py` 只读检查显示链路。显式传入 `--hdr native` 时，启动器先检查活动屏幕和 Vulkan 窗口的 PQ / HLG 能力。直接打开文件时还会用 ffprobe 匹配传递函数。无法确认时保持 SDR。通过检查后由 libmpv 申请原生色彩信令，`hdr_requested` 仅表示发起请求。实际 HDR 显示仍需在支持 HDR 的设备上核验。

Vulkan 视频输出在起播时明确报初始化失败，播放器会先重建一次 Vulkan 输出，再失败则改用 OpenGL、`auto-copy` 和 SDR。检查 `--metrics` 的 `vo_retries`、`gpu_api`、`hwdec` 可识别实际路径。若是 AutoUI 窗口配置失败，运行时最多尝试三次。NVIDIA X11 的普通启动还可在 20 秒内用已安装的 Mesa lavapipe 重启一次，可能增加 CPU 占用。显式指定 Vulkan 驱动、WGPU 后端或 `--metrics` 时禁用进程级重启。

原生窗口稳定播放时，外围控件默认每 950 ms 更新进度，输入和片尾恢复正常调度。用 `AUTO_VIDEO_UI_STATS=1` 记录界面事件、视图构建、布局和绘制次数，用 `AUTO_VIDEO_IDLE_MS=500` 等值调整控件更新间隔。见[多轮同机对比与起播回归](docs/linux-startup-benchmark.md)。

若 X11 显示器休眠后出现视频卡顿，可在启动 Vulkan 播放时设置 `AUTO_VIDEO_SCREEN_OFF=1`。该选项启用即时呈现，不操作锁屏或显示器电源。亮屏使用可能撕裂，日常播放建议保留默认设置。

### 准备运行时

- 在 Ubuntu 24.04 上安装 `libmpv2`。其他位置的库可用 `AUTO_MPV_LIB` 指定绝对路径。
- `AUTO_UI_TOOL_BIN` 可显式指定可执行文件。否则依次查找本仓 `target/ace`（优先 release）、相邻的 AutoOS 桌面运行时、AutoUI 构建目录和 PATH。普通的 Vue 生成工具可能没编入视频解码支持。
- 推荐在完整的 AutoStack 源码工作区执行下列构建。需要 Git、Rust/Cargo、AutoUI 的 Linux X11 构建依赖。默认在本仓的上一级查找 `auto-ui`、`auto-lang`、`auto-web` 等依赖，可设置 `AUTOSTACK_ROOT` 改变位置。依赖已缓存时可加 `--offline`。

```sh
python3 tools/build_linux.py --release
python3 play.py
```

构建脚本在临时副本上解析 Cargo.lock，应用[多组件主题修复](tools/ace-package-theme.patch)、[目录刷新修复](tools/ace-media-rescan.patch)、[硬解和统计](tools/ace-playback.patch)、[色调映射](tools/ace-hdr.patch)、[X11 视频窗口](tools/ace-gpu.patch)、[控件调度](tools/ace-idle.patch)、[窗口恢复](tools/ace-wgpu-recover.patch)、[视频生命周期管理](tools/ace-video-lifecycle.patch)和[进度事件处理](tools/ace-progress.patch)，生成 `target/ace/release/auto-ui-tool`。省略 `--release` 会生成 debug 版本。相邻仓库保持原样。外部旧版运行时可能只切换主题图标，面板颜色保持不变。主题策略与适配范围见[主题说明](docs/specs/theme-adoption.md)。

## 回归验证

桌面测试需要 FFmpeg（含 ffprobe、x264、x265、libvpx、libaom 等编码器）、Xvfb、xauth、Python Pillow、ALSA 和可用的图形驱动。测试使用自动生成的素材，运行时需允许绑定本机回环端口。

```sh
python3 tests/linux_playback.py             # 12 组起播检查
python3 tests/linux_playback.py --full      # 额外要求每组播至片尾
python3 tests/linux_playback.py --full hevc av1 4k
python3 tests/linux_desktop.py -v           # 文件选择和明暗主题
python3 tests/linux_hwdec.py                # 4K H.264、HEVC Main 10、VP9 和 AV1
python3 tests/linux_hdr.py -v               # PQ、HLG、SDR 和关闭映射
python3 tests/linux_gpu_window.py -v        # 真实 X11 桌面，控件唤醒、切片和文件选择器
python3 -m unittest discover -s tests -p 'test_linux_*.py'
bash tests/hdr_pixels.sh                    # 实际 WGSL 的离屏渲染读回
xvfb-run -a -s '-screen 0 1280x800x24 -noreset' python3 -m unittest discover -s tests -p ace_acceptance.py -v
bash tests/assert-style.sh
```

ACE 验收沿用同一入口。Windows 可显式设置 `AUTO_UI_TOOL_BIN` 指向 `auto-ui-tool.exe`、`AUTO_MPV_LIB` 指向 `libmpv-2.dll`，运行上面的 unittest 命令并去掉 xvfb-run 前缀。

## Web

使用兼容的 `auto` CLI、AutoUI 工具、Rust 与 pnpm。以下命令创建独立测试库并启动真实的媒体服务。日常使用时可把 `AUTO_MEDIA_ROOT` 换成自己的目录。默认前端端口为 17828，后端为 17829。

```sh
python3 tests/make_web_media.py
AUTO_MEDIA_ROOT="$PWD/tmp/web-media" auto run
```

另开终端执行测试。可设置 `VIDEO_PLAYER_URL` 指向实际前端地址。若使用系统 Chrome，省略 `VIDEO_BROWSER_CHANNEL=bundled`。浏览器的编解码支持因构建而异。

```sh
cd tests
pnpm install --frozen-lockfile
pnpm exec playwright install chromium
VIDEO_BROWSER_CHANNEL=bundled pnpm exec playwright test
```

## 设计与来源

- 先生成[播放页设计稿](docs/design/linux-player.png)，再按稿实现。保留[生成提示词](docs/design/prompt.md)与 Linux 播放测试片的[深色](docs/design/linux-dark.png)、[浅色](docs/design/linux-light.png)实机截图。
- [播放契约](SPEC.md)记录各端行为。官方主题包固定在 `vendor/themes`，StyleKit 固定在 `vendor/stylekit`。文件选择和分页组件来自 AutoUI 的 `packages/file-dialog` 与 `packages/pagination`。
- [SOURCE-IMPORT.json](SOURCE-IMPORT.json) 记录首次导入来源。AutoOS 通过 [apps/030-video-player](https://github.com/auto-stack/auto-os/tree/v0.6-dev/apps/030-video-player) 子模块固定版本。旧社区示例保留在 `references/019-video-app`。
