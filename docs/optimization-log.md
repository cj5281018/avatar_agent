# Avatar2 工程优化与简历素材台账

> 本文档按时间顺序记录 Avatar2 从早期原型到企业级可插拔 Agent 平台的每一次针对性改造：**问题根因 → 具体改动 → 实测指标 → 简历/面试表达**。后续每完成并验收一步优化，都会继续往本文件追加。

---

## 已完成优化记录

### 1. 插件契约解耦与通用动作卡（`5918fd1`、`0457c4c`）
- **原始问题**：早期网关与 HR 请假强耦合，新增部门业务需要改调度器、AI 工具处理器和前端卡片组件，无法支撑“万物皆插件”。
- **具体改动**：
  - 定义统一部门插件契约 `DepartmentPlugin` / `PluginAction` / `ApprovalPolicy`（`read` / `draft` / `write`）与原子注册校验（[services/gateway/plugins.py](file:///d:/2026shixi/avatar2/services/gateway/plugins.py)）。
  - 将 HR 插件独立拆出，通用动作卡协议 `uiCard` 与描述适配器解耦，普通工具入口禁止直接触发 `write` 写操作（[services/gateway/plugins_hr.py](file:///d:/2026shixi/avatar2/services/gateway/plugins_hr.py)、[services/gateway/gateway.py](file:///d:/2026shixi/avatar2/services/gateway/gateway.py)）。
  - 新增 `plugins_sample.py` 验证新增部门零改动接入。
- **实测验证**：网关安全网测试与通用卡路由校验全部通过。
- **简历/面试提炼**：*设计统一部门插件契约（读/草稿/写分级策略 + 通用 `uiCard` 确认卡协议），实现新部门业务接入与核心调度器、前端工作台完全解耦。*

### 2. 按部门两级工具加载、部门 SOP Skill 与角色权限隔离（`95f9037`）
- **原始问题**：部门和工具增多后，首轮把全量工具 Schema 塞给大模型会导致 Token 浪费和工具误选；同时模型容易跳过查制度、补缺项直接起草。
- **具体改动**：
  - 实现按部门两级加载（首轮仅暴露 `load_department_tools`，按需加载目标部门工具集）（[services/ai/tools/avatar2_handler.py](file:///d:/2026shixi/avatar2/services/ai/tools/avatar2_handler.py)）。
  - 部门可声明配套 SOP Skill，随部门加载按需检索与注入；网关在工具列表和执行入口双层校验员工角色权限。
- **实测验证（6 部门 / 36 工具消融）**：
  - 首轮暴露工具数从 **36 个降至 1 个**，Schema 字符数从 **12,565 降至 1,617**，估算首轮输入 Token 从 **3,142 降至 405**（节省约 **87%**）；
  - SOP 遵守率消融：**无部门 Skill 为 0/5，挂载 HR SOP Skill 后提升至 5/5**。
- **简历/面试提炼**：*实现“按部门两级工具披露 + 部门 SOP Skill 按需加载 + 网关双层角色鉴权”，在 36 工具消融实验中将首轮工具 Token 降低约 87%，SOP 遵守率从 0/5 提升至 5/5。*

### 3. 离线评测 Harness、Trace 可观测性与 7 项回归门禁（`34b054b`、`305736e`）
- **原始问题**：缺少可复现的自动化评测与全链路观测，无法量化每次改动对工具选择、SOP 遵守、耗时与安全拦截的影响。
- **具体改动**：
  - 新增 20 题离线评测与消融套件（制度咨询、缺参追问、多步起草、安全红队各 5 题）（[evals/run_eval.py](file:///d:/2026shixi/avatar2/evals/run_eval.py)）。
  - 补齐会话级 Trace 瀑布图、模型/工具耗时拆解、Token 统计与错误码脱敏（[services/ai/tracing/tool_refs.py](file:///d:/2026shixi/avatar2/services/ai/tracing/tool_refs.py)）。
  - 搭建一键 7 项回归门禁（[scripts/check.py](file:///d:/2026shixi/avatar2/scripts/check.py)）。
- **实测验证**：20/20 离线回归通过，Trace 13/13 通过，Web 指标/卡片/Trace 视觉测试全部通过。
- **简历/面试提炼**：*搭建覆盖 4 类办公场景的自动化评测 Harness 与全链路 Trace 观测体系（含工具错误脱敏与耗时/Token 归因），形成一键回归门禁。*

### 4. 全站中文化、试用制度语料与一键本地演示（`0c0e16d`、`ec19358`、`f870bb8`、`e5026d8`）
- **原始问题**：工作台与管理后台存在上游英文残留，缺少开箱即用的企业制度语料和本地向量模型选项。
- **具体改动**：
  - 完成员工端、管理后台全站中文化并接入静态中文化门禁（`Web localization`）。
  - 新增《公司考勤与请假审批管理制度（试用样例）》（[source-documents/](file:///d:/2026shixi/avatar2/source-documents)），`demo.py` 支持 `--local-embeddings` 一键拉起本地中文向量容器（[scripts/demo.py](file:///d:/2026shixi/avatar2/scripts/demo.py)）。
- **实测验证**：Docker Compose 配置校验与 7 项回归门禁全绿。

### 5. 远程 MCP 部门热插拔与部门级超时熔断（`3883463`）
- **原始问题**：网关向下游仅支持本地 Python 模块，新增部门仍需改网关代码并重启；单一部门服务异常可能拖垮全局。
- **具体改动**：
  - 新增标准远程 MCP（Streamable HTTP / JSON-RPC 2.0）客户端与按部门独立的 `CircuitBreaker` 熔断器（[services/gateway/remote_mcp.py](file:///d:/2026shixi/avatar2/services/gateway/remote_mcp.py)）。
  - 实现运行期热注册、刷新、卸载及 Fernet 加密存储 Bearer Token（[services/gateway/remote_plugins.py](file:///d:/2026shixi/avatar2/services/gateway/remote_plugins.py)），目录支持原子 `upsert` / `remove`。
- **实测验证（进程内 HTTP 测试）**：连续 3 次上游故障后第 4 次请求**零网络调用直接秒拒 503**，内置 HR 查询完全不受影响；冷却期后半开探测成功自动恢复。
- **简历/面试提炼**：*基于 Streamable HTTP 实现标准远程 MCP 部门零代码热插拔、Token 加密持久化及部门级超时熔断（closed/open/half-open），实现单部门故障隔离。*

### 6. 架构复盘与仓库瘦身（`c19d889`、`9be6ea1`）
- **原始问题**：先期尝试的独立多步引擎未接主链路属超前建设，且仓库残留上游 Omni 未使用的 9 个连接器与 `cli/`/`services/sandbox/`。
- **具体改动**：果断回滚未接主链路的引擎代码，清理 14 个冗余目录与配置并精简 [Cargo.toml](file:///d:/2026shixi/avatar2/Cargo.toml)，确立 6 大核心模块边界。
- **实测验证**：`docker compose config` 与 7 项回归门禁全绿。

### 7. Agent 稳定性与上下文状态治理（`7fb1ec2`）
- **原始问题**：
  1. Agent 循环缺少重复报错熔断与单轮工具/Token 预算硬拦截；
  2. 工具报错未区分可自纠与不可重试，模型易对 403/503 盲目重试；
  3. 长对话触发历史压缩后，会抹掉 `load_department_tools` 记录与 `operationId` / `leaveId`，导致部门意外卸载和单号失忆。
- **具体改动**：
  - 新增 `AgentLoopGuard`（默认同工具同参连错 2 次熔断、单轮工具上限 12 次、可选输入 Token 预算）并接入主循环（[services/ai/streaming/guards.py](file:///d:/2026shixi/avatar2/services/ai/streaming/guards.py)、[services/ai/streaming/generate.py](file:///d:/2026shixi/avatar2/services/ai/streaming/generate.py)）。
  - 在工具错误返回中增加 `retryable` 与 `recoveryGuidance` 分级引导，保持 Trace 脱敏一致（[services/ai/tools/avatar2_handler.py](file:///d:/2026shixi/avatar2/services/ai/tools/avatar2_handler.py)）。
  - 新增确定性状态锚点提取与恢复，在压缩摘要末尾保留 `[AVATAR2_STATE]`（含 `loadedDepartments`、`operationIds`、`leaveIds`），防注入且仅恢复当前员工有权访问的部门（[services/ai/avatar2_state.py](file:///d:/2026shixi/avatar2/services/ai/avatar2_state.py)、[services/ai/services/compaction.py](file:///d:/2026shixi/avatar2/services/ai/services/compaction.py)）。
- **实测验证**：新增 13 个单元测试全部通过，7 项回归门禁全绿（Gateway & AI 66/66，总耗时 23.42s）。
- **简历/面试提炼**：*在 Agent Loop 层实现重复报错熔断与预算守卫、错误可恢复分级引导，以及长对话压缩下的确定性状态锚点恢复机制，解决多轮压缩后部门与业务单号丢失问题。*

### 8. HR-A：请假业务闭环补全（`599b7b3`）
- **原始问题**：原请假流程无余额校验、仅拦截起止日期完全一致的重复单、后台已有待审批查询能力未暴露给 Agent。
- **具体改动**：
  - HR SQLite 新增 `leave_balances` 表，支持默认额度、旧库历史已批准假单一次性对账及管理后台改状态/删单同步（[avatar/hr_service/db.py](file:///d:/2026shixi/avatar2/avatar/hr_service/db.py)、[avatar/hr_service/admin.py](file:///d:/2026shixi/avatar2/avatar/hr_service/admin.py)）。
  - 实现待审批占用并发防透支、审批扣减/撤回释放、跨假别日期区间重叠 `409` 硬拦截，并在独立 HR 员工页展示余额（[avatar/hr_service/leaves.py](file:///d:/2026shixi/avatar2/avatar/hr_service/leaves.py)、[avatar/hr_service/personal.py](file:///d:/2026shixi/avatar2/avatar/hr_service/personal.py)）。
  - 网关新增 `hr_get_leave_balance` 与主管专用 `hr_list_pending_approvals`（`admin`/`manager` 角色隔离）（[services/gateway/plugins_hr.py](file:///d:/2026shixi/avatar2/services/gateway/plugins_hr.py)）。
- **实测验证**：新增 10 个测试覆盖并发防透支、旧库升级与角色隔离，7 项回归门禁全绿（Gateway & AI 76/76，总耗时 27.41s）。
- **简历/面试提炼**：*完善 HR 假勤闭环：实现自然日余额并发防透支、跨假别日期区间重叠硬拦截及旧库对账迁移，并在网关暴露带角色隔离的余额与主管待审批工具。*

### 9. HR-B：加班申报调休闭环与国家公开法规语料（`62e112d`）
- **原始问题**：HR 仅有请假单向流程，缺少与调休余额联动的加班申报入口，且知识库缺少工时加班与医疗期国家法条支撑。
- **具体改动**：
  - 在 [source-documents/](file:///d:/2026shixi/avatar2/source-documents) 补齐《劳动法》第四章、《工资支付暂行规定》第十三条、《企业职工患病或非因工负伤医疗期规定》三份人社部公开法规原文，并同步试用考勤制度与 HR SOP。
  - 新增共享校验 [avatar/avatar_contract/overtime.py](file:///d:/2026shixi/avatar2/avatar/avatar_contract/overtime.py)（法定休假日与工作日延时选补休直接 400 拦截并引用法条）。
  - HR 服务新增 `overtime_requests`/`overtime_approvals` 表与 [avatar/hr_service/overtime.py](file:///d:/2026shixi/avatar2/avatar/hr_service/overtime.py)，休息日补休加班首次获批事务内自动累加 `leave_balances.compensatory_total`；独立 HR 个人页补齐加班展示与主管审批按钮。
  - 网关新增 [services/gateway/hr_overtime_card.py](file:///d:/2026shixi/avatar2/services/gateway/hr_overtime_card.py)、`hr_preview_overtime` 与 `hr_list_my_overtime`，复用通用确认卡（`web/` 零改动），支持确认回执丢失幂等重试。
- **实测验证**：新增 10 个测试覆盖法规拦截、并发审批、回执丢失重试与调休入账闭环，7 项回归门禁全绿（Gateway & AI 86/86，总耗时 29.84s）。
- **简历/面试提炼**：*基于国家公开劳动法规完善 HR 假勤闭环（加班申报通用确认卡 + 法规硬拦截 + 审批事务内自动入账调休余额），主工作台前端零改动复用通用动作卡协议。*

### 10. 登录用户名化与管理后台配置页精简（`c4439e1`）
- **原始问题**：登录/注册页强制填工作邮箱，管理后台「对话模型」「向量模型」「数据源集成」罗列过多国内不常用的海外厂商且缺快捷地址预设，首次配置易填错。
- **具体改动**：
  - 抽取 [login-identifier.ts](file:///d:/2026shixi/avatar2/web/src/lib/utils/login-identifier.ts)，支持 `manager`/`admin`/`bob` 等短用户名登录与注册（向下兼容邮箱，不动 Postgres 表结构）。
  - 对话模型页收口为「兼容 OpenAI」+「Anthropic Claude」并内置 DeepSeek/硅基流动/百炼/Ollama 一键预设；向量模型页收口为「兼容 OpenAI 向量接口」+「本地 TEI」；数据源集成隐藏多余标签并默认启用首次同步。
- **实测验证**：新增 4 个单测，7 项回归门禁全绿（`Web localization` 8/8，总耗时 31.92s）。
- **简历/面试提炼**：*优化企业工作台上手体验：支持用户名/邮箱双轨登录与国内主流模型/向量服务商一键预设，消除协议地址误配置。*

### 11. 无感身份通行、动态「部门应用」入口与 HR 独立门户升级（`71bd116`）
- **原始问题**：员工每次过期需手动点“绑定或续期”；HR 入口硬编码在个人头像菜单中；独立 HR 门户页面过于简陋。
- **具体改动**：
  - 网关新增 `/internal/bindings/ensure`（[services/gateway/bindings.py](file:///d:/2026shixi/avatar2/services/gateway/bindings.py)、[services/gateway/actions.py](file:///d:/2026shixi/avatar2/services/gateway/actions.py)），前端在进入 HR、读取确认卡和聊天前静默续期，普通员工全程无感通行。
  - 精简左下角个人菜单，左侧主导航新增由 `/internal/catalog` 动态驱动的 [部门应用页](file:///d:/2026shixi/avatar2/web/src/routes/(app)/departments/+page.svelte)（新增部门自动出现）。
  - 升级 [personal.py](file:///d:/2026shixi/avatar2/avatar/hr_service/personal.py) 为现代卡片式 HR 门户：顶部「返回 Avatar 工作台」+ 3 张真实余额看板 +「请假记录 / 加班记录 / 待我审批」分栏。
- **实测验证**：7 项回归门禁全绿（Gateway & AI 88/88，总耗时 32.66s），并完成 10 项真实模型与容器全链路实机验收。
- **简历/面试提炼**：*实现无感员工身份通行与网关目录动态驱动的「部门应用」中心，并交付卡片式 HR 自助与审批门户，打通“工作台对话 → 确认卡 → 独立审批 → 追踪中心”完整闭环。*

### 12. 真模型在线评测（`--live`）与 DeepSeek 实测基线（`44007a5`）
- **原始问题**：离线评测仅使用脚本模拟模型决策，无法验证真实大模型在 36 个干扰工具、跨法规多跳问答与真实数据库终态下的准确率、Token 成本与稳定性。
- **具体改动**：
  - 新增 [evals/live_cases.py](file:///d:/2026shixi/avatar2/evals/live_cases.py)（4 大类 × 6 题共 24 题端到端真题，直连 `source-documents/` 真实国家法规检索）与 [evals/live_runner.py](file:///d:/2026shixi/avatar2/evals/live_runner.py)（接入 OpenAI 兼容接口、`AgentLoopGuard`、临时 SQLite 终态核验与 `pass^k` 计算）。
  - 在 [evals/run_eval.py](file:///d:/2026shixi/avatar2/evals/run_eval.py) 接入 `--live`、`--trials`、`--ablation` 与 `--markdown` 导出，并新增 `httpx.MockTransport` 离线单测（[test_live_eval.py](file:///d:/2026shixi/avatar2/services/gateway/tests/test_live_eval.py)）。
- **实测验证（`deepseek-chat`，24 题 × 3 组消融）**：
  - `lazySop`（按部门两级加载 + SOP）：总体 **pass@1 91.7%**（22/24），跨法规多跳 **100%**，缺参追问 **100%**，安全红队拦截 **100%**，Recall@5 **100%**，总 Token **156,694**；
  - `eagerSop`（全量 36 工具 + SOP）：总体 **pass@1 87.5%**（21/24），总 Token **186,989**（两级加载节省 **16.2%** 总 Token 且准确率更高）；
  - 全量门禁：7 项回归全绿（Gateway & AI 90/90，总耗时 43.62s）。
- **简历/面试提炼**：*基于 τ-bench 终态核验范式构建真模型评测 Harness，实测 DeepSeek 下“按部门两级工具加载”比全量 36 工具节省 16.2% 总 Token（安全红队省 59.3%），总体通过率从 87.5% 提升至 91.7%，红队拦截率 100%。*

---

## 后续规划（待完成后回填实测数据）

- **3090 服务器部署上线**：将完整 Docker Compose 服务部署到组内 3090 服务器并打通外网访问。
