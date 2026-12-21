# API Key 配置与安全说明

> 本项目副本用于实训归档与提交，**故意不包含 `.env`、任何真实 API Key、本地 SQLite 数据库、运行日志和登录会话**。这不是文件遗漏，而是为了防止密钥和个人运行数据泄露。

## 一、配置文件在哪里

项目根目录只提供安全模板：

```text
.env.example
```

真实配置应放在项目根目录的：

```text
.env
```

`.env` 已被 `.gitignore` 忽略，不应上传到公开仓库、作业平台或发送给其他人，也不要把 Key 写入 README、截图、报告、聊天记录或源代码。

### 1.1 两个示例配置文件的区别

- 根目录 `.env.example`：**实际运行配置模板**。运行项目时应复制为 `.env`，后端会读取 `.env`。
- `config/models.example.json`：**字段结构和模型名称示例**，程序不会自动从该文件读取Key，也不要直接在此文件填写并提交真实Key。
- 如个人开发需要另建 `config/models.json`，该文件已加入 `.gitignore`，仍应避免传播。

## 二、创建 `.env`

### Windows PowerShell

在项目根目录执行：

```powershell
Copy-Item .env.example .env
notepad .env
```

### Linux / Ubuntu

```bash
cp .env.example .env
chmod 600 .env
nano .env
```

模板中的 Key 行默认被注释。需要使用某项在线功能时，删除该行开头的 `#`，再填写自己申请的真实值。

## 三、各项配置与功能对应关系

| 配置项 | 是否必须 | 对应功能 | 未配置时的表现 |
|---|---|---|---|
| `DEEPSEEK_API_KEY` | 完整分析与内置问答需要 | 风险报告、标题辅助、查询改写、普通用户/管理员问答、余额查询 | 本地指标仍可计算，但大模型报告或问答会不可用/降级 |
| `DEEPSEEK_BASE_URL` | 使用 DeepSeek 官方时保留 | DeepSeek 官方兼容接口地址 | 默认值为 `https://api.deepseek.com/v1` |
| `DEEPSEEK_CHAT_MODEL` | 使用 DeepSeek 时保留 | 后端对话与风险分析模型 | 项目验证模型为 `deepseek-v4-pro` |
| `SF_API_KEY` | 仅PDF/图片OCR需要 | 调用视觉模型识别资产负债表、利润表、现金流量表 | “开始OCR识别”会提示未配置，默认Excel分析不受影响 |
| `VISION_MODEL` | 使用视觉OCR时保留 | OCR视觉模型名称 | 默认 `Qwen/Qwen3-VL-8B-Instruct` |
| `RAGFLOW_KEY` | 仅 `RETRIEVE_MODE=ragflow` 时需要 | 调用当前RAGFlow实例的检索API | `text` 本地检索模式不需要 |
| `RAGFLOW_DEFAULT_KB` | 仅RAGFlow模式需要 | 当前RAGFlow实例的数据集/知识库ID | 原开发环境ID不能直接用于新实例，必须重新获取 |
| `RAGFLOW_BASE` | 仅RAGFlow模式需要 | RAGFlow服务地址 | 本地Docker通常为 `http://localhost:9380` |
| `BAIDU_API_KEY`、`BAIDU_SECRET` | 可选 | 百度OCR备用骨架 | 当前主流程不依赖百度OCR |

## 四、推荐的两种运行方式

### 方式A：不部署RAGFlow，使用本地文本检索（推荐用于复制版和学校服务器）

```env
RETRIEVE_MODE=text
RETRIEVE_SCORE_THRESHOLD=0.15
ANNUAL_REPORT_JSON=data/processed/茅台_2023_年报全文.json
```

该方式使用项目自带的贵州茅台年报全文JSON、jieba、TF-IDF和余弦相似度，不需要 `RAGFLOW_KEY`，也不需要Docker。若需要完整风险报告和问答，仍需配置 `DEEPSEEK_API_KEY`；若需要PDF/图片OCR，则还需配置 `SF_API_KEY`。

### 方式B：使用RAGFlow向量检索

先启动自己的RAGFlow实例、创建知识库、上传：

```text
data/cleaned/茅台_2023_年报_检索版.md
```

完成解析后，获取该实例自己的API Key和Dataset ID，再配置：

```env
RETRIEVE_MODE=ragflow
RAGFLOW_BASE=http://localhost:9380
RAGFLOW_KEY=填写当前实例的Key
RAGFLOW_DEFAULT_KB=填写当前实例的Dataset ID
RETRIEVE_SCORE_THRESHOLD=0.6
```

文档中记录的知识库名称、Dataset ID、分块数和实验结果属于原开发环境记录，**不能代替新实例的Key和Dataset ID**。

## 五、最小功能与完整功能

### 不填写任何真实Key时

可以使用：

- 系统启动和健康检查；
- 用户注册、登录和管理员用户管理；
- 默认结构化Excel数据读取；
- 本地财务指标计算和勾稽校验；
- `text` 模式年报本地检索；
- 历史记录、执行轨迹和基础监控。

不可完整使用：

- DeepSeek风险报告和系统内问答；
- PDF/图片视觉OCR；
- RAGFlow向量检索和真实余额查询。

### 完整演示建议至少填写

```env
DEEPSEEK_API_KEY=自己的DeepSeek官方Key
SF_API_KEY=自己的视觉模型接口Key
```

RAGFlow为可选项；没有RAGFlow时保持 `RETRIEVE_MODE=text` 即可。

## 六、安全检查

检查Key是否配置时，只输出“已配置/未配置”，不要打印Key正文：

```bash
python - <<'PY'
from dotenv import dotenv_values
cfg = dotenv_values('.env')
for name in ('DEEPSEEK_API_KEY', 'SF_API_KEY', 'RAGFLOW_KEY'):
    print(name, '已配置' if (cfg.get(name) or '').strip() else '未配置')
PY
```

如果项目需要提交或打包，应再次确认：

- 不包含 `.env`；
- 不包含真实Key；
- 不包含 `backend/db/fin_agent.db`；
- 不包含日志、缓存和登录会话；
- 只保留 `.env.example` 供使用者填写。
