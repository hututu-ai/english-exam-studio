# 参与改进英语实战讲评

## 反馈课堂问题

在 [Issues](https://github.com/hututu-ai/english-exam-studio/issues) 搜索关键词，例如「听力」「投屏字号」。遇到相同现象，可以在原讨论补充你的设备和复现步骤。首次反馈时，选择 [课堂使用问题或功能建议](https://github.com/hututu-ai/english-exam-studio/issues/new/choose)。

“iPad 横屏，用 Safari 打开导出的单文件 → 选择投屏字号 → 点击阅读，希望打开题目，实际仍停在听力页”比“平板用不了”更容易复现。截图可以只截控件，也可以用[仓库示例](examples/README.md)替代真实试卷。Issue 和 PR 都是公开的，请移除学生姓名、学校班级、账号以及未经许可公开的试卷或录音。

## 提交修改

1. 从默认分支新建工作分支。外部贡献者可以先 Fork，再从自己的分支发起 Pull Request。
2. 修改对应的源文件。课堂页面在 `assets/lesson.html`，生成与打包在 `scripts/`，教师说明在 `docs/`。修改课堂模板时同步核对 `assets/template-manifest.json` 的模板指纹，然后重新生成示例。
3. 在 PR 中写明用户遇到的现象、修改后的行为和实际验证结果。已有 Issue 时可用 `Fixes #编号` 关联。页面改动可以附同一视口下的前后截图，性能改动可以附同一份合成样例的耗时或文件大小。

## 本地验证

在仓库根目录按改动选择命令。以下命令以 Python 3 为例，Windows 可将 `python3` 换成 `py -3`。

| 修改内容 | 验证方式 |
| --- | --- |
| 文档或用法示例 | `python3 scripts/check_docs.py`，并打开改动的链接 |
| Python 逻辑 | 先跑涉及的测试文件，例如 `python3 -m unittest discover -s tests -p "test_portable_lesson.py"`。全量命令为 `python3 -m unittest discover -s tests` |
| 字号、布局、听力控件 | `python3 tests/make_browser_fixture.py work/browser-input work/browser-output` 生成六题型示例，在浏览器打开 `work/browser-output/index.html`，重走反馈中的操作 |
| 已配好 Node、Playwright 和浏览器的环境 | 生成上述示例后，执行 `node scripts/browser_check.cjs work/browser-output --stress`，结果在 `work/browser-output/browser-check.json` |

提交后，PR 的 **Checks** 会显示 Windows、macOS、Linux 的测试结果。浏览器作业的日志和产物会记录通过、跳过或失败的检查。[查看工作流配置](https://github.com/hututu-ai/english-exam-studio/blob/HEAD/.github/workflows/compatibility.yml) · [查看运行记录](https://github.com/hututu-ai/english-exam-studio/actions/workflows/compatibility.yml)
