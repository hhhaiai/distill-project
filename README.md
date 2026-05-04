# 蒸馏项目模板 v2

通用数字分身 / 方法论蒸馏工程。目标不是“复活真人”，而是把有权处理的聊天记录、文档、邮件、公开材料等结构化成一个可加载、可追溯、可审阅的 Agent Skill 包。

当前版本已从“提示词生成器”增强为生产化 v2 引擎：

- **本地优先**：无 API Key 时默认 `dry-run`，只生成 prompt-pack，不上传材料。
- **四维 + 七维 + Hybrid**：支持结构化知识与人格校准同时输出。
- **证据优先**：每个输出要求标注 `verbatim / artifact / impression / inferred` 和 `source_id`。
- **反面校准**：把“TA 绝不会说/做什么”作为运行时最高优先级，降低跑偏与冒充风险。
- **质量报告**：自动生成 `evidence.json`、`quality_report.json`、敏感信息扫描和覆盖度统计。
- **Web 界面**：提供本地 Web 表单，用户可提交目标信息与材料后后台蒸馏。
- **多协议模型**：支持自定义 ChatGPT-compatible、OpenAI Chat/Responses、Claude Messages、Google Gemini 原生协议。
- **协议配套**：`protocol/` 可生成 `LICENSE-DISTILL.md` 与机器可读 manifest，声明材料使用范围。

---

## 1. 项目架构

```text
distill-project/
├── config.yaml                  # v2 蒸馏配置：目标、模式、AI provider、隐私策略、输出目录
├── corpus/                      # 原始材料目录，支持 txt/md/json/csv/log/html
├── output/                      # 蒸馏输出目录
│   └── <slug>/
│       ├── SKILL.md             # Agent 加载入口，短规则 + 读取顺序 + 边界
│       ├── manifest.json        # 机器可读元数据、来源、指纹、覆盖度
│       ├── evidence.json        # 证据统计与 source_id 索引
│       ├── quality_report.json  # 质量、风险、敏感信息扫描、warnings
│       ├── negative_calibration.md
│       ├── speech_style.md
│       ├── personality_anchors.md
│       ├── procedure.md
│       ├── interaction.md
│       ├── key_memories.md
│       ├── memory.md
│       ├── stances.md
│       ├── emotion_patterns.md
│       ├── working_style.md
│       ├── personality.md
│       ├── contradictions.md
│       └── conflicts.md
├── protocol/                    # 蒸馏协议：授权/禁止范围声明
│   ├── SKILL.md
│   ├── protocol_gen.py
│   ├── LICENSE-DISTILL.template.md
│   └── robots-snippet.txt
├── prompts/                     # 人工蒸馏提示词说明
├── scripts/
│   ├── distill.py               # v2 CLI / 核心蒸馏引擎 / 多协议模型 provider
│   ├── web.py                   # 本地 Web UI，无额外 Web 框架依赖
│   └── self_check.py            # Linux/macOS 自检：编译、单测、CLI smoke
├── tests/                       # unittest：蒸馏、稳定性、多协议 provider
├── docs/
│   └── MODELS.md                # 底层模型、协议矩阵、商用路由建议
├── Makefile                     # install/test/smoke/self-check/web
├── Dockerfile                   # Linux 容器部署
└── requirements.txt             # 当前仅依赖 pyyaml
```

### 分层设计

```text
用户 / Web / CLI
   │
   ▼
输入层 Input Layer
   - config.yaml
   - corpus/ 文件
   - CLI --text / --text-file
   - Web 表单提交
   │
   ▼
材料层 Corpus Layer
   - 扫描支持格式
   - 排除 README/LICENSE/tmp 等污染文件
   - 生成 source_id、sha256、字符统计
   - 可选敏感信息扫描
   │
   ▼
蒸馏层 Distillation Engine
   - mode 解析：four_dim / seven_dim / hybrid
   - role 解析：self / colleague / mentor / family / partner / friend / public-figure
   - chunking：超长材料分块
   - prompt 构建：维度定义 + source catalog + 证据要求
   - provider：dry-run / OpenAI-compatible / OpenAI Responses / Claude / Gemini
   │
   ▼
封包层 Skill Packaging
   - 写入维度文件
   - 生成 SKILL.md 入口
   - 生成 manifest.json / evidence.json / quality_report.json
   - 生成 conflicts.md / contradictions.md
   │
   ▼
运行层 Runtime Usage
   - 复制 output/<slug>/ 到 AI skills 目录
   - AI 按 SKILL.md 读取顺序加载维度文件
```

---

## 2. 实现方案

### 2.1 输入规范

材料可以来自：

- 聊天记录导出：微信、飞书、Slack、Telegram、iMessage 等
- 邮件往来：mbox 或纯文本
- 文档笔记：Markdown、txt、csv、json、log、html
- 公开资料：访谈、演讲、博客、论文、公开社交媒体
- Web 表单：直接粘贴材料

当前工程不主动爬取第三方平台，生产集成时建议把平台采集器作为单独的“采集服务”，统一写入 `corpus/` 或调用 API 提交文本。

### 2.2 维度体系

#### 四维：结构化知识底座

| 维度 | 文件 | 作用 |
|---|---|---|
| procedure | `procedure.md` | 程序性知识：做事流程、工具链、验收标准、决策依据 |
| interaction | `interaction.md` | 互动风格：提问、推回、冲突、语气、情感表达 |
| memory | `memory.md` | 记忆经历：故事、事件、人生节点、共同回忆 |
| personality | `personality.md` | 性格价值观：人格特质、优先级、抗压方式 |

#### 七维：人格运行校准

| 维度 | 文件 | 作用 |
|---|---|---|
| speech_style | `speech_style.md` | 句式、口头禅、高频词、标点、称呼 |
| personality_anchors | `personality_anchors.md` | “遇到 X → 会 Y”的稳定行为锚点 |
| negative_calibration | `negative_calibration.md` | 反面校准：绝不会说/做什么，最高优先级 |
| key_memories | `key_memories.md` | 高频/中频/低频关键记忆 |
| stances | `stances.md` | 对具体话题的立场和条件性观点 |
| emotion_patterns | `emotion_patterns.md` | 开心、生气、关心、安慰、压力下的表达 |
| working_style | `working_style.md` | 做事方式、时间偏好、执行习惯、反馈循环 |
| contradictions | `contradictions.md` | 矛盾面：前后不一致、场景差异、观点变化 |

> `hybrid` 是生产推荐模式：保留四维的工程可维护性，同时加入七维的运行校准。

### 2.3 证据等级

每条结论必须尽量包含：

```markdown
- [artifact] 接需求前先写 mini-RFC，列目标、非目标、方案和风险。source: S002
```

证据等级：

| 等级 | 含义 | 可信边界 |
|---|---|---|
| `verbatim` | 原话或可直接指回聊天记录 | 最高，但仍受上下文限制 |
| `artifact` | 文档、邮件、公开作品中的客观陈述 | 高，适合方法论/流程 |
| `impression` | 数据提供者主观印象 | 低，必须隔离标注 |
| `inferred` | AI 从材料中推断 | 最低，必须说明依据和不确定性 |

### 2.4 AI Provider 策略

`distill.py` 支持两种运行状态：

1. **dry-run / prompt-pack**
   - 不调用外部模型。
   - 每个维度文件里写入完整 prompt。
   - 适合人工审阅、离线复制到任意 AI、敏感材料先走本地流程。

2. **多协议 provider**
   - `openai-compatible`：自定义 ChatGPT 协议，使用 `/v1/chat/completions`。
   - `openai-chat`：OpenAI `/v1/chat/completions`。
   - `openai-responses`：OpenAI `/v1/responses`。
   - `anthropic`：Claude Messages API `/v1/messages`。
   - `google-gemini`：Google Gemini 原生 `generateContent`。
   - 通过环境变量或配置提供：

```bash
export DISTILL_API_KEY="..."
export DISTILL_MODEL="..."
# 可选：兼容服务地址
export DISTILL_BASE_URL=""  # 可选；留空时按 provider 使用默认地址
```

如果 `provider: auto` 且没有 key/model，系统自动降级为 dry-run，避免误上传材料。详见 `docs/MODELS.md` 的协议矩阵。

### 2.5 多协议 Provider 实现逻辑

核心实现位于 `scripts/distill.py`：

| 类 / 函数 | 职责 |
|---|---|
| `ProviderSettings` | 保存 provider、base_url、api_key、model、temperature、timeout、max_tokens 等运行参数 |
| `BaseLLMClient` | 所有模型客户端的统一接口：`complete(system, user)` |
| `OpenAIChatClient` | OpenAI Chat Completions 和自定义 ChatGPT-compatible 服务 |
| `OpenAIResponsesClient` | OpenAI Responses API |
| `AnthropicMessagesClient` | Claude / Anthropic Messages API |
| `GoogleGeminiClient` | Google Gemini 原生 `generateContent` API |
| `choose_provider()` | 根据 `provider` 字段选择具体 client；`auto` 有 key 时默认走 `openai-compatible`，否则 dry-run |
| `extract_dimension()` | 对每个维度构造 prompt；根据 client 调模型或写 prompt-pack |
| `run_full_distillation()` | 完整流水线：加载材料 → 选择 provider → 提取维度 → 生成报告 → 原子发布输出包 |

统一抽象是：

```python
client.complete(system_prompt, user_prompt) -> markdown_text
```

每个 provider 只负责三件事：

```text
1. endpoint()       # 拼出请求地址
2. build_payload()  # 把 system/user prompt 转成厂商协议 payload
3. parse_response() # 从厂商响应中抽出最终文本
```

### 2.6 Provider 协议映射

| provider | endpoint 逻辑 | 鉴权头 | 请求结构 | 响应解析 |
|---|---|---|---|---|
| `openai-compatible` | `{base_url}/chat/completions`，若 base_url 已包含 `/chat/completions` 则直接使用 | `Authorization: Bearer` | `messages=[system,user]` | `choices[0].message.content` |
| `openai-chat` | 同上，默认 base_url 为 `https://api.openai.com/v1` | `Authorization: Bearer` | `messages=[system,user]` | `choices[0].message.content` |
| `openai-responses` | `{base_url}/responses`，若 base_url 已包含 `/responses` 则直接使用 | `Authorization: Bearer` | `instructions=system`, `input=user` | 优先 `output_text`，否则 `output[].content[].text` |
| `anthropic` | `{base_url}/messages`，默认 `https://api.anthropic.com/v1` | `x-api-key`, `anthropic-version` | `system=system`, `messages=[{role:user}]` | `content[]` 中的 text part |
| `google-gemini` | `{base_url}/models/{model}:generateContent`，若 base_url 已包含 `:generateContent` 则直接使用 | `x-goog-api-key` | `systemInstruction`, `contents[].parts[].text` | `candidates[].content.parts[].text` |

### 2.7 Provider 调用时序

```text
run_full_distillation(config)
  │
  ├─ load_corpus() / inline_documents
  │    └─ 生成 source_id / sha256 / source catalog
  │
  ├─ choose_provider(config.provider)
  │    ├─ dry-run -> client=None
  │    ├─ openai-compatible/openai-chat -> OpenAIChatClient
  │    ├─ openai-responses -> OpenAIResponsesClient
  │    ├─ anthropic -> AnthropicMessagesClient
  │    └─ google-gemini -> GoogleGeminiClient
  │
  ├─ for dimension in config.dimensions
  │    ├─ build_dimension_prompt()
  │    ├─ chunk_text()
  │    ├─ dry-run: prompt_pack()
  │    └─ real provider:
  │         ├─ client.complete(SYSTEM_PROMPT, dimension_prompt)
  │         ├─ 超多 chunk 时 build_merge_prompt()
  │         └─ 写入 <dimension>.md
  │
  ├─ quality_report() / evidence.json
  ├─ generate_skill_md()
  ├─ build_manifest()，记录 provider_config
  └─ staging 目录原子发布到 output/<slug>/
```

### 2.8 多协议配置样例

自定义 ChatGPT-compatible：

```yaml
ai:
  provider: "openai-compatible"
  base_url: "https://your-host/v1"
  model: "your-model"
  max_tokens: 4096
```

OpenAI Responses：

```yaml
ai:
  provider: "openai-responses"
  base_url: ""       # 留空使用 https://api.openai.com/v1
  model: "gpt-5.4-mini"
  max_tokens: 4096
```

Claude：

```yaml
ai:
  provider: "anthropic"
  base_url: ""       # 留空使用 https://api.anthropic.com/v1
  model: "claude-sonnet-4-6"
  max_tokens: 4096
```

Gemini 原生：

```yaml
ai:
  provider: "google-gemini"
  base_url: ""       # 留空使用 https://generativelanguage.googleapis.com/v1beta
  model: "gemini-2.5-flash"
  max_tokens: 4096
```

---

## 3. 调用流程

### 3.1 CLI 调用流程

```text
python3 scripts/distill.py
   │
   ├─ main()
   │    ├─ 解析 CLI 参数：--provider / --base-url / --model / --api-key / --max-tokens
   │    ├─ find_config() 找 config.yaml
   │    └─ load_config() 合并 config + CLI override + 环境变量
   │
   ├─ run_full_distillation(config)
   │    ├─ 校验 slug / role / mode / dimensions
   │    ├─ 加载材料：corpus/ 或 --text / --text-file
   │    ├─ 扫描并排除 README.md、LICENSE、tmp、bak
   │    ├─ 为每个文件生成 source_id + sha256
   │    ├─ choose_provider() 选择协议 client
   │    ├─ 每个维度：
   │    │    ├─ build_dimension_prompt()
   │    │    ├─ chunk_text()
   │    │    ├─ dry-run：写 prompt-pack
   │    │    └─ client.complete()：按协议调用模型并解析文本
   │    ├─ 敏感信息扫描：email / 手机号 / token-like / 身份证-like
   │    ├─ 生成 evidence.json / quality_report.json
   │    ├─ 生成 SKILL.md / manifest.json / conflicts.md
   │    └─ 原子发布：staging -> output/<slug>/，旧版本保留为 .slug.bak-*
   │
   └─ 输出完成路径和 warnings
```

### 3.2 Web 调用流程

```text
用户打开 http://127.0.0.1:8787
   │
   ├─ 填写 name / slug / role / mode / provider / base_url / model / material
   ├─ 勾选“有权处理材料”确认
   ├─ POST /api/distill
   │    ├─ parse_body() 读取 JSON/form 请求
   │    ├─ build_config_from_payload()
   │    │    ├─ 校验 consent / slug / role / provider
   │    │    ├─ 限制请求体大小，当前 2MB
   │    │    ├─ 真实 provider 必须有 API Key + model
   │    │    └─ 生成 DistillationConfig
   │    ├─ JobStore.create() 创建内存 job
   │    │    └─ API Key 不写入 JobStore，只记录 api_key_provided=true/false
   │    ├─ 后台线程 run_job()
   │    │    └─ 调用 run_full_distillation()
   │    └─ 返回 job_id
   ├─ 前端轮询 GET /api/jobs/<job_id>
   └─ 完成后展示 output_dir、quality、manifest、warnings
```

Web UI 默认只绑定 `127.0.0.1`，避免把本地敏感材料处理服务暴露到公网。

---

## 模型选型

底层模型清单、推荐配置和商用路由策略见 [`docs/MODELS.md`](docs/MODELS.md)。当前引擎已支持自定义 ChatGPT-compatible、OpenAI Chat Completions、OpenAI Responses、Claude Messages API、Google Gemini 原生 API。

---

## 4. 快速开始

### 4.1 安装依赖

```bash
python3 -m pip install -r requirements.txt
```

当前只需要：

```text
pyyaml
```

### 4.2 准备材料

把材料放入 `corpus/`：

```text
corpus/
├── chat.txt
├── email.md
└── public-interview.md
```

注意：默认会排除 `corpus/README.md`，避免把说明文档蒸进人格。

### 4.3 本地 dry-run

```bash
python3 scripts/distill.py --dry-run
```

输出：

```text
output/example-person/
├── SKILL.md
├── manifest.json
├── evidence.json
├── quality_report.json
├── negative_calibration.md
├── speech_style.md
└── ...
```

此时维度文件是 prompt-pack，需要人工交给 AI 或配置 provider 后重新运行。

### 4.4 直接传文本测试

```bash
python3 scripts/distill.py \
  --name "李工" \
  --slug "li-gong" \
  --role colleague \
  --mode hybrid \
  --text "李工：没有监控等于没上线。先写 RFC，再讨论方案。" \
  --output-base /tmp/distill-output \
  --dry-run
```

### 4.5 自动调用模型

自定义 ChatGPT-compatible / OpenAI-compatible：

```bash
export DISTILL_API_KEY="你的 key"
export DISTILL_MODEL="你的模型名"
python3 scripts/distill.py --provider openai-compatible
```

OpenAI Responses：

```bash
export DISTILL_API_KEY="$OPENAI_API_KEY"
export DISTILL_MODEL="gpt-5.4-mini"
python3 scripts/distill.py --provider openai-responses
```

Claude / Anthropic：

```bash
export DISTILL_API_KEY="$ANTHROPIC_API_KEY"
export DISTILL_MODEL="claude-sonnet-4-6"
python3 scripts/distill.py --provider anthropic
```

Google Gemini 原生：

```bash
export DISTILL_API_KEY="$GEMINI_API_KEY"
export DISTILL_MODEL="gemini-2.5-flash"
python3 scripts/distill.py --provider google-gemini
```

也可以指定兼容服务：

```bash
python3 scripts/distill.py \
  --provider openai-compatible \
  --base-url "https://your-compatible-endpoint/v1" \
  --api-key "$DISTILL_API_KEY" \
  --model "$DISTILL_MODEL"
```

---

## 5. Web 界面

### 5.1 启动

```bash
python3 scripts/web.py --host 127.0.0.1 --port 8787
```

打开：

```text
http://127.0.0.1:8787
```

### 5.2 Web 表单字段

| 字段 | 说明 |
|---|---|
| 目标名称/代号 | 被蒸馏对象的显示名 |
| slug | 输出目录名，必须是小写字母/数字/连字符 |
| 角色 | self / colleague / mentor / family / partner / friend / public-figure |
| 模式 | hybrid / seven_dim / four_dim |
| Provider | dry-run / auto / openai-compatible / openai-chat / openai-responses / anthropic / google-gemini |
| 模型名 | 可选；也可用环境变量 `DISTILL_MODEL` |
| 材料内容 | 粘贴聊天记录、文档、公开资料等 |
| API Key | 可选；仅本地进程使用，不写入输出文件 |
| 授权确认 | 必须勾选，确认有权处理材料 |

### 5.3 Web API

提交任务：

```bash
curl -X POST http://127.0.0.1:8787/api/distill \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "李工",
    "slug": "li-gong",
    "role": "colleague",
    "mode": "hybrid",
    "provider": "dry-run",
    "corpus_text": "李工：没有监控等于没上线。先写 RFC，再讨论方案。",
    "consent": true
  }'
```

查询任务：

```bash
curl http://127.0.0.1:8787/api/jobs/<job_id>
```

健康检查：

```bash
curl http://127.0.0.1:8787/api/health
```

---

## 6. 输出文件说明

### `SKILL.md`

Agent 加载入口，包含：

- frontmatter 元数据
- 读取顺序
- 运行规则
- 伦理边界
- 局限说明

原则：`SKILL.md` 要短，长内容放独立维度文件。

### `manifest.json`

机器可读封包元数据：

- schema/version
- target/role/mode
- provider/dry_run
- sources/source_id/sha256
- dimensions
- evidence_counts
- fingerprints
- warnings

### `evidence.json`

证据索引和来源统计，便于审计和 UI 展示。

### `quality_report.json`

质量报告，包含：

- source_count / total_source_chars
- evidence_counts
- coverage_score
- sensitive_scan
- warnings

### `negative_calibration.md`

最高优先级运行约束，描述 TA 绝不会说/做什么。加载人格时应先读这个文件。

### `conflicts.md` / `contradictions.md`

保存前后不一致、场景差异、观点变化和未裁定冲突。

---

## 7. 角色类型与默认维度

| 角色 | 推荐用途 | 默认维度策略 |
|---|---|---|
| `self` | 自我备份、表达方式、工作流 | hybrid 全量 |
| `colleague` | 交接、培训、团队对齐 | 重点 procedure / interaction / working_style，弱化私人 memory |
| `mentor` | 教学风格和指导智慧 | hybrid 全量 |
| `family` | 家庭记忆和纪念 | 重点 interaction / key_memories / emotion_patterns |
| `partner` | 正当关系回忆 | 高敏，重点脱敏、边界、反面校准 |
| `friend` | 友谊互动和共同经历 | 重点 speech / memory / emotion |
| `public-figure` | 公开方法论顾问 | 仅公开资料，不模拟私人对话 |

---

## 8. 生产部署建议

当前 Web UI 是本地单机工程界面。若要做成正式产品，建议增加以下层：

```text
Browser
  │
  ▼
Web Frontend
  │
  ▼
API Gateway / Auth
  │
  ├─ Consent & Policy Service
  ├─ Upload Service
  ├─ PII Redaction Service
  ├─ Distillation Worker Queue
  ├─ Evidence Store
  ├─ Skill Package Store
  └─ Audit Log
```

必要增强：

1. **用户系统与权限**：每个资料包必须有 owner、授权范围和访问控制。
2. **文件上传与对象存储**：大文件不要直接进内存；上传后异步处理。
3. **任务队列**：蒸馏是长任务，生产应使用 worker queue。
4. **PII 脱敏流水线**：在模型调用前检测并替换隐私信息。
5. **证据数据库**：source_id、claim_id、fingerprint 可查询。
6. **版本快照**：每次增量蒸馏生成 snapshot，支持 rollback。
7. **人工复核**：高风险角色、低证据结论、隐私命中必须进入人工审核。
8. **协议与授权**：把 `protocol/` 输出纳入每个资料包。
9. **审计日志**：记录谁在何时蒸馏了什么材料、生成了什么包。
10. **运行时防冒充策略**：对外展示时强制说明“非本人、不代表授权”。

---

## 9. 蒸馏协议

蒸馏完成后，可以为输出包添加协议：

```bash
cd protocol
python3 protocol_gen.py --owner "你的名字" --tier human_only --output ../output/<slug>
```

三个档位：

| `--tier` | 说明 |
|---|---|
| `human_only` | 仅供人类阅读，禁止训练/蒸馏 |
| `no_commercial_distill` | 允许个人学习，禁止商用蒸馏产物 |
| `research_ok` | 允许研究用途，禁止商用，需署名 |

会生成：

- `LICENSE-DISTILL.md`
- `manifest.json`

> 该协议是意愿表达和机器可读声明，不构成法律意见。

---

## 10. 安全与伦理底线

- 不处理无权使用的私密聊天记录。
- 不把第三方隐私并入人格包。
- 不用蒸馏结果跟踪、骚扰、操控或欺骗他人。
- 不模拟公众人物私人对话。
- 不伪造本人授权、承诺、签名、审批或实时观点。
- 材料不足时必须说“不确定”，不要补完一个好看但假的人格。

一句话：**这套工程应被当作“有证据追溯的人格/方法论 Skill 生成器”，不是复活机，也不是冒充工具。**

---

## 11. Linux / macOS 稳定性与商用级基线

本工程按 Linux + macOS 双平台设计，核心运行路径只依赖 Python 标准库 + `pyyaml`：

| 能力 | Linux | macOS | 说明 |
|---|---:|---:|---|
| CLI 蒸馏 | ✅ | ✅ | `scripts/distill.py` 使用 pathlib/stdlib，避免 GNU-only shell 特性 |
| Web UI | ✅ | ✅ | `http.server.ThreadingHTTPServer`，默认绑定 `127.0.0.1` |
| 原子文件写入 | ✅ | ✅ | 先写 staging 目录，成功后 promote；旧输出保留为隐藏 backup |
| 单元测试 | ✅ | ✅ | `python -m unittest discover -s tests -v` |
| CI | ✅ | ✅ | `.github/workflows/ci.yml` 覆盖 Ubuntu/macOS + Python 3.10/3.11/3.12 |
| Docker | ✅ | 可运行 | `Dockerfile` 面向 Linux 容器部署；macOS 可用 Docker Desktop |

### 11.1 稳定性设计

1. **无部分提交**：输出先写入 `.slug.tmp-*` staging 目录；全部文件生成成功后再切换为 `output/<slug>/`。
2. **旧版本保留**：如果目标目录已存在，旧目录会移动为 `.slug.bak-*`，避免失败或误覆盖导致数据丢失。
3. **单文件原子写**：每个文件先写 `.filename.tmp-*`，再 `os.replace()`，避免半截文件。
4. **Web 密钥不进入 JobStore**：Web 提交的 API Key 只传给后台线程，不通过 `/api/jobs` 暴露。
5. **显式 Provider 校验**：Web 中选择任一真实 provider 时必须同时提供 API Key 和模型名；否则拒绝任务。
6. **可移植自检**：`scripts/self_check.py` 不使用 GNU-only 参数，可在 Linux/macOS 运行。
7. **敏感信息扫描**：输出 `quality_report.json` 会标记 email、手机号、token-like、身份证-like 命中。
8. **dry-run 安全默认**：没有 key/model 时默认只生成 prompt-pack，不误传材料。

### 11.2 本地质量门禁

每次修改后执行：

```bash
make install
make self-check
```

或不用 Make：

```bash
python3 -m pip install -r requirements.txt
python3 scripts/self_check.py
```

`self_check.py` 会执行：

1. Python 编译检查：`distill.py`、`web.py`、`protocol_gen.py`
2. 单元测试：维度选择、corpus 排除、dry-run 输出、backup 保留、敏感扫描、多协议 provider 解析、Web provider 校验
3. CLI smoke：生成一个临时 Skill 包并校验 manifest/schema/SKILL

### 11.3 CI

GitHub Actions 配置在：

```text
.github/workflows/ci.yml
```

矩阵：

```text
ubuntu-latest × Python 3.10 / 3.11 / 3.12
macos-latest  × Python 3.10 / 3.11 / 3.12
```

### 11.4 Docker 部署

构建：

```bash
docker build -t distill-project:local .
```

运行 Web：

```bash
docker run --rm -p 8787:8787 \
  -v "$PWD/output:/data/output" \
  distill-project:local
```

如需调用模型：

```bash
docker run --rm -p 8787:8787 \
  -e DISTILL_API_KEY="$DISTILL_API_KEY" \
  -e DISTILL_MODEL="$DISTILL_MODEL" \
  -v "$PWD/output:/data/output" \
  distill-project:local
```

### 11.5 商用上线前还需要补齐的外部设施

当前仓库已经具备本地/单机生产原型稳定性；真正商用 SaaS 还需要额外服务化组件：

- 登录、组织、RBAC、资料包 owner 权限
- 加密对象存储与上传断点续传
- 异步队列和 worker 水平扩容
- 数据库持久化 job、claim、source、audit log
- PII 脱敏服务与人工审核流
- 模型调用限流、重试、熔断、成本预算
- 租户隔离、密钥管理、KMS、备份恢复
- 法务协议、删除权、导出权、数据保留周期
- 对外人格运行时强制显示“非本人/非授权代表”

建议生产化顺序：

```text
本地 v2 引擎稳定
→ API 服务化
→ Job 队列化
→ 存储与审计持久化
→ 脱敏/审核/授权工作流
→ 多租户与计费
```
