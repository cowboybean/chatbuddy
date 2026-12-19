# chatbuddy · 把 AI 伴侣留在自己的电脑里

> **本地模型驱动 · 性格各异的 AI 伴侣 · 数据不出本机**
>
> 模型跑在你自己的显卡上，聊天记录躺在自己的硬盘里。
> 建一个温柔的倾听者、一个毒舌好友、一个深夜电台主播——随时找他们说话，不用担心隐私外泄。

<p align="center">
  <img src="docs/README_chat.png" alt="chatbuddy 聊天界面" width="760" />
</p>

---

## 为什么是 chatbuddy？

市面上的 AI 伴侣很多，但大多数把你的对话上传到云端。**chatbuddy 反其道而行**：把大模型、推理服务、聊天数据全部装进你自己的电脑，开箱即用。

| 价值主张 | 它意味着什么 |
|---|---|
| 🔒 **数据只属于你** | Ollama 本地推理 + SQLite 本地存储，默认**零联网**；聊天记录、伴侣档案、长期记忆全在 `backend/data/chatbuddy.db`，不上传任何云端。 |
| 🎭 **各色各样的伴侣** | 萌妹、知性、倾听者、毒舌好友……可从预置库一键添加，也能自己新建：姓名、头像、性别、生日、一句话设定、性格、关系、亲密度都能调。 |
| 💬 **像微信一样自然** | 逐字流式回复、可视化输入状态、历史自动回填、人设一致、4K 上下文裁剪；支持停止生成、多会话并行、局域网手机访问。 |
| 🌙 **不止于私聊** | 「发现」页内置 10 个直播间，观众弹幕实时互动，主播自动接话；还能自己新建、导入、导出直播间。 |
| 🎭 **一个人也能玩剧本杀** | V1.7 新增「发现 · 剧本杀」：内置《雨夜来信》预设体验，NPC 由本地模型扮演，每轮给出 A/B 动态选项与 C 自由输入，带阶段推进、线索册与多结局；也能导入别人分享的 JSON 或自己创作剧本。 |
| 🧭 **卡住了就问系统** | V1.7.1 新增：在输入框写 `（系统，下一步我该做什么）` 即可得到依据当前阶段与线索的场外建议，**不消耗剧情轮次**；每个剧本还能单独设定系统的功能、限制与触发称呼。 |
| 🧠 **会记事、会用工具** | 14 项本地能力：感知时间、关系时间轴、聊天检索、档案查询、计算、随机选择、长期记忆、提醒……默认全本地，无需联网。 |
| 📦 **解压即用** | 一键分发包自带模型、运行时和网页，**不需要**预装 Python / Node / Ollama，也不需要联网和 `npm install`。 |

---

## 界面一览

### 聊天 · 和 TA 像真人一样对话

三栏式微信 PC 布局：左侧会话列表，中间聊天区，右侧功能栏。消息逐字浮现，刷新后历史完整回填。图中有三位伴侣正在等你：小伴、苏晚、阮软。

<p align="center">
  <img src="docs/README_chat.png" alt="桌面端聊天界面" width="760" />
</p>

### 发现 · 直播间与朋友圈

发现页每次为你随机推荐 9 个直播间，点「换一批」即重新抽取。进入直播间后可以发弹幕，主播会接着聊；支持新建、导入、导出自己的直播间配置。朋友圈为占位入口。

<p align="center">
  <img src="docs/README_discover.png" alt="发现页直播推荐" width="760" />
</p>

### 发现 · 剧本杀（V1.7 新特性）

发现页新增「剧本杀」入口：内置《雨夜来信》可直接开玩，也能导入分享的 JSON 或自己创作。游玩页由旁白卡、NPC 对白气泡、线索提示与 A / B / C 三个交互位组成，进度与线索册都留在本地数据库。

<p align="center">
  <img src="docs/README_script_list.png" alt="剧本杀列表页" width="760" />
</p>

<p align="center">
  <img src="docs/README_script_play.png" alt="剧本杀游玩页" width="760" />
</p>

移动端同样折叠为单栏，A / B 选项与自由输入框上下排列：

<p align="center">
  <img src="docs/README_script_list_mobile.png" alt="移动端剧本杀列表" width="300" />
  <img src="docs/README_script_play_mobile.png" alt="移动端剧本杀游玩" width="300" />
</p>

### 系统互动与系统设定（V1.7.1 新特性）

游玩中用括号问法向场外系统求助，绿色的系统提示卡会把建议与「问了什么」一起展示，剧情轮次与阶段进度都不变：

<p align="center">
  <img src="docs/README_v171_system_hint.png" alt="剧本杀场外系统提示" width="760" />
</p>

创作 / 编辑剧本时，「系统设定 system」区块可以给这个剧本单独指定系统的称呼、能做什么、有什么限制与补充设定：

<p align="center">
  <img src="docs/README_v171_system_setting.png" alt="剧本编辑器系统设定" width="760" />
</p>

### 伴侣配置 · 捏一个你想要的 TA

从头像、姓名、别名、性别、生日，到一句话设定、当前性格、与你的关系、好感度——每个细节都可以自定义。添加伴侣后即可一键发起会话。

<p align="center">
  <img src="docs/README_profile.png" alt="伴侣档案配置页" width="760" />
</p>

### 设置 · 模型切换与伴侣能力

设置页包含用户档案、服务状态、推理模型动态切换（无需改配置、无需重启），以及 V1.6 新增的「伴侣能力」——每个工具都可单独开关，联网能力默认关闭且本版本仅作占位。

<p align="center">
  <img src="docs/README_settings.png" alt="设置页与伴侣能力" width="760" />
</p>

### 移动端 · 同样的体验，装进口袋

后端以 `0.0.0.0` 启动时，手机连同一个 Wi-Fi 即可用浏览器打开，界面自动折叠为单栏逐级导航。

<p align="center">
  <img src="docs/README_chat_mobile.png" alt="移动端聊天" width="300" />
  <img src="docs/README_discover_mobile.png" alt="移动端发现页" width="300" />
</p>

---

## V1.7 新特性：发现 · 剧本杀

> V1.7 封版时为 `v1.7.0`（APP_VERSION 1.7.0），当前版本见下方「V1.7.1 新特性」。V1.7 完整验收见 `docs/V1.7_验收报告.md`：`v17_smoke.py` 61/61 全绿、既有七套回归 176/176 零回退，并在真实 `qwen3.6:35b-a3b-iq2m` 模型下完成真机补验。界面截图见上方「界面一览」。

### 三种开局方式

| 入口 | 能做什么 |
|---|---|
| **预设体验** | 内置《雨夜来信》：5 位角色 / 4 个阶段 / 6 条线索 / 3 个结局，点卡片即进入；有存档时可选择「重新开始」或「接着上次玩」 |
| **导入 / 导出** | 统一 `chatbuddy.script/v1` 单 JSON；导出只含剧本定义（不含 id、内置标记、时间戳与游玩记录），导入支持 `create` 生成副本与 `overwrite` 覆盖，内置剧本只读、可导出后另存 |
| **自定义创作** | 可视化编辑器填封面、开场旁白、主持人提示、角色、阶段、线索与结局；字段与引用完整性校验、脏检查离开确认、保存并试玩、导出分享 |

### 一局怎么玩

- 每轮固定 6 项结构化输出：`narration` / `dialogues` / `options` / `clue_updates` / `stage_advance` / `ending`；四级兜底（JSON 对象 → fenced JSON → 中文标签 → 整段）保证 A / B 恒有内容。
- A、B 由模型按当前剧情动态生成，点击即以其文案作为本轮用户消息发送；C 恒为输入框支持自定义行动。trigger 分 `option_a` / `option_b` / `free` 并落库，生成中禁用、发言即上屏，结局轮不再输出 A / B。
- 阶段状态机 `stay` / `next` / `ending:<id>` 由后端校验不越级，单阶段超轮次强制收敛；线索只发放当前阶段且未获得的 id，线索册随时可查；命中结局置 `finished` 并可重新开始。
- NPC 由剧本 `roles` 定义、本地模型统一扮演，不绑定已有伴侣、不复用长期记忆；台词不带任何引号，动作 / 表情 / 内心描写用中文全角括号（），头像统一为角色 emoji。
- 体验细节：进入剧本需等待模型生成首轮（约 3~10 秒），提供分阶段进度条与全屏遮罩防止重复点击进入；结构化输出走 `format:json`，遇到截断 JSON 有一次重试与字段还原兜底。

### 数据与接口

新增 `script_scripts` / `script_sessions` / `script_messages` 三表（`migrate_v17` 幂等，V1.0 旧库免手工迁移）、`ScriptService` 与 12 个 `/script/*` 接口；沿用统一 `ApiResponse`、全局 `TaskLock` 与 4K 上下文裁剪，`/status` 增只读 `script_enabled`。导入、导出与创作编辑器同构，剧本定义与游玩记录严格分离。

---

## V1.7.1 新特性：系统互动与剧本系统设定

> 当前版本 `v1.7.1`（APP_VERSION 1.7.1）。验收：`v17_smoke.py` **71/71**、既有七套回归 **176/176** 零回退，并在真实 `qwen3.6:35b-a3b-iq2m` 模型下完成真机补验。详见 `docs/V1.7.1_验收报告.md`。

### 玩到一半，用括号问系统

在 C 输入框里把整条消息用括号包起来、以系统称呼开头，就会走**场外提示**而不是剧情轮次：

```
（系统，下一步我该做什么）
（系统：这封信是什么意思？）
（系统）                      ← 等价于「下一步我该做什么」
```

- 系统依据**当前阶段目标、已获线索、最近剧情**回答，只给可操作的下一步建议或解释当前局面，中文 200 字以内；
- **不推进剧情轮次**、不改变阶段状态机与线索册，不计入 `round_count`；玩家消息与系统回复都落库，历史可回放；
- 硬底线（剧本配置只能收紧、不能放开）：不剧透角色秘密与结局、不替用户做决定、不虚构线索册之外的信息、不写 JSON / markdown / 引号；
- 绕过前端直接调 `/round` 时，括号问法也会自动转接系统提示，不会被当成普通剧情输入。

### 每个剧本都能设定「系统」

`chatbuddy.script/v1` 新增顶层 `system` 对象，导入 / 导出 / 自定义创作编辑器三者同构；在编辑器「系统设定 system」区块可视化配置：

| 字段 | 作用 | 上限 |
|---|---|---|
| `enabled` | 是否启用场外系统；关闭后括号问法按普通剧情输入处理 | 布尔 |
| `name` | 系统称呼兼触发词，改成「线索助手」就要写 `（线索助手，…）` | 20 字 |
| `description` | 系统是什么、以什么身份回答 | 300 字 |
| `capabilities` | 有什么功能（可回答哪类问题、能做什么） | 1000 字 |
| `restrictions` | 有什么限制（不能提什么、回答形式要求等） | 1000 字 |
| `prompt` | 语气、格式、范围等自由补充设定 | 1000 字 |

这些字段会拼进场外提示词与系统人设；未配置或旧剧本缺该字段时自动取 `default_system_config()` 出厂默认，因此**已有剧本与旧导入文件无需迁移**。内置《雨夜来信》额外给了贴合剧情的克制设定。

### 数据与接口

不新增表、不新增错误码：`system` 存进 `script_scripts.content` JSON（与 `opening` / `roles` / `stages` 等同列），`/script/config` 增 `system_default` 与 `system_limits` 供编辑器初始化。新增第 13 个接口 `POST /script/scripts/{id}/system`；系统消息 `role=system` + `trigger=system` + `payload.type=hint`，与同为 `role=system` 的**结局消息**（`trigger=ending`）在前端靠 `payload.type` 区分，绿色提示卡与紫色结局卡互不干扰。

---

## 核心功能

| 模块 | 能力 |
|---|---|
| 本地推理 | Ollama + Qwen3.6-35B-A3B IQ2_M（默认），设置页可切换已导入模型，一键回退；4K 上下文裁剪，显存基线记录 |
| 多伴侣档案 | 新建 / 编辑 / 删除伴侣，预置库、附近的人、通讯录、性格预设、两层对话参数配置 |
| 会话与聊天 | SSE 流式主路径 + 非流式兜底，停止生成，全局任务锁（互斥 + 立即拒绝），历史持久化 |
| 发现与直播 | 10 个内置直播间、每次推荐 9 个、换一批、弹幕上屏、直播间新建 / 导入 / 导出 / 删除 |
| 用户档案 | 名称 / 昵称 / 性别 / 头像 / 生日 / 个性签名，昵称变更自动重编译会话人设 |
| 伴侣能力（V1.6） | 14 个注册工具：时间、关系时间轴、聊天检索、档案查询、计算、随机选择、长期记忆、提醒、统计、联网占位；被动注入 + 按需调用双路径 |
| 剧本杀（V1.7） | 内置《雨夜来信》预设体验；旁白 + NPC 对白 + 每轮 A/B 动态选项 + C 自由输入；阶段状态机、线索册与结局；导入 / 导出 / 自定义创作编辑器，统一 `chatbuddy.script/v1` 格式 |
| 隐私边界 | 默认全本地、零联网；联网三项默认关闭且本版只做开关占位、不发起真实网络请求 |

> 联网能力只在显式启用并自填 API Key 后才会访问外部服务，届时不再满足「零联网 / 数据不出本机」。

---

## 技术栈

- **前端**：Vue 3 + Vite + Pinia，微信 PC 三栏界面，390px 响应式
- **后端**：FastAPI + SQLite（WAL），8000 单端口同时托管接口与网页
- **推理**：Ollama 本地模型，默认 `qwen3.6:35b-a3b-iq2m`
- **分发**：可重定位 CPython + 便携 Ollama + 模型 blob，整包约 14 GB

```
chatbuddy/
├── start_ollama.bat / pull_model.bat / setup_ollama.bat   # 本地模型与推理服务
├── start_backend.bat / start_web_dev.bat / build_web.bat  # 后端与前端
├── make_dist.bat                                          # 一键打包分发
├── backend/                                               # FastAPI、SQLite、接口、工具层
├── frontend/                                              # Vue 3 界面
├── docs/                                                  # 验收记录与界面截图
└── scripts/dist/                                          # 分发包 run/stop 脚本模板
```

---

## 部署与运行

### 方式一：下载分发包（推荐，解压即用）

适合只想体验的用户。

> **下载分发包（百度网盘）**：`chatbuddy-v1.6.0.zip`（约 13 GB，含本地模型，解压即用）
>
> 链接：https://pan.baidu.com/s/1CQkuDkETiebAWb4xivQUOA?pwd=9qrn
> 提取码：`9qrn`
>
> 若链接失效，可在 [Issues](https://github.com/cowboybean/chatbuddy/issues) 留言，我会更新。

1. 下载上面的分发包，解压到**非 C 盘**、剩余空间 ≥16 GB 的目录，路径尽量不含中文、空格和特殊符号。
2. 双击 `run.bat`，弹出黑色窗口显示启动进度。
3. 出现 `3/3 Health check passed. chatbuddy is ready.` 后，浏览器自动打开 `http://127.0.0.1:8000/`。
4. 用完双击 `stop.bat` 停止服务（**直接关闭黑窗口不会停止服务**）。

> 首次发送第一条消息时，模型要从磁盘加载进显存，约 30~90 秒无回复属正常；之后常驻期间回复明显变快。

**运行要求**

| 项 | 要求 |
|---|---|
| 系统 | Windows 10 / 11，64 位 |
| 显卡 | 推荐 NVIDIA GPU 8 GB 显存及以上（如 RTX 4060）；无 N 卡会退化为 CPU 推理，速度极慢 |
| 内存 | 推荐 32 GB（模型约 11.7 GB，显存放不下的部分走系统内存） |
| 磁盘 | ≥16 GB 可用空间 |
| 网络 | 基础运行**无需联网** |
| 预装软件 | **不需要** Python、Node.js、Ollama 或任何运行时，包内已自带 |

**常用调整**：在黑窗口里先设环境变量再运行 `run.bat`——`APP_HOST=0.0.0.0` 允许局域网设备用 `http://<内网IP>:8000/` 访问；`APP_PORT=8080` 换端口；`CHATBUDDY_NO_BROWSER=1` 禁止自动弹浏览器。

### 方式二：从源码运行（开发者）

```bat
:: 0. 仅一次：把官方 ollama-windows-amd64.zip 放到 tools/ 后解压为工程内便携版
setup_ollama.bat

:: 1. 仅一次：另开窗口启动 Ollama，再导入 models/qwen/ 下的本地 GGUF
start_ollama.bat
pull_model.bat

:: 2. 启动后端（自动建 venv、装依赖，监听 127.0.0.1:8000）
start_backend.bat

:: 3. 构建前端到 backend/static，由 8000 单端口托管
build_web.bat
```

浏览器打开 `http://127.0.0.1:8000/`。开发调试可改用 `start_web_dev.bat`（`http://127.0.0.1:5173`，`/api` 代理到 8000）。

打包分发包：运行 `make_dist.bat`，产物在 `dist/chatbuddy/`。

#### 模型怎么获取？（最常被问到）

- **用分发包的话不用下载**：模型 `qwen3.6:35b-a3b-iq2m`（约 11.7 GB）已随包附带，解压即用、全程离线。
- **从源码跑才需要自己放模型**：仓库不含模型文件（`models/` 已 gitignore）。到 Hugging Face 等社区下载 `Qwen3.6-35B-A3B-Uncensored-HauhauCS-Aggressive` 的 **IQ2_M 量化 GGUF**（约 11.66 GB），放到 `models/qwen/Qwen3.6-35B-A3B-Uncensored-HauhauCS-Aggressive-IQ2_M.gguf`——文件名必须一致，`Modelfile.qwen36` 与 `pull_model.bat` 都引用它。然后按上面步骤 1 用 `pull_model.bat` 导入为 `qwen3.6:35b-a3b-iq2m` 即可。
- **显存不够可换小模型**：`ollama pull qwen2.5:7b-instruct-q4_K_M`，再把 `backend/.env` 的 `OLLAMA_MODEL` 改为该 tag。

### 方式三：没有模型也能先看界面

```bat
start_mock_ollama.bat
start_backend.bat
build_web.bat
```

`mock_ollama.py` 在 11434 模拟 Ollama，可完整跑通聊天界面、SSE 流式、并发锁与历史回填，但**不产生真实推理**。

### 数据与升级

- 所有数据只在本机：聊天记录、伴侣档案、配置、长期记忆与提醒保存在 `backend/data/chatbuddy.db`。
- **升级或重装前请先备份 `backend/data`**；删除该目录等于清空所有聊天记录。
- 模型与程序都在解压目录内，不占 C 盘；唯一例外是 Ollama 首次启动会在用户目录写几 KB 的 Ed25519 标识密钥（Ollama 自身行为，非模型文件）。

**常见问题**

| 现象 | 处理 |
|---|---|
| `Port 11434 is occupied` | 本机已有其它 Ollama 在跑，先停掉它，或先运行 `stop.bat` 再试 |
| `Port 8000 is occupied` | 设置 `APP_PORT=8080` 换端口 |
| `Package incomplete` / `Model not found` | 解压不完整，重新解压完整包 |
| 启动后长时间无回复 | 首次加载模型 30~90 秒；查看 `backend/logs/backend.err.log` |
| 回复「有思考但没正文」 | 包内已配置 `OLLAMA_THINK=false`，勿改成 true |

---

> 当前版本：**V1.7.1 系统互动与剧本系统设定**（`v1.7.1`，APP_VERSION 1.7.1）。
> 上方网盘分发包链接仍为 V1.6.0 包；V1.7.1 分发包由 `make_dist.bat` 重打包后另行上传。
> 规格与开发依据以项目资产中 `chatbuddy_项目知识/`（00~06）为准。
