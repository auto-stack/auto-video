# 主题采纳合同（theme-adoption）

> 来源：auto-os/PLAN-058（2026-11-04 work 候选 T-03）。宿主主合同：
> auto-os `docs/specs/shell/host-theme-policy-and-delivery.md`；
> 本批登记页：auto-os `docs/specs/apps/product-theme-batch-058.md`。

## 消费形态

- **固定快照**：`vendor/themes` = UI 管理渠道发布的官方主题包快照
  （`themes` 0.2.0，内容 digest
  `9fa07742dc68aa5377ae06cb2d966386002063f184c515b6c5dddf8a6bef838e`，
  per-file sha256 与源包校验同律：pac.at `2e66212b…`、themes.at
  `329c2d56…`）。快照不可二次编辑、非第二权威源；升级 = UI 发新快照
  替换 + 本仓重验。
- **pac 声明**：`dep themes { path: "vendor/themes" }`；原显式
  `theme: "dark"` 键**退役** = **follow 宿主**（宿主策略完整快照 >
  本 design 默认 > legacy 回退）。品牌 accent（indigo）保留豁免。
- **源内导入**：`use themes.themes: Auto, Solarized`（031/C-11 注册链）。
- **design 默认**：`theme: .theme_name`（默认 Auto） + dark_mode 位派生 mode（默认 true=
  暗色，与原 pac theme:"dark" 的独立默认一致）；顶栏主题按钮
  ToggleDarkMode 翻转链原样（Plan 409 根件魔法变量契约，变量名勿改）；
  env/宿主链沿 Plan 458/615 播种机制。

## 豁免与不变量

- 品牌 accent（indigo）为 App 命名空间固定值豁免。
- 内容域豁免：媒体像素、viewport 黑/透明底、解码画面不被主题重染
  （viewport 媒体面与主题面分离）。
- §2.2 视觉语言不变量（发丝线扁平、无卡片阴影渐变）由主题 token 承载，
  不引入新装饰面；诚实降级契约（无假标题/假时长/假分辨率字面量）保持。

## Linux 与 Web 验证

- 桌面使用 `tools/build_linux.py` 编译的 ACE。AutoUI 工作树基于 `5245b313`，其多组件加载流程会跳过根组件 design。仓库内的 `tools/ace-package-theme.patch` 在加载和缓存恢复时绑定主题选择字段，按当前组件帧发布主题候选，并继续校验官方主题包。缓存只保存选择字段，格式升为 v2。未改动外部源码或主题快照。
- `python3 tests/linux_desktop.py -v` 通过真实启动器打开中文路径，在播放时切换 Auto 明暗，核对队列空白处由 `#0f0f12` 变为 `#ffffff`、视频两侧黑边保持黑色、时间继续前进。独立启动支持 `AUTO_UI_THEME=light`。没有显式设置时应用默认深色。
- 在隔离副本内把初始族设为 Solarized，去除变化的媒体代理端口，分别验证首次构建和缓存命中。两次面板色均从 `#073642` 变为 `#eee8d5`。应用没有另设主题族选择菜单。真实 AutoOS 会话里的策略投递、切换和跨进程联动尚待验证。
- Web 端由根组件持有 `theme_name`、`dark_mode` 和 `accent_color`。Playwright 核对顶栏背景明暗变化、黑色画布、媒体地址和进度。新增 `src/back/api.at` 后当前工具链能生成实际 Rust 媒体服务，已通过真实扫描与播放测试。
- 以前的 Windows VM 验证记录见 `tests/test_058_theme.py` 与 `tests/vm-smoke.mjs`。本次以 Linux ACE 和 Chromium 为准，未复验旧 VM 工具链。
