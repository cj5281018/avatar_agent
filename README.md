# Avatar2 可插拔企业 Agent 平台

Avatar2 是面向企业员工的内部业务助手，设计理念是“万物皆插件”。各部门将自己的业务能力作为独立服务接入，员工通过同一个 Web 工作台查知识、发起申请并跟踪结果。当前已接入 HR 请假与审批。

![Avatar2 登录后的工作台](docs/brand/workbench.png)

[快速开始](#快速开始) · [验收一次请假](#验收一次请假) · [功能与架构](#功能与架构)

## 快速开始

### 前置条件

| 准备项  | 要求 |
| ---  | --- |
| 本机工具  | Git、Python 3.9+、已启动的 Docker（Linux 容器）和支持 `!reset` 的 Docker Compose |
| 网络与端口 | 首次构建需要联网下载镜像和依赖。默认使用本机端口 `8300`（工作台）和 `8892`（HR）。 |
| 模型配置 | 准备支持工具调用的对话模型和文本 Embedding 模型。使用云服务时准备 Base URL、模型 ID 和 API Key，在本机管理页面填写。 |

Docker 会安装服务依赖，启动时会自动生成本地配置。

### 一键启动与体验账号

```sh
git clone --branch avatar2 https://github.com/cj5281018/avatar_agent.git
cd avatar_agent
python scripts/demo.py
```

脚本启动独立的 Compose 项目（默认名为 `avatar2-demo-<规范化后的仓库目录名>`，可用 `--project` 指定项目名以隔离数据卷；镜像前缀与项目名一致），生成本机专用的 `.env.demo`，并创建以下两个工作台账号、关联 HR 身份、完成服务配对。再次运行复用演示数据。工作台默认在 http://localhost:8300，HR 在 http://localhost:8892。端口占用时可运行 `python scripts/demo.py --web-port 18300 --hr-port 18892`。固定体验密码仅用于本机演示。

| 角色 | 工作台邮箱 | 密码 |
| --- | --- | --- |
| 主管兼演示管理员 | manager@example.test | admin123456 |
| 员工 Bob | bob@example.test | admin123456 |

### 配置模型与知识库

首次登录主管账号，按以下顺序配置。

1. 打开 `/admin/settings/llm`，添加模型提供方、API 地址、模型 ID 和密钥，选择可用于对话和工具调用的模型。容器内的 `localhost` 指容器自身；Docker Desktop 上访问宿主机模型服务可使用 `host.docker.internal`。
2. 打开 `/admin/settings/embeddings`，配置文本向量模型及对应服务凭据。
3. 在管理设置的集成页面选择文件系统，创建知识源，目录填 `/knowledge`，启动同步。

仓库自带年休假法规 Markdown，开发者无需另行准备资料。等待同步结束，用员工账号搜索“年休假”并打开来源。绑定到期可在账号菜单「员工服务」续期。

## 验收一次请假

1. 员工登录后搜索“年休假”，打开一条结果，核对法规标题和正文。若结果为空，在知识源页面检查同步状态和容器目录 `/knowledge`。
2. 用员工账号发起对话，例如“请查年休假规定，并帮我起草下一工作日的一天年假”。如提示补充日期或审批人，按提示填写。在确认卡核对日期后提交，记下 HR 单号。
3. 用另一个浏览器会话登录已绑定的主管账号，从账号菜单进入「我的待审批（HR）」，找到该单并批准。
4. 员工回到原卡点击「回查同一申请」。在本轮 Trace 中核对操作 ID、同一 HR 单号和 `approved` 状态。

## 功能与架构

- **部门插件**使用统一契约声明工具、参数和确认要求。Python/FastAPI 网关提供 MCP 工具发现、参数校验和动作分派。[部门插件接入说明](docs/department-plugins.md)
- **知识检索**结合 BM25 和向量检索，Agent 使用检索到的法规生成带来源的回答。
- **请假审批和 Trace**通过确认卡提交请假，主管在独立 HR 页面审批，员工可从原卡或 Trace 查询同一单据。

```mermaid
flowchart LR
    W["Web 工作台"] --> A["Agent"]
    A --> S["Searcher · 混合检索"]
    A --> G["部门插件网关"]
    G --> H["HR 插件 · 请假与审批"]
    S --> D[("PostgreSQL · 检索索引与 Trace")]
    A -.->|记录 Trace| D
    H --> Q[("SQLite · HR 业务数据")]
```

### 代码结构

```text
avatar_agent/
├── web/                  # Web 工作台、对话与确认卡
├── services/
│   ├── ai/               # Agent 运行与 Trace 采集
│   ├── searcher/         # 混合检索
│   ├── indexer/          # 文档索引
│   └── gateway/          # 部门插件注册、身份绑定与动作路由
├── avatar/hr_service/    # 请假、审批与独立 HR 网页
├── source-documents/     # 年休假法规演示语料
├── scripts/
│   ├── demo.py           # 一键启动与演示初始化
│   ├── knowledge/        # 语料准备与检索检查
│   └── trace/            # Trace 与 HR 流程验收
├── docs/                 # 插件接入说明与截图
└── docker/               # Docker Compose 与镜像配置
```

仓库保留上游 [Apache License 2.0](LICENSE) 与源文件中的归属声明。外部评测数据、模型和其他依赖遵循各自的适用许可。
