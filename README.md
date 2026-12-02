# auto-video

视频播放器，使用 AutoLang / AutoUI 开发的独立应用。

本仓是首批产品源码基线；当前能力以导入版本为准，仓库描述中的产品方向不表示全部已实现。

## 运行

安装对应版本的 `auto` CLI 后，从本仓根执行：

```sh
auto run
auto run -r vm
```

前端端口：`17828`。后端端口：`17829`。

共享 StyleKit 已固定在 `vendor/stylekit`，无需相邻 auto-lang 示例目录。

配置 `AUTO_MEDIA_ROOT` 指向自己的媒体目录；原始开发机路径已移除。真实视频播放还需要对应媒体运行库。

默认入口为播放器，视频社区来源保留在 `references/019-video-app`，短期不部署社区服务。

## 来源与组合

来源提交、路径与文件 hash 见 `SOURCE-IMPORT.json`。首次导入提交保留在 `source-sync` 分支；完整 v0.5 恢复后从该基线导入差异，再与产品开发线合并。

AutoOS 通过 [`apps/030-video-player`](https://github.com/auto-stack/auto-os/tree/v0.6-dev/apps/030-video-player) submodule 固定本仓版本；教学 Demo 保留在来源仓。

已有测试随源导入；端口与平台相关测试需要按本仓配置准备运行环境。安装/启动与双端完整功能验收是不同检查项。

## ACE 桌面验收（auto-os/PLAN-064 B-A20）

独立窗 ACE 包面验收（真实受检回环媒体代理 + `libmpv-2.dll` 解码播放/暂停/seek/结束/错误/双实例隔离/关闭重开与资源回收 + `AUTO_UI_ENGINE=vm` 拒绝反例，零测试内隐式编译）：

```sh
AUTO_UI_TOOL_BIN=<candidate>/auto-ui-tool.exe \
AUTO_MPV_LIB=D:/autostack/tools/mpv/libmpv-2.dll \
python -m unittest discover -s tests -p ace_acceptance.py -v
```

桌面宿主派发由 AutoOS `apps.manifest`（`030-video-player` `"launch": "ace"`）经 `os-desktop` 实测覆核。

## 主题采纳（auto-os/PLAN-058）

- `vendor/themes` 为 UI 管理渠道发布的固定版本快照（`themes` 0.2.0，内容
  digest `9fa07742dc68aa5377ae06cb2d966386002063f184c515b6c5dddf8a6bef838e`），
  经 `pac.at` `dep themes` 消费；快照不可二次编辑、非第二权威源。
- 主合同（宿主策略/跟随/拒绝语义）在 **auto-os/PLAN-058**
  （`auto-os` 仓 `docs/plans/058-media-products-theme-adoption.md`
  与其 canonical specs）：本产品原显式 `theme: "dark"` 键已退役 =
  **follow 宿主**；`src/front/app.at` `design { theme: "Auto",
  mode: dark_mode 派生 }` 为独立默认腿（顶栏主题按钮翻转链原样，
  Plan 458/615 播种机制）。合同细则与两项目名预存红
  （media 能力臂后端生成、冻结线子模块导入解析）见
  `docs/specs/theme-adoption.md`。
- 品牌 accent（indigo）为 App 命名空间固定值豁免；媒体像素与
  viewport 底色不随主题重染。
