# 授权与来源 / License scope and sources

## 原始来源 / Original sources

- **本项目是基于原作修改的版本（衍生版）**，不是从零原创：核心思路与原始 Forge（Rust）
  插件实现属于原作；本仓库是在原作基础上重写为 C 插件并修复/扩展（原作者是原作者，不是协助者）。
- **【最早来源 · B 站视频，2026-10-31】**（本 mod 使用者最初从这里下载）：
  - 标题：`mhgu防止边缘换区MOD`
  - UP 主：**坏実**（B 站 mid 50347064，<https://space.bilibili.com/50347064>）
  - 链接：<https://www.bilibili.com/video/BV1XXxr6MEzC/>
  - 发布时间：2026-10-31 10:40:11（UTC+8）
- **【后续 GitHub 源码/发布仓库，2026-11-14，晚于 B 站视频】**：
  - 仓库：`Akumi-xu/MHGU-No-Area-Move`（所有者 Akumi-xu，显示名 GameAku）
    <https://github.com/Akumi-xu/MHGU-No-Area-Move>（描述“MHGU 无边缘传送：成品与源码”）
  - 原发布页（2026-11-14 存档版）：
    <https://github.com/Akumi-xu/MHGU-No-Area-Move/releases/tag/archive-2026-11-14>
  - 该 GitHub 仓库页面没有说明其与 B 站 UP 主 坏実 的关系，且创建/发布晚于 B 站视频；
    **不能仅凭该 GitHub 账号确认它就是原作者/首发者**，此处只把它列为后续源码仓库。
    本仓库的 C 插件重写基于该仓库 2026-11-14 快照源码与行为分析。
  - 该快照包含 MulanPSL-2.0 LICENSE 与 NOTICE；上游当前 main 的 NOTICE.md（2026-12-29 起）
    写明“本项目未为当前版本的原创内容另设许可证。此前已发布版本的许可记录保留在对应历史版本中”，
    并保留第三方权利声明。

本项目的最初思路与原始实现来自原 mod `MHGU-No-Area-Move`（Forge Rust 插件）：
阻止普通走位换区、保留攀爬与跳下等自然换区。本仓库是在原思路与行为基础上重写的 C 插件，
修复了原版蹲下表与受击动作组冲突导致的“被怪打在角落换区”问题，并逐步加入了
手动 A 换区、剥取/采集保护、掉悬崖卡死保护等行为。

## 本仓库改动 / Changes in this repository

- C 语言重写（`src/no_area_move.c`），不再依赖 Rust/mhgu-forge crate 运行时；
- 手动换区改为收刀 + 正常站走/跑 + 新按 A，且附近有可交互物时让给游戏剥取/采集；
- 删除错误的旧蹲下表；攀爬/跳下自然换区不计时；
- 掉悬崖/受击卡死保护：1 秒只在换区触发点内累计，探测原版 checkAreaMove 并回滚副作用；
- 离线 Unicorn 测试 92 项。

本仓库不是任何一方的官方版本，与 B 站 UP 主 坏実 及 GitHub 仓库 Akumi-xu/MHGU-No-Area-Move
没有隶属关系；来源信息仅用于说明出处。本仓库的 C 插件重写、修复、测试与文档更新由
Smashelbow 维护（2026-12）。

## 许可 / License

除另有说明外，本仓库有权授权的原创源代码、脚本和文档采用
[木兰宽松许可证第 2 版](LICENSE)（MulanPSL-2.0）。

本仓库不包含 Capcom 的游戏代码、游戏本体、ROM、密钥或游戏素材。Monster Hunter 名称、
logo 及游戏素材版权归 Capcom 所有。第三方依赖及其他第三方内容遵循各自的许可和版权声明。

Unless otherwise stated, the original source code, scripts and documentation that this
repository has the right to license are licensed under the
[Mulan Permissive Software License, Version 2](LICENSE). Capcom game code, game assets,
ROMs and keys are not included; Monster Hunter names, logos and game assets belong to
Capcom. Third-party dependencies and materials remain subject to their respective
licenses and copyright notices.
