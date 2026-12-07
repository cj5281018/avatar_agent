# Avatar2 可插拔企业 Agent 平台

Avatar2 是企业内部业务助手。员工在同一个 Web 工作台检索企业制度、起草业务申请、确认提交并追踪办理结果。当前演示包含 HR 请假与审批。

![Avatar2 登录后的工作台](docs/brand/workbench.png)

[快速开始](#快速开始) · [文本向量模型获取与下载渠道](#文本向量模型获取与下载渠道) · [知识库试用文档与公开法规下载渠道](#知识库试用文档与公开法规下载渠道) · [验收一次请假](#验收一次请假)

## 快速开始

### 1. 启动工作台

准备 Git、Python 3.9+ 和已启动的 Docker Linux 容器环境。Compose 需支持 `!reset`。首次构建、拉取镜像和下载模型所需时间取决于网络和硬件，以下是服务启动后的最短配置路径。

```sh
git clone --branch avatar2 https://github.com/cj5281018/avatar_agent.git
cd avatar_agent
python scripts/demo.py
```

工作台默认在 [localhost:8300](http://localhost:8300)，HR 默认在 [localhost:8892](http://localhost:8892)。端口占用时，运行 `python scripts/demo.py --web-port 8310 --hr-port 18892`。

| 角色 | 工作台用户名 | 体验密码 |
| --- | --- | --- |
| 主管兼管理员 | `manager`（或 `admin`） | `admin123456` |
| 员工 Bob | `bob` | `admin123456` |

仍可使用完整邮箱 `manager@example.test` 和 `bob@example.test` 登录。

脚本生成独立的 `.env.demo`、创建体验账号、关联 HR 身份并配对服务。默认 Compose 项目名取自规范化后的仓库目录名，如 `avatar2-demo-avatar2`。不同目录如果规范化后同名，可用 `--project` 明确指定不同名称。再次运行同一项目会复用数据。体验账号仅用于本机演示。

工作台左侧的 **部门应用** 会自动显示当前部门目录。已有 HR 分配的账号会自动续期，演示脚本会预先关联 manager 和 bob。其他环境可在 **系统设置 → HR 身份关联** 分配员工，或用环境变量 `AVATAR2_AUTO_HR_ACCOUNTS` 提供 JSON 映射，键为工作台用户 ID，值为 HR 句柄。值设为 `true` 时，从该已授权账号的用户名推导句柄。本地自助注册的用户名不能单独证明 HR 身份。

### 2. 配置对话模型

用主管账号登录，在账号菜单进入 **系统设置 → 对话模型 → 连接服务商**。填写服务商要求的连接信息，按需点击 **添加模型** 输入模型 ID，再在 **模型用途** 中选择 **默认模型**。对话模型需要支持工具调用，才能使用检索和部门动作。

| 渠道 | 怎么填 |
| --- | --- |
| 已有 OpenAI 兼容服务 | 选 **兼容 OpenAI**，填写服务商给出的 Base URL 和 API Key，再填已开通且支持工具调用的模型 ID。可参考 [硅基流动控制台](https://cloud.siliconflow.cn)与[官方上手指南](https://docs.siliconflow.cn/docs/userguide/quickstart)。 |
| 模型厂商原生 API | 可选 **OpenAI**、**Anthropic Claude** 或 **Google Gemini**，从对应控制台获取模型与密钥。[OpenAI](https://platform.openai.com/) · [Anthropic](https://console.anthropic.com/) · [Google AI Studio](https://aistudio.google.com/) |
| 本机模型 | 从 [Ollama 模型库](https://ollama.com/search)选支持工具调用的对话模型并下载；Docker Desktop 上选 **兼容 OpenAI**，Base URL 填 `http://host.docker.internal:11434/v1`，模型 ID 填本机安装时使用的名称。[Ollama OpenAI 兼容接口](https://docs.ollama.com/api/openai-compatibility) |

### 3. 配置向量模型并同步知识源

进入 **系统设置 → 向量模型**，从下列路线选一种。保存后确认模型是当前服务商，必要时点 **设为当前服务商**。

进入 **系统设置 → 数据源集成 → 数据源**，在 **可用集成** 中找到 **文件系统知识源**，点击 **连接**。在 **连接本地目录** 中填写名称（例如 `企业制度知识库`），**目录路径**填 `/knowledge`。连接后查看同步状态；也可在 **组织数据源** 主动启动同步。同步完成后，打开工作台搜索“年休假”。

## 文本向量模型获取与下载渠道

### 路线一：云端 API，免下载

账号可用模型、试用额度及计费以厂商控制台为准。

| 渠道 | 在「向量模型」中选择 | 地址 | 模型 |
| --- | --- | --- | --- |
| [硅基流动 SiliconFlow](https://cloud.siliconflow.cn) | **OpenAI**，使用 OpenAI 兼容接口 | Base URL `https://api.siliconflow.cn/v1` | `BAAI/bge-m3` 或 `BAAI/bge-large-zh-v1.5`。[官方 Embedding 示例](https://docs.siliconflow.cn/docs/usercases/use-siliconcloud-in-DB-GPT) |
| [阿里云百炼 DashScope](https://bailian.console.aliyun.com) | **OpenAI**，使用 OpenAI 兼容接口 | 填工作空间所在地域、厂商文档给出的 `/compatible-mode/v1` Base URL | `text-embedding-v3`。[地域端点与模型文档](https://www.alibabacloud.com/help/en/model-studio/text-embedding-synchronous-api) |
| [Jina AI](https://jina.ai/embeddings/) | **Jina AI** | API URL `https://api.jina.ai/v1/embeddings` | `jina-embeddings-v3`。[模型说明](https://jina.ai/en-US/models/jina-embeddings-v3/) |

在相应控制台开通模型并创建 API Key，在工作台填写地址、模型与密钥。使用 **OpenAI** 时填 Base URL，应用会追加 `/embeddings`；Jina AI 使用表中的完整接口地址。

### 路线二：本机 Ollama，下载后可离线使用

从 [Ollama 官网](https://ollama.com/download)安装并启动 Ollama，然后下载 [bge-m3](https://ollama.com/library/bge-m3)。

```sh
ollama pull bge-m3
```

Docker Desktop 上，在 **向量模型** 选择 **OpenAI**，即使用 OpenAI 兼容接口。Base URL 填 `http://host.docker.internal:11434/v1`，模型填 `bge-m3`。如果表单要求 API Key，本机默认无鉴权的 Ollama 可填占位值 `ollama`。容器必须能访问宿主机服务。使用原生 Linux Docker 时，请填写部署环境中容器可达的宿主机地址。

### 路线三：模型权重与 Docker 内置 TEI

| 模型 | ModelScope 魔搭社区 | Hugging Face |
| --- | --- | --- |
| BGE-M3 | [bge-m3](https://modelscope.cn/models/BAAI/bge-m3) | [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) |
| BGE Small 中文版 | [bge-small-zh-v1.5](https://modelscope.cn/models/BAAI/bge-small-zh-v1.5) | [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5) |

希望由 Docker 管理本地向量服务时，运行：

```sh
python scripts/demo.py --local-embeddings
```

脚本启动 CPU 版 TEI，首次下载 `BAAI/bge-small-zh-v1.5` 到该 Compose 项目的模型卷。网络受限时，可以按所在环境的规则使用镜像端点。例如在 PowerShell 中设置：

```powershell
$env:HF_ENDPOINT = 'https://hf-mirror.com'
python scripts/demo.py --local-embeddings
```

等 TEI 完成模型下载和加载后，在 **系统设置 → 向量模型** 选择 **本地模型（TEI）**。API URL 填 `http://embeddings:8001/v1`，模型填 `BAAI/bge-small-zh-v1.5`。TEI 地址用于 Compose 容器之间的访问。默认启动方式不会拉起 TEI。内置服务提供文本向量，对话仍需按上节配置。[TEI CPU 镜像说明](https://huggingface.co/docs/text-embeddings-inference/en/supported_models)

## 知识库试用文档与公开法规下载渠道

- [source-documents/](source-documents/) 包含《职工带薪年休假条例》《企业职工带薪年休假实施办法》拆解的 29 份 Markdown，以及新加入的[公司考勤与请假审批管理制度（试用样例）](source-documents/公司考勤与请假审批管理制度（试用样例）.md)。该目录只读挂载到文件系统连接器的 `/knowledge`。
- [knowledge/](knowledge/) 保留上述两部法规的 2 份官方 PDF 原件，可用来校对拆条后的内容。演示同步读取 `source-documents/`。
- 扩充法规可从[国家法律法规数据库](https://flk.npc.gov.cn)和[中国政府网国务院政策文件库](https://www.gov.cn/zhengce/)查找官方版本。下载后核对发布机关、生效日期和适用范围，并保留来源链接。[条例官方检索页](https://xzfg.moj.gov.cn/SearchTitleFront?QueryAll=%E8%81%8C%E5%B7%A5%E5%B8%A6%E8%96%AA%E5%B9%B4%E4%BC%91%E5%81%87%E6%9D%A1%E4%BE%8BZVING1) · [实施办法官方原件](https://www.mohrss.gov.cn/xxgk2020/gzk/gz/202112/P020211229590352867273.pdf)

将新文档放入本机的 `source-documents/` 后，回到 **系统设置 → 数据源集成 → 数据源 → 组织数据源**，对对应文件系统知识源启动同步。若界面提供方式选择，可先点 **启动增量同步**，需要重新扫描全部文件时用 **启动全量同步**。在工作台搜索文档标题并核对来源。生产部署应以公司正式制度替换演示样例。

## 验收一次请假

1. 用员工账号搜索“年休假”，核对一条法规来源和一条试用制度。
2. 发起对话，例如“按制度帮我起草 2027 年 1 月 6 日的一天年假，事由是处理个人事务”。如系统追问，补齐信息。核对动作卡后点击 **确认提交**，记下 HR 单号。
3. 在另一个浏览器会话登录主管，从账号菜单进入 **我的待审批（HR）**，按单号处理申请。若体验员工绑定到期，在 **员工服务** 中续期。
4. 回到原卡点 **刷新办理状态**，再到 **追踪中心** 核对操作编号、同一业务单号和审批状态。

## 功能与架构

- 独立部门插件声明工具、审批策略和 SOP Skill。Agent 先按需加载部门，再取得具体工具；网关在工具列表和执行入口都校验角色。卡片由插件描述，员工确认后提交业务操作。[部门插件接入说明](docs/department-plugins.md)
- 知识源通过文件系统连接器同步到检索索引。工作台支持混合检索，SOP 可指导 Agent 先查制度、核对缺项，再起草确认卡。
- 追踪中心展示模型与工具阶段、耗时和关联业务。运行 `python scripts/check.py` 执行确定性回归、离线评测与消融。[评测口径与复现指南](docs/evaluation.md)

```mermaid
flowchart LR
    W["Web 工作台 · 通用动作卡"] --> A["Agent · 部门两级工具加载"]
    A --> S["Searcher · 混合检索"]
    F["文件系统连接器 · /knowledge"] --> I["Indexer · 向量模型"]
    I --> D[("PostgreSQL · 检索索引与 Trace")]
    S --> D
    A --> G["部门网关 · 列表和执行角色校验"]
    G --> H["独立 HR 插件 · 请假工具与 SOP Skill"]
    H --> R["HR 服务 · 审批与业务数据"]
    A -.->|记录 Trace| D
```

仓库保留上游 [Apache License 2.0](LICENSE) 与源文件中的归属声明。外部模型、评测数据和其他依赖遵循各自的许可。
