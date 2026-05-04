# 底层模型选型与配置

> Last verified: 2026-05-04. 模型列表变化很快，生产上线前必须以各厂商 `/models` 或官方控制台返回为准。

本工程当前已支持多协议 provider：

```text
openai-compatible  -> POST {base_url}/chat/completions     # 自定义 ChatGPT 协议
openai-chat        -> POST {base_url}/chat/completions     # OpenAI Chat Completions
openai-responses   -> POST {base_url}/responses            # OpenAI Responses
anthropic          -> POST {base_url}/messages             # Claude Messages API
google-gemini      -> POST {base_url}/models/{model}:generateContent
```

配置入口：

```yaml
ai:
  provider: "auto"              # auto | dry-run | openai-compatible | openai-chat | openai-responses | anthropic | google-gemini
  base_url: ""                  # 留空时按 provider 使用默认官方地址
  model: ""
  max_tokens: 4096
```

---

## 0. 协议支持矩阵

| 协议 / Provider | 当前状态 | 默认 base_url | 典型模型 | 说明 |
|---|---:|---|---|---|
| `openai-compatible` | ✅ | `https://api.openai.com/v1` | 自定义 | 自定义 ChatGPT 协议；也适合 Qwen/DeepSeek/Kimi/本地 vLLM 等兼容服务 |
| `openai-chat` | ✅ | `https://api.openai.com/v1` | `gpt-*` | OpenAI `/v1/chat/completions` |
| `openai-responses` | ✅ | `https://api.openai.com/v1` | `gpt-*` | OpenAI `/v1/responses`，解析 `output_text` 或 `output[].content[].text` |
| `anthropic` | ✅ | `https://api.anthropic.com/v1` | `claude-*` | Claude Messages API，使用 `x-api-key` + `anthropic-version` |
| `google-gemini` | ✅ | `https://generativelanguage.googleapis.com/v1beta` | `gemini-*` | Gemini 原生 `generateContent`，使用 `x-goog-api-key` |
| `dry-run` | ✅ | - | - | 只生成 prompt-pack，不调用模型 |
| `auto` | ✅ | - | - | 有 key 时默认走 `openai-compatible`，否则 dry-run |

---

## 1. 推荐结论

### 生产默认推荐

| 场景 | 推荐模型池 | 原因 |
|---|---|---|
| 中文材料、国内商用、成本敏感 | Qwen / DeepSeek / Kimi | 中文理解、价格、国内访问与结算更友好 |
| 国际化、高质量人格合并 | OpenAI GPT / Gemini / Claude | 复杂推理、长上下文、稳定结构化输出较强 |
| 高隐私材料 | 本地 OpenAI-compatible 模型服务 | 原始材料不出本机/内网，但质量取决于自托管模型 |
| 大批量低成本初提取 | Flash / Mini / Nano / Turbo 类模型 | 适合按 chunk 抽取证据，不适合最终裁定 |
| 最终合并与风险复核 | Pro / Opus / GPT 高阶模型 | 更适合冲突裁定、反面校准、质量报告复核 |

### 推荐流水线

商用稳定版本不要只用一个模型跑到底，建议两段式：

```text
chunk 级维度提取：低成本/快速模型
  -> 维度合并：高质量模型
  -> 风险复核：高质量模型或人工审核
```

当前代码暂时只支持 `DISTILL_MODEL` 一个模型；后续可扩展成：

```yaml
ai:
  extractor_model: "qwen3.6-flash"
  merger_model: "qwen3.6-plus"
  reviewer_model: "deepseek-v4-pro"
```

---

## 2. 直接可用：OpenAI-compatible Chat Completions

### 2.1 OpenAI

> 官方模型页列出了 GPT-5.5、GPT-5.4、GPT-5.4 mini/nano、GPT-5 mini/nano、GPT-4.1 等 API 模型。注意：OpenAI 新模型优先围绕 Responses API 演进；本工程当前走 Chat Completions，生产前需用目标模型做一次 smoke test。

配置：

```bash
export DISTILL_BASE_URL="https://api.openai.com/v1"
export DISTILL_API_KEY="$OPENAI_API_KEY"
export DISTILL_MODEL="gpt-5.4-mini"   # 示例，按账号实际可用模型调整
python3 scripts/distill.py --provider openai-compatible
```

建议：

| 模型族 | 用法建议 |
|---|---|
| `gpt-5.5` / `gpt-5.5-pro` | 最高质量合并、冲突裁定、最终复核；成本较高 |
| `gpt-5.4` / `gpt-5.4-pro` | 高质量生产默认候选 |
| `gpt-5.4-mini` | 大批量维度提取、成本/质量平衡 |
| `gpt-5.4-nano` / `gpt-5-nano` | 超低成本预处理或简单分类，不建议单独做最终人格裁定 |
| `gpt-4.1` | 非推理型稳定文本任务候选；用于兼容旧工作流 |

生产注意：

- 优先使用明确版本或稳定生产模型，避免不可控 alias。
- 如果 Chat Completions 不支持目标模型，需要新增 `responses` provider adapter。

Source: <https://developers.openai.com/api/docs/models/all>

---

### 2.2 Google Gemini

Google Gemini 提供 OpenAI compatibility endpoint，当前工程可直接配置 `base_url` 使用。

配置：

```bash
export DISTILL_BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai"
export DISTILL_API_KEY="$GEMINI_API_KEY"
export DISTILL_MODEL="gemini-2.5-flash"  # 或按官方 models 页面选择
python3 scripts/distill.py --provider openai-compatible
```

候选：

| 模型 | 用法建议 |
|---|---|
| `gemini-2.5-pro` | 复杂材料、长上下文、最终合并 |
| `gemini-2.5-flash` | 低延迟/高吞吐维度提取 |
| `gemini-2.5-flash-lite` | 最低成本批量预处理 |
| `gemini-3-flash-preview` | 官方 OpenAI compatibility 示例模型；preview 模型需谨慎用于生产 |
| Gemini 3.1 Pro / Flash-Lite Preview | 可评估，但生产前确认具体模型 ID、区域、限额和 deprecation |

生产注意：

- Google 官方说明 preview/experimental 模型稳定性和弃用策略不同，生产优先 stable 模型。
- Gemini 3 / 2.5 thinking 参数可通过 OpenAI compatibility 的 reasoning/extra_body 映射；当前工程未暴露 extra_body，默认只走普通 chat completions。

Sources:

- <https://ai.google.dev/gemini-api/docs/models>
- <https://ai.google.dev/gemini-api/docs/openai>

---

### 2.3 阿里云百炼 / Qwen

阿里云百炼提供 OpenAI 兼容接口，只需替换 API Key、BASE_URL 和模型名。

配置：

```bash
export DISTILL_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
export DISTILL_API_KEY="$DASHSCOPE_API_KEY"
export DISTILL_MODEL="qwen3.6-plus"
python3 scripts/distill.py --provider openai-compatible
```

海外/国际站可按官方说明换区域：

```bash
# 弗吉尼亚
export DISTILL_BASE_URL="https://dashscope-us.aliyuncs.com/compatible-mode/v1"

# 新加坡
export DISTILL_BASE_URL="https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
```

候选：

| 模型 | 用法建议 |
|---|---|
| `qwen3.6-plus` | 中文生产默认候选；适合维度提取 + 合并 |
| `qwen3.6-flash` | 批量 chunk 提取、低延迟低成本 |
| `qwen3.5-plus` / `qwen3.5-flash` | 兼容候选，按账号可用性选择 |
| `qwen-plus` / `qwen-plus-latest` | 稳定通用候选；生产更建议 pin 快照版 |
| `qwen-turbo` | 低成本预处理，不建议最终人格裁定 |
| `qwen3-coder-plus` | 代码/工程材料蒸馏可评估，不是通用人格默认首选 |

生产注意：

- 国内商用、中文聊天记录、成本敏感场景优先评估 Qwen。
- 避免长期依赖 `latest`；能 pin 快照就 pin 快照，并把模型名写进 `manifest.json`。

Source: <https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope>

---

### 2.4 DeepSeek

DeepSeek 官方 API 支持 OpenAI-compatible base URL。

配置：

```bash
export DISTILL_BASE_URL="https://api.deepseek.com"
export DISTILL_API_KEY="$DEEPSEEK_API_KEY"
export DISTILL_MODEL="deepseek-v4-flash"
python3 scripts/distill.py --provider openai-compatible
```

候选：

| 模型 | 用法建议 |
|---|---|
| `deepseek-v4-flash` | 高性价比维度提取、中文材料初蒸馏 |
| `deepseek-v4-pro` | 更高质量合并、冲突裁定、最终复核 |
| `deepseek-chat` | 兼容别名，将来弃用；不要作为新生产默认 |
| `deepseek-reasoner` | 兼容别名，将来弃用；不要作为新生产默认 |

生产注意：

- 官方文档显示 `deepseek-chat` / `deepseek-reasoner` 将于 2026-07-24 弃用；新项目使用 `deepseek-v4-*`。
- 适合做中文材料成本优化和二次复核。

Source: <https://api-docs.deepseek.com/>

---

### 2.5 Moonshot / Kimi

Kimi/Moonshot API 提供 `/v1/chat/completions`，可按 OpenAI-compatible 接入。

配置：

```bash
export DISTILL_BASE_URL="https://api.moonshot.ai/v1"
export DISTILL_API_KEY="$MOONSHOT_API_KEY"
export DISTILL_MODEL="kimi-k2.6"
python3 scripts/distill.py --provider openai-compatible
```

候选：

| 模型 | 用法建议 |
|---|---|
| `kimi-k2.6` | 当前优先评估；适合 Agent/code/视觉/通用智能任务，蒸馏合并可用 |
| `kimi-k2.5` | 兼容候选，若账号暂未开 `k2.6` 可评估 |
| `kimi-k2-thinking` / `kimi-k2-thinking-turbo` | 更复杂冲突裁定和推理；成本/延迟需评估 |
| `moonshot-v1-128k` | 传统长上下文文本；适合长材料但能力不等同 K2 新模型 |
| `moonshot-v1-32k` / `moonshot-v1-8k` | 小规模材料或低成本兼容 |

生产注意：

- 官方建议通过 List Models API 获取当前可用模型。
- 旧 `kimi-latest` 已停止维护；不要用于生产配置。

Sources:

- <https://platform.kimi.ai/docs/models.md>
- <https://platform.kimi.ai/docs/api/list-models.md>

---

## 3. 需要 adapter 或网关的模型

### 3.1 Anthropic Claude

Claude 当前已通过 `anthropic` provider 原生接入 Anthropic Messages API。

配置：

```bash
export DISTILL_PROVIDER="anthropic"
export DISTILL_API_KEY="$ANTHROPIC_API_KEY"
export DISTILL_MODEL="claude-sonnet-4-6"
python3 scripts/distill.py --provider anthropic
```

候选：

| 模型 | 用法建议 |
|---|---|
| `claude-opus-4-7` | 复杂推理、最终合并、伦理/风险复核 |
| `claude-sonnet-4-6` | 质量/速度平衡，适合生产默认候选 |
| `claude-haiku-4-5` | 低成本快速提取，不建议单独做最终裁定 |

生产注意：

- 已实现直连 Anthropic Messages API；商用时仍需确认账号区域、速率限制和数据策略。
- Claude 模型也可通过 Amazon Bedrock、Vertex AI、Microsoft Foundry 等平台使用；这些平台需要额外 adapter 或网关。

Source: <https://docs.anthropic.com/en/docs/about-claude/models/overview>

---

### 3.2 本地 / 私有化模型

只要本地服务提供 OpenAI-compatible `/v1/chat/completions`，当前工程就能接：

```bash
# Ollama/LM Studio/vLLM 等，具体 base_url 以你的服务为准
export DISTILL_BASE_URL="http://127.0.0.1:8000/v1"
export DISTILL_API_KEY="local-placeholder"
export DISTILL_MODEL="your-local-model-name"
python3 scripts/distill.py --provider openai-compatible
```

适合：

- 极高隐私材料；
- 内网部署；
- 大批量低成本预处理；
- 对模型效果可接受且有自托管运维能力的团队。

不适合：

- 需要强人格一致性、冲突裁定、伦理复核但本地模型能力不足的场景；
- 没有 GPU/推理服务稳定性保障的商用 SaaS。

---

## 4. 商用模型路由建议

### 4.1 单模型简化配置

适合 MVP：

```bash
export DISTILL_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
export DISTILL_API_KEY="$DASHSCOPE_API_KEY"
export DISTILL_MODEL="qwen3.6-plus"
python3 scripts/distill.py --provider openai-compatible
```

### 4.2 双模型生产配置（建议后续实现）

```yaml
ai:
  provider: "openai-compatible"
  extractor:
    base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model: "qwen3.6-flash"
  merger:
    base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model: "qwen3.6-plus"
  reviewer:
    base_url: "https://api.deepseek.com"
    model: "deepseek-v4-pro"
```

### 4.3 三段式高稳配置

```text
1. extractor：便宜快模型，按 source chunk 提取候选 claim
2. merger：高质量模型，去重、保留冲突、生成维度文件
3. reviewer：不同厂商模型交叉复核，标出低证据/隐私/冒充风险
```

---

## 5. 模型选择原则

1. **生产不要盲用 preview / latest / deprecated**：preview 变动大，latest 会热切换，deprecated 会下线。
2. **优先长上下文**：蒸馏材料通常很长，至少选择 128k 级别更稳；超长材料依然应 chunk。
3. **中文材料优先中文强模型**：Qwen、DeepSeek、Kimi 通常更适合中文口语、聊天记录、国内业务语境。
4. **最终合并用更强模型**：人格一致性和反面校准比简单摘要更难，最终合并不要只用最低价模型。
5. **记录模型版本**：每次输出都应把 provider/base_url/model 写入 `manifest.json`，方便回溯。
6. **做固定评测集**：至少准备 10 份真实脱敏材料，比较：证据命中率、幻觉率、反面校准质量、成本、延迟。

---

## 6. 当前工程适配优先级

| 优先级 | 要做什么 | 说明 |
|---:|---|---|
| P0 | 保持多协议 provider 稳定 | 已支持 OpenAI Chat/Responses、自定义 ChatGPT-compatible、Claude、Gemini 原生 |
| P1 | 增加多模型路由 | extractor/merger/reviewer 分离，提升成本与质量稳定性 |
| P1 | 增加 JSON schema / structured output | 降低维度文件格式漂移 |
| P1 | 增加 provider smoke test | 启动前验证 base_url/model/key 是否可用 |
| P2 | 增加厂商特有参数 | OpenAI reasoning、Gemini thinking、Claude extended thinking 等 extra_body |
| P3 | 增加本地模型 profile | Ollama/vLLM/LM Studio 配置样例与质量警戒线 |
