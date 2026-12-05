# 统一语音分段与对齐链路（faster-whisper 优先 / 兼容 WhisperX）

本次有听力才使用。先问范围与功能；已有原音指纹一致的时间转写先复用。新装环境默认优先轻量 `faster-whisper`（免 2GB+ PyTorch，约 80–150MB，原生输出逐词时间戳）；电脑上已有 WhisperX 环境（https://github.com/m-bain/whisperX ）时直接复用，不重复安装另一套。

## 1. 探测与按需准备

```bash
python3 scripts/speech_runtime.py probe
python3 scripts/doctor.py --whisperx-python 环境中的Python
python3 scripts/speech_runtime.py prepare --root 用户目录/speech-env --cache 用户目录/speech-cache
```

`EXAM_WHISPERX_PYTHON`、`EXAM_SPEECH_PYTHON` 或 `--python` 可指向现有虚拟环境；不解析其可执行文件软链接到系统 Python。Windows 为 Scripts/python.exe，Mac 为 bin/python。

prepare 默认仅报告需要安装的内容与目录；说明修改范围和空间占用，收到安装授权后加 `--install-approved`。默认 `--engine faster_whisper`（如需兼容旧版可指定 `--engine whisperx`），**国内网络推荐加 `--mirror cn`**（启用清华 pip 镜像与 `hf-mirror`，也可自行设置 `HF_ENDPOINT` / `PIP_INDEX_URL`）。新建独立虚拟环境，默认 CPU，不要求 CUDA/API Key。安装、资源准备共用有界预算（默认 180 秒），失败保留完整错误与已完成目录，不无限重装、不使用管理员命令。

```bash
python3 scripts/speech_runtime.py prepare --install-approved --mirror cn --root 用户目录/speech-env --cache 用户目录/speech-cache --seconds 180
```

## 2. 短音频试跑 → 转写或复用 → 题组窗口 → 对齐 → 单题语境

```bash
python3 scripts/listening_pipeline.py run --audio WORK/原音.mp3 --exam WORK/exam.json --plan WORK/generation-plan.json --source-ledger WORK/source-ledger.json --python 环境中的Python --cache 用户目录/speech-cache --out WORK/listening --seconds 600
```

- 没有时间转写时：先真实处理 25 秒，成功再跑整卷（CPU/int8），国内下载模型可加 `--hf-endpoint https://hf-mirror.com`。
- 使用 `faster-whisper` 时，转写产物自带逐词时间戳，`listening_pipeline.py` 自动直接构建 `aligned.json`，跳过重型 PyTorch 对齐；使用 WhisperX 对齐时，`align_whisperx.py` 对个别缺失时间的数字/符号会自动前后线性插值并记入 `warnings`，不再因 1 个词中断整卷。
- 窗口与单题匹配自动归一化常见英语缩写与数字，并在精确匹配不足时启用模糊匹配候选（标 `needs_review`），单题失败不影响其余题目切出。
- 已有同源时间转写时加 `--transcript WORK/transcript.json`；人工修订题组窗口用 `--windows WORK/windows-reviewed.json` 续跑。

## 3. 试听复核 → 真正裁剪 → 构建与浏览器验收

Agent 实际试听首尾并核对题意后，在候选清单逐项写具体 `evidence` 与 `verified=true`；题组条目记录至少三个英文词的 `opening_quote` 和 `closing_quote`。

```bash
python3 scripts/listening_pipeline.py cut --audio WORK/原音.mp3 --manifest WORK/cuts-reviewed.json --transcript WORK/listening/aligned.json --out WORK/audio-out
```

若个别小题确实无法切出独立语境，可加 `--allow-partial` 保留全部已核对题组和其余逐题切片，并在计划里记录 `listening_delivery.mode="partial"`，未切出小题自动回退所属题组播放器并标注待核，避免 1 题卡死整卷。

整段进入 `audio-out`，单题进入 `audio-out/questions`，自动沿用 `scripts/audio_wiring.py` 接入 HTML。更新文字不重切；同源且切点不变才复用缓存。
