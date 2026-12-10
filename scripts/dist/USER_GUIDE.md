# chatbuddy 使用说明（解压即用）

只需一个脚本：**双击 `run.bat`**，本地 AI 伴侣和本地大模型会一起启动，浏览器自动打开 `http://127.0.0.1:8000/`。

## 一、第一次使用

1. 把整个 `chatbuddy` 文件夹解压到任意目录。
   - 建议放在**非 C 盘**、剩余空间 ≥16 GB 的位置；
   - 路径尽量**不含中文、空格和特殊符号**（例如 `D:\chatbuddy`）；
   - 请解压完整文件夹，不要只复制其中几个文件（整个包约 14 GB）。
2. 双击 `run.bat`（会弹出一个黑色窗口，显示启动进度）。
3. 看到 `3/3 Health check passed. chatbuddy is ready.` 后即可使用。
4. 用完双击 `stop.bat` 停止服务。**直接关闭黑窗口不会停止服务**。

> 首次打开页面后发出第一条消息时，需要把本地模型加载进显存，约 30~90 秒无回复属正常，请耐心等待；之后常驻期间回复明显变快。

## 二、运行要求

| 项 | 要求 |
|---|---|
| 系统 | Windows 10 / 11，64 位 |
| 显卡 | 推荐 NVIDIA GPU 8 GB 显存及以上（如 RTX 4060）；无 N 卡会退化为 CPU 推理，速度极慢、基本不可用 |
| 内存 | 推荐 32 GB（模型约 11.7 GB，显存放不下的部分走系统内存） |
| 磁盘 | ≥16 GB 可用空间 |
| 网络 | **不需要联网** |
| 预装软件 | **不需要** Python、Node.js、Ollama 或任何运行时，包内已自带 |

## 三、包里有什么

- `runtime/python/`：可独立运行的 Python 3.13 与后端依赖；
- `runtime/ollama/`：便携版 Ollama（不会安装到系统、不写 C 盘模型目录）；
- `models/`：本地模型 `qwen3.6:35b-a3b-iq2m`（**只带这一个模型**）；
- `backend/`：应用后端与已构建好的网页，8000 单端口同时提供接口与页面；
- `run.bat` / `stop.bat`：启动与停止。

后端只有 **uvicorn 一台 web 服务器**，网页是已构建好的静态文件，由它直接托管，不需要 Nginx / Apache / Node。

## 四、常用调整

在黑色窗口里先设置环境变量，再运行 `run.bat`：

```bat
set APP_HOST=0.0.0.0
run.bat
```

- **局域网访问**：`APP_HOST=0.0.0.0`，其他设备用 `http://<本机内网IP>:8000/` 打开。
- **换端口**：`APP_PORT=8080`（8000 被占用时用），页面地址随之变为 `http://127.0.0.1:8080/`。
- 不想自动弹浏览器：设 `CHATBUDDY_NO_BROWSER=1`。

## 五、数据与隐私

- 全部数据只在本机：聊天记录、伴侣档案、配置保存在 `backend\data\chatbuddy.db`，不会上传云端。
- **升级或重装前请先备份 `backend\data`**；删除该目录等于清空所有聊天记录。
- 模型与程序都在解压目录内，不占 C 盘；唯一例外是 Ollama 首次启动会在用户目录写几 KB 的 Ed25519 标识密钥（Ollama 自身行为，非模型文件）。

## 六、常见问题

| 现象 | 处理 |
|---|---|
| 提示 `Port 11434 is occupied` | 本机已有别的 Ollama 在跑。先停掉它，或先运行 `stop.bat` 再试 |
| 提示 `Port 8000 is occupied` | 按上面「换端口」设置 `APP_PORT` |
| 提示 `Package incomplete, missing ...` | 解压不完整，重新解压完整包 |
| 提示 `Model ... not found` | `models` 目录不完整，重新解压完整包 |
| 启动后长时间无回复 | 首次加载模型 30~90 秒；查看 `backend\logs\backend.err.log` |
| 回复「有思考但没正文」 | 包内已配置 `OLLAMA_THINK=false`；勿改成 true |
| 设置页「推理模型」只有一个 | 本包只带 qwen3.6，属预期；需要别的模型可自行用 `ollama create` 导入 |

日志位置：`backend\logs\`（`backend.err.log`、`ollama.err.log` 等），排错时请一并查看。
