# 03 多智能体 LangGraph 流程设计

> **提交副本配置说明（2026-07-25）**：本项目副本出于安全原因未包含 `.env`、真实API Key和本地数据库。文中“已配置”“已启用”“验证成功”等表述属于原开发环境的实施记录，不表示副本携带密钥，也不表示原RAGFlow Dataset ID可在新实例复用。运行前请按根目录 [`API_KEY配置与安全说明.md`](../API_KEY配置与安全说明.md) 创建自己的 `.env`。默认 `RETRIEVE_MODE=text`，无需RAGFlow Key即可使用本地年报检索。


> LangGraph 不是模型，而是编排框架。它负责：谁先执行、谁后执行、什么条件下分支、失败后怎么兜底。

## 一、LangGraph 核心概念（面试高频）

| 概念 | 含义 | 本项目对应 |
|---|---|---|
| State | 多 Agent 共享的状态 | 财报解析结果、检索结果、指标、预警、反思次数 |
| Node | 一个处理节点，可以是 Agent | 5 个 Agent + 反思节点 |
| Edge | 节点之间的执行顺序 | 提取→检索→计算→预警→反思 |
| Conditional Edge | 条件分支 | 数据缺失→拒答；可计算→本地校验；不可计算→大模型 |
| Checkpoint | 保存中间状态 | 便于恢复、追踪、定位错误 |

## 二、5 个 Agent 职责边界

| Agent | 职责 | 可调用工具 | 权限 |
|---|---|---|---|
| 提取 Agent | 从财报解析出三表数据与文字 | MinerU / 百度 OCR | 只读 |
| 检索 Agent | 调 RAGFlow top-k 检索年报知识库 | RAGFlow 客户端 | 只读检索 |
| 计算 Agent | 财务指标公式计算 + 勾稽校验 | 本地计算器 | 只读计算 |
| 预警 Agent | 根据指标与检索结果生成风险预警 | 无（基于上游数据） | 生成 |
| 反思 Agent | 校验计算一致性、判断是否达标/重试 | 无 | 控制 |
| 知识库改进建议 Agent | 评估检索质量、给出知识库优化建议 | 无 | 建议（不自动改库） |

> 调度逻辑由 LangGraph 的边与条件边承担，不单独设"调度 Agent"节点，符合"谁负责调度、谁负责执行"的边界划分。

## 三、共享 State 设计

```python
class AgentState(TypedDict):
    file_id: str                # 本次上传文件标识
    raw_text: str               # OCR/MinerU 解析原文
    tables: dict                # 三表数据（JSON 结构）
    extraction_ok: bool         # 提取是否成功
    missing_keys: list          # 缺失的关键数据项
    retrieval_chunks: list      # RAGFlow top-k 结果
    metrics: dict               # 计算出的指标
    calc_check: bool            # 勾稽校验是否通过
    warnings: list              # 风险预警
    final_report: str           # 二次包装后的报告
    reflect_count: int          # 反思次数（防无限循环）
    max_reflect: int            # 反思上限（停止条件）
    route: str                  # 当前路由：local / llm / reject
    trace: list                 # 每个 Agent 的输入输出（可观测性）
```

## 四、流程图

```
START
  │
  ▼
[提取 Agent] ──解析失败/关键数据缺失──▶ [拒答/降级] ──▶ END
  │ 提取成功
  ▼
[检索 Agent] 调 RAGFlow top-k
  │
  ▼
[计算 Agent]
  │
  ├─ 可计算项 ──▶ 本地公式快算 + 勾稽校验
  └─ 不可计算项 ─▶ 标记走大模型
  │
  ▼
[预警 Agent] 生成风险预警
  │
  ▼
[反思 Agent] ──校验不通过且 reflect_count < max──▶ 回到 [计算/检索] 重试
  │ 校验通过
  ▼
[二次包装 + 知识库改进建议]
  │
  ▼
END（结果写 SQLite）
```

## 五、关键控制逻辑

### 1. 停止条件（防无限循环）
- `reflect_count` 每次反思 +1，超过 `max_reflect`（默认 3）直接终止并返回当前最佳结果 + 说明。
- 任何 Agent 抛异常 → 反思记录错误 → 决定重试或降级。

### 2. 拒答 / 降级
- 关键数据缺失（如三表缺失主表）→ 提取 Agent 直接返回"数据不足，无法分析"。
- RAGFlow 检索为空 → 检索 Agent 标记 `retrieval_empty=True`，预警 Agent 改为"仅基于指标，未找到年报佐证"。
- 大模型调用失败 → 降级返回本地计算结果 + 提示。

### 3. 二次包装（面试高频）
- RAGFlow 返回 top-k 块 → 预警/分析 Agent 用大模型把检索片段 + 计算指标包装成用户能看懂的报告。
- top-k 数量控制：默认 k=5，根据大模型上下文预算动态调整；超过上下文时按相关性分数截断或摘要压缩。

## 六、面试 9 问对应

1. 为什么不用一个 Agent 而用多个？→ 职责单一、Prompt 不膨胀、工具不混乱、结果可排查。
2. 每个 Agent 职责边界？→ 见第二节表格。
3. 谁调度谁执行？→ LangGraph 边调度，5 个 Agent 执行。
4. 工具与权限？→ 见第二节"可调用工具/权限"列。
5. 某个 Agent 失败怎么办？→ 反思判断重试或降级。
6. 会不会无限循环？→ `max_reflect` 停止条件。
7. RAGFlow 没检索到内容？→ 检索 Agent 标记空，预警改为无佐证，不编造。
8. 怎么知道哪个 Agent 出错？→ `trace` 记录 + Checkpoint 定位。
9. 怎么降低幻觉？→ 可计算项强制本地校验，大模型只做不可计算项且需检索佐证。
