# 从整段原音到逐题精听

正式入口是 `scripts/listening_pipeline.py run`。输入本次已选试题、材料登记和完整原音。生成者准备题组原文、题号与本题证据；已有答案册原文可直接用。缺书面原文时，先结合实际转写、题卷与题号提示确认归属；无法确认时保留受影响题号并继续查证。教师无需准备字幕或时间轴。

## 1. 选用已有的转写环境

准备好 FFmpeg 与 ffprobe 后，可以直接运行下面的命令。默认优先使用已安装的 whisper.cpp 和本地模型，两者未就绪时再探测 WhisperX。显式指定 WhisperX 的 Python 或模型名时，使用 WhisperX；指定本地 `.bin` 模型时，使用 whisper.cpp。WhisperX 能导入只表明 Python 包可用，模型与实际识别以短音频试跑结果为准。已有 whisper.cpp 且希望指定模型时，再在命令末尾加 `--model "/path/to/ggml-base.en.bin"`，替换为实际路径。

```bash
python3 scripts/listening_pipeline.py run --audio WORK/原音.mp3 --exam WORK/exam.json --plan WORK/generation-plan.json --source-ledger WORK/source-ledger.json --out WORK/listening --seconds 600
```

whisper.cpp 路径解码原音并从实际识别结果取得词级时间。只安装了可执行文件时仍需准备模型；现有时间记录只到整句、缺少逐词定位时，流程会尝试 WhisperX 对齐。已有 WhisperX 环境可用下面的命令探测与按需准备。

```bash
python3 scripts/speech_runtime.py probe
python3 scripts/doctor.py --whisperx-python 环境中的Python
python3 scripts/speech_runtime.py prepare --root 用户目录/whisperx-env --cache 用户目录/speech-cache
```

`EXAM_WHISPERX_PYTHON` 或 `--python` 可指向现有虚拟环境；不解析其可执行文件软链接到系统 Python。Windows 为 Scripts/python.exe，Mac 为 bin/python。

prepare 默认仅报告需要安装的内容与目录；说明修改范围和数 GB 依赖/模型空间，收到安装授权后加 `--install-approved`。复用已有环境；新建独立虚拟环境，默认 CPU，不要求 CUDA/API Key；Windows CPU torch/torchaudio 与 WhisperX 使用固定兼容组合。建议现有 Python 3.12；没有兼容 Python 时先报告，不覆盖系统 Python。安装、资源准备共用有界预算，失败保留完整错误与已完成目录，不无限重装、不使用管理员命令。

```bash
python3 scripts/speech_runtime.py prepare --install-approved --python 现有Python312 --root 用户目录/whisperx-env --cache 用户目录/speech-cache --seconds 120
```

准备包含 WhisperX、英语对齐权重与分句资源。package_ready 只说明包可导入，模型和实际音频仍须试跑。首次转写的 ASR 模型缓存也需要下载，应在上述说明中一并告知并获得许可。

## 2. 短音频试跑 → 转写或复用 → 题组窗口 → 对齐 → 单题语境

```bash
python3 scripts/listening_pipeline.py run --audio WORK/原音.mp3 --exam WORK/exam.json --plan WORK/generation-plan.json --source-ledger WORK/source-ledger.json --python 环境中的Python --cache 用户目录/speech-cache --out WORK/listening --seconds 600
```

WhisperX 从原音转写时，先试跑 25 秒，再处理完整录音，使用 CPU/int8/Silero VAD。脚本记录失败阶段、实际错误与用时。

已有同源时间转写时，加 `--transcript WORK/transcript.json`；严格检查原音指纹与时间范围，直接查找题组窗口。有真实词级时间的转写可复用；只有整句时间时，再由 WhisperX 完成逐词对齐。

窗口按答案册原文与录音转写匹配，排除中文开场指令，重复朗读保留一遍并记录候选。`windows.json` 是候选，不是人工精确时间。匹配失败时不给假秒数；Agent 核对实际录音并修订窗口、原文规范化（金额、缩写、数字）。将同源修订窗口用 `--windows WORK/windows-reviewed.json` 继续执行，不从头重做。

`alignment_text` 只能按实际读法规范化，保留 text 原文并填写 normalization_note。没有原件听力原文时，先核对自动转写、按真实题组建立文本，再继续。不要把两遍录音的整段硬对齐成一遍原文。

单题候选从本题 evidence 引句匹配逐词时间，再扩为完整句；输出 `question-contexts.json` 与 `cuts-candidates.json`。找不到或不唯一时列出问题。Agent 继续检查需要的前文/指代/否定/因果/推断语境，必要时扩大范围；允许题间重叠，不只剪答案单词。

`listening-run.json` 的 `needs_review` 表示题组窗口或单题证据仍有缺项，命令返回非零。先修订对应题组或题号；同源时间轴仍可复用。`scripts/align_whisperx.py` 执行逐词对齐，`scripts/preferences.py` 按本次已确认范围筛选题目。

## 3. 同源证据核验、裁剪与播放

题组原文、同源转写、逐词时间及本题证据引句都通过严格比对时，`cuts-candidates.json` 的状态变为 `ready_to_cut`。保留该清单、同目录的 `transcript.json` 和 `aligned.json`，以及这次的试题、原件与生成计划。下列命令会复核指纹、重算题组及每题切点，再执行裁剪。

```bash
python3 scripts/listening_pipeline.py cut --audio WORK/原音.mp3 --manifest WORK/listening/cuts-candidates.json --out WORK/audio-out
```

如有 `issues`，生成者先按题号核对原文、证据引句和词级时间，必要时局部重转写或回听，再生成清单。`cuts_machine_checked` 表示机器重新核验并裁剪成功，`cuts_verified_by_record` 表示沿用同源的既有试听复核记录。两种路径都要继续核查题意和必要上下文，并在最终课件测试整段及逐题播放。

`scripts/audio_wiring.py` 将整段、逐题文件与同源转写交给构建步骤。支持的常用音频原件保留原始字节，用于校验转写出处；逐题片段采用 MP3。

更新文字不重切；同源且切点不变才复用缓存。下载超时或后端未就绪时，生成者先检查可复用转写、缓存和已有后端。确实缺少某段原音、需要新授权或改变任务范围时，向教师说明具体原因和受影响题号。
