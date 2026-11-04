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
- **源内导入**：`use themes.themes: Auto`（031/C-11 注册链）。
- **design 默认**：`theme: "Auto"` + dark_mode 位派生 mode（默认 true=
  暗色，与原 pac theme:"dark" 的独立默认一致）；顶栏主题按钮
  ToggleDarkMode 翻转链原样（Plan 409 根件魔法变量契约，变量名勿改）；
  env/宿主链沿 Plan 458/615 播种机制。

## 豁免与不变量

- 品牌 accent（indigo）为 App 命名空间固定值豁免。
- 内容域豁免：媒体像素、viewport 黑/透明底、解码画面不被主题重染
  （viewport 媒体面与主题面分离）。
- §2.2 视觉语言不变量（发丝线扁平、无卡片阴影渐变）由主题 token 承载，
  不引入新装饰面；诚实降级契约（无假标题/假时长/假分辨率字面量）保持。

## 验证与测试设施（主检出链工具链：auto-man main 构建内嵌 lang main/ui main；本产品 VM 轨在该线为绿）

- `tests/test_058_theme.py`（本批新增反控，两腿×单 boot 序）：
  - **腿 A 显式覆盖轨**：`AUTO_UI_THEME=dark` → 队列面板像素逐位
    `#0f0f12`（Auto dark `card` 官方 token）、dark_mode 状态 true。
  - **腿 B OS 跟随轨**：env 未设 → OS 系统主题播种（本机浅色）→
    面板像素 `#ffffff`（Auto light `card` token）。
  - 诚实降级不变量：Plan-542 已否决常量（00:45/BigBuckBunny/1080P/
    H.264）零出现；证据目录 `plan-artifacts/plan-058/auto-os/video/`。
- `tests/vm-smoke.mjs` 原样保留：**ALL PASS**（诚实降级 A-F 全绿，
  本批采纳后复跑 exit 0）。

## 具名预存红（A/B 两臂同证，非本批引入；预存源 b6efa4e）

1. **media-capability 后端生成红**（阻塞真实 scan/播放腿与
   `tests/smoke.spec.ts`）：`auto service --server rust` 与 boot 期后端
   拉起均报 `backend Cargo.toml missing under rust-workspace\
   auto-video-db65e00f-back (generate_api reported success?)`——
   media_root 能力臂（无 src/back/api.at 形态，PLAN-617 T-11 承诺面）
   在冻结线（man 2bbd954+lang 2f558fc93 组树）与主检出线（lang main
   ffc59e505）两臂同样失败；photo 能力臂（photos 17833）同机制正常。
   **owner=auto-lang 后端生成（media 能力臂）**；关闭条件=该臂生成完整
   工作区 + 本产品真实 scan/播放门（smoke.spec.ts）绿。届时由 owner
   或后继批按 918 规则补验，本批不削减该承诺、不以空视图代 PASS。
2. **冻结线子模块 dep-style 导入解析红**（VM 轨）：`playlist.at:124`
   `caption_text`（`use stylekit.styles:` 子件导入）在冻结线
   plan-446 C1 fatal；主检出线正常 boot（ok=true）。**owner=auto-lang
   解析线**；本批门跑主检出线，冻结线兼容由 lang 线 owner 处置。

## 运行 env

- VM 轨：`AUTO_BIN`=主检出链 auto.exe、`AUTOUI_MCP_PORT` 钉定；
  受管媒体根 `AUTO_MEDIA_ROOT`=plan-artifacts 夹具（不触用户 E 盘——
  该根当前仅经后端消费，后端 hold 期间 VM 为诚实空态）。
