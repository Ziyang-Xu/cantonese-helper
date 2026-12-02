# 粤提示 (yuetype)

一个 macOS 浮动小窗：把你正在输入的文字翻译成**粤语**（每个字上方标注粤拼）、法语或德语，一键替换回原来的输入框，或者朗读出来。适合用普通话思考、想用粤语打字聊天的人。

A small floating macOS helper that translates what you type into Cantonese (with Jyutping ruby), French or German, and can paste the result back into the app you were typing in.

## 用法

- 粤提示常驻在**菜单栏**，图标是「粵」。
- 在任何软件的输入框里打字，它会弹到**菜单栏「粵」图标下方**（图标被刘海挡住时在右上角），不挡你正在看的内容；切换软件、切换桌面、进入全屏都会跟过来。
- **等你停下来再翻译**：你打字时不翻译，停顿约 2 秒后才翻译。这样不会让本机模型把没打完的半句也翻一遍。
- 点 ✕ 会收起窗口，这条输入不会再弹出；退出请用菜单栏图标里的「退出」。

菜单栏图标里可以设置：

| 设置 | 选项 |
|---|---|
| 弹出方式 | 有输入时自动弹出（默认）/ 点击图标才弹出 |
| 什么时候翻译 | 停止输入 1 秒 / 2 秒 / 4 秒后，或只在按 `⌃⌥T` 时 |
| 没有输入时自动收起 | 10 秒 / 30 秒（默认）/ 1 分钟 / 不自动收起；鼠标停在窗口上时不会收起 |
| 窗口位置 | 菜单栏图标下方（默认，不挡内容）/ 输入框旁边 / 我拖到哪就在哪 |
| 开机启动 | 开 / 关 |

## 功能

- **读取**正在输入的文字（`⌃⌥T`）：通过 macOS 辅助功能读取当前输入框的内容，也可以直接在小窗里输入。
- **粤语译文带粤拼**：每个汉字上方显示粤拼，点一个字就能听它的读音。
- **替换**（`⌃⌥R`）：把译文写回原来的输入框，比如 WhatsApp 或微信。
- **朗读**（`⌃⌥S`）：用 macOS 自带的粤语、法语或德语语音朗读译文。
- **发音练习**（可选）：录下你的读音，识别出粤拼后和目标读音对比。
- 深色和浅色模式会跟随系统自动切换。

## 翻译引擎

| 引擎 | 需要 | 说明 |
|---|---|---|
| **本机 TranslateGemma** | Apple Silicon，约 8 GB 空闲内存 | 完全在本机运行，不需要账号和网络，也没有调用限制。写出来的是口语粤语（佢、嘅、唔、咗） |
| 百度翻译 | API 账号 | 有专门的粤语目标语言 |
| 微软翻译 | Azure 密钥 | `yue` |
| Google | 无 | 非官方免费接口，用作兜底；大量使用会被限流 |

没有在配置里指定引擎时，按 **百度 > 微软 > 本机（服务在运行时）> Google** 的顺序自动选择。

### 使用本机 TranslateGemma

```bash
tools/translategemma_server.sh      # 第一次运行会下载约 6.7 GB 的模型
```

如果装了 [双语阅读器](https://github.com/Ziyang-Xu/bilingual-reader) 的菜单栏应用，它已经在 8090 端口提供按需加载的 TranslateGemma 服务（空闲 15 分钟后自动释放内存），粤提示会直接用它，不用另外启动。否则运行上面的脚本，它会在 `http://127.0.0.1:8090` 启动 [mlx-lm](https://github.com/ml-explore/mlx-lm) 服务，加载 [TranslateGemma 12B](https://huggingface.co/mlx-community/translategemma-12b-it-4bit)（4-bit）。服务开着时粤提示会自动使用它，不需要任何配置。

TranslateGemma 的官方语言列表里没有粤语，但只要在提示词里写明要翻成 "Cantonese (yue)"，它就会写出地道的口语粤语，例如：

> 他已经吃过饭了，你不要再给他东西吃。→ 佢已經食過飯喇，你唔好再畀嘢佢食。

如果你习惯用 Ollama：

```json
{"engine": "local", "local_api": "ollama", "local_model": "translategemma:12b"}
```

### 配置文件

配置文件是 `~/.config/yuetype/config.json`，不放在仓库里，你的 API 密钥只留在本机。

```json
{"engine": "baidu", "baidu_appid": "...", "baidu_key": "..."}
{"engine": "microsoft", "microsoft_key": "...", "microsoft_region": "westeurope"}
{"engine": "local"}
```

Google 也可以用官方 Cloud Translation 接口：设置环境变量 `GOOGLE_TRANSLATE_API_KEY`，或者在配置里写 `google_api_key`。

## 安装与运行

需要 macOS、Python 3.12 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone --recursive <this repo>
cd cantonese-helper
uv sync                 # 只装基础功能
uv sync --extra pron    # 再加上发音练习（PyTorch、wav2vec2）
uv run yuetype
```

做成应用（开机自启、菜单栏常驻、不需要命令行）：

```bash
tools/install_app.sh
open ~/Applications/粤提示.app
```

第一次运行时，系统会要求授予「辅助功能」权限（读取和替换输入框）和「输入监控」权限（全局快捷键）。
- 在「系统设置 → 隐私与安全性」里允许「粤提示」，允许后会自动生效，不需要重启。
- 如果之前是用终端运行的，应用需要重新授权一次。

## 目录

```
yuetype/app.py        浮动窗口（PyQt6）、粤拼注音、语言切换
yuetype/translate.py  翻译引擎（百度 / 微软 / 本机 TranslateGemma / Google）
yuetype/macos.py      全局快捷键、读取与写回输入框、剪贴板、朗读
yuetype/keymap.py     按当前键盘布局换算按键（AZERTY 下 ⌘A 不会变成 ⌘Q）
yuetype/pron.py       发音识别（wav2vec2-BERT 粤拼模型）
tools/                安装成应用（install_app.sh）、TranslateGemma 服务脚本、图标、诊断脚本
vendor/               wav2vec2bert-jyutping（git 子模块，上游仓库）
```

## 致谢

- [ToJyutping](https://github.com/CanCLID/ToJyutping)：汉字转粤拼
- [OpenCC](https://github.com/BYVoid/OpenCC)：简繁转换
- [hon9kon9ize/wav2vec2bert-jyutping](https://github.com/hon9kon9ize/wav2vec2bert-jyutping)：粤拼语音识别
- [TranslateGemma](https://blog.google/innovation-and-ai/technology/developers-tools/translategemma/)（Google）和 [MLX](https://github.com/ml-explore/mlx)（Apple）
