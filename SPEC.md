# Auto Video 播放契约

## 窗口与主题

`src/front/app.at` 持有主题、顶栏和文件选择对话框。`viewport.at` 的视频始终挂载并按比例适配黑色画布。右侧 `playlist.at` 显示目录分组、当前条目、文件大小与选择入口，可关闭和再次展开。`controls.at` 在底部显示进度、状态、上一条、播放或暂停、下一条、静音、音量、倍速。

界面以[生成设计稿](docs/design/linux-player.png)为依据。文件名、时长、队列和视频来自实际媒体。颜色使用 AutoOS 的语义色，详见[主题采纳说明](docs/specs/theme-adoption.md)。

## Linux 视频输出

- 私有 ACE 构建默认使用 `texture`。解码选项为 `auto-copy`、`nvdec-copy`、`vaapi-copy`、`vdpau-copy` 或 `no`。无法硬解时允许 libmpv 回退。实际路径取自 `hwdec-current`。
- 仅对 BT.2020 原色且明确标注 PQ 或 HLG 的纹理启用 SDR 映射。换源后重新读取元数据。可使用 `--hdr off` 禁用。未识别或缺失元数据时不猜测 HDR。
- `--renderer gpu-next` 从 ACE 取得实际的 X11 父窗口，在加载媒体前创建、定位和映射视频子窗口。父窗口保留到播放器和子窗口释放。初始化子窗口失败时回到纹理。独立窗口由 libmpv 控制帧调度和色彩，默认目标为 BT.709 原色和 sRGB 传递函数。此模式额外允许 `--hwdec auto`、`nvdec`、`vaapi`、`vulkan`，直接互操作需逐机验证。
- `--hwdec vulkan` 自动选择 `gpu-next`，使用 x11vk，关闭独立的异步计算和传输队列。解码优先级为 `vulkan,auto-copy`。当前媒体尚未取得视频输出格式且 libmpv 确认 Vulkan 视频输出初始化失败时，重建一次 Vulkan 输出。再次失败则转 OpenGL 与 `auto-copy`，撤销原生 HDR 请求。普通媒体错误、用户停止和已经正常播放后的故障不触发重播。`vo_retries` 记录输出重试次数。
- Linux wgpu 窗口配置最多尝试三次，失败后分别等待 30 和 120 ms 再试。仍失败时向启动器报告并以 78 退出。普通启动只对 NVIDIA X11 前 20 秒内的特定 wgpu 窗口错误且已安装 lavapipe 时重启一次，使用 lavapipe 绘制界面，撤销原生 HDR 请求，将 Vulkan / NVDEC 直连切换到 `auto-copy`。显式驱动、后端或统计模式均跳过此进程级重启。
- `--hdr native` 在 Linux 自动选择 `gpu-next`。仅在单个活动 X11 输出的 EDID 与 Vulkan 高精度表面具有匹配的 PQ 或 HLG 能力时，才允许请求 `target-colorspace-hint=yes`。直接打开文件时进一步要求 ffprobe 识别到可用的传递函数。目录和选片由 libmpv 按源协商。信令按启动时的显示环境决定，不强制 SDR 片源转 PQ，不保证跨屏或热插拔后重新探测。Wayland 仅提供诊断。
- 原生子窗口活动、当前进度大于零、距离片尾超过 3 秒、选片器关闭、脚本执行完毕且无输入时，ACE 控件默认每 950 ms 更新一次，可用 `AUTO_VIDEO_IDLE_MS` 设置为 50 至 1000 ms。关闭的文件对话框不执行计时器。输入触发恢复正常调度至少 400 ms。显式 `AUTO_UI_TICK_INTERVAL_MS`、片尾、时长未知或纹理模式保留原调度。视频帧始终由独立窗口自行调度。
- 空闲时只合并同一视频连续的进度通知，先读取进度再更新布局。仅当媒体绑定和代次有效、事件队列为空、实例没有在途请求和待发布结果时，允许原生时钟的本地 `OnTime` 同步执行。换源、播放状态、错误和片尾仍按顺序处理。启用 `AUTO_UI_EVIDENCE_PATH` 时保留完整状态历史。
- `--metrics` 在播放期间按界面调度向标准错误输出以 `[auto-video]` 开头的 JSON，两次采样间隔至少 500 ms。`AUTO_VIDEO_UI_STATS=1` 额外输出 `[auto-video-ui]` 累计计数。视频帧、解码丢帧、纹理提交计数、音画时钟和颜色参数仅在对应接口可用时有效。选项对应 `AUTO_VIDEO_RENDERER`、`AUTO_VIDEO_HWDEC`、`AUTO_VIDEO_HDR` 与 `AUTO_VIDEO_METRICS=1`。
- `vulkan_direct` 要求实际解码器与输出帧格式均为 Vulkan 且渲染器为 gpu-next。基准另检查输入帧格式。`controls_idle` 表示控件已降频。`gamma` 和 `primaries` 描述片源，`hdr_requested` 与 `target_hint` 描述信令请求和选项。`target_transfer` 可能为空。以上字段均无法确认显示器已进入 HDR。
- AutoOS 的语义色与边框按当前主题作用域、版本及明暗模式缓存，强调色单独实时解析。主题切换会废弃旧缓存。
- `AUTO_VIDEO_SCREEN_OFF=1` 用于显示器已休眠的 Vulkan 播放。libmpv 请求 `vulkan-swap-mode=immediate`，保留音频时钟。AutoUI 在未指定 `ICED_PRESENT_MODE` 时使用 `no_vsync`。此选项只在启动时读取，不改变系统锁屏、显示或电源设置。亮屏时可能撕裂，默认关闭。

## 文件与服务

| 入口 | 播放来源 | 行为 |
| --- | --- | --- |
| 桌面文件参数或 `AUTO_OPEN_PATH` | 本地绝对路径 | 直接播放，跳过首次扫描 |
| 桌面“打开文件” | AutoUI `FileDialog` 返回的单个文件路径 | 接受后播放，取消保持原状态 |
| Web“打开文件” | `file_picker.vue` 生成的 blob URL | 只在本地播放，换源或卸载时回收，折叠列表不影响播放 |
| 目录 | `AUTO_MEDIA_ROOT` 或 `pac.at` 的 `media_root` | 按目录递归建立队列，默认根为空 |

桌面 `desktop_api: "av"` 使用 ACE 独立进程的本机临时端口代理。Web 使用 AutoWeb 生成的 Rust 服务，`src/back/api.at` 注册 `GET /api/player/status` 以启用后端生成。该路由只检查服务是否响应。

- 两端用 `Http.get_json("/api/media/scan")` 读取 `entries` 和 `root_missing`。响应已解析，不能重复做 JSON 转换。服务不可达、根目录缺失和空目录分别提示。
- 条目使用 `id`、`title`、`name`、`rel_dir`、`size_str` 与 `video_url`。按目录分组并保留扫描顺序。服务以 `/api/media/stream/{id}` 提供媒体流，支持 HEAD 与字节范围请求。
- 重新扫描会请求索引并选择首项。Linux 私有构建在显式扫描时刷新索引。当前 Web 生成服务将索引缓存在进程内，文件变化后可能需要重启服务。

## 共享状态

`player_store.at` 维护 `PlayerStore`。启动时优先处理桌面文件参数，否则加载媒体库。空库清除当前项、时长、进度、错误和音轨状态。选片按媒体令牌识别条目，换源时清空进度、时长和错误。重选同一队列项时保留已知时长，避免没有新元数据事件时失去跳转能力。本地文件用独立的 `local-file` 标识，不误亮队列条目。

| 受控视频接口 | 单位和含义 |
| --- | --- |
| `src`、`paused` | 当前地址、播放状态的反值 |
| `position` | 秒，目标改变时触发跳转。进度条回传 0 到 1 的比例，已知时长时才能换算 |
| `volume`、`muted` | 音量 0 到 100，步长为 5。调整音量解除静音 |
| `rate` | 倍速在 0.5、0.75、1、1.25、1.5、2 间循环 |
| `OnTime`、`OnDuration` | 真实位置和时长，单位为秒 |
| `OnPlayState`、`OnEnded` | 同步播放状态，队列中播完后自动下一条，末项回到首项 |
| `OnMediaError` | 显示播放错误并停止，切换到有效条目可恢复 |

Chromium 播放超过一秒且音频解码字节为零时提示可能缺少音轨或浏览器不支持。没有该计数器时不推断声音状态。Web 端播放达到半秒、已有媒体数据但视频宽或高为零时提示缺少画面，尺寸恢复后撤回。两种提示均不能确定源文件的编码。分辨率、编码和码率不从文件名推断。

[运行和自动化命令](README.md) · [Linux 验证结果与边界](docs/linux-playback.md)
