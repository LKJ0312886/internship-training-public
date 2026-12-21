# 上市公司财报智能分析与风险预警多智能体系统

> 实训项目 · FastAPI + LangGraph + RAGFlow + DeepSeek + Qwen3-VL OCR

> **API Key 安全说明**：本提交副本不包含 `.env` 或任何真实API Key。运行前请将 `.env.example` 复制为 `.env`，并只填写自己申请的密钥。默认 `RETRIEVE_MODE=text`，因此不部署RAGFlow也能使用本地年报检索。完整配置见 [`API_KEY配置与安全说明.md`](API_KEY配置与安全说明.md)。

## 一、项目定位

系统面向上市公司财报分析。用户上传 PDF 或财报截图后，系统完成“视觉识别 → 人工校正 → 知识检索 → 指标计算 → 风险预警 → 反思校验 → 报告生成”，并将分析结果与多智能体执行轨迹保存到 SQLite。

## 二、技术栈

| 技术 | 本项目作用 |
| --- | --- |
| Docker Desktop | 本地部署 RAGFlow 及其依赖服务 |
| RAGFlow v0.26.4 | 年报知识库、分块、向量检索 |
| BAAI/bge-m3 | RAGFlow Embedding 模型 |
| DeepSeek 官方 `deepseek-v4-pro` | 财务分析、风险报告与反思校验 |
| SiliconFlow Qwen3-VL | PDF/图片视觉 OCR，提取三大财务报表 |
| FastAPI | 登录、OCR、分析、历史、监控等后端接口 |
| LangGraph | 编排提取、检索、质检、计算、预警、反思等节点 |
| SQLite | 持久化用户分析记录与执行轨迹 |
| HTML/CSS/JavaScript | 普通用户端和管理员端页面 |
| pytest | 登录权限、数据隔离、余额隐私和 RAGFlow 客户端测试 |

## 三、核心功能

### 普通用户

- 使用账号登录，历史记录按用户隔离。
- 上传 PDF、PNG、JPG、JPEG、BMP、WEBP。
- 使用 Qwen3-VL 提取资产负债表、利润表和现金流量表。
- 在页面人工校正识别结果后提交分析。
- 查看实时分析阶段、核心指标、风险预警、完整报告和历史记录。
- 查看 DeepSeek、SiliconFlow 的余额状态，但不显示具体金额。
- 在系统内使用 DeepSeek 财报问答，可关联指定报告或个人历史报告。

### 管理员

- 查看全体分析统计、Agent 调用次数、指标分布和执行轨迹。
- 查看 RAGFlow 当前知识库、文档数、分块数和连接状态。
- 查看 OCR 提供商、模型、支持格式和处理流程。
- 查看 API 具体余额，并设置余额告警阈值。
- 查看全部用户历史记录及记录所属账号。
- 使用 DeepSeek 管理智能助手解释系统、RAGFlow、OCR、Agent 和用户问答用量。

## 四、多智能体流程

`extract → retrieve → quality_check → calc → warn → reflect → kb_improve`

- `quality_check` 负责检索质量判断和有限次数重试。
- `reflect` 负责引用、计算和报告质量复核。
- 超过重试上限时进入 `reject` 兜底路径，避免无限循环。

## 五、数据与知识库

- 严格版单一数据集：贵州茅台 2023 年年度报告。
- 结构化三大报表：`data/processed/茅台_2023_合并三大报表.xlsx`。
- 年报全文：`data/processed/茅台_2023_年报全文.json`。
- 原开发环境的 RAGFlow 正式知识库：`fin_E_clean_tbl`，包含 1 个文档、259 个分块。
- 上述知识库名称、Key和Dataset ID属于原开发实例，提交副本不包含，也不能在新实例直接复用。
- 复制版默认使用 `RETRIEVE_MODE=text` 和项目自带年报全文JSON；改用RAGFlow后再配置当前实例的Key与Dataset ID。
- 原RAGFlow检索实验参数：`top_k=10`、`similarity_threshold=0.3`、`vector_similarity_weight=0.65`。

## 六、部署与运行

### 6.1 创建本地配置

本副本没有 `.env` 和真实Key。先在项目根目录执行：

```powershell
Copy-Item .env.example .env
notepad .env
```

- 完整报告与内置问答：取消注释并填写 `DEEPSEEK_API_KEY`。
- PDF/图片OCR：取消注释并填写 `SF_API_KEY`。
- 默认 `RETRIEVE_MODE=text`，不需要Docker、`RAGFLOW_KEY` 或知识库ID。
- 如改用RAGFlow，必须填写当前实例自己的 `RAGFLOW_KEY` 和 `RAGFLOW_DEFAULT_KB`，原开发环境ID不可直接复用。
- 百度OCR配置为可选备用项，当前主流程不依赖。

详细说明：[`API_KEY配置与安全说明.md`](API_KEY配置与安全说明.md)。

> 程序实际读取根目录的 `.env`；`config/models.example.json` 仅展示字段结构，不能代替 `.env`，也不应写入真实Key后提交。配置目录说明见 [`config/README.md`](config/README.md)。

### 6.2 安装依赖

```powershell
python -m pip install -r backend/requirements.txt
```

### 6.3 启动服务

在项目根目录执行：

```powershell
.\start_server.ps1
```

脚本会先检测 `8000` 端口。服务已经运行时直接返回现有地址，不重复启动，也不会删除正在占用的日志。

访问：`http://localhost:8000`

演示账号：

- 管理员：`admin / admin`
- 普通用户：`user / user`

## 七、主要接口

- `POST /login`：登录。
- `POST /extract_preview`：登录用户上传 PDF/图片并执行 OCR 预览。
- `POST /analyze_stream`：登录用户执行流式多智能体分析。
- `POST /analyze`：登录用户执行同步分析。
- `GET /history`：普通用户查看本人历史，管理员查看全部历史。
- `GET /result/{file_id}`：按所有权查看结果。
- `GET /trace/{file_id}`：按所有权查看执行轨迹。
- `GET /balance-status`：登录用户查看不含金额的服务状态。
- `POST /chat/stream`：角色化 DeepSeek 流式问答。
- `GET /chat/usage`：查看当日问答次数，管理员可查看用户汇总。
- `GET /admin/stats`：管理员实时监控。
- `POST /admin/balance-threshold`：管理员设置余额告警阈值。
- `GET /health`：服务健康检查。

## 八、自动化测试

```powershell
python -m pytest -q
```

当前覆盖：

- 登录与管理员权限。
- 未登录接口拦截。
- 用户历史、结果和轨迹数据隔离。
- 普通用户余额状态不泄露金额。
- RAGFlow v0.26.4 检索结果字段兼容。
- DeepSeek 问答权限、SSE 流式输出、用量统计和余额保护。

## 九、当前完成情况

已完成：Docker/RAGFlow、单一年报数据集、多模态清洗、视觉 OCR、人工校正、多智能体分析、流式进度、暂停请求、角色权限、用户数据隔离、管理员监控、API 余额告警、历史记录、执行轨迹和自动化测试。

仍可完善：服务器独立RAGFlow部署、真正可恢复的后台任务暂停、systemd自动恢复、安全对外访问、前端模块拆分和更多公司/年度数据集。
