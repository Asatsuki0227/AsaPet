# AsaPet

Windows 桌面宠物，支持透明 PNG 和 Live2D 模型。你可以拖动角色、点击互动、用应用抽屉打开软件，也可以接入兼容 OpenAI Chat Completions 的服务，让角色陪你聊天。

[下载 Windows x64 版](https://github.com/Asatsuki0227/AsaPet/releases/latest) · [Live2D 动作映射指南](./Live2D动作映射指南.md) · [反馈问题](https://github.com/Asatsuki0227/AsaPet/issues)

## 第一次运行

1. 在 Releases 下载 `AsaPet-vX.X.X-Windows-x64.zip`，解压到一个有写入权限的文件夹，双击 `AsaPet.exe`。
2. 右键桌宠，选择 **切换角色…**。图片模式选择透明 PNG，Live2D 模式选择模型目录里的 `.model3.json`。请保留模型的贴图、动作和其他配套文件。
3. 单击角色试试互动，或右键打开 **应用抽屉（快捷启动）…**，输入应用名称后按 Enter 启动。这些功能无需 API Key。

> **只看到了应用图标？** 公开版本不附带个人立绘。可以直接右键图标选择角色，也可以把自己的图片命名为 `1.png` 放在程序旁边，清空图片模式的自定义路径后重启。

## v1.6.1 修复

修复 v1.6.0 Windows 发布包误报 Live2D 未安装的问题。退出桌宠，用新版 `AsaPet.exe` 替换原目录中的同名文件即可，保留个人配置和模型。使用 EXE 无需安装 Python。源码运行请使用 `requirements.txt` 指定的 `live2d-py==0.8.1`。

## v1.6.0 更新

| 场景 | 变化 |
| --- | --- |
| 首次启动 | 找不到默认立绘时显示内置图标，仍可打开角色选择菜单。 |
| Live2D | 模型加载完动作列表后再同步给 AI。待机目标约 30 FPS，互动动作期间约 60 FPS，仅在光标进入窗口后采样透明度。 |
| 隐藏桌宠 | 暂停渲染、鼠标穿透轮询、待机动画和主动搭话，从托盘恢复显示后继续。 |
| 连续聊天 | 按发送顺序处理消息，每次请求限时 60 秒。戳一戳和主动搭话不会再次执行之前的启动指令。 |
| 自动记忆 | 从首轮符合条件的对话起，累计 3 轮或等待 30 秒就提取一次，以先到者为准。 |
| 检查更新 | 后台查询 GitHub Releases，分别提示网络失败、已是最新版和发现新版本。 |

### 从旧版升级

退出旧版并备份原文件夹。使用便携版时，可用新版 `AsaPet.exe` 替换旧程序，保留原目录中的个人文件。若要并排试用，请将需要的文件复制到新版程序旁边。

| 文件 | 保存内容 |
| --- | --- |
| `config.json` | 模型接口、API Key、角色路径和偏好设置 |
| `persona.json` | 角色人设 |
| `dialogues.json` | 点击和待机台词 |
| `memory.json` | 用户称呼和长期记忆 |
| `chat_history.json` | 最近的聊天记录 |

如果移动了角色素材，请重新选择图片或模型路径。保留模型目录中的 `motion_map.json` 可以沿用自定义动作映射。

## 常用操作

| 操作 | 功能 |
| --- | --- |
| 单击角色 | 戳一戳，触发互动动作和回复 |
| 按住左键拖动 | 移动位置。右键开启 **物理掉落** 后可以抛掷、弹跳 |
| 滚动滚轮 | 调整高度，范围为 120–800 像素 |
| 右键角色 | 切换角色、发起对话、管理记忆、调整置顶或检查更新 |
| 右键系统托盘图标 | 显示、隐藏或退出桌宠 |

**快捷启动** 支持在聊天框输入“打开 Steam”“启动记事本”等明确指令。未配置 API 时，程序直接搜索本机应用。接入模型后，还可以用“我想听歌”等自然语言表达意图，模型回复中的启动标签可能直接打开本机应用。

## 聊天与角色设置

1. 右键角色，打开 **模型**，填写服务商提供的 Base URL、API Key 和模型 ID。可以点击 **获取** 选择模型，或手动填写。
2. 选择 **编辑人设…**，写下角色的性格、语气和称呼偏好。
3. 选择 **发起对话…** 或 **和角色名聊天…**，输入消息后按 Enter 发送。
4. 在 **记忆管理…** 中查看或修改长期记忆、开关自动记忆、清空近期对话。清空对话或更换接口、密钥、模型时，待处理的聊天请求会取消。

- **离线台词** 可参考 [dialogues.example.json](./dialogues.example.json) 创建 `dialogues.json`。程序优先读取模型目录中的台词，其次读取程序目录中的台词，最后使用内置台词。
- **Live2D 动作** 可在 **动作精简…** 中试播和筛选。开启 **AI自主选动作** 后，程序会根据回复额外请求模型选择动作。详细配置见 [动作映射指南](./Live2D动作映射指南.md)。
- **自动记忆** 会跳过戳一戳、主动搭话以及不超过两个字符的短消息。退出时尚未提取的批次会丢弃，已保存的聊天记录仍会保留。

## 隐私与费用

- API Key 以明文保存在本机 `config.json` 中。分享安装包或反馈问题时，请移除个人配置、聊天记录、记忆和可能含有个人信息的 `run.log`。
- 使用在线模型时，程序会将当前消息、近期上下文、人设和相关记忆发送到你配置的服务。自动记忆和 AI 选动作会产生额外请求，费用取决于服务商。
- 记忆提取和动作选择共用辅助模型设置。地址、密钥和模型名分别在留空时沿用主对话设置。若辅助服务使用不同地址，请核对其密钥，避免将主服务密钥发送到其他地址。

## 从源码运行

建议使用 Windows 10/11 x64 和 Python 3.11。只用图片模式时可仅安装 `PySide6`，完整依赖还包括 `live2d-py` 和 PyInstaller。

```powershell
git clone https://github.com/Asatsuki0227/AsaPet.git
cd AsaPet
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe desktop_pet.py
```

### 打包单文件程序

```powershell
.\.venv\Scripts\python.exe -m PyInstaller AsaPet.spec
```

生成的程序位于 `dist/AsaPet.exe`。打包时如果项目根目录有 `1.png`，PyInstaller 会将其嵌入程序。对外分发前请确认素材授权。

### 代码导航

| 模块 | 职责 |
| --- | --- |
| [desktop_pet.py](./desktop_pet.py) | 主窗口、鼠标交互、物理动画和系统托盘 |
| [pet_renderer.py](./pet_renderer.py) | 图片渲染、Live2D 和透明度采样 |
| [ai_chat.py](./ai_chat.py) | 请求队列、上下文、长期记忆和动作选择 |
| [app_launcher.py](./app_launcher.py) | 本地应用索引、搜索和启动 |
| [updater.py](./updater.py) | 版本检查与更新下载 |

## 许可与致谢

项目源码采用 [MIT 许可证](./LICENSE)。感谢 [PySide6](https://wiki.qt.io/Qt_for_Python) 和 [live2d-py](https://github.com/Arkueid/live2d-py)。角色立绘、模型及第三方组件遵循各自的授权条款。
