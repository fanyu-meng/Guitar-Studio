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

## 关键帧精剪（可选，任何歌曲）

默认剪辑是整幅画面 + 竖版模糊背景，不用写任何东西。想要“多机位”的感觉（推近左手、切全景、竖版上下分屏看琴颈和右手），在歌曲 yaml 里加一段 `edit:`，**全部是数据，不用写代码**：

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

* 时间都是**工程时间**（REAPER 0 秒），重新测同步不会让剪辑错位；坐标是原片像素（左上角为原点）。
* 裁切框跑出画面时 `gcs make` 会报出具体时间点。
* 完整示例：`songs/2026-12-13-黄昏.yaml`（一条 iPhone 原片剪成横竖两版，竖版两段上下分屏）。
* macOS 上用 Accelerate 加速（`gcs/reframe.cpp`，自动编译）；其他系统自动退回 numpy/Pillow，结果相同。

## 手画吉他渐弱

除了跟随伴奏的淡出（默认），可以直接画一条只作用在吉他上的曲线：

```yaml
fade:
  mode: curve
  points: [[39.5, 0], [44.5, -9], [47.0, -18], [49.0, -30], [50.5, -inf]]   # [工程秒数, dB]
  # slopes: [...]       # 可选：每个点的斜率（线性增益/秒），不写就自动取单调平滑
timeline: {end: fade}   # 全片在渐弱结束处收尾（默认 guitar = 吉他声音结束处）
```

REAPER 渲染时这条曲线写进吉他轨的音量包络。用 `--mix` 传入已经包含这条渐弱的混音时加 `printed: true`，避免重复衰减。

## 不用 REAPER：直接用分轨

任何 DAW（Logic、Ableton、Cubase、GarageBand……）导出两条从同一时刻开始的分轨即可，混音就是分轨相加，插件效果都保留：

```yaml
stems:
  guitar: guitar.wav      # 你的吉他（已经处理过的声音）
  backing: backing.wav    # 其余所有东西；也可以写多条
video: IMG_1234.MOV
```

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

账号写在 `config/local.yaml` 的 `accounts` 里（不进 git，照抄 `config/local.example.yaml`）。发布前会逐个核对登录的账号名，对不上或没填就不传。

## 常用调整（写在歌曲 yaml 里，覆盖默认值）

```yaml
tracks: {guitar: ["^Lead Gtr$"]}   # 自动识别吉他轨不对时
sync_offset: 5.30                  # 手动指定：REAPER 0 秒在视频里的时间
fade: {start: 58.0, end: 66.0}     # 手动指定吉他渐弱区间
timeline: {tail: 2.0}              # 吉他结束后多留几秒
sync_check: spectrum               # 用频谱再独立核对一次同步，两者不一致就停下
loudness: {integrated: -16}        # 例如 Apple Podcasts 用 -16 LUFS
video: {title_hold: 6, sharpen: "cas=strength=0.3"}
```

机器相关的设置（REAPER / Chrome 路径）放 `config/local.yaml`（不进 git）。

## 没有 REAPER 时

最好的办法是导出分轨，见上面「不用 REAPER：直接用分轨」。只有 RPP、没有 REAPER 时：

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
`master.py`（响度）、`video.py`（ffmpeg 默认剪辑）、`reframe.py` + `reframe.cpp`（关键帧精剪）、`stems.py`（分轨输入）、`titles.py`（标题/封面）、`meta.py`（文案/标签）、
`pipeline.py`（串起来）、`publish/`（各平台上传）。
