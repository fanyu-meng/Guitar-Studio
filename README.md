# guitar-cover-studio

把 **REAPER 工程** 和 **手机单独录的视频** 自动做成可以发布的吉他视频，然后发到
视频号 / 小红书 / Instagram / 哔哩哔哩 / YouTube。

替代以前 iMovie 里手动做的那一套：对齐、淡入淡出、加标题、调音量。

## 它做什么

| 步骤 | 说明 |
|---|---|
| 读工程 | 解析 `.RPP`，自动找出吉他轨（名字里有 guitar / gtr / 吉他 / DI / solo / lead）和伴奏轨 |
| 起止时间 | **从 REAPER 工程的 0 秒开始，到吉他声音结束为止**（再留 1.2 秒余音） |
| 吉他渐弱 | 测出伴奏 (backing track) 在 solo 结束前的 fade-out 曲线，把**同一条曲线**写进吉他轨的音量包络，再让 REAPER 带着所有插件（箱头模拟等）渲染。吉他和伴奏一起淡出 |
| 音画同步 | 手机麦克风一般只录到拨弦声。我们用“起音强度”互相关（onset cross-correlation）把手机音轨和工程里的 DI 吉他对齐，精度约 10 ms（不到 1/3 帧），还会检查两边时钟漂移 |
| 画质 | iPhone HDR (HLG/杜比视界) → 正确色调映射到 SDR BT.709（否则在微信/小红书里常常发灰、过曝）；轻度降噪、对比度/饱和度微调、自适应锐化 |
| 淡入淡出 | 视频开头 1 秒从黑场淡入，结尾 2 秒淡出到黑；音频开头 0.5 秒淡入 |
| 标题 | 开头 1~6 秒左下角淡入淡出歌名 + “周传雄 · 电吉他 Solo”；竖版视频上方常驻标题 |
| 封面 | 自动挑独奏部分最清晰的一帧，生成 16:9（B站/YouTube）、3:4（小红书）、9:16（视频号/Reels）三种带字封面 |
| 音频母带 | 统一到 **-14 LUFS 响度、-1.5 dBTP 真峰值**（YouTube / Instagram / B站 / 小红书 / 视频号 / Spotify 播客的通用标准）。方法：静态增益 + 4 倍过采样限幅，不用会“抽吸”的动态 loudnorm |
| 两个版本 | `_16x9.mp4`（1920×1080，B站、YouTube），`_9x16.mp4`（1080×1920 模糊背景填充，小红书、视频号、Instagram） |
| 文案 | 每个平台按各自限制生成标题、正文和 hashtag（常用：电吉他、电吉他solo、摇滚 + 歌手 + 歌名 + 每首歌另配的好玩标签） |
| 发布 | **先人工确认**：`gcs approve` 之后才允许发布。发布前逐个核对登录的账号名，对不上就不传 |

## 《黄昏》精剪版（2026-12-13）

此工作树位于原项目的 `黄昏/studio/`。本次拍摄使用 iPhone 横屏 HLG 原片，另有一份 REAPER 导出的 24 位未母带混音。第二版输出到本工作树的 `export/v2/`。第一版保留在 `export/`。

从本工作树根目录复现本次导出（macOS、命令行开发工具、系统行楷与苹方字体）：

```bash
../../.venv/bin/python tools/restore_sunset.py --fast-fade
../../.venv/bin/python -m gcs make songs/2026-12-13-黄昏.yaml --mix export/v2/work/fast_fade.wav
```

- `tools/restore_sunset.py` 从 `../黄昏/export/work/gcs_mix.wav` 读取旧混音，以原始单声道录音做相消校验，保留原工程的渐弱和立体声伴奏。`--fast-fade` 从 39.5 秒开始单独降低吉他音量，47 秒时比第一版低 18 dB，50.5 秒归零。
- `fade.mode: sunset_solo` 按上述包络分析吉他结束时间，在 51 秒结束全片。传入的混音必须已包含这条吉他包络，避免对伴奏重复衰减。
- `sync_check: spectrum` 复核起音互相关。吉他素材的起始偏移为 2 秒，必须使用工程时间轴。各段测量值随状态保存在 `export/v2/state.json`。
- `edit: sunset` 启用本次拍摄的镜头表、轻度调色和字幕，横竖两版共用解码帧，封面和片头只写歌名和歌手。其他歌曲仍走默认剪辑流程。
- 审片后沿用下方确认和发布流程。在此工作树中可用 `../../.venv/bin/python -m gcs` 代替 `.venv/bin/gcs`，确保加载当前分支。

## 每次的流程

1. 在 REAPER 里录好（工程里有伴奏轨 + 吉他轨），手机视频放进工程文件夹（或 ~/Downloads）。
2. 新建一个歌曲文件，例如 `songs/2026-12-13-黄昏.yaml`（照抄格式，改歌名、歌手、文案、视频文件名）。
3. 渲染：
   ```bash
   .venv/bin/gcs make songs/2026-12-13-黄昏.yaml
   ```
   结果在 `<工程文件夹>/export/`：两个 mp4、三张封面、`posts.md`（各平台文案）、`state.json`（同步偏移、fade、响度等数据）。
4. **看视频，确认没问题**，然后：
   ```bash
   .venv/bin/gcs approve songs/2026-12-13-黄昏.yaml
   ```
5. 发布：
   ```bash
   .venv/bin/gcs publish songs/2026-12-13-黄昏.yaml
   ```
   默认只**填好**所有平台的上传页，等你检查后自己点“发布”。确认自动发布没问题后可以加 `--submit` 让它直接点发布。
   只发某个平台：`-p bilibili -p youtube`。

## 第一次安装（Mac）

```bash
git clone https://github.com/fanyu-meng/Guitar-Studio.git ~/Guitar-Studio
```

```bash
cd ~/Guitar-Studio && ./setup.sh
```

```bash
.venv/bin/gcs browser --login
```

第二条命令会打开一个**专用的 Chrome**（独立配置文件 `~/.gcs/chrome-profile`），里面打开五个平台的登录页，扫码/登录一次即可，之后会一直记住。用普通 Chrome 而不是自动化浏览器，是因为 Google、微信、小红书经常拒绝自动化浏览器登录。

核对账号：
```bash
.venv/bin/gcs publish songs/2026-12-13-黄昏.yaml --check-accounts
```

账号（`config/defaults.yaml` → `accounts`）：

| 平台 | 账号 |
|---|---|
| 视频号 | your_account_name |
| 小红书 | your_xiaohongshu_name |
| Instagram | your_instagram_handle |
| 哔哩哔哩 | your_account_name |
| YouTube | your_youtube_channel |

## 常用调整（写在歌曲 yaml 里，覆盖默认值）

```yaml
tracks: {guitar: ["^Lead Gtr$"]}   # 自动识别吉他轨不对时
sync_offset: 5.30                  # 手动指定：REAPER 0 秒在视频里的时间
fade: {start: 58.0, end: 66.0}     # 手动指定吉他渐弱区间
timeline: {tail: 2.0}              # 吉他结束后多留几秒
loudness: {integrated: -16}        # 例如 Apple Podcasts 用 -16 LUFS
video: {title_hold: 6, sharpen: "cas=strength=0.3"}
```

机器相关的设置（REAPER / Chrome 路径）放 `config/local.yaml`（不进 git）。

## 没有 REAPER 时

`gcs make ... --no-reaper` 直接用工程里的原始音频混音（**没有插件效果**，只适合预览同步/剪辑点），
或者 `--mix 已导出的混音.wav`（渐弱会作用在整个混音上）。

## 已知限制

* 五个平台都没有给个人账号的官方上传 API（YouTube 的 API 对未审核应用会强制设为私享），所以发布用浏览器自动化。
  网页改版后某一步的选择器可能失效：这时那个平台会报错、其他平台继续，没完成的部分在打开的标签页里手动补上即可。
* 发布只能在登录过的那台 Mac 上运行。
* 吉他轨如果没有直接录 DI、而是只有多轨里混在一起的音频，同步会退回到用整个混音对齐。

## 开发

```bash
.venv/bin/pytest -q
```

```bash
.venv/bin/gcs inspect "~/Documents/REAPER Media/黄昏/黄昏.RPP"
```

代码结构：`gcs/rpp.py`（RPP 读写）、`audio.py`（混音、包络、fade 检测）、`sync.py`（音画同步）、
`master.py`（响度）、`video.py`（ffmpeg）、`titles.py`（标题/封面）、`meta.py`（文案/标签）、
`pipeline.py`（串起来）、`publish/`（各平台上传）。
