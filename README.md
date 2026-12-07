# Avatar2 可插拔企业 Agent 平台

Avatar2 是面向企业员工的统一内部业务助手，核心理念是 **“万物皆插件”**：各部门把自己的业务能力作为独立服务或远程 MCP 插件接入，员工在同一个 Web 工作台就能查企业制度、发起业务申请、确认提交并追踪审批全过程。

当前内置演示已打通 **HR 假勤闭环**（制度问答、请假申请与余额校验、加班申报与调休入账、主管审批、全链路 Trace 追踪）。

![Avatar2 登录后的工作台](docs/brand/workbench.png)

## 核心能力

- **部门插件与动态应用**：部门通过统一契约或标准远程 MCP 热插拔接入；支持按部门两级工具加载、角色权限校验与部门级熔断隔离，左侧 **部门应用** 自动展示已接入部门。
- **制度知识检索**：内置 33 份劳动法规与企业试用制度（`source-documents/`），支持混合检索与引用溯源。
- **通用确认卡与 HR 闭环**：敏感写操作先生成确认卡，经员工确认后再提交至独立 HR 服务；支持请假防透支/防重叠、加班法规校验与休息日调休自动入账。
- **全链路 Trace 与回归门禁**：工作台内置追踪中心查看模型/工具耗时与关联业务单号；提供 `python scripts/check.py` 一键回归与离线评测。

## 快速开始

### 1. 构建并启动

准备 Git、Python 3.9+ 和已启动的 Docker（Linux 容器，Docker Compose 2.24.4+）。首次启动会拉取镜像并从源码构建，需要能访问镜像仓库和依赖源。

```sh
git clone --branch avatar2 https://github.com/cj5281018/avatar_agent.git
cd avatar_agent
python scripts/demo.py
```

- 启动完成后打开[工作台](http://localhost:8300)或 [HR 门户](http://localhost:8892)。端口冲突时运行 `python scripts/demo.py --web-port 8310 --hr-port 18892`。
- 如需在容器内运行中文向量模型，启动时加 `--local-embeddings`。该 TEI 镜像提供 `linux/amd64` 版本，首次运行会从 Hugging Face 下载模型。ARM64 主机可选用兼容 OpenAI 的向量接口。
- 脚本会从 `.env.example` 生成含随机密钥的 `.env.demo`。后续启动会复用该文件和 Compose 数据卷。

内置体验账号（仅限本机演示，支持短用户名或完整邮箱登录）：

| 角色 | 用户名 | 密码 |
| --- | --- | --- |
| 主管兼管理员 | `manager`（或 `admin`） | `admin123456` |
| 员工 Bob | `bob` | `admin123456` |

### 2. 配置模型与知识库

用 `manager` 登录工作台，从左下角菜单进入 **系统设置**，按顺序完成三步：

1. **对话模型**：进入 **对话模型 → 连接服务商**，选择 **兼容 OpenAI** 或 **Anthropic Claude**，填写服务地址、服务商要求的 API Key 和支持工具调用的模型 ID，再设为默认模型。
2. **向量模型**：选择 **兼容 OpenAI 向量接口**，例如硅基流动的 `BAAI/bge-m3`。使用 `--local-embeddings` 时，选择 **本地模型（TEI）**，填入启动脚本输出的地址和模型，默认分别为 `http://embeddings:8001/v1` 和 `BAAI/bge-small-zh-v1.5`。
3. **同步知识源**：进入 **数据源集成 → 数据源**，连接 **文件系统知识源**，目录路径填 `/knowledge`，等待同步完成即可。

## 体验完整流程

1. **查制度**：用 `bob` 登录，在工作台搜索“年休假”或“加班”，查看命中的法规与试用制度。
2. **起草并提交**：发起对话，例如“帮我起草下周一的一天年假，事由是处理个人事务”，核对确认卡后点击 **确认提交**。
3. **主管审批**：另开浏览器会话用 `manager` 登录，从左侧 **部门应用** 进入 HR 门户，在待审批列表中批准该单。
4. **回查与追踪**：回到 `bob` 的原确认卡点击 **刷新办理状态**，或进入 **追踪中心** 查看完整调用链路与业务单号。

## 远程演示与运维

在服务器运行同样的启动命令，然后在本机建立 SSH 转发。默认体验账号和端口仅供本机或 SSH 转发访问。

```sh
ssh -N -L 8300:127.0.0.1:8300 -L 8892:127.0.0.1:8892 user@server
```

启动排查可查看容器状态与日志。以下命令使用默认克隆目录对应的项目名。如果启动时指定了 `--project`，同步替换 `-p` 的值。

```sh
docker compose -p avatar2-demo-avatar-agent --env-file .env.demo -f docker/docker-compose.yml -f docker/avatar2.compose.yaml --profile filesystem ps -a
docker compose -p avatar2-demo-avatar-agent --env-file .env.demo -f docker/docker-compose.yml -f docker/avatar2.compose.yaml --profile filesystem logs --tail 100
```

启用了本地向量模型时，可加 `--profile local-embeddings` 查看 TEI 容器。

## 架构与目录

```mermaid
flowchart LR
    W["Web 工作台 · 通用确认卡"] --> A["Agent · 按部门两级工具加载"]
    A --> S["Searcher · 混合检索"]
    F["文件系统连接器 · /knowledge"] --> I["Indexer · 向量索引"]
    I --> D[("PostgreSQL · 检索与 Trace")]
    S --> D
    A --> G["部门网关 · 鉴权与熔断"]
    G --> H["HR 插件 / 远程 MCP 插件"]
    H --> R["HR 服务 · 审批与业务数据"]
    A -.->|记录 Trace| D
```

```text
avatar_agent/
├── web/                  # Web 工作台、确认卡与部门应用页
├── services/
│   ├── ai/               # Agent 运行、循环守卫与 Trace 采集
│   ├── gateway/          # 部门插件注册、远程 MCP、鉴权与熔断
│   ├── searcher/         # 混合检索服务
│   └── indexer/          # 文档向量索引服务
├── avatar/hr_service/    # HR 请假/加班/调休与独立门户
├── source-documents/     # 33 份公开劳动法规与试用制度 Markdown
├── scripts/              # 一键演示 (demo.py) 与回归门禁 (check.py)
├── evals/                # 离线评测与消融套件
├── docs/                 # 部门插件接入说明、评测指南与截图
└── docker/               # Docker Compose 与镜像配置
```

延伸文档：[部门插件接入说明](docs/department-plugins.md) · [评测口径与复现指南](docs/evaluation.md)

仓库保留上游 [Apache License 2.0](LICENSE) 与源文件中的归属声明。外部模型、评测数据和其他依赖遵循各自的许可。
