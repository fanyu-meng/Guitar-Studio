# Guitar Cover Studio 吉他翻弹视频工作室

[English](README.md) · **中文**

把 **DAW 里录的吉他**（REAPER 工程，或者 Logic、Ableton、Cubase、GarageBand 导出的分轨）
和 **手机单独录的视频** 自动做成可以发布的吉他视频：音画同步、淡入淡出、响度统一、加标题，
横竖两版，然后可选地发到 YouTube / Instagram / 哔哩哔哩 / 小红书 / 视频号。

替代以前 iMovie 里手动做的那一套：对齐、淡入淡出、加标题、调音量、导出两遍、写文案。

## 它做什么

| 步骤 | 说明 |
|---|---|
| 读工程 | 解析 `.RPP`，自动找出吉他轨（名字里有 guitar / gtr / 吉他 / DI / solo / lead）和伴奏轨；或者直接读分轨 |
| 起止时间 | **从工程 0 秒开始，到吉他声音结束为止**（再留 1.2 秒余音） |
| 吉他渐弱 | 测出伴奏在 solo 结束前的 fade-out 曲线，把**同一条曲线**写进吉他轨的音量包络，再让 REAPER 带着所有插件（箱头模拟等）渲染，吉他和伴奏一起淡出；也可以自己画曲线 |
| 音画同步 | 手机麦克风一般只录到拨弦声。用“起音强度”互相关把手机音轨和吉他干声对齐，精度约 10 ms（不到 1/3 帧），检查时钟漂移，还可以用频谱再独立核对一次（`sync_check: spectrum`） |
| 画质 | iPhone HDR (HLG/杜比视界) → 正确色调映射到 SDR BT.709（否则在微信/小红书里常常发灰、过曝）；轻度降噪、对比度/饱和度微调、自适应锐化 |
| 淡入淡出 | 视频开头从黑场淡入，结尾淡出到黑；音频开头淡入 |
| 标题 | 开头几秒淡入淡出歌名 + “歌手 · 电吉他 Solo”；竖版视频上方常驻标题 |
| 封面 | 自动挑独奏部分最清晰的一帧（或你指定的画面），生成 16:9、3:4、9:16 三种带字封面 |
| 音频母带 | 统一到 **-14 LUFS 响度、-1.5 dBTP 真峰值**（YouTube / Instagram / B站 / 小红书 / 视频号 / Spotify 的通用标准）。静态增益 + 4 倍过采样限幅，不用会“抽吸”的动态 loudnorm |
| 两个版本 | `_16x9.mp4`（1920×1080，B站、YouTube），`_9x16.mp4`（1080×1920，小红书、视频号、Reels、Shorts） |
| 关键帧精剪 | 可选：一条原片剪出“多机位”的感觉，推近左手、切全景、竖版上下分屏。全部写在歌曲 yaml 里，不用写代码 |
| 文案 | 每个平台按各自限制生成标题、正文和 hashtag，中文或英文 |
| 发布 | **先人工确认**：`gcs approve` 之后才允许发布。发布前逐个核对登录的账号名，对不上就不传 |

## 安装

需要 Python ≥ 3.10、带 `zscale` 的 ffmpeg（处理手机 HDR），用 `.RPP` 时还需要 REAPER。

```bash
git clone https://github.com/fanyu-meng/Guitar-Studio.git ~/Guitar-Studio
```

```bash
cd ~/Guitar-Studio && ./setup.sh
```

`setup.sh` 在 macOS 上用 Homebrew。Linux 上自己装好带 zimg/zscale 的 ffmpeg，再
`python3 -m venv .venv && .venv/bin/pip install -e ".[publish,dev]"`。

个人设置（账号名、语言、REAPER / Chrome 路径）放 `config/local.yaml`，不进 git，照抄
[`config/local.example.yaml`](config/local.example.yaml)。中文用户建议写上 `locale: zh`。

## 每次的流程

1. 在 DAW 里录好（伴奏 + 吉他），同时用手机拍自己弹。
2. 新建歌曲文件，例如照抄 [`examples/rpp-song.yaml`](examples/rpp-song.yaml)（REAPER）或
   [`examples/stems-song.yaml`](examples/stems-song.yaml)（任何 DAW 的分轨）到
   `songs/2026-12-13-黄昏.yaml`，改歌名、歌手、文案、视频文件名。
3. 渲染：
   ```bash
   .venv/bin/gcs make songs/2026-12-13-黄昏.yaml
   ```
   结果在 `<工程文件夹>/export/`：两个 mp4、三张封面、`posts.md`（各平台文案）、`state.json`（同步偏移、fade、响度等数据）。
   看日志：同步置信度应该大于 1.5。
4. **看视频，确认没问题**，然后：
   ```bash
   .venv/bin/gcs approve songs/2026-12-13-黄昏.yaml
   ```
5. 发布：
   ```bash
   .venv/bin/gcs publish songs/2026-12-13-黄昏.yaml
   ```
   默认只**填好**所有平台的上传页，等你检查后自己点“发布”。加 `--submit` 让它直接点发布，
   只发某个平台：`-p bilibili -p youtube`。

## 关键帧精剪（可选，任何歌曲）

默认剪辑是整幅画面 + 竖版模糊背景，不用写任何东西。想要“多机位”的感觉，在歌曲 yaml 里加一段 `edit:`：

```yaml
edit:
  grade: natural            # iPhone HLG 原片的自然调色（不是 HLG 时自动改用 ffmpeg 色调映射）
  fade: {in: 0.46, out: 3.14, black_tail: 0.26}
  title: {font: Xingkai.ttc, ornament: sun, fade_in: [0.12, 1.1], fade_out: [3.8, 5.0]}
  covers:
    - {name: 16x9, size: [1920, 1080], t: 26.2, crop: [1004, 571, 1824], title: {at: [102, 60], width: 493}}
  landscape:
    size: [1920, 1080]
    title: {at: [112, 86], width: 383}
    layout:
      crop:                 # [工程秒数, [中心x, 中心y, 裁切宽度]]，相邻关键帧之间自动缓动
        - [0.0,  [936, 589, 1738]]
        - [8.8,  [860, 625, 1560]]
        - [8.8,  [738, 716, 1104]]   # 同一时间写两次 = 硬切
  vertical:
    size: [1080, 1920]
    layout: solo
    segments: [{from: 16.7, to: 20.7, layout: split}]
  layouts:
    solo:  {x: [[0, 635], [4.2, 893]], w: 579, bottom: 1078}     # 每个数都可以是常数或关键帧
    split: {background: [11, 12, 16], panels: [
             {at: [0, 0],    size: [1080, 1048], x: 1130, y: 554, w: 703},
             {at: [0, 1056], size: [1080, 864],  x: 532,  y: 712, w: 658}]}
```

* 时间都是**工程时间**（DAW 0 秒），重新测同步不会让剪辑错位；坐标是原片像素（左上角为原点）。
* `gcs edit-template songs/<歌曲>.yaml` 生成一份骨架，切点放在吉他换气的地方，只需要改裁切框。
* 裁切框跑出画面时 `gcs make` 会报出具体时间点。
* 示例：[`examples/keyframed-edit.yaml`](examples/keyframed-edit.yaml)（单独文件，用 `edit: keyframed-edit.yaml` 引用），
  完整实例 `songs/2026-12-13-黄昏.yaml`（一条 iPhone 原片剪成横竖两版，竖版两段上下分屏）。
* macOS 上用 Accelerate 加速（`gcs/reframe.cpp`，自动编译）；其他系统自动退回 numpy/Pillow。

## 手画吉他渐弱

```yaml
fade:
  mode: curve
  points: [[39.5, 0], [44.5, -9], [47.0, -18], [49.0, -30], [50.5, -inf]]   # [工程秒数, dB]
  # slopes: [...]       # 可选：每个点的斜率（线性增益/秒），不写就自动取单调平滑
timeline: {end: fade}   # 全片在渐弱结束处收尾（默认 guitar = 吉他声音结束处）
```

REAPER 渲染时这条曲线写进吉他轨的音量包络。用 `--mix` 传入已经包含这条渐弱的混音时加 `printed: true`，避免重复衰减。

## 不用 REAPER：直接用分轨

任何 DAW 导出从同一时刻开始的分轨即可，混音就是分轨相加，插件效果都保留：

```yaml
stems:
  guitar: guitar.wav      # 你的吉他（已经处理过的声音）
  backing: backing.wav    # 其余所有东西；也可以写多条
video: IMG_1234.MOV
```

只有 RPP、没有 REAPER 时：`--no-reaper` 直接用原始音频混音（**没有插件效果**，只适合预览），
或者 `--mix 已导出的混音.wav`。

## 发布

五个平台都没有给个人账号的官方上传 API（YouTube 的 API 对未审核应用会强制设为私享），所以用浏览器自动化，
在一个**专用的 Chrome**（独立配置文件 `~/.gcs/chrome-profile`）里操作。用普通 Chrome 而不是自动化浏览器，
是因为 Google、微信、小红书经常拒绝自动化浏览器登录。第一次登录：

```bash
.venv/bin/gcs browser --login
```

账号名写在 `config/local.yaml` 的 `accounts` 里。发布前逐个核对登录的账号名，对不上或没填就不传。只核对不上传：

```bash
.venv/bin/gcs publish songs/2026-12-13-黄昏.yaml --check-accounts
```

`locale: zh` 默认发 B站、YouTube、小红书、视频号、Instagram；`locale: en` 只发 YouTube 和 Instagram。
也可以用 `platforms: {order: [...]}` 自己指定。

其他平台：在任何可导入的模块里写一个 `gcs.publish.platforms.Uploader` 子类，然后在配置里加
`platforms: {tiktok: {variant: 9x16, uploader: "my_uploaders:TikTok"}}` 并放进 `order`，
它会收到一份通用文案（`title`、`description`、`tags`）。

## 常用调整（写在歌曲 yaml 里，覆盖默认值）

```yaml
locale: zh                         # zh | en：标题、文案、标签的语言和默认平台
tracks: {guitar: ["^Lead Gtr$"]}   # 自动识别吉他轨不对时
sync_offset: 5.30                  # 手动指定：工程 0 秒在视频里的时间
fade: {start: 58.0, end: 66.0}     # 手动指定吉他渐弱区间
timeline: {tail: 2.0}              # 吉他结束后多留几秒
sync_check: spectrum               # 用频谱再独立核对一次同步，两者不一致就停下
loudness: {integrated: -16}        # 例如 Apple Podcasts 用 -16 LUFS
video: {title_hold: 6, sharpen: "cas=strength=0.3"}
```

## 已知限制

* 网页改版后某一步的选择器可能失效：这时那个平台会报错、其他平台继续，没完成的部分在打开的标签页里手动补上即可。
* 发布只能在登录过的那台电脑上运行。
* 如果没有单独的吉他干声或分轨，同步会退回到用整个混音对齐。

## 开发

```bash
.venv/bin/pytest -q
```

代码结构：`gcs/rpp.py`（RPP 读写）、`stems.py`（分轨输入）、`audio.py`（混音、包络、fade）、`sync.py`（音画同步）、
`master.py`（响度）、`video.py`（ffmpeg 默认剪辑）、`reframe.py` + `reframe.cpp`（关键帧精剪）、`titles.py`（标题/封面）、
`meta.py`（文案/标签）、`pipeline.py`（串起来）、`publish/`（各平台上传）。参与开发见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

[MIT](LICENSE)
