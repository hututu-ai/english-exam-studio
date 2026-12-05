---
name: english-exam-studio
description: 将英语试卷、参考答案与听力音频制作成可离线使用的互动 HTML 讲评课件。用于英语讲试卷、阅读讲评、听力自动接入选段与挖空精听，覆盖阅读、七选五、完形、语法填空和写作；内置答案原件溯源核对（answers.json + source-ledger + 逐题审计）与多引擎听力切片，严禁手写 HTML 替代官方模板。
display_name: "讲卷鸭"
display_name_en: "English Exam Studio"
description_zh: "先发试卷和答案，讲听力就把原始录音也发来。选讲整卷、只做听力或指定板块，再勾选你想用的功能。讲卷鸭帮你做好一份浏览器打开就能投屏的互动课件。"
description_en: "Send your English exam and answer key, plus the original recording if you want listening practice. Choose what to teach and which extras to include. Get an interactive lesson you can open in a browser."
version: "1.0.127"
author: "图图老师 · hututu-ai"
examples_zh:
  - "我是第一次用讲卷鸭，带我做一份英语试卷讲评课件。"
  - "我想只做听力精听，告诉我先发哪些材料。"
  - "试卷和答案发来了，先让我选这次讲哪些部分。"
examples_en:
  - "Turn my exam and answer key into an interactive review lesson. Confirm the scope first."
  - "Review only the reading and gap-fill sections, with passage evidence and vocabulary notes."
  - "Check whether my listening recording can be split by question before creating a listening lesson."
---

# 英语实战讲评 Skill（讲卷鸭）

> **三条不可突破的红线**
> 1. **严禁手写任何 HTML 课件代码！** 无论遇到什么报错、超时或环境缺失，**绝不**从零手写简化网页、PPT 或半成品页面冒充本 Skill 成品。所有成品 HTML **必须**由 `python3 scripts/build.py` 注入官方 `assets/lesson.html` 模板生成，再由 `python3 scripts/verify_output.py` 验证 `status=passed`。当前环境跑不了 Python 或缺少模板时，直接如实告知被挡在哪一步。
> 2. **交付必须附带「1 秒验真口诀」**：提醒老师打开后看两处——顶栏直接有 **`A− / A＋`**（及「显示设置 → 字号」，支持 `48 · 投屏` / `56 · 超大`），且页脚/标题带 **`讲卷鸭官方模板`** 版本标识；如果看不到这两处，说明 AI 偷懒手写了网页，让老师直接回复“不要手写 HTML，重新用 build.py 官模生成”。
> 3. **标 🧑 的步骤必须等老师真实回答**：不替老师默认整卷或全选功能，不编造答案、原题或验收结果。

## 一、首次引导、收材料与 20MB 大文件

老师点“试试这样用”、问怎么用或首次调用时，先发一条短消息（无需先等 Python 就绪）：
> “先发试卷和参考答案，PDF、照片或 Word 都行。要讲听力的话，把原始录音也一起发来，不用自己剪。**如果音频或 PDF 超过 20MB 传不上去，直接回我「文件太大」，我教你 10 秒传进来。**”

- **超过 20MB 传不上去**：一旦老师提到文件太大、超过 20MB、WorkBuddy 传不了，立刻读取 [大文件导入指南](references/large-files.md)，按“① 放入工作区文件夹 → ② 一键复制本地路径 → ③ `音频瘦身到20MB以内.bat` / 分批发图”发 10 秒操作卡片。
- **一步一步问选择**（详见 [教师选项](references/teacher-options.md) 与 [范围与提速](references/generation-planning.md)）：
  - 第 1 问（范围）：`A 只做听力 / B 整张试卷 / C 只做指定板块`。在 WorkBuddy 直接发聊天选项并结束本轮，不弹窗、不把发材料当成同意整卷。选 C 时列出本卷真实题型和题号。
  - 第 2 问（扩展功能）：用宿主真实多选控件或 `python3 scripts/plan.py menu --stage features` 列出 7 项，拿到真实回复后用 `python3 scripts/plan.py make --confirmed --range ... --features ... --response ... --material ... --out WORK/generation-plan.json` 写入并 `plan.py check`。
- **多套试卷**：同时收到多套材料时，按 [多套试卷批量生成](references/batch-generation.md) 配对确认并分套执行。
- **图片版材料**：只有手机拍照/截图时，按 [图片版材料处理](references/image-inputs.md) 用 `scripts/image_pages.py` 登记页序和指纹，不要让老师先转 PDF。

## 二、主流程路由与安装核对

**主流程见 [生成主流程（第一步到第十三步）](references/harness.md)**，新建/重建与复核见 [新建、重建与内容复核](references/reliable-generation.md)。

确认有可用 Python（缺失按 [首次环境准备](docs/SETUP.md) 处理）后，先跑 `python3 scripts/check_install.py` 到 `status=complete` 与 `python3 scripts/host_probe.py --json`（能力边界与回退见 [宿主能力与回退](references/host-compatibility.md)）。
网络受限时按四条路径依次尝试（顺序同 `host_probe.py --network`）：① **老师把发布 ZIP 作为附件上传**（最稳）→ ② `python3 scripts/fetch_package.py --base https://raw.githubusercontent.com/hututu-ai/english-exam-studio/main --out 临时目录` → ③ `raw` 不通时换 `https://cdn.jsdelivr.net/gh/hututu-ai/english-exam-studio@main` → ④ `git clone github.com`（沙箱常拦 TLS，不反复重试）。全部装完必须 `check_install.py` 为 `complete`。详见 [更新说明](docs/UPDATE.md) 与 [老师一页说明](docs/TEACHER-QUICKSTART.md)。

Windows 环境排查可运行同层 `一键体检.bat`（只读本机、不安装不下载）。

## 三、快速高质量出课件（核心提速策略）

想又快又稳且少返工，**严格按以下 6 条做**：

1. **优先缩小范围或先出快速档**：整卷任务若老师时间紧，主动建议先做本节课要讲的指定板块，或经老师同意在计划中设 `profile="quick"` 先出可上课完整讲评版（保留全部逐题解析、答案证据、证据段译文、核心词汇与听力精听），课后按需补深度精读。
2. **机械字段交给脚本自动算，不要让模型手算**：
   - `quick_words` **不用手数 `occurrences`**，留空由 `build.py` 自动按原文词频统计；
   - 精听 `blanks` **不用手数 `start`/`end` 字符下标**，直接写 `{"paragraph_id":"L1-p1","text":"关键短语","question_ids":["1"],"focus_type":"answer_evidence","purpose":"..."}`，`build.py` 自动定位精确下标；
   - 引文弯/直引号与多余空格差异由 `build.py` 自动对齐原段落；长引文优先写 `quote_ref` 再跑 `python3 scripts/quotes.py fill WORK/exam.json`。
3. **一次性骨架与并行分节**：用 `scripts/extract.py`（DOCX）与 `scripts/answers.py extract` 解析答案原件，再由 `scripts/scaffold.py ledger` / `scaffold.py exam` 建骨架（详见 [原件核对与交付门槛](references/source-verification.md)）。大卷用 `scripts/parts.py split` 分节编写、`parts.py merge` 合并，局部返工不重写整卷。
4. **精简增量复核（省 80% 复核耗时）**：默认执行 `python3 scripts/teaching_review.py draft WORK/exam.json --plan WORK/generation-plan.json --scope focused --out WORK/teaching-review.json`——对高风险项（文化背景、精听挖空）逐项核对，对常规生词/词汇/结构按**章节汇总**复核；后续小改 `exam.json` 时加 `--merge WORK/teaching-review.json` 保留未改动条目的已审状态，只重审变动项。
5. **一轮改完所有报错**：`build.py` 会把结构、栏目、证据链与答案审计问题一次列全并带实际值，按清单一次改完再重跑；开工前可用 `python3 scripts/cost.py` 估算编写量。
6. **严守内容真实性与原卷结构**：数据格式见 [内容数据格式](references/schema.md)，阅读导图与读后积累见 [语篇导图与读后总结](references/passage-review.md)，教学与教研参考见 [教学与参考](references/teaching-sources.md)、[教研资料与词典](references/local-resources.md)、[开源词典接口](references/online-dictionaries.md)、[本篇文化背景规范](references/culture-background.md) 与 [API 接入取舍](references/api-options.md)。核心硬约束：
   - 章节顺序与题型名来自试卷本身，原卷图片选项用 `option_images`；
   - 答案走 `answers.json` → `source-ledger.json` → `answer_audit.py` 三层证据链；
   - 词句、结构、句子精讲与背景必须锚定原文真实子串（由 `grounding.py` / `culture.py` 校验），严禁复制套话或占位符。

## 四、自动分段与精听

> 只在**本次有听力**时读这一节；原卷没有听力就跳过（也不要生成听力板块或提示老师补听力）。

统一按 [语音分段与对齐流程](references/whisperx-workflow.md) 与 [听力交付与故障处理](references/listening-delivery.md) 执行；细则见 [听力流程](references/listening.md) 与 [无语音模型的听力路径](references/listening-alternatives.md)。

1. **轻装优先、国内友好**：先跑 `python3 scripts/doctor.py --minutes 听力时长` 与 `python3 scripts/speech_runtime.py probe`。
   - 已有同源时间字幕/转写时直接用 `scripts/import_timed_text.py` 复用，跳过安装；
   - 已有 WhisperX 或 faster-whisper 时直接复用，不重复装另一套；
   - 需要首次安装时，**默认用轻量 `faster-whisper` + 内置 `imageio-ffmpeg`**（免 2GB+ PyTorch、免手工配系统 FFmpeg，原生自带逐词时间戳，共约 110–180MB），国内网络加 `--mirror cn`（启用清华 pip 源与 `hf-mirror`）：
     ```bash
     python3 scripts/speech_runtime.py prepare --install-approved --mirror cn --seconds 180
     ```
   - 下载超时按 [依赖失败与有界恢复](references/dependency-recovery.md) 处理，不无限卡死。旧的 `whisper.cpp`（[Whisper 准备](references/whisper-setup.md)）仅作已有环境备选。
2. **高容错分段与裁剪**：
   ```bash
   python3 scripts/listening_pipeline.py run --audio WORK/原音.mp3 --exam WORK/exam.json --plan WORK/generation-plan.json --source-ledger WORK/source-ledger.json --out WORK/listening
   python3 scripts/listening_pipeline.py cut --audio WORK/原音.mp3 --manifest WORK/cuts-reviewed.json --transcript WORK/listening/aligned.json --out WORK/audio-out
   ```
   - `faster-whisper` 产物自带逐词时间，自动跳过重型 PyTorch 对齐；用 WhisperX 对齐时，个别数字/符号缺时间会自动前后线性插值并记入 warning，不再一词卡死整卷；
   - 题组与逐题匹配自动归一化缩写和数字，支持模糊匹配候选（标 `needs_review`）；
   - **温和局部降级**：若 20 道题里个别小题确实难以切出独立语境，可加 `--allow-partial` 保留所有已核对题组和其余逐题切片，并在计划里设 `listening_delivery.mode="partial"`，未切出小题自动回退所属题组播放器并标注待核，绝不因 1 题卡死整卷。

### 听力三档接入（无可用语音模型时的保底）

> 只在**本次有听力**时读这一节；原卷没有听力就跳过（也不要生成听力板块或提示老师补听力）。

1. **完整/局部分段**：有 FFmpeg + `faster-whisper`/WhisperX/同源字幕 → 交付题组 + 逐题切片（个别难题允许 `partial` 回退题组）。
2. **静音分段**：只有 FFmpeg 无转写 → `scripts/audio.py analyze --no-asr` 生成静音候选，核对后 `cut --allow-unverified` 并标“边界待核对”。
3. **整卷原音**：无 FFmpeg 或老师明确只要整卷原音 → 经老师同意后设 `listening_delivery={mode:"full_recording",confirmed:true,teacher_response:...}` 接入原音，绝不删掉听力板块或留死播放器。

## 五、构建、验收与交付

读取 [启动与交付验收](references/runtime-delivery.md) 与 [单文件与触屏课堂](references/portable-classroom.md)。

```bash
python3 scripts/build.py WORK/exam.json OUTPUT --source-ledger WORK/source-ledger.json --plan WORK/generation-plan.json --review WORK/teaching-review.json --audio-bundle WORK/audio-out
python3 scripts/verify_output.py OUTPUT
node scripts/browser_check.cjs OUTPUT
python3 scripts/qa_report.py init OUTPUT --prefill-machine
python3 scripts/qa_report.py check OUTPUT
python3 scripts/package_lesson.py OUTPUT LESSON.zip
```

- 缺 Node/Playwright 时如实标注待浏览器验收版（`--allow-unchecked`），不伪造通过。
- 交付消息**先给独立 HTML（“打开课件”）**，再给**完整课件 ZIP**，并附上**「1 秒验真口诀」**与系统浏览器打开提示（勿仅在微信或宿主预览窗查看）。

## 六、跨平台与手机打开

> 只在**交付或答疑**时读（Windows/手机/iPad/希沃打开、微信预览这类问题）；只写教学内容时可以跳过。

读取 [Windows 与手机适配](references/platforms.md)。默认内嵌听力与原卷页图，单个 HTML 可直接转发至电脑/iPad/希沃用系统 Chrome/Edge/Safari 打开；微信内置浏览器易拦截脚本，引导选「用其他应用打开」；备课修订后点「导出单文件课件」即可携带修改转发。

## 七、模板行为与界面基线

> 模板行为说明：**写教学内容时可以跳过这一节**；只有改模板、或回答老师关于界面的问题时才需要读。

全部界面布局、六套浅色主题、顶栏与投屏字号（18–56px）、批注、划除选项、逻辑线索、直接修订与速对答案规范，已集中收敛至 [模板行为与界面基线](references/template-behavior.md) 与 [功能回归清单](references/regression.md)。
