# chatbuddy · 本地 AI 伴侣 H5 应用

> 工程根目录：`D:\workbuddy\chatbuddy`（Windows）

阶段 0（M0）脚手架。目标：**一键起后端 + 一键起前端，空页面可访问 8000**。

> 规格依据：《开发计划》第 3 章 T0.0~T0.8、规格书 V1.2（决策基线版）。
> 说明：《开发计划》原文与规格书 V1.1 未在项目云盘/资料库中检索到，本目录树按任务描述与 V1.2 决策基线落地，详见 `docs/环境检查表.md`。

## 目录结构

```
chatbuddy/
├── start_ollama.bat        # 一键起 Ollama（127.0.0.1:11434）
├── start_backend.bat       # 一键起后端（127.0.0.1:8000）
├── start_web_dev.bat       # 一键起前端 dev（127.0.0.1:5173）
├── build_web.bat           # 前端生产构建 -> backend/static
├── pull_model.bat          # 拉取 7B Q4_K_M 量化模型（T0.1 准备）
├── docs/
│   └── 环境检查表.md        # T0.1 产出
├── backend/
│   ├── app/                # config / state / schemas / database / utils / main / api/v1
│   ├── static/             # Vite 构建产物（outDir），也是 FastAPI 静态托管目录
│   ├── data/               # SQLite 数据库（WAL）
│   ├── scripts/init_db.py  # 独立建表脚本
│   ├── requirements.txt
│   └── .env.example
└── frontend/
    ├── src/                # Vue 3 + Router + Axios + store
    ├── vite.config.js      # /api 代理 8000、outDir ../backend/static、base ./
    └── .env.development
```

## 快速开始（Windows，双击即可）

| 步骤 | 脚本 | 说明 |
| --- | --- | --- |
| 0（仅一次） | `pull_model.bat` | 需先安装 Ollama，拉取约 4.7GB 的 7B Q4_K_M 模型 |
| 1 | `start_ollama.bat` | 启动本地推理服务，M1 才需要，M0 冒烟可跳过 |
| 2 | `start_backend.bat` | 自动建 venv、装依赖、启动 `http://127.0.0.1:8000` |
| 3 | `build_web.bat` | 构建前端到 `backend/static`（8000 直接托管静态页） |
| 4 | `start_web_dev.bat` | 启动 `http://127.0.0.1:5173`，`/api` 代理到 8000 |

## 配置

后端配置集中在 `backend/.env`（已 gitignore），模板为 `backend/.env.example`。不创建 `.env` 时 `config.py` 走内置默认值（与模板一致），可直接运行；需要改端口、模型、锁超时、CORS 时复制模板再改即可。

## M0 出口 DoD

- [x] `GET /api/v1/status` 返回 `idle`
- [x] `http://127.0.0.1:8000/` 托管静态页（生产构建产物）
- [x] `http://127.0.0.1:5173/api/v1/status` 代理转发正常
- [x] SQLite 四表一次建齐并开启 WAL，避免二/三期迁移

## 已拍板决策（规格书 V1.2）

- **Q1**：`/chat/stream`（SSE）为对话主路径，保留 `/chat` 兜底。
- **Q2**：全局任务锁只做「互斥 + 立即拒绝」，锁忙返回 `409/423`，不排队、无优先级。
- **Q6**：一期提供最小人设设置面板。
- **Q10**：TTS 选型在 M2 通过后（T3.0）验证，运行时可切换音色。

## 环境缺口（详见环境检查表）

- 本机 **未安装 Ollama**、`nvcc`/CUDA Toolkit 不可用；模型尚未拉取。
- 已准备 `pull_model.bat` 与检查表，安装与下载属系统级动作，需在本机手动执行。
