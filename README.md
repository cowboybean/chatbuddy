# chatbuddy · 本地 AI 伴侣 H5 应用

> 工程根目录：`D:\workbuddy\chatbuddy`（Windows，D 盘）
> 当前版本：**V1.6 伴侣基础能力：工具调用与本地记忆** · `v1.6.0`（APP_VERSION 1.6.0，基于 V1.5 / `v1.5.0`）

本地运行的 AI 伴侣 H5 应用：Ollama 提供本地大模型中文对话（默认 Qwen3.6-35B-A3B IQ2_M，可在设置页动态切换），FastAPI + SQLite 持久化，Vue 3 微信 PC 版三栏界面，8000 单端口托管，支持局域网访问。V1.1 新增多伴侣档案、通讯录、附近的人、性格预设与两层对话参数配置；V1.1.1 补充性别字段（女 / 男 / 保密，默认保密）；V1.2 新增用户档案（名称 / 昵称 / 性别 / 头像 / 生日 / 个性签名）、伴侣生日与自动年龄、会话与伴侣一对一，并移除聊天顶栏「+」；V1.3 新增设置页动态模型选择（Ollama 已导入模型下拉即时切换、落库持久化、一键回退）；V1.5 提供一键运行分发包；V1.6 新增工具调用与本地记忆（14 个注册项：时间 / 关系时间轴 / 聊天检索 / 档案 / 计算 / 随机 / 长期记忆 / 提醒 / 统计 / 联网占位），让伴侣能感知时间、检索本地信息，默认全本地、零联网。

> 规格依据（唯一事实源）：项目「资产」中的 `chatbuddy_项目知识/`（00~06 共 7 个 md）。
> IMA 知识库已停用；本地规格说明书、旧版验收报告与版本计划均已归档弃用，不再作为开发依据；冲突时一律以资产条目为准。

---

## 目录结构

```
chatbuddy/
├── start_ollama.bat        # 起 Ollama（模型强制指向工程内 models/）
├── pull_model.bat          # 从 models/qwen/ 的本地 GGUF 导入模型（需先起 Ollama 服务）
├── Modelfile.qwen36        # 本地 GGUF 导入用的 Modelfile
├── setup_ollama.bat        # 解压官方 zip 为工程内便携版 Ollama
├── start_mock_ollama.bat   # 起工程内 mock 推理服务（仅回归用）
├── start_backend.bat       # 起后端（127.0.0.1:8000）
├── start_web_dev.bat       # 起前端 dev（127.0.0.1:5173）
├── build_web.bat           # 前端生产构建 -> backend/static/
├── models/                 # 【模型目录】Ollama blobs + qwen/ 原始 GGUF，gitignore，不占 C 盘
├── tools/ollama/           # 【便携版 Ollama】解压后的 ollama.exe，gitignore
├── docs/                   # 环境检查表、冒烟记录、M1 验收报告、显存基线、联调结果
├── backend/
│   ├── app/
│   │   ├── llm/            # Ollama 客户端（流式/非流式/超时/预加载）、显存基线
│   │   ├── session/        # 会话管理、人设、4K 上下文裁剪
│   │   ├── profile/        # V1.1 伴侣档案 / 预设 / 预置库 / 两层配置 / 迁移；V1.2 用户档案 user_service.py
│   │   ├── api/v1/         # status / chat / companions（V1.1）/ user（V1.2）/ tools（V1.6）接口
│   │   ├── tools/          # V1.6 工具层：registry / protocol / executor / orchestrator / builtin
│   │   ├── config.py / state.py / schemas.py / database.py / main.py
│   │   └── utils/
│   ├── scripts/            # init_db.py、mock_ollama.py、m1/v11/v12/v14/v141/v142_smoke.py、v16_smoke.py
│   ├── static/             # Vite 构建产物（8000 静态托管）
│   ├── data/               # SQLite（WAL）
│   ├── logs/               # app.log、vram_baseline.jsonl
│   ├── requirements.txt
│   └── .env.example
└── frontend/
    ├── src/                # api / stores / router / views / components / shared.js / style
    ├── vite.config.js      # /api 代理 8000、outDir ../backend/static、base ./
    └── .env.development
```

---

## V1.6 伴侣基础能力：工具调用与本地记忆

在系统中增加「模型可调用方法」，让伴侣更像现实中的人（能感知时间、检索本地信息）。

| 层 | 实现 |
|---|---|
| 工具层 | `backend/app/tools/`：registry（14 个注册项 + app_state 开关）、protocol（被动注入锚点 + 四级兜底解析）、executor（白名单 / 5s 超时 / 500 字截断 / 降级）、orchestrator（最多 2 轮编排）、builtin（P0 六工具 / P1 五工具 / 联网三占位） |
| 数据 | 新增 `memories` / `reminders` 两表（业务表 9 → 11），`migrate_v16` 幂等，V1.0 旧库免手工迁移 |
| 接口 | `GET /tools`、`PUT /tools/{name}`、`PUT /tools/network`、`DELETE /tools/memories/{id}`、`DELETE /tools/reminders/{id}`；`/status` 增 `tools_enabled` |
| 协议 | 不采用原生 tool_calls；「被动注入 + 按需调用」双路径、文本标记 + 四级兜底、全程同一把 TaskLock、SSE 两阶段、中间产物不落库、失败降级普通回复 |
| 配置 | `TOOLS_ENABLED=true`、`TOOL_MAX_ROUNDS=2`、`TOOL_TIMEOUT_SECONDS=5`、`TOOL_RESULT_MAX_CHARS=500`、`TOOL_PROMPT_MAX_CHARS=800`、`TOOL_NETWORK_ENABLED=false` |
| 前端 | 设置页「伴侣能力」区（逐个开关、联网风险提示、记忆与提醒查看 / 删除）；聊天面板「正在查询…」状态 |

**隐私边界**：默认全本地、零联网；联网三项默认关闭且本版只做开关占位、不发起真实网络请求，启用需显式授权并自填 API Key，启用后不再满足「零联网 / 数据不出本机」。验收：`v16_smoke.py` 25/25、既有 6 套 smoke 151/151 零回退、分发包 13.12 GB 重打包。

---

## V1.5 一键运行分发包（给用户用）

开发者在本机运行 `make_dist.bat`，产出 `dist/chatbuddy/` 完整分发包（约 14 GB）。把整个文件夹拷给对方，**解压后双击 `run.bat`** 即可：便携 Ollama（本地模型 `qwen3.6:35b-a3b-iq2m` 随服务就绪）与 uvicorn（8000 单端口托管页面）依次启动，浏览器自动打开。

- 对方**不需要**预装 Python / Node / Ollama，基础运行不需要联网（V1.6 联网能力默认关闭），不需要 `npm install` / `pip install` / `ollama create`；
- 用完运行 `stop.bat` 停止；直接关闭黑色窗口不会停止服务；
- 包内只带 qwen3.6 一个模型，设置页「推理模型」下拉只有一个 tag，旧 7B 一键回退在分发包内不可用；
- 打包者说明：`docs/V1.5_打包说明.md`；用户说明：`scripts/dist/USER_GUIDE.md`（打包后为包内 `USER_GUIDE.md` / `使用说明.md`）；
- 版本计划与决策 D28~D34：项目资产 01 / 02，父计划 `r9crrU`。

> 下方「快速开始」是**开发机**的分步脚本，分发包用户无需执行。

---

## 快速开始（Windows，双击即可）

| 步骤 | 脚本 | 说明 |
| --- | --- | --- |
| 0（仅一次） | `setup_ollama.bat` | 把官方 `ollama-windows-amd64.zip` 放到 `tools/` 后解压为工程内便携版 |
| 1（仅一次） | `pull_model.bat` | 先启动 `start_ollama.bat`（另开窗口保持运行），再把 `models/qwen/` 下 11.6GB 本地 GGUF 导入为 `qwen3.6:35b-a3b-iq2m` |
| 2 | `start_ollama.bat` | 启动本地推理服务 `127.0.0.1:11434` |
| 3 | `start_backend.bat` | 自动建 venv、装依赖、启动 `http://127.0.0.1:8000` |
| 4 | `build_web.bat` | 构建前端到 `backend/static`（8000 直接托管） |
| 5 | 浏览器打开 | `http://127.0.0.1:8000/`；局域网用 `http://<内网IP>:8000/`（后端以 `APP_HOST=0.0.0.0` 启动） |
| 开发调试 | `start_web_dev.bat` | `http://127.0.0.1:5173`，`/api` 代理到 8000 |

### 无模型时如何体验 / 回归

```bat
start_mock_ollama.bat
start_backend.bat
build_web.bat
```

`backend/scripts/mock_ollama.py` 在 11434 模拟 Ollama，可完整跑通聊天界面、SSE 流式、并发锁、历史回填，但**不产生真实推理与显存占用**。

---

## 模型与程序都不安装在 C 盘（重要）

- `start_ollama.bat` 与 `pull_model.bat` 都强制设置 `OLLAMA_MODELS=%~dp0models`，模型 blobs 落在 `D:\workbuddy\chatbuddy\models\`，**不会**回落到默认的 `C:\Users\<user>\.ollama\models`。
- `setup_ollama.bat` 使用官方 Windows **zip 便携版**解压到 `tools/ollama/`，**不要运行 `OllamaSetup.exe`**（安装版会写入 C 盘用户目录）。
- `models/`、`tools/ollama/`、`tools/*.zip` 均已 gitignore，不进版本库。
- 若本机已存在系统级 Ollama，脚本会复用其二进制，但模型依旧写入工程目录。

---

## V1.3.1 删除伴侣时聊天记录一并删除（2026-11-30）

推翻 V1.2（D9）「删除伴侣时消息并入默认伴侣、消息保留」的口径：删除伴侣时，其绑定的全部会话与聊天记录一并清除，不再并入默认伴侣；默认伴侣仍不可删，会话创建幂等不变。

|层|实现|
|---|---|
|后端|`profile/service.py` 的 `delete_profile` 重写：逐会话删 settings(scope=session) / image_records / audio_records / messages / sessions，再删 profiles 与该伴侣 settings。`DELETE /profiles/{id}` 响应保留 `merged_into`/`moved_messages`（null/0），新增 `deleted_sessions`/`deleted_messages`/`deleted_session_ids`|
|前端|删除确认文案「其所有聊天记录会被一并删除，且无法恢复」；删除后当前会话若在已删列表则清空并回到空态，提示清除的消息数|
|不可恢复|物理删除，无回收站；依赖前端二次确认提示|

验证：真实库临时伴侣端到端（消息清除、默认伴侣不变、history=1004）、隔离库 v11_smoke 31/31 + v12_smoke 18/18；未重跑 m1_smoke 20/20（该脚本不含删除伴侣断言）。既有接口只增不改，错误码不变。

---

## V1.3 模型替换与动态选择（2026-11-30）

用户下载的新权重放在 `models/qwen/`（裸 GGUF，非 Ollama 仓库结构），已用 `pull_model.bat` + `Modelfile.qwen36` 导入为 `qwen3.6:35b-a3b-iq2m`，并把 `backend/.env`、`backend/app/config.py`、`.env.example`、`mock_ollama.py` 的默认 tag 全部切到新模型。旧 tag `qwen2.5:7b-instruct-q4_K_M` 仍保留在 `models/`，随时可回退。

|项|实测值|
|---|---|
|模型|Qwen3.6-35B-A3B MoE / IQ2_M / 11.66 GB（另带 0.9 GB mmproj 视觉投影，当前未导入）|
|Ollama 识别|family qwen35moe、34.7B、runner llamacpp、原生上下文 262144（工程用 4096）|
|显存|默认混合调度约 6.0 / 8.0 GB；强制全量 offload 时经 WDDM 共享 GPU 内存可达 11.7 GB，但生成速度下降约 7 倍|
|冷启动|首次加载约 52 s，首轮含 prompt 约 94 s；模型常驻后短回复约 1~2 s|
|注意|8 GB 显存装不下全部权重，超出的部分走系统内存；共享 GPU 内存能用但只是「能跑」，不是「更快」。|

回退方法：把 `backend/.env` 里的 `OLLAMA_MODEL` 改回 `qwen2.5:7b-instruct-q4_K_M` 并重启后端即可；也可直接在设置页下拉选回旧模型（见下节）。

---

### V1.3 核心功能：设置页动态模型选择

在「设置 → 推理模型」里下拉选择 Ollama 已导入的模型，点「应用模型」即时生效，**不用改 `.env`、不用重启后端**。

|层|实现|
|---|---|
|数据源|后端 `GET /models` 转发 Ollama `/api/tags`，新导入 / pull 的模型自动出现在下拉，含参数量、量化、体积|
|切换|`PUT /models/current` 校验 tag 存在 → 写入 `app_state` 表 → 更新 `OllamaClient.current_model`（运行时值）→ 卸载旧模型释放显存；生成中（全局锁忙）返回 423 + 1001 拒绝切换|
|持久化|`app_state(key, value, updated_at)` 单行 KV；启动时恢复优先级：设置页选择 > `.env` 默认；`/status` 新增 `model_default` / `model_source` 只读字段|
|显示|`/status`、SSE `meta.model`、显存基线日志均改读运行时当前模型；`/chat` 与 `/chat/stream` 自动使用新模型|
|回退|下拉选回 `qwen2.5:7b-instruct-q4_K_M` 即可；「选中默认模型」一键选中 `.env` 默认 tag|

改动文件：`backend/app/database.py`（新增 app_state 表）、`backend/app/llm/ollama_client.py`（current_model / set_model / list_models / unload）、`backend/app/model_service.py`（新）、`backend/app/api/v1/models.py`（新）、`main.py`、`status.py`、`chat.py`、`vram.py`；前端 `api/index.js`、`stores/app.js`、`components/SettingsPanel.vue`。既有 V1.0~V1.2 接口只增不改，`settings` 两层配置表未动。

实测：切换耗时 0.2 s，旧模型卸载成功（`old_unloaded=true`）；切到 7B 后真实对话 `code=0`、7.85 s（含首次加载 6.7 s）、回复正常中文；切回 35B 后重启后端，`/status` 仍恢复为设置页所选模型，持久化生效。

注意：切换接口只改配置不预加载，选中大模型后的**首次**对话仍需冷启动（本机 35B 约 50~90 s）；8 GB 显存无法同时常驻两个大模型，切换会自动卸载旧模型。

---

## 接口（前缀 `/api/v1`）

| 接口 | 说明 |
| --- | --- |
| `GET /status` | 服务状态、全局任务锁、数据库、当前模型（含 `model_default` / `model_source`）、上下文配置 |
| `GET /models` | Ollama 已导入模型清单 + 当前生效模型 + `.env` 默认 |
| `PUT /models/current` | 切换当前推理模型（body `{"model": "tag"}`，即时生效、落库） |
| `POST /session/create` | 创建会话 |
| `GET /session/{id}/history` | 历史消息 + 人设 + 上下文统计（刷新回填） |
| `POST /session/{id}/persona` | 更新会话人设 / system_prompt |
| `GET /personas` | 预设人设列表 |
| `POST /chat` | 非流式对话（兜底通道） |
| `POST /chat/stream` | SSE 流式对话（主路径），事件 `meta` / `token` / `done` / `error` |

统一响应 `{code, message, data}`：业务错误 200 + code（仅 5000 用 500）；锁忙特例 HTTP 423 + `code=1001`（Q2：互斥 + 立即拒绝，不排队）。前端按 code 判定，同时兼容 M0 基线码 2001。

---

## 已拍板决策（规格书 V1.2）

- **Q1**：`/chat/stream`（SSE）主路径，保留 `/chat` 兜底；前端可「停止生成」中途取消，断线不自动重发以免重复生成。
- **Q2**：全局任务锁只做「互斥 + 立即拒绝」，锁忙 `423 + 1001`，无队列、无优先级；SSE 断开 `finally` 释放锁 + background 兜底。
- **Q5 / Q7**：`/status` 与 `/history` 结构补齐；`session_id` 存 localStorage，刷新拉 history 回填。
- **Q6**：一期提供最小人设设置面板（4 预设 + 自定义 prompt，绑定当前会话）。
- **Q10**：TTS 选型在 M2 通过后的 T3.0 验证，运行时可切换音色（M3 范围）。
- **Q12**：业务错误 200 + code，仅 5000 用 500（锁忙 423 为 Q2 特例）。

---

## 配置

后端配置集中在 `backend/.env`（已 gitignore），模板为 `backend/.env.example`。不创建 `.env` 时 `config.py` 走内置默认值，可直接运行。M1 新增可调项：

`OLLAMA_KEEP_ALIVE`、`OLLAMA_CONNECT_TIMEOUT`、`OLLAMA_READ_TIMEOUT`、`OLLAMA_PRELOAD_ON_STARTUP`、`CONTEXT_MAX_TURNS`（默认 20）、`CONTEXT_MAX_CHARS`（默认 12000）、`MAX_MESSAGE_CHARS`、`VRAM_SAMPLE_ENABLED`、`VRAM_SAMPLE_INTERVAL`。

> 局域网访问：以 `APP_HOST=0.0.0.0` 启动后端（或设置到 `.env`），本机 / 手机访问 `http://<内网IP>:8000/`。

---

## M1 验收结论

- 自动化联调 **20 / 20 通过**（`docs/M1_联调结果.json`）：双通道对话、SSE、并发锁、人设一致性、连续 20 轮、4K 裁剪（长会话稳定在 42 条上下文）、统一响应。
- 重启后历史 **2 / 2 通过**（52 条消息、人设保持）。
- 生产构建、8000 单端口托管、局域网 IP 访问均通过；`git tag v1.0.0`。
- **未达成项**：本机未安装 Ollama、模型未拉取（下载带宽约 30~58 KB/s，1.59GB 程序 + 4.7GB 模型无法在合理时间完成）。本次 20 轮与显存基线基于**工程内 mock 上游**，真实 7B 模型显存稳定性 / OOM 尚未实测，规格 10.2 第 3 条只完成接口级验证。
- 模型就绪后的补验命令见 `docs/M1_验收报告.md` 第 4 节。

详见 `docs/M1_验收报告.md`、`docs/显存基线.md`、`docs/冒烟记录.md`（M0）。

---

## M0 基线（已完成）

- [x] `GET /api/v1/status` 返回 `idle`
- [x] `http://127.0.0.1:8000/` 托管静态页（生产构建产物）
- [x] `http://127.0.0.1:5173/api/v1/status` 代理转发正常
- [x] SQLite 四表一次建齐并开启 WAL（sessions / messages / image_records / audio_records）
