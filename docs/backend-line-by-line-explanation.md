# 聆心AI 后端逐行解释

这份文档用于配合源码阅读。为了保持可读性，空行、成组 import、连续 DTO 字段这类“没有独立业务含义”的内容会按行段解释；真正影响请求流程、数据流、风险判断、RAG 检索和后台工具执行的语句会逐行说明。

## 0. 一次聊天请求的主链路

1. 浏览器请求 `POST /api/chat/stream`。
2. `app/api/routes.py` 校验当前用户，禁止管理员发起学生对话。
3. `ChatService.stream_chat()` 调用 `MindBridgeAgentHarness.run()`。
4. `MindBridgeAgentHarness` 做输入脱敏、会话解析、Agent runtime 调用、用户消息落库、心理报告和 trace 保存。
5. `AgentRuntimeService` 依次运行 `MemoryAgent`、`SupervisorAgent`、`KnowledgeAgent`、`RiskGuardianAgent`、`CompanionAgent` 或 `CounselorAgent`。
6. `ChatService` 把最终 prompt 交给 `AiClient.stream()`，通过 SSE 返回 token。
7. 回复结束后，`MindBridgeAgentHarness.dispatch_tools()` 把报告后处理任务放入工具队列。
8. `ToolQueueWorker` 后台执行 Excel 台账、风险个案、邮件/log 预警。

---

## 1. `app/main.py`

### L1-L10：导入依赖

- L1：导入 `Path`，用于定位 `app/static` 静态文件目录。
- L3：导入 `FastAPI`，用于创建 ASGI 应用实例。
- L4：导入 `StaticFiles`，用于挂载 HTML/CSS/JS 静态前端。
- L6：导入 API 路由对象 `router`，后续挂载所有后端接口。
- L7：导入 `create_schema` 和 `seed_data`，用于启动时建表和初始化演示数据。
- L8：导入 `get_settings`，用于读取 `.env` 或默认配置。
- L9：导入 `SessionLocal`，用于启动时创建数据库会话。
- L10：导入 `get_tool_queue_worker`，用于启动后台工具队列 worker。

### L13-L15：创建应用

- L13：中文注释说明 `create_app()` 是应用工厂，集中负责中间件、生命周期、路由和静态前端。
- L14：定义 `create_app() -> FastAPI`，返回一个 FastAPI 应用对象。
- L15：实例化 FastAPI，设置标题为 `聆心AI Python`，版本为 `0.1.0`。

### L17-L24：禁用前端缓存中间件

- L17：用 `@app.middleware("http")` 注册 HTTP 中间件。
- L18：定义异步中间件函数，`request` 是请求，`call_next` 是继续执行后续处理的函数。
- L19：先让请求继续往后走，得到正常响应。
- L20：取出请求路径。
- L21：说明为什么要禁用缓存：前端演示文件经常修改。
- L22：如果访问根路径、HTML、JS 或 CSS 文件，就认为它是前端静态资源。
- L23：设置 `Cache-Control: no-store`，告诉浏览器不要缓存。
- L24：返回响应。

### L26-L38：启动生命周期

- L26：注册 FastAPI startup 事件。
- L27：定义启动时执行的函数。
- L28：注释说明启动时要准备数据库、演示账号、内置知识库。
- L29：调用 `create_schema()`，用 SQLAlchemy ORM 创建表。
- L30：创建数据库 Session。
- L31-L34：用 `try/finally` 确保 `seed_data(db)` 执行后一定关闭数据库连接。
- L32：`seed_data` 会创建默认账号，并同步 `app/knowledge/*.md` 到知识库。
- L35：注释说明工具队列的职责。
- L36：按当前配置取得全局工具队列 worker。
- L37：启动 worker 后台线程。
- L38：把 worker 存进 `app.state`，方便 shutdown 时取出并停止。

### L40-L51：停止生命周期与路由挂载

- L40：注册 FastAPI shutdown 事件。
- L41：定义停机时执行的函数。
- L42：注释说明停机时要停止后台线程。
- L43：从 `app.state` 里取出之前保存的 worker，没有则返回 `None`。
- L44：如果 worker 存在，进入停止逻辑。
- L45：调用 `worker.stop()`，通知线程退出并关闭线程池。
- L47：挂载 API 路由。注意它在静态文件挂载之前，所以 `/api/*` 不会被静态目录抢走。
- L48：计算 `app/static` 目录路径。
- L49：注释说明剩余路径交给前端。
- L50：把静态目录挂到 `/`，并允许自动寻找 `index.html`。
- L51：返回应用对象。

### L54：模块级 app

- L54：创建全局 `app`，让 `uvicorn app.main:app` 可以直接启动服务。

---

## 2. `app/api/routes.py`

### L1-L18：路由层依赖

- L1：导入 `Annotated`，配合 FastAPI `Depends` 写类型清晰的依赖注入。
- L3：导入 FastAPI 路由、依赖、文件上传、HTTP 异常等基础对象。
- L4：导入 `StreamingResponse`，用于 SSE 流式返回聊天 token。
- L5：导入 SQLAlchemy `Session` 类型。
- L7-L18：导入项目内部服务：Agent 状态、配置、数据库、认证、ORM 用户、DTO、聊天服务、知识库服务、模型资产状态、报告服务和 Skill 状态。

### L20-L26：健康检查

- L20：创建 `APIRouter`，所有接口都注册到这个 router 上。
- L23：注册 `GET /actuator/health`。
- L24：定义健康检查函数。
- L25：说明该接口用于 Docker、负载均衡器或测试脚本。
- L26：返回 `{"status": "UP"}`，表示进程可响应请求。

### L29-L36：当前用户资料

- L29：注册 `GET /api/profile`。
- L30：通过 `Depends(current_user)` 自动完成 Basic Auth 校验，并拿到当前用户。
- L31：返回前端需要的用户信息字典。
- L32：返回数据库用户 id。
- L33：返回登录名。
- L34：返回显示名。
- L35：把角色字符串转换成前端常见的 `{authority: role}` 格式。
- L36：结束返回对象。

### L39-L50：学生聊天 SSE 接口

- L39：注册 `POST /api/chat/stream`。
- L40-L44：定义异步函数，入参包括 `ChatRequest`、当前登录用户、数据库 Session。
- L45：说明学生对话会触发心理评估和后台报告。
- L46：检查用户角色。
- L47：如果是管理员，返回 403，因为管理员只看后台，不参与学生端聊天。
- L48：创建 `ChatService`，注入数据库 Session 和配置。
- L49：说明返回 SSE token 流。
- L50：返回 `StreamingResponse`，媒体类型是 `text/event-stream`。

### L53-L85：Agent 状态接口

- L53：注册 `GET /api/agent/status`。
- L54：定义函数，当前只要求登录，不区分学生/管理员。
- L55：读取配置。
- L56：把 `ai_provider` 转成小写，统一比较。
- L57：根据 provider 决定当前模型名：Ollama 用 `ollama_model`，OpenAI 用 `openai_model`，mock 显示 `mock`。
- L58：读取 Agent 框架状态，判断实际用 LangGraph 还是 custom fallback。
- L59：说明该接口给前端展示系统状态。
- L61-L65：返回 provider、model、是否真实模型、Agent 框架、微调模型资产状态。
- L66-L73：返回六个 Agent 的名称、状态和说明。
- L74：返回标准 Skill 文件加载状态。
- L75-L79：返回 runtime harness 的说明。
- L80-L84：返回 bounded agent loop 的类型、最大步数和调度器名称。
- L85：结束状态响应。

### L88-L190：报告、后台和知识库接口

- L88-L91：`/api/reports/me`，学生查看自己的最近报告。
- L94：说明后续接口统一要求管理员权限。
- L95-L97：管理员查看所有心理报告。
- L100-L102：管理员查看 Excel 台账写入记录。
- L105-L107：管理员查看预警发送记录。
- L110-L112：管理员查看风险个案。
- L115-L117：管理员查看某个个案的备注。
- L120-L122：管理员查看工具队列任务。
- L125-L127：管理员查看死信任务。
- L130-L132：管理员查看 Agent 运行 trace。
- L135-L137：管理员查看工具审计记录。
- L140-L145：管理员按 session id 查看完整会话；找不到会话时返回 404。
- L148-L156：管理员直接提交一段知识文本，系统切块入库并返回切块数量。
- L159-L161：管理员查看知识库状态，包括向量库是否可用。
- L164-L170：管理员手动重建 Chroma 向量索引；不可用时返回 503。
- L173-L179：管理员备份 Chroma 持久化目录；失败返回 503。
- L182-L190：管理员上传知识文件，支持 PDF 和文本，解析后入库。

---

## 3. `app/services/chat.py`

### L1-L15：导入和 logger

- L1：启用 postponed annotations，减少类型注解运行时解析问题。
- L3：导入 `json`，用于拼 SSE data。
- L4：导入 `logging`，用于记录工具派发失败。
- L6：导入数据库 Session 类型。
- L8-L12：导入 harness、配置、用户实体、DTO 和 AI 客户端。
- L15：创建当前模块 logger。

### L18-L24：服务初始化

- L18：定义聊天服务类。
- L19：构造函数接收数据库 Session 和配置。
- L20-L21：保存依赖，后续方法复用。
- L22：创建 `AiClient`，负责真正调用 Ollama/OpenAI/mock。
- L23：说明 harness 承担业务编排。
- L24：创建 `MindBridgeAgentHarness`。

### L26-L48：流式聊天主方法

- L26：定义异步生成器 `stream_chat`。
- L27：说明先跑完整 Agent，再开始流式输出。
- L28：调用 harness，得到 session、prompt、报告、工具计划等结果。
- L29：先发送 `meta` SSE，告诉前端本轮 sessionId。
- L30：创建列表，用来收集模型生成的 token。
- L31：调用 AI 流式接口，逐段接收 token。
- L32：把 token 追加到列表，方便最后拼成完整助手消息落库。
- L33：把 token 包成 SSE `token` 事件发送给浏览器。
- L34：如果模型确实有输出，进入保存逻辑。
- L35：说明避免空回复污染历史。
- L36：保存助手消息到 MySQL，并同步到 Redis 短期记忆。
- L37：开始工具派发保护块。
- L38：说明工具失败不影响学生端回复。
- L39：根据工具计划派发队列或 MCP 工具。
- L40-L47：捕获工具派发异常并写日志。
- L48：发送 `done` SSE，告诉前端本轮流结束。

### L51-L53：SSE 格式化

- L51：定义 SSE 文本生成函数。
- L52：说明 SSE 的 `event` 和 `data` 格式。
- L53：用 `json.dumps(..., ensure_ascii=False)` 保留中文，拼出标准 SSE 块。

---

## 4. `app/agents/harness.py`

### L1-L20：导入依赖

- L1：启用延迟注解。
- L3：导入 `uuid`，用于创建公开 session id。
- L4：导入 `dataclass`，用于定义轻量结果对象。
- L6：导入数据库 Session 类型。
- L8-L20：导入 runtime 工厂、AgentStep、枚举、ORM 实体、DTO、评估结果、检索结果、MCP client、Redis 记忆、隐私脱敏、工具队列和 trace 服务。

### L23-L31：AgentToolPlan

- L23：声明 dataclass。
- L24：定义工具计划类。
- L25：说明工具计划在回复完成后执行。
- L26：保存报告 id；没有报告则不需要工具。
- L27：保存风险等级，用于决定队列任务类型。
- L29-L31：`requires_tools` 返回是否存在报告 id。

### L34-L47：AgentHarnessOutcome

- L34-L35：声明 harness 返回对象。
- L36：保存当前会话。
- L37：保存用户原始输入。
- L38：保存脱敏后的模型输入。
- L39：保存分类后的意图。
- L40：保存报告风险等级。
- L41：保存心理评估结果。
- L42：保存最终要传给模型的 messages。
- L43：保存 Agent 执行步骤。
- L44：保存 RAG 检索结果。
- L45：保存报告 id。
- L46：保存工具计划。
- L47：保存 trace id。

### L50-L62：harness 初始化

- L50：定义 harness 类。
- L51-L56：英文 docstring 说明它是单轮 Agent 的业务外壳。
- L58：构造函数接收数据库 Session 和配置。
- L59-L60：保存依赖。
- L61：创建隐私脱敏器。
- L62：创建 Redis 短期记忆存储。

### L64-L98：单轮运行

- L64：定义 `run`，这是聊天主链路的核心编排入口。
- L65：说明这个方法做脱敏、会话、Agent、落库、报告和 trace。
- L66：去掉用户输入首尾空白，得到原文。
- L67：对原文做手机号、邮箱、身份证等脱敏，得到模型输入。
- L68：解析或创建会话。
- L69：创建 runtime 并运行多 Agent。
- L70：说明 MySQL 保存原文，模型使用脱敏文本。
- L71：保存用户消息。
- L73：根据 Agent 结果决定是否创建心理报告。
- L74：如果有报告，取报告风险等级。
- L75-L83：保存 Agent trace，包括原文、脱敏文本、记忆摘要、Agent 结果和 report id。
- L84：构造工具计划。
- L85-L98：把本轮所有关键结果包装成 `AgentHarnessOutcome` 返回给 `ChatService`。

### L100-L151：消息、工具和报告

- L100-L101：保存助手消息，内部复用 `save_message`。
- L103-L110：派发工具。无报告返回空；启用队列则入队；关闭队列则通过 MCP 同步执行。
- L112-L118：保存一条消息到 MySQL，刷新会话更新时间，提交事务，再追加 Redis 记忆。
- L120-L131：解析会话。传了 sessionId 就校验属于当前用户；没传就创建新会话。
- L133-L151：普通聊天不建报告；咨询/风险场景创建 `PsychologicalReport` 并刷新得到 id。

---

## 5. `app/agents/runtime.py`

### L18-L23：普通任务关键词

- L18：定义 `GENERAL_TASK_WORDS`。
- L19：说明这些词帮助普通学习/编程/校园事务留在 `CHAT` 路径。
- L20-L22：列出中英文关键词。
- L23：结束列表。

### L26-L31：AgentStep

- L26-L27：定义 dataclass，表示 Agent 的一个执行步骤。
- L28：第几步。
- L29：哪个 Agent。
- L30：做了什么动作。
- L31：观察结果摘要。

### L34-L57：AgentContext

- L34-L35：定义多 Agent 共享上下文。
- L36：说明布尔字段表示阶段是否完成。
- L37-L40：保存用户、会话、原始输入、脱敏输入。
- L41-L46：六个状态开关：记忆、意图、知识、风险、回复、结束。
- L47：默认记忆摘要。
- L48：意图，初始为空。
- L49：风险等级默认 LOW。
- L50：心理评估结果，初始为空。
- L51：知识库查询词。
- L52：检索到的知识。
- L53：传给模型的历史消息。
- L54：最终传给模型的 messages。
- L55：负责回复的 Agent 名称。
- L56：回复策略。
- L57：Agent 步骤列表。

### L60-L73：AgentRunResult

- L60-L68：定义 runtime 对外返回的结果字段。
- L70-L73：`requires_report` 判断是否需要生成心理报告；只有非 `CHAT` 才需要。

### L76-L112：runtime 初始化与循环

- L76：定义自研 Agent runtime。
- L77：最大 Agent 步数为 8，防止循环失控。
- L79-L85：初始化数据库、配置、AI、知识库、记忆和心理评估服务。
- L87-L89：创建本轮 `AgentContext`。
- L90-L97：定义 Agent 顺序：记忆、监督、知识、风险、普通陪伴、咨询回复。
- L98-L103：最多循环 8 步，每一步从头找第一个能推进状态的 Agent。
- L104-L112：把上下文里的最终状态整理成 `AgentRunResult`。

### L114-L140：MemoryAgent

- L114：定义记忆 Agent。
- L115：说明先读 Redis，没有再从 MySQL 回填。
- L116-L117：如果已经读过记忆，本 Agent 不执行。
- L118：尝试从 Redis 读取最近消息。
- L119：默认来源标记为 `redis`。
- L120：如果 Redis 没读到历史，进入 MySQL 回填。
- L121-L127：从 `chat_messages` 查最近若干条消息。
- L128：反转为时间正序。
- L129：把 ORM 行转成 `AiMessage`。
- L130-L132：如果 MySQL 有历史，就写回 Redis，并把来源标记为 `mysql_seeded`。
- L133：对历史做脱敏、摘要和压缩。
- L134-L136：构建模型历史，并把当前输入追加为 user 消息。
- L137：生成本轮记忆摘要。
- L138：标记记忆阶段完成。
- L139：记录 AgentStep。
- L140：返回 True，表示本轮推进了一步。

### L142-L178：Supervisor、Knowledge、Risk

- L142-L152：SupervisorAgent。只有记忆完成且尚未分类时执行；调用 `_classify` 得到 `CHAT / CONSULT / RISK`；如果是 `CHAT`，直接跳过知识检索和风险评估。
- L154-L164：KnowledgeAgent。只对咨询/风险路径执行；改写查询词；调用知识库检索；保存检索结果和步骤。
- L166-L178：RiskGuardianAgent。只在知识检索后执行；调用心理评估；如果意图已是 `RISK` 但评估没有 HIGH，则强制上调为 HIGH；保存评估和步骤。

### L180-L225：回复规划 Agent

- L180-L195：CompanionAgent。只处理 `CHAT`；设置低风险；构造普通回答 system prompt；加入记忆历史；标记结束。
- L197-L225：CounselorAgent。处理 `CONSULT/RISK`；拼接 RAG 知识；选择 Skill；构造心理支持回答 prompt；加入记忆和检索 query；标记结束。

### L228-L279：辅助方法

- L228-L245：`_classify`。先检查高风险硬规则，再用普通任务关键词判断 `CHAT`，然后调用模型分类；模型异常时用关键词兜底。
- L247-L256：`_rewrite_query`。让模型把学生输入改写成适合知识库检索的中文短查询；失败就用原输入。
- L258-L265：`_bounded_model_history`。限制传给模型的历史长度；如果第一条是 system 摘要，就尽量保留它。
- L267-L279：`_summarize_memory`。尝试用模型生成 1-3 条中文记忆摘要；失败时返回确定性摘要。

---

## 6. `app/services/ai.py`

### L13-L60：PromptTemplates

- L13：定义 prompt 模板类。
- L14：说明所有系统提示词集中管理。
- L16-L24：`intent_prompt` 构造意图分类 prompt，只允许输出 `CHAT / CONSULT / RISK`。
- L27-L35：`psychology_prompt` 构造心理评估 prompt，要求模型返回严格 JSON。
- L38-L60：`answer_system_prompt` 构造最终回复 system prompt。`CHAT` 路径禁止输出心理标签；咨询/风险路径强调共情、非诊断、不暴露后台风险等级；高风险时追加安全规则。

### L63-L89：AI 客户端入口

- L63-L65：保存配置。
- L67-L74：同步 `complete`，用于分类、评估、查询改写等短任务。
- L76-L89：异步 `stream`，用于最终回复 token 流；mock 模式用固定长度切片模拟流式输出。

### L91-L158：Ollama 和 OpenAI-compatible 调用

- L91-L101：同步调用 Ollama `/api/chat`。
- L103-L120：流式调用 Ollama，逐行解析 JSON，取 `message.content` 作为 token。
- L122-L134：同步调用 OpenAI-compatible `/chat/completions`。
- L136-L158：流式调用 OpenAI-compatible SSE，跳过非 `data:` 行和 `[DONE]`。

### L160-L186：mock provider

- L160-L163：取最后一条用户消息和所有 system prompt。
- L164-L169：如果是心理评估 JSON prompt，按关键词返回固定 JSON。
- L170-L175：如果是意图分类 prompt，按关键词返回 `RISK / CONSULT / CHAT`。
- L176-L185：根据当前负责的 Agent 返回模拟回复。
- L186：兜底返回通用支持文本。

### L189-L215：关键词和工具函数

- L189-L193：格式化最近历史。
- L196：高风险关键词表。
- L197：咨询关键词表。
- L200-L203：检查高风险信号。
- L206-L209：检查咨询信号。
- L212-L215：把 mock 文本按固定长度切片。

---

## 7. `app/services/assessment.py`

- L11-L17：`PsychologyAssessment` 保存情绪标签、情绪分数、风险等级、置信度和摘要。
- L20-L22：评估服务保存 `AiClient`。
- L24-L27：`assess` 先检查高风险硬规则，命中直接返回 HIGH。
- L28-L37：调用模型评估并解析 JSON，转成枚举和值。
- L38-L43：按分数推导风险，只允许上调；如果情绪是 HIGH_RISK，风险强制 HIGH。
- L44：返回最终评估。
- L45-L47：模型或 JSON 失败时走启发式兜底。
- L50-L56：启发式逻辑。咨询信号中出现抑郁/低落词则 MEDIUM，否则焦虑压力类 LOW；没有咨询信号则 NORMAL/LOW。
- L59-L65：情绪标签映射默认分数。
- L68-L73：分数映射风险等级。
- L76-L77：风险等级排序，用于比较是否需要上调。

---

## 8. `app/services/memory.py`

### L19-L30：记忆配置和 Redis 初始化

- L19-L22：定义 Protocol，表示只需要这三个记忆压缩配置字段。
- L25-L30：`RedisShortTermMemoryStore` 保存配置、脱敏器，并连接 Redis。

### L32-L73：Redis 读写

- L32-L40：读取最近消息；Redis 不可用或读取失败返回空列表。
- L42-L44：把 MySQL 消息行转成脱敏 `AiMessage`。
- L46-L57：追加一条消息到 Redis，裁剪长度并刷新 TTL；失败只记录 warning。
- L59-L73：用一批消息替换 Redis 列表，用于 MySQL 回填缓存。

### L75-L121：内部序列化

- L75-L87：从 Redis JSON 字符串还原消息，并再次脱敏。
- L89-L105：连接 Redis；没装依赖直接抛错；连接失败则禁用 Redis。
- L107-L108：MySQL 行转 `AiMessage`。
- L110-L118：消息序列化为 JSON，同时写入 UTC 创建时间。
- L120-L121：生成 Redis key。

### L124-L190：历史压缩

- L124-L156：`compact_history_for_prompt`。先脱敏；没有历史则返回空；生成摘要；历史短或禁用压缩则原样返回；历史长时生成一个 system 摘要并保留最近几条。
- L159-L182：`summarize_history_for_memory`。不用模型，确定性提取学生近期关注、已给过的支持和本轮输入关注。
- L185-L190：`_clip` 控制摘要长度。

---

## 9. `app/services/knowledge.py`

### L21-L43：数据结构和初始化

- L21-L27：`SearchResult` 表示一次知识命中。
- L30-L35：`RetrievalCandidate` 保存同一切块的向量分数和 BM25 分数。
- L38-L43：`KnowledgeService` 保存数据库、配置，并创建 Chroma 向量库封装。

### L45-L125：知识库状态和入库

- L45-L46：统计数据库中的知识切块数量。
- L48-L60：`ensure_source` 用于启动同步内置知识。内容未变则不重建，内容变了才调用 `ingest`。
- L62-L92：`status` 返回当前检索模式、数据库切块数、向量库可用性、Chroma 路径、候选数量、融合权重等。
- L94-L101：手动重建向量索引，不可用则抛错。
- L103-L110：备份 Chroma 向量库目录。
- L112-L125：`ingest` 按 source 整体替换：先切块，删旧向量和旧数据库记录，再插入新切块并索引。

### L127-L160：文件入库和 BM25 召回

- L127-L134：PDF 用 `pypdf` 抽文本，其他按 UTF-8 解码。
- L136-L148：`retrieve` 主流程：向量召回、BM25 召回、融合重排、扩展最佳切块。
- L150-L160：本地 BM25 召回，选出 score 大于 0 的切块并倒序排序。

### L162-L215：融合和重排

- L162-L173：准备候选字典，并分别归一化向量分数和 BM25 分数。
- L175-L182：把两路结果合并到同一个 `RetrievalCandidate`。
- L184-L185：如果没有候选，返回空。
- L187-L192：计算融合权重，向量为空时自动交给 BM25。
- L194-L200：计算每个候选的融合分数。
- L202-L204：取候选前若干条，再进入本地 rerank。
- L206-L215：rerank 结合基础分、词面相似度、覆盖率和短语命中。

### L217-L330：向量检索和上下文扩展

- L217-L218：候选数量至少等于最终 top_k。
- L220-L242：向量检索。不可用返回空；可用则确保索引、生成 query embedding、查询 Chroma，并回查数据库切块。
- L244-L256：懒同步向量索引，确保数据库切块和 Chroma id 完全一致。
- L258-L264：按 source 删除 Chroma 中旧向量。
- L266-L275：为新切块生成 embedding，写入数据库缓存并 upsert 到 Chroma。
- L277-L286：全量同步 Chroma。
- L288-L306：优先复用 `embedding_json`，只为缺失切块请求 embedding。
- L308-L318：向量异常处理；如果配置要求向量必须可用就抛错，否则记录 warning 并降级。
- L320-L330：对最佳命中向前后扩一块，给最终回答更完整上下文。

---

## 10. `app/services/tool_queue.py`

### L24-L65：入队服务

- L24-L27：保存数据库和配置。
- L29-L41：根据报告风险等级创建工具任务。所有报告写 Excel；中高风险建个案；高风险发预警。
- L43-L65：按报告 id 和任务类型幂等创建任务，避免重复副作用。

### L68-L86：限流器

- L68-L72：保存每分钟限制、事件时间队列和锁。
- L74-L86：滑动窗口限流。没超过限制则允许；超过则返回需要等待的秒数。

### L89-L118：worker 生命周期

- L89-L102：初始化停止事件、派发线程、Excel 线程池、邮件线程池和邮件限流器。
- L104-L110：启动 worker。禁用队列或已经启动则直接返回；启动前恢复 RUNNING 任务。
- L112-L118：停止 worker，通知线程退出并关闭线程池。

### L120-L188：扫描和执行任务

- L120-L126：轮询循环，周期性调用 `_dispatch_once`。
- L128-L148：取到期 PENDING 任务，标记 RUNNING，提交到线程池。
- L150-L154：Excel/个案任务走 Excel 线程池，预警任务走邮件线程池。
- L156-L188：每个任务用独立数据库 Session 执行。先检查状态和依赖，再做限流，增加 attempts，执行工具，成功则标记 SUCCESS；异常则进入失败/死信逻辑。

### L190-L301：工具执行、依赖、重试和死信

- L190-L215：把 job kind 路由到具体工具动作：Excel、个案、预警、旧版 RISK_ALERT。
- L217-L233：检查预警依赖。高风险预警必须等待个案或 Excel 等前置动作完成。
- L235-L238：生成依赖等待原因。
- L240-L247：可恢复问题重新入队，设置 `run_after` 延迟。
- L249-L275：达到最大尝试次数后写死信；否则延迟重试。
- L277-L290：服务重启时把卡住的 RUNNING 任务恢复为 PENDING。
- L293-L301：全局单例 worker，供 FastAPI startup/shutdown 管理。

---

## 11. 继续阅读建议

上面是聊天主链路逐行解释。剩余后端文件可以按下面顺序继续读：

- `app/core/config.py`：所有环境变量和默认配置。
- `app/core/database.py`：SQLAlchemy engine 和 Session 生命周期。
- `app/core/security.py`：Basic Auth、密码哈希、管理员权限。
- `app/models/entities.py`：数据库表结构。
- `app/services/vector_store.py`：Chroma 持久化向量库封装。
- `app/services/tools.py`：Excel、风险个案、邮件/log 预警的具体副作用。
- `app/services/report.py`：后台查询 DTO 转换。
- `app/services/skills.py`：标准 Skill 文件加载、选择和交接摘要渲染。
- `app/services/trace.py`：Agent 运行轨迹落库。
- `app/mcp_tools/server.py`：MCP 工具入口。
- `app/harness/runner.py`：本地工程 harness。

如果要继续把这些文件也扩展成同样粒度，可以按这个列表追加章节。
