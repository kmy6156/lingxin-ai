# 聆心AI (Lingxin AI)

> **高校多智能体心理支持与全双工实时语音预警平台**  
> 基于 **LangGraph 有界多智能体编排 + FastAPI + WebSocket/WebRTC 全双工语音 + 混合 RAG + MCP 异步治理队列** 构建的校园心理关怀系统。

---

## 核心特性

- **全双工实时语音陪伴 (`/api/voice/duplex`)**：基于 **WebSocket + WebRTC（AEC 回声消除 / NS 降噪 / 实时声波 VAD）** 实现双向语音通话；支持**双阈值流式标点分句**、**`Semaphore(3)` 多句并发预合成保序队列**与**前端音频硬件时钟驱动声字同步**；内置心理倾诉附和词（`“嗯嗯/好的”`）防误打断、扬声器外放回声指纹过滤与 **Barge-in 实时插话打断**，按客户端实际已播字数精准截断落库记忆，同时保障中断场景下高危预警任务 100% 不丢失。
- **三级意图路由与高危硬兜底**：采用 `高风险词典优先 → LLM JSON 结构化评估 → 关键词兜底` 的三级分流策略（`CHAT / CONSULT / RISK`），普通闲聊跳过检索降低推理开销，高风险信号强制切入危机干预链路。
- **LangGraph 受控多智能体编排 (`max_steps=8`)**：协同 `MemoryAgent`、`SupervisorAgent`、`KnowledgeAgent`、`RiskGuardianAgent`、`CompanionAgent`、`CounselorAgent` 6 类智能体；未安装框架或离线环境下自动平滑回退至自研有界循环 Runtime。
- **隐私审计隔离与运行时护栏**：学生原始消息落本地 MySQL 供合规审计，发送至云端/本地大模型及写入 Redis 短期记忆前统一经 `PrivacySanitizer` 完成手机号、邮箱、身份证等正则脱敏。
- **混合检索与优雅降级 RAG**：融合 Chroma 向量检索与 BM25 关键词召回并进行本地重排；当向量服务或 Embedding 接口不可用时，**自动无缝降级至本地 BM25 + 词面混合重排**，保障服务零中断。
- **MCP 工具封装与异步可靠队列**：将风险台账归档、个案建档与辅导员邮件预警封装为标准 **MCP 工具**，通过 MySQL 持久化异步任务队列解耦首包流式输出与慢 I/O 副作用，支持任务依赖编排、幂等去重、滑动窗口限流、失败重试、死信队列及进程重启孤儿任务自动恢复。

---

## 系统架构

```text
学生端 (SSE 流式文字 / WebSocket + WebRTC 全双工语音 + 声字同步)
    │
    ▼
FastAPI 接入与鉴权层 (Basic Auth 角色隔离：学生端 / 咨询师管理后台)
    │
    ▼
运行时护栏 (AgentRuntimeHarness：入模正则脱敏 │ 会话解析 │ 全链路 Trace)
    │
    ▼
LangGraph 有界多智能体循环 (max_steps = 8)
 ├── MemoryAgent       (Redis TTL 短期记忆 + 历史摘要压缩)
 ├── SupervisorAgent   (三级路由：CHAT / CONSULT / RISK)
 ├── KnowledgeAgent    (查询改写 + Chroma 向量 & BM25 混合检索 + 自动降级)
 ├── RiskGuardianAgent (高危词典硬拦截 + LLM JSON 情绪/风险分级评估)
 ├── CompanionAgent    (日常学习与校园陪伴回复)
 └── CounselorAgent    (动态挂载心理 Skill + 共情疏导与线下转介指引)
    │
    ├──► 主链路：SSE 流式吐字 / 全双工双阈值切句 + 多句并发 Edge-TTS 音频推流
    └──► 异步旁路：MySQL 可靠任务队列 ──► MCP Server (Excel 台账 / 风险建档 / 限流邮件预警)
```

---

## 量化评测基线

### 1. 全双工语音交互专项实测 (`python -m app.voice_eval.runner`)
实测报告存档于 [`data/voice-eval-report.json`](./data/voice-eval-report.json)：

| 评测维度 | 对照基线 (Baseline) | 聆心AI 全双工方案 | 提升幅度 / 结果 |
| :--- | :--- | :--- | :--- |
| **首包发声响应延迟 (TTFA)** | 半双工整段生成后合成：`4673.9 ms` | 首句激进切分 + 流式并行合成：`2385.8 ms` | **延迟降低 49.0%** |
| **多句 TTS 合成总耗时** | 逐句串行合成：`6906.2 ms` | `Semaphore(3)` 多句并发预合成：`2420.3 ms` | **耗时降低 65.0%** |
| **Barge-in 服务端打断延迟** | 半双工不支持中途打断 | WebSocket 实时协程取消 | **P95 `70.1 ms`** |
| **附和防误打断 & 记忆截断** | 50 条倾诉插话集 + 20 轮打断压测 | 已播字数对齐 + 5 轮高危打断验证 | **截断一致率与预警保留率 `100%`** |

### 2. RAG 检索评测 (`python -m app.rag_eval.runner`)
内置校园心理支持评测集（`app/rag_eval/mindbridge-rag-eval.json`），支持离线自动化计算 `Recall@K`、`Precision@K`、`MRR`、`NDCG@K` 与 `HitRate`。

---

## 目录结构

```text
├── app/
│   ├── agents/          # LangGraph 6-Agent 有界编排、运行时护栏与自研兜底 Runtime
│   ├── api/             # FastAPI RESTful / SSE 流式与 WebSocket 全双工语音路由
│   ├── core/            # 配置管理、数据库连接池、安全鉴权与启动知识同步
│   ├── harness/         # 工程化端到端自检套件
│   ├── knowledge/       # 内置 11 类高校心理支持与危机干预知识库文档
│   ├── mcp_tools/       # MCP 工具服务端（风险台账、个案创建、辅导员预警）
│   ├── models/          # SQLAlchemy ORM 数据实体（会话、报告、队列、死信、审计）
│   ├── rag_eval/        # RAG 离线检索评测数据集与脚本
│   ├── voice_eval/      # 全双工语音 TTFA 消融、并发预合成与打断安全评测脚本
│   ├── schemas/         # Pydantic 数据传输契约
│   ├── services/        # 模型接入、全双工语音状态机、混合检索、脱敏、记忆压缩与队列
│   └── static/          # 学生端（含 WebRTC 全双工语音面板）与管理员后台原生前端
├── models/              # Ollama 本地微调 Qwen2.5-7B GGUF 模型 Modelfile 定义
├── scripts/             # 一键开发启动与微调模型注册脚本
├── skills/              # 按心理场景动态挂载的标准化 SKILL.md 库
└── tests/               # 隐私脱敏、记忆压缩、工具治理、Skill 与全双工语音单元测试
```

---

## 快速启动

### 方式一：本地零依赖一键体验（自动检测 MySQL/Ollama，未启动时自动回退 SQLite + Mock + 真人 Edge-TTS）

```powershell
pip install -r requirements.txt
.\scripts\run-voice-demo.ps1
```

### 方式二：Docker Compose 完整启动（MySQL 8.0 + Redis 7.2 + 本地 Ollama 微调模型）

```bash
cp .env.example .env
docker compose up -d --build
```

浏览器访问 `http://127.0.0.1:8080`：
- **学生端演示账号**：`student` / `student123`（登录后点击右上角 **🎙️ 开启全双工语音** 即可体验双向实时语音与插话打断）
- **辅导员/管理员后台**：`admin` / `admin123`

---

## 运行测试与评测

```bash
# 运行全量单元测试（17 项核心用例）
python -m unittest discover -s tests -v

# 运行全双工语音消融与打断安全评测
python -m app.voice_eval.runner

# 运行 RAG 检索离线评测
python -m app.rag_eval.runner
```
