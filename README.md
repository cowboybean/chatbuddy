# chatbuddy · 本地 AI 伴侣 H5 应用

> 工程根目录：`D:\workbuddy\chatbuddy`（Windows，D 盘）
> 当前版本：**V1.2 用户档案与伴侣信息完善（M1.2）** · `v1.2.0`（基于 V1.1 / `v1.1.1`）

本地运行的 AI 伴侣 H5 应用：Ollama 提供 7B 中文对话，FastAPI + SQLite 持久化，Vue 3 微信 PC 版三栏界面，8000 单端口托管，支持局域网访问。V1.1 新增多伴侣档案、通讯录、附近的人、性格预设与两层对话参数配置；V1.1.1 补充性别字段（女 / 男 / 保密，默认保密）；V1.2 新增用户档案（名称 / 昵称 / 性别 / 头像 / 生日 / 个性签名）、伴侣生日与自动年龄、会话与伴侣一对一，并移除聊天顶栏「+」。

> 规格依据（唯一事实源）：IMA 知识库「本地伴侣项目」（`ima_kb_zGryDSgE`）。
> 本地规格说明书、旧版验收报告与版本计划均已归档弃用，不再作为开发依据；冲突时一律以知识库为准。

---

## 目录结构

```
chatbuddy/
├── start_ollama.bat        # 起 Ollama（模型强制指向工程内 models/）
├── pull_model.bat          # 拉 7B Q4_K_M 模型到工程内 models/
├── setup_ollama.bat        # 解压官方 zip 为工程内便携版 Ollama
├── start_mock_ollama.bat   # 起工程内 mock 推理服务（仅回归用）
├── start_backend.bat       # 起后端（127.0.0.1:8000）
├── start_web_dev.bat       # 起前端 dev（127.0.0.1:5173）
├── build_web.bat           # 前端生产构建 -> backend/static/
├── models/                 # 【模型目录】Ollama blobs，gitignore，不占 C 盘
├── tools/ollama/           # 【便携版 Ollama】解压后的 ollama.exe，gitignore
├── docs/                   # 环境检查表、冒烟记录、M1 验收报告、显存基线、联调结果
├── backend/
│   ├── app/
│   │   ├── llm/            # Ollama 客户端（流式/非流式/超时/预加载）、显存基线
│   │   ├── session/        # 会话管理、人设、4K 上下文裁剪
│   │   ├── profile/        # V1.1 伴侣档案 / 预设 / 预置库 / 两层配置 / 迁移；V1.2 用户档案 user_service.py
│   │   ├── api/v1/         # status / chat / companions（V1.1）/ user（V1.2）接口
│   │   ├── config.py / state.py / schemas.py / database.py / main.py
│   │   └── utils/
│   ├── scripts/            # init_db.py、mock_ollama.py、m1_smoke.py、v11_smoke.py、v12_smoke.py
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

## 快速开始（Windows，双击即可）

| 步骤 | 脚本 | 说明 |
| --- | --- | --- |
| 0（仅一次） | `setup_ollama.bat` | 把官方 `ollama-windows-amd64.zip` 放到 `tools/` 后解压为工程内便携版 |
| 1（仅一次） | `pull_model.bat` | 拉取约 4.7GB 的 `qwen2.5:7b-instruct-q4_K_M` 到 `models/` |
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

## 接口（前缀 `/api/v1`）

| 接口 | 说明 |
| --- | --- |
| `GET /status` | 服务状态、全局任务锁、数据库、模型、上下文配置 |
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
