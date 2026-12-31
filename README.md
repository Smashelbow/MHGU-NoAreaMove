# MHGU-NoAreaMove

## 原作者与来源

- **本项目是基于原作修改的版本（衍生版）**，不是从零原创，也不是任何一方官方发布。
  原 mod 的核心思路与原始 Forge（Rust）实现属于原作；本仓库在原作基础上重写为 C 插件
  并修复/扩展（原作者是原作者，不是“协助者”）。按目前可查的公开时间，来源依次为：
- **【最早来源 · B 站视频，2026-10-31】**（使用者最初从这里下载）：
  - 标题：`mhgu防止边缘换区MOD`
  - UP 主：**坏実**（B 站 mid `50347064`，<https://space.bilibili.com/50347064>）
  - 链接：<https://www.bilibili.com/video/BV1XXxr6MEzC/>
  - 发布时间：2026-10-31 10:40:11（UTC+8）；标签：怪物猎人 / MOD / 演示 / 怪猎GU / 换区气刃斩 / MHXX / MHGU
- **【后续 GitHub 源码/发布仓库，2026-11-14，晚于 B 站视频】**：
  - 仓库：`Akumi-xu/MHGU-No-Area-Move`（所有者 **Akumi-xu**，显示名 **GameAku**）
  - 链接：<https://github.com/Akumi-xu/MHGU-No-Area-Move>；原发布页（2026-11-14 存档版）：
    <https://github.com/Akumi-xu/MHGU-No-Area-Move/releases/tag/archive-2026-11-14>
  - 仓库当前 main 的 NOTICE.md（2026-12-29 起）写明“未为当前版本的原创内容另设许可证，
    此前已发布版本的许可记录保留在对应历史版本中”；本仓库所基于的 2026-11-14 快照
    带有 MulanPSL-2.0 许可文件与 NOTICE。
  - 该 GitHub 仓库页面未说明其与 B 站 UP 主 坏実 的关系，且创建/发布晚于 B 站视频，
    **不能仅凭该 GitHub 账号确认它就是原作者/首发者**；这里只把它列为后续源码仓库。
    本仓库的 C 插件重写基于该仓库 2026-11-14 快照源码与行为分析。
- **本仓库版本**：在上述原作思路与行为基础上重写为 C 插件并持续修复（v2.0 ~ v2.10），
  由 **Smashelbow** 维护：<https://github.com/Smashelbow/MHGU-NoAreaMove>。

MHGU（Monster Hunter Generations Ultimate / XX 1.4.0）Recomp 的 Forge 插件：**阻止被怪物打中、打飞、在角落击倒时误换区**；保留攀爬与跳下的自然换区；支持**收刀后按 A 手动换区**，并避免覆盖怪物尸体剥取、采集、开箱与对话。

- 项目名：**MHGU-NoAreaMove**；mod / 安装文件夹名：**NO_AREA_MOVE**；游戏内插件显示名：`No Area Move (climb/jump natural + manual A)`（不带游戏名）
- 目标游戏：MHGU **1.4.0**（`0100770008DD8000`）
- 插件接口：Forge **2.0.0** ABI（当前 ABI 2.0.10，Forge 2.0.0 加载器可正常加载）
- module id：`MHGU.NoAreaMove.v30`
- 当前发布：**v2.10.0**（mod 版本 v2.10）
- 实机验证环境：Android 版 MHGU Recomp **1.2.1** + Forge **2.0.0**
- 离线测试：**92/92**（Unicorn 执行编译后的 ARM ELF）
- 本仓库不包含游戏本体、ROM 或密钥，需自备正版游戏。

> 非官方粉丝作品，与 Capcom 没有任何关联。Monster Hunter 名称、logo 及游戏素材版权归 Capcom 所有。

## 行为一览

| 情况 | 是否换区 |
|---|---|
| 普通站立 / 走 / 跑 / 翻滚（没有按 A） | 否 |
| 被怪物打中 / 击飞 / 倒地 / 硬直 / 连打受控（group 0x40，包括在角落被打飞） | 否；按着 A 也不放行（掉崖卡死例外见下） |
| 攀爬（group 1 的 19 个实测攀爬动作） | **是，立即自然换区**，不需要按 A，不参与任何计时 |
| 跳下 / 悬崖 / 空中（group 4） | **是，立即自然换区**，不需要按 A |
| 收刀 + 正常站走/奔跑姿势 + **新按一次 A** + 附近没有可交互物（`player+0x32B4 == 0`） | **是，手动换区** |
| 附近有可交互物：怪物尸体剥取、采集点（1）、补给箱/纳品箱（5/9）、NPC（13）、搬运（17）等，`player+0x32B4 != 0` | 否；A 交给游戏正常剥取/采集/开箱/对话 |
| 正在交互动作（如 `0001:0070`）、喝药（`0001:0055`）等非正常站走/跑姿势时按 A | 否 |
| 掉悬崖 / 卡死：group 0x40 的受击/陨落动作族 `04,05,08,19,21,22,24,51,8b` 或任何 0x40 且 `physics!=0`；或任意非受击、非 group4、非攀爬且 `player+0x2505 != 0` 的空中动作（如 `0010:003f`） | 先拦截；**只在换区触发点内累计，满 1.0 秒真实游戏时间后放行**；离开触发点、落地、起身、离开该状态、死亡即清零 |
| 死亡 / 猫车（group 0x100 / 0x200）、猎人艺术（group 0x4000） | 否，任何情况下都不放行 |

说明：

- 手动键是 **Switch A**（Npad bit 0），且必须是**新按下的一次**；按住不放不会连续触发。**L 键不再有任何手动换区效果。**
- 1 秒阈值在 `src/no_area_move.c` 的 `STUCK_FRAMES`（当前 `60u`，按 60fps 帧计算）；想改 2 秒改成 `120u` 重新构建即可。
- 计时使用游戏自身的帧步长（`main+0x2126764 -> system+0x68`，f32，60fps 帧），所以 30 / 60 / 120fps 都是真实 1 秒，不是固定调用次数。
- 触发点判定：嫌疑状态下每帧调用原版 `checkAreaMove` 做探测；它命中时只会写 `sGameControl+0x4a`、`sGameControl+0x51`、`stage+0x1a4`（bit2），插件探测前保存、调用后立即恢复，所以未满 1 秒绝不会提前请求换区。

## 安装

1. 从 [Releases](https://github.com/Smashelbow/MHGU-NoAreaMove/releases/latest) 下载 `NO_AREA_MOVE.zip`。
2. 解压到游戏使用的 `mods` 目录，最终路径应为：

   ```text
   mods/NO_AREA_MOVE/romfs/nativeNX/plugins/no_area_move.nro
   mods/NO_AREA_MOVE/说明.txt
   ```

   压缩包保留了原 mod 附带的 Forge 支持文件（`exefs/subsdk9`、`romfs/nativeNX/forge/*` 等），按原目录结构解压即可。

3. **完全关闭并重新打开游戏**（只回到标题不算重启）。
4. 使用多个 mod 时，确保 `mods/load_order.txt` 中包含 `NO_AREA_MOVE`，或在游戏 Mods 界面启用它。

卸载：删除 `mods/NO_AREA_MOVE` 文件夹（或停用该 mod）并重新启动游戏。

## 手动换区怎么按

1. 收起武器，走到或跑到地图边缘的换区触发点。
2. 确保附近没有可剥取/采集/开箱/对话的目标（此时 `player+0x32B4 == 0`）。
3. **按一次 A** 即可换区；不需要长按，也不要按 L。

**在怪物尸体旁**：只要尸体还可以剥取，`player+0x32B4` 就非 0，按 A 会正常剥取而不会换区；剥取完毕或离开可交互范围后该值归零，再按 A 即可手动换区。采集点、补给箱、NPC 同理。

## 掉落悬崖 / 卡死保护

被怪物打下悬崖时，猎人可能停留在受击/陨落动作（实机日志见过 `0040:0021`、`0040:0024`）或拿刀空中动作（实机日志见过 `0010:003f`）无法恢复。插件对这些状态：

- 先拦截，不立即换区；正常在角落被击倒/打飞（通常 1~3 秒）会自然起身/落地，计时清零，不会被打换区。
- 只在猎人**实际位于换区触发点内**时累计游戏时间（探测原版 `checkAreaMove` 并回滚其副作用）；连续满 1 秒才调用原版放行换区。
- 离开触发点、落地、起身、离开该动作、死亡都会清零计时。
- 攀爬与 group 4 跳下/空中永远不参与该计时，始终立即放行。

如果猎人已经掉出换区触发体的范围（原版 `checkAreaMove` 只在触发体内返回命中），计时不会开始，也就不会触发换区。

## 日志关键字（Forge info 级别）

```text
[noarea] loaded base=... target=...: climb/group4 natural; manual A (sheathed, no interactable) ; knockback/airborne stuck in exit trigger 60 game frames (1 s) allowed
[noarea] block first: group=.... act=.... drawn=.. hp=.. physics=.. cat=.. A=.
[noarea] blocked hit/hold: group=0040 act=.... drawn=.. hp=.. physics=.. cat=.. A=.
[noarea] allow: reason=1..4 group=.... act=.... drawn=.. hp=.. physics=.. cat=.. A=.. stuck=..
```

- `reason`：`1` = 手动收刀 + A（附近无可交互物）；`2` = 攀爬；`3` = group 4 跳下/空中；`4` = 受击/空中状态在触发点内卡满 1 秒。
- `cat` = `player+0x32B4` 可交互物类别（0 = 无）。
- `stuck` = 放行时在触发点内已经连续累计的 60fps 帧数（满 60 即 1 秒）。
- 每种 `allow reason` 与 block 日志只在首次出现时打印；`allow` 只在原版 `checkAreaMove` 真的返回非 0 时打印。

## 构建与测试

需要 Python 3.10+、一套 ARM 交叉编译器（Zig，或 `arm-none-eabi-gcc`），以及 `pip install -r requirements-dev.txt`（capstone / unicorn / keystone-engine）。

```bash
# Zig：把 zig 放到 PATH，或设置 ZIG=/path/to/zig
python build.py          # 独立检出：写入 romfs/nativeNX/plugins/no_area_move.nro
python test_emulation.py # 92 项离线断言
```

在工作区（`.research/no-area-move-src`）里运行时，`build.py` 会写入 `mods/NO_AREA_MOVE/romfs/nativeNX/plugins/no_area_move.nro`。

当前构建产物：

- `no_area_move.nro` 12,288 字节，SHA-256 `85B1ED53A108B8DFAD46A6E7B4F260A332F36D441AB3C6F0C0596CDE2105A480`
- 动态导入 4 个：`forge_mem_getMainTextAddr`、`forge_hook_create`、`forge_log`、`forge_input_isDown`
- 无 VFP/NEON 指令

**Forge 版本坑**：Forge 2.0.0 加载器只接受 `forge_onLoad` 声明的 `major=2, minor=0`；写 2.1.0 之类会导致插件被静默跳过（`active=false`，`forge_onInit` 不执行）。本项目 ABI 为 2.0.10，请不要改高 minor。

## 关键地址与字段（MHGU 1.4.0，main text 基址 0x200000）

| 说明 | 位置 |
|---|---|
| `sStage::checkAreaMove`（hook 目标，函数头 `E92D4FF0`） | `main+0x50005C` |
| 本地玩家 helper / sPlayer 指针 | `main+0x276278` / `main+0x1885B58` |
| 动作 group / act / 物理模式 | `player+0x2506` / `+0x250A` / `+0x2505`（u8，0=落地，2=空中） |
| 武器状态（1 拔刀，0 收刀） | `player+0x114C`（u8） |
| 生命 | `player+0x13D6`（s16） |
| 附近可交互物类别（0=无） | `player+0x32B4`（u32） |
| sGameControl 指针；换区副作用 | `main+0x188CA48`（运行时 `0x1a8ca48`）；`+0x4a` 下一区域、`+0x51` 出现点 |
| 换区请求标志 | `stage+0x1A4` bit2 |
| 帧步长 f32（60fps 帧） | `main+0x2126764` → `system+0x68` |
| group 0x40 受击族 handler | `0x4ba82c`（04,05,08,19,24,51,8b）、`0x4bde24` variants 0/1（21,22） |
| 攀爬动作（group 1） | 08,09,0a,0b,0c,1e,1f,20,21,22,23,27,28,29,2a,2b,2c,69,8c |

## 已知限制

- 只支持 MHGU v1.4.0；安装 hook 前核对 `checkAreaMove` 函数头 `0xE92D4FF0`，不符只写错误日志、不改游戏。
- 蹲下不会自然换区（旧版蹲下表里的 23/24 实际是翻滚，已删除；要恢复真实蹲下换区需先实录蹲下时的 `group:act`）。
- 掉悬崖卡住要在触发点内约 1 秒才会自动放行，期间没有逃生键。
- 站在未剥取完的尸体/采集点/箱子/NPC 旁时 `player+0x32B4 != 0`，按 A 不会手动换区（会正常交互）；离开后归零再按 A。
- 拦截后玩家仍可能继续走进原来的换区通道/墙边，游戏不会自动传送。

## 仓库结构

```text
build.py                 独立检出/工作区两用构建脚本
src/no_area_move.c       Forge C 插件源码
src/nro_start.S/nro.ld    NRO 头、链接脚本
src/exports.map          导出符号
test_emulation.py        Unicorn 离线测试（92 项）
romfs/nativeNX/plugins/no_area_move.nro
说明.txt                 中文说明
LICENSE / NOTICE.md      许可与来源
requirements-dev.txt     测试依赖
```

## 原作者、许可与来源

- 本仓库是**基于原作修改的版本（衍生版）**，不是从零原创：核心思路与原始 Forge（Rust）实现属于原作；
  本仓库是在原作基础上重写为 C 插件并修复/扩展（原作者是原作者，不是“协助者”）。
- 最早来源：B 站视频《mhgu防止边缘换区MOD》，UP 主 **坏実**（mid 50347064），
  <https://www.bilibili.com/video/BV1XXxr6MEzC/>，2026-10-31 10:40:11（UTC+8）；使用者最初从这里下载。
- 后续 GitHub 仓库：`Akumi-xu/MHGU-No-Area-Move`（所有者 Akumi-xu，显示名 GameAku），创建/发布于 2026-11-14，
  晚于 B 站视频。该仓库页面未说明其与 UP 主 坏実 的关系，不能仅凭该 GitHub 账号确认原作者/首发者；仅作为后续源码仓库列出。
  原 2026-11-14 快照带有 MulanPSL-2.0 许可；上游当前 NOTICE 说明当前版本未另设许可证、历史版本许可记录保留。
- 本仓库的 C 插件重写、后续修复与测试、文档更新：**Smashelbow**（2026-12）。
- 本仓库源码、构建脚本、测试和文档采用木兰宽松许可证第 2 版（MulanPSL-2.0），详见 `LICENSE` 与 `NOTICE.md`。许可不涵盖 Capcom 的游戏代码、游戏素材或其他第三方内容。
