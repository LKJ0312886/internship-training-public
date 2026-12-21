# config 配置目录说明

> 本项目提交副本不包含任何真实API Key。

## 文件用途

- `models.example.json`：模型、接口地址和知识库字段的**结构示例**，其中全部Key和Dataset ID均为占位符。
- 根目录 `.env.example`：后端实际使用的环境变量模板。
- 根目录 `.env`：个人运行时配置，需由使用者自行创建，已被 `.gitignore` 忽略。

后端通过 `python-dotenv` 读取根目录 `.env`，不会自动读取 `models.example.json`。因此不要只修改JSON模板，也不要将填写了真实Key的配置文件放入提交目录。

完整配置方法见：[`../API_KEY配置与安全说明.md`](../API_KEY配置与安全说明.md)。
