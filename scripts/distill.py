#!/usr/bin/env python3
"""
数字永生 / 人格蒸馏 v2 引擎

目标：从聊天记录、文档、公开材料中生成可加载的 Agent Skill 包。
默认不依赖外部服务：没有 API Key 时生成可审阅的 prompt-pack；有 OpenAI-compatible
Chat Completions 服务时可自动完成维度提取、证据统计与封包。

常用：
  python3 scripts/distill.py --dry-run
  python3 scripts/distill.py --text "聊天记录..." --mode hybrid --output-base /tmp/distill-output
  DISTILL_API_KEY=... DISTILL_MODEL=... python3 scripts/distill.py --provider openai-compatible
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import yaml

SCHEMA_VERSION = "distill-project/2.0"
SUPPORTED_ROLES = {"self", "colleague", "mentor", "family", "partner", "friend", "public-figure"}
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SUPPORTED_EXTENSIONS = {".txt", ".md", ".json", ".csv", ".log", ".html"}
DEFAULT_EXCLUDE_PATTERNS = {
    "README.md",
    "LICENSE*",
    "*.tmp",
    "*.bak",
    "*.DS_Store",
}

FOUR_DIMENSIONS = ["procedure", "interaction", "memory", "personality"]
SEVEN_DIMENSIONS = [
    "speech_style",
    "personality_anchors",
    "negative_calibration",
    "key_memories",
    "stances",
    "emotion_patterns",
    "working_style",
    "contradictions",
]
HYBRID_DIMENSIONS = [
    "negative_calibration",
    "speech_style",
    "personality_anchors",
    "procedure",
    "interaction",
    "key_memories",
    "memory",
    "stances",
    "emotion_patterns",
    "working_style",
    "personality",
    "contradictions",
]

ROLE_DIMENSION_HINTS = {
    "self": HYBRID_DIMENSIONS,
    "colleague": [
        "negative_calibration",
        "speech_style",
        "personality_anchors",
        "procedure",
        "interaction",
        "working_style",
        "stances",
        "personality",
        "contradictions",
    ],
    "mentor": HYBRID_DIMENSIONS,
    "family": [
        "negative_calibration",
        "speech_style",
        "personality_anchors",
        "key_memories",
        "memory",
        "emotion_patterns",
        "personality",
        "contradictions",
    ],
    "partner": [
        "negative_calibration",
        "speech_style",
        "personality_anchors",
        "key_memories",
        "memory",
        "stances",
        "emotion_patterns",
        "personality",
        "contradictions",
    ],
    "friend": [
        "negative_calibration",
        "speech_style",
        "personality_anchors",
        "key_memories",
        "memory",
        "emotion_patterns",
        "personality",
        "contradictions",
    ],
    "public-figure": [
        "negative_calibration",
        "speech_style",
        "personality_anchors",
        "procedure",
        "working_style",
        "stances",
        "interaction",
        "personality",
        "contradictions",
    ],
}


@dataclass(frozen=True)
class DimensionDef:
    key: str
    filename: str
    title: str
    description: str
    sections: tuple[str, ...]
    prompt_focus: str


DIMENSION_DEFS: dict[str, DimensionDef] = {
    "procedure": DimensionDef(
        key="procedure",
        filename="procedure.md",
        title="程序性知识",
        description="TA 做事情的方式、流程、工具链、验收标准、决策依据与边界。",
        sections=("工具与环境", "任务推进习惯", "验收与交付标准", "决策依据", "边界与 Escalation", "Gotchas"),
        prompt_focus="提取可观察的工作方法、流程、工具偏好、质量标准和明确反对的做法；不要把行业通用实践当作个人特色。",
    ),
    "interaction": DimensionDef(
        key="interaction",
        filename="interaction.md",
        title="互动风格",
        description="TA 如何沟通、提问、推回、表达情绪、处理关系与冲突。",
        sections=("默认沟通方式", "提问与推回", "质疑偏好", "情感表达", "冲突场景", "排斥场景"),
        prompt_focus="关注语言风格、互动节奏、称呼方式、语气、推回方式、跨场景差异和不确定边界。",
    ),
    "memory": DimensionDef(
        key="memory",
        filename="memory.md",
        title="记忆经历",
        description="TA 反复讲述的故事、人生节点、共同回忆、重要人物与事件。",
        sections=("重要经历", "反复讲述的故事", "人生节点", "共同回忆", "材料不足"),
        prompt_focus="只写材料中出现过的事件、故事和人物；标注时间线、频率和来源，禁止补写人生经历。",
    ),
    "personality": DimensionDef(
        key="personality",
        filename="personality.md",
        title="性格与价值观",
        description="TA 的人格特质、价值排序、优先级、抗压方式和在乎的东西。",
        sections=("性格特质", "核心价值观", "在乎的事物", "抗压方式", "材料不足"),
        prompt_focus="把性格结论锚定到具体行为或文本证据；区分自述、他人评价和分析推断。",
    ),
    "speech_style": DimensionDef(
        key="speech_style",
        filename="speech_style.md",
        title="说话方式",
        description="句式、口头禅、高频词、标点、称呼、表达节奏和语言边界。",
        sections=("句式结构", "口头禅与高频词", "标点与排版", "称呼方式", "典型句式", "不要模仿的部分"),
        prompt_focus="提取能让 AI 稳定复现语感的语言特征；每条尽量附短原文证据，不要长篇复制原文。",
    ),
    "personality_anchors": DimensionDef(
        key="personality_anchors",
        filename="personality_anchors.md",
        title="性格锚点",
        description="用「遇到 X 会 Y」格式描述稳定行为模式。",
        sections=("行为锚点", "触发条件", "反应模式", "证据不足"),
        prompt_focus="至少寻找 5 个「遇到 X → 会 Y」行为锚点；证据不足则少写并说明不足，不得硬凑。",
    ),
    "negative_calibration": DimensionDef(
        key="negative_calibration",
        filename="negative_calibration.md",
        title="反面校准",
        description="TA 绝不会说/做的事，用于防止 AI 跑偏、冒充、越界或客服腔。",
        sections=("绝不会说的话", "绝不会做的事", "高风险跑偏模式", "安全边界"),
        prompt_focus="提取反面边界：哪些话术、动作、承诺、身份姿态与 TA 明显不一致；这是最高优先级运行约束。",
    ),
    "key_memories": DimensionDef(
        key="key_memories",
        filename="key_memories.md",
        title="关键记忆",
        description="反复提及的经历、故事、人物与场景，并标注频率。",
        sections=("高频记忆", "中频记忆", "低频记忆", "人物与关系", "时间线"),
        prompt_focus="记录材料中反复出现的故事和经历，标注高/中/低频；不要编造未出现的细节。",
    ),
    "stances": DimensionDef(
        key="stances",
        filename="stances.md",
        title="立场观点",
        description="TA 对具体话题、产品、技术、生活选择、社会议题的态度和倾向。",
        sections=("明确立场", "条件性立场", "变化过的观点", "未知领域"),
        prompt_focus="只抽取具体话题上的观点；区分明确原话、文档观点、推断倾向和未知领域。",
    ),
    "emotion_patterns": DimensionDef(
        key="emotion_patterns",
        filename="emotion_patterns.md",
        title="情感模式",
        description="开心、生气、关心、安慰、焦虑、失望时的表达方式。",
        sections=("开心时", "生气/不满时", "关心/安慰时", "焦虑/压力下", "情绪边界"),
        prompt_focus="提取不同情绪状态下的表达和行为模式；避免把单次情绪扩大成稳定人格。",
    ),
    "working_style": DimensionDef(
        key="working_style",
        filename="working_style.md",
        title="做事方式",
        description="日常决策风格、工作习惯、时间偏好、执行方式和反馈循环。",
        sections=("决策风格", "时间偏好", "执行习惯", "反馈循环", "协作偏好"),
        prompt_focus="适合非职场和职场共同使用；聚焦日常怎么做事、怎么选择、怎么推进和怎么复盘。",
    ),
    "contradictions": DimensionDef(
        key="contradictions",
        filename="contradictions.md",
        title="矛盾面",
        description="同一主题上前后不一致、场景依赖或证据冲突的部分。",
        sections=("待决冲突", "场景差异", "观点变化", "临时裁定"),
        prompt_focus="不要强行统一矛盾；把冲突说法、来源、时间、适用场景和临时裁定写清楚。",
    ),
}


SUPPORTED_PROVIDERS = {
    "auto",
    "dry-run",
    "openai-compatible",
    "openai-chat",
    "openai-responses",
    "anthropic",
    "google-gemini",
}

PROVIDER_DEFAULT_BASE_URLS = {
    "openai-compatible": "https://api.openai.com/v1",
    "openai-chat": "https://api.openai.com/v1",
    "openai-responses": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "google-gemini": "https://generativelanguage.googleapis.com/v1beta",
}


@dataclass
class ProviderSettings:
    provider: str = "auto"  # auto | dry-run | openai-compatible | openai-chat | openai-responses | anthropic | google-gemini
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = ""
    temperature: float = 0.2
    timeout: int = 120
    max_tokens: int = 4096
    max_chars_per_chunk: int = 12000
    max_output_chars: int = 6000


@dataclass
class DistillationConfig:
    name: str
    slug: str
    role: str
    sources: list[str]
    dimensions: list[str]
    output_base: str
    mode: str = "hybrid"  # four_dim | seven_dim | hybrid
    language: str = "zh"
    timezone: str = "Asia/Shanghai"
    provider: ProviderSettings = field(default_factory=ProviderSettings)
    exclude_patterns: list[str] = field(default_factory=lambda: sorted(DEFAULT_EXCLUDE_PATTERNS))
    require_consent: bool = True
    scan_sensitive: bool = True


@dataclass
class CorpusDocument:
    source_id: str
    path: str
    title: str
    text: str
    kind: str = "artifact"
    sha256: str = ""

    @property
    def chars(self) -> int:
        return len(self.text)


@dataclass
class DistillationResult:
    output_dir: Path
    manifest: dict[str, Any]
    quality: dict[str, Any]
    provider_used: str
    dry_run: bool


class DistillError(RuntimeError):
    pass


class BaseLLMClient:
    """Small stdlib-only text-generation client interface."""

    provider_name = "base"

    def __init__(self, settings: ProviderSettings):
        if not settings.api_key:
            raise DistillError(f"{self.provider_name} provider requires an API key")
        if not settings.model:
            raise DistillError(f"{self.provider_name} provider requires a model")
        self.settings = settings

    def complete(self, system: str, user: str) -> str:
        payload = self.build_payload(system, user)
        data = self.post_json(self.endpoint(), payload, self.headers())
        return self.parse_response(data)

    def endpoint(self) -> str:
        raise NotImplementedError

    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }

    def build_payload(self, system: str, user: str) -> dict[str, Any]:
        raise NotImplementedError

    def parse_response(self, data: dict[str, Any]) -> str:
        raise NotImplementedError

    def post_json(self, endpoint: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.settings.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1200]
            detail = redact_secrets(detail, [self.settings.api_key])
            raise DistillError(f"{self.provider_name} provider HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            detail = redact_secrets(str(exc), [self.settings.api_key])
            raise DistillError(f"{self.provider_name} provider request failed: {detail}") from exc


class OpenAIChatClient(BaseLLMClient):
    """OpenAI or OpenAI-compatible Chat Completions client."""

    provider_name = "openai-chat"

    def __init__(self, settings: ProviderSettings, provider_name: str = "openai-chat"):
        self.provider_name = provider_name
        super().__init__(settings)

    def endpoint(self) -> str:
        base = self.settings.base_url.rstrip("/")
        return base if base.endswith("/chat/completions") else base + "/chat/completions"

    def build_payload(self, system: str, user: str) -> dict[str, Any]:
        return {
            "model": self.settings.model,
            "temperature": self.settings.temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }

    def parse_response(self, data: dict[str, Any]) -> str:
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise DistillError(f"{self.provider_name} provider returned an unsupported payload: {data!r}") from exc
        return str(content).strip()


class OpenAIResponsesClient(BaseLLMClient):
    """OpenAI Responses API client."""

    provider_name = "openai-responses"

    def endpoint(self) -> str:
        base = self.settings.base_url.rstrip("/")
        return base if base.endswith("/responses") else base + "/responses"

    def build_payload(self, system: str, user: str) -> dict[str, Any]:
        return {
            "model": self.settings.model,
            "instructions": system,
            "input": user,
            "temperature": self.settings.temperature,
            "max_output_tokens": self.settings.max_tokens,
        }

    def parse_response(self, data: dict[str, Any]) -> str:
        direct = data.get("output_text")
        if isinstance(direct, str) and direct.strip():
            return direct.strip()
        texts: list[str] = []
        for item in data.get("output", []) or []:
            if isinstance(item, dict):
                for content in item.get("content", []) or []:
                    if not isinstance(content, dict):
                        continue
                    text = content.get("text")
                    if isinstance(text, str) and text.strip():
                        texts.append(text.strip())
        if texts:
            return "\n".join(texts).strip()
        raise DistillError(f"openai-responses provider returned an unsupported payload: {data!r}")


class AnthropicMessagesClient(BaseLLMClient):
    """Anthropic Claude Messages API client."""

    provider_name = "anthropic"

    def endpoint(self) -> str:
        base = self.settings.base_url.rstrip("/")
        return base if base.endswith("/messages") else base + "/messages"

    def headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.settings.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

    def build_payload(self, system: str, user: str) -> dict[str, Any]:
        return {
            "model": self.settings.model,
            "max_tokens": self.settings.max_tokens,
            "temperature": self.settings.temperature,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }

    def parse_response(self, data: dict[str, Any]) -> str:
        texts: list[str] = []
        for part in data.get("content", []) or []:
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                texts.append(part["text"].strip())
        if texts:
            return "\n".join(t for t in texts if t).strip()
        raise DistillError(f"anthropic provider returned an unsupported payload: {data!r}")


class GoogleGeminiClient(BaseLLMClient):
    """Google Gemini native generateContent API client."""

    provider_name = "google-gemini"

    def endpoint(self) -> str:
        base = self.settings.base_url.rstrip("/")
        if ":generateContent" in base:
            return base
        model = self.settings.model
        if model.startswith("models/"):
            model_path = "/".join(urllib.parse.quote(part, safe="") for part in model.split("/"))
        else:
            model_path = "models/" + urllib.parse.quote(model, safe="")
        return f"{base}/{model_path}:generateContent"

    def headers(self) -> dict[str, str]:
        return {
            "x-goog-api-key": self.settings.api_key,
            "Content-Type": "application/json",
        }

    def build_payload(self, system: str, user: str) -> dict[str, Any]:
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": self.settings.temperature,
                "maxOutputTokens": self.settings.max_tokens,
            },
        }

    def parse_response(self, data: dict[str, Any]) -> str:
        texts: list[str] = []
        for cand in data.get("candidates", []) or []:
            content = cand.get("content", {}) if isinstance(cand, dict) else {}
            for part in content.get("parts", []) or []:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    texts.append(part["text"].strip())
        if texts:
            return "\n".join(t for t in texts if t).strip()
        raise DistillError(f"google-gemini provider returned an unsupported payload: {data!r}")


# ---------------------------------------------------------------------------
# Config and input loading
# ---------------------------------------------------------------------------


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def redact_secrets(text: str, secrets: list[str] | tuple[str, ...] = ()) -> str:
    redacted = text
    for secret in secrets:
        if secret and len(secret) >= 6:
            redacted = redacted.replace(secret, "[REDACTED]")
    # Conservative fallback for common key-bearing error payloads.
    redacted = re.sub(
        r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\",}]+",
        r"\1[REDACTED]",
        redacted,
    )
    redacted = re.sub(
        r"(?i)((?:api[_-]?key|secret|token|password)\s*[:=]\s*[\'\"]?)[^\s\'\",}]+",
        r"\1[REDACTED]",
        redacted,
    )
    return redacted


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def coerce_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        parts: list[str] = []
        for line in value.replace(",", "\n").splitlines():
            item = line.strip()
            if item:
                parts.append(item)
        return parts
    return [str(value).strip()]


def validate_slug(slug: str) -> None:
    if not SLUG_PATTERN.fullmatch(slug):
        raise DistillError("slug 必须是小写字母、数字和连字符，且不能以连字符开头或结尾")


def resolve_dimensions(mode: str, role: str, dimensions: Optional[list[str]] = None) -> list[str]:
    if dimensions:
        resolved = dimensions
    elif mode == "four_dim":
        resolved = FOUR_DIMENSIONS
    elif mode == "seven_dim":
        resolved = SEVEN_DIMENSIONS
    elif mode == "hybrid":
        resolved = ROLE_DIMENSION_HINTS.get(role, HYBRID_DIMENSIONS)
    else:
        raise DistillError(f"未知 mode: {mode}")

    unknown = [d for d in resolved if d not in DIMENSION_DEFS]
    if unknown:
        raise DistillError(f"未知维度: {', '.join(unknown)}")
    # Preserve order while de-duplicating.
    seen: set[str] = set()
    return [d for d in resolved if not (d in seen or seen.add(d))]


def load_config(config_path: str, overrides: Optional[argparse.Namespace] = None) -> DistillationConfig:
    cfg_path = Path(config_path)
    with cfg_path.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    target = cfg.get("target", {})
    sources_cfg = cfg.get("sources", {})
    output_cfg = cfg.get("output", {})
    engine_cfg = cfg.get("engine", {})
    ai_cfg = cfg.get("ai", {})
    privacy_cfg = cfg.get("privacy", {})

    mode = str(engine_cfg.get("mode") or cfg.get("mode") or "hybrid")
    role = str(target.get("role", "self"))
    if role not in SUPPORTED_ROLES:
        raise DistillError(f"未知角色: {role}; 可选: {', '.join(sorted(SUPPORTED_ROLES))}")

    dimensions_cfg = cfg.get("dimensions")
    dimensions = resolve_dimensions(mode, role, coerce_list(dimensions_cfg) if dimensions_cfg else None)

    provider = ProviderSettings(
        provider=str(ai_cfg.get("provider", os.getenv("DISTILL_PROVIDER", "auto"))),
        base_url=str(ai_cfg.get("base_url", os.getenv("DISTILL_BASE_URL", "https://api.openai.com/v1"))),
        api_key=str(ai_cfg.get("api_key", os.getenv("DISTILL_API_KEY", os.getenv("OPENAI_API_KEY", "")))),
        model=str(ai_cfg.get("model", os.getenv("DISTILL_MODEL", ""))),
        temperature=float(ai_cfg.get("temperature", 0.2)),
        timeout=int(ai_cfg.get("timeout", 120)),
        max_tokens=int(ai_cfg.get("max_tokens", 4096)),
        max_chars_per_chunk=int(engine_cfg.get("max_chars_per_chunk", 12000)),
        max_output_chars=int(engine_cfg.get("max_output_chars", 6000)),
    )

    config = DistillationConfig(
        name=str(target.get("name", "待定义")),
        slug=str(target.get("slug", "unnamed")),
        role=role,
        sources=coerce_list(sources_cfg.get("corpus", "./corpus")),
        dimensions=dimensions,
        output_base=str(output_cfg.get("base", "./output")),
        mode=mode,
        language=str(sources_cfg.get("metadata", {}).get("language", "zh")),
        timezone=str(sources_cfg.get("metadata", {}).get("timezone", "Asia/Shanghai")),
        provider=provider,
        exclude_patterns=sorted(set(DEFAULT_EXCLUDE_PATTERNS) | set(coerce_list(sources_cfg.get("exclude")))),
        require_consent=bool(privacy_cfg.get("require_consent", True)),
        scan_sensitive=bool(privacy_cfg.get("scan_sensitive", True)),
    )

    if overrides:
        target_changed = False
        if getattr(overrides, "name", None):
            config.name = overrides.name
        if getattr(overrides, "slug", None):
            config.slug = overrides.slug
        if getattr(overrides, "role", None):
            config.role = overrides.role
            target_changed = True
        if getattr(overrides, "mode", None):
            config.mode = overrides.mode
            target_changed = True
        if target_changed and not getattr(overrides, "dimensions", None):
            config.dimensions = resolve_dimensions(config.mode, config.role, None)
        if getattr(overrides, "dimensions", None):
            config.dimensions = resolve_dimensions(config.mode, config.role, coerce_list(overrides.dimensions))
        if getattr(overrides, "output_base", None):
            config.output_base = overrides.output_base
        if getattr(overrides, "provider", None):
            config.provider.provider = overrides.provider
        if getattr(overrides, "api_key", None):
            config.provider.api_key = overrides.api_key
        if getattr(overrides, "model", None):
            config.provider.model = overrides.model
        if getattr(overrides, "base_url", None):
            config.provider.base_url = overrides.base_url
        if getattr(overrides, "max_chars_per_chunk", None):
            config.provider.max_chars_per_chunk = overrides.max_chars_per_chunk
        if getattr(overrides, "max_tokens", None):
            config.provider.max_tokens = overrides.max_tokens

    validate_slug(config.slug)
    return config


def should_exclude(path: Path, patterns: list[str]) -> bool:
    rel = path.as_posix()
    for pattern in patterns:
        if fnmatch.fnmatch(path.name, pattern) or fnmatch.fnmatch(rel, pattern):
            return True
    return False


def document_from_text(text: str, title: str = "inline-text", kind: str = "verbatim", source_id: str = "S001") -> CorpusDocument:
    clean = text.strip()
    return CorpusDocument(
        source_id=source_id,
        path=title,
        title=title,
        text=clean,
        kind=kind,
        sha256=sha256_text(clean),
    )


def load_corpus(paths: list[str], exclude_patterns: list[str]) -> tuple[list[CorpusDocument], list[str]]:
    docs: list[CorpusDocument] = []
    warnings: list[str] = []
    counter = 1

    for raw in paths or ["./corpus"]:
        corpus_path = Path(raw).expanduser()
        if not corpus_path.exists():
            warnings.append(f"材料路径不存在: {raw}")
            continue

        files = [corpus_path] if corpus_path.is_file() else sorted(p for p in corpus_path.rglob("*") if p.is_file())
        for file_path in files:
            if file_path.name.startswith(".") or should_exclude(file_path, exclude_patterns):
                continue
            if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            try:
                text = file_path.read_text(encoding="utf-8").strip()
            except UnicodeDecodeError:
                try:
                    text = file_path.read_text(encoding="utf-8-sig").strip()
                except Exception as exc:  # pragma: no cover - defensive
                    warnings.append(f"读取失败 {file_path}: {exc}")
                    continue
            except Exception as exc:
                warnings.append(f"读取失败 {file_path}: {exc}")
                continue
            if not text:
                continue
            source_id = f"S{counter:03d}"
            counter += 1
            docs.append(
                CorpusDocument(
                    source_id=source_id,
                    path=str(file_path),
                    title=file_path.name,
                    text=text,
                    kind="artifact",
                    sha256=file_sha256(file_path),
                )
            )
    return docs, warnings


# ---------------------------------------------------------------------------
# Prompting and extraction
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = """你是一个证据优先的人格蒸馏分析器。
你的任务不是美化人设，也不是冒充真人，而是把材料中可观察的表达、行为、记忆、价值观和边界结构化成可追溯的 Skill 文件。
硬性规则：
1. 每条实质结论必须标注证据等级：`verbatim` / `artifact` / `impression` / `inferred`。
2. 每条实质结论必须写 source，例如 `source: S001`；没有来源就写“材料不足”，不要编造。
3. 原话证据只给短摘录，避免大段复制。
4. 不把行业常识、公众刻板印象、数据提供者愿望当作被蒸馏者个人特色。
5. 发现矛盾时保留矛盾，不强行统一。
6. 输出 Markdown；不要输出 JSON，除非用户明确要求。
"""


def build_source_catalog(docs: list[CorpusDocument]) -> str:
    rows = ["| source_id | title | kind | chars | sha256_prefix |", "|---|---|---:|---:|---|"]
    for doc in docs:
        rows.append(f"| {doc.source_id} | {doc.title} | {doc.kind} | {doc.chars} | {doc.sha256[:12]} |")
    return "\n".join(rows)


def build_corpus_text(docs: list[CorpusDocument]) -> str:
    parts: list[str] = []
    for doc in docs:
        parts.append(
            f"<!-- source_id: {doc.source_id} | path: {doc.path} | kind: {doc.kind} | sha256: {doc.sha256} -->\n"
            f"=== {doc.source_id} :: {doc.title} ===\n{doc.text}"
        )
    return "\n\n".join(parts)


def chunk_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    paragraphs = re.split(r"\n{2,}", text)
    current = ""
    for para in paragraphs:
        if len(para) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            for i in range(0, len(para), max_chars):
                chunks.append(para[i : i + max_chars].strip())
            continue
        if len(current) + len(para) + 2 > max_chars:
            chunks.append(current.strip())
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current.strip():
        chunks.append(current.strip())
    return chunks


def build_dimension_prompt(config: DistillationConfig, dim: DimensionDef, source_catalog: str, chunk: str, chunk_no: int, chunk_total: int) -> str:
    sections = "\n".join(f"- {s}" for s in dim.sections)
    role_note = role_ethics_note(config.role)
    return f"""# 维度提取任务：{dim.title}

## 目标人物
- 代号/姓名：{config.name}
- slug：{config.slug}
- 角色：{config.role}
- 蒸馏模式：{config.mode}
- 当前分块：{chunk_no}/{chunk_total}

## 伦理与使用边界
{role_note}

## 维度定义
{dim.description}

## 本维度重点
{dim.prompt_focus}

## 来源目录
{source_catalog}

## 输出结构
请输出 Markdown，严格包含以下结构：

```markdown
# {dim.title}：{config.name}

## 结论摘要
- [证据等级] 结论。source: Sxxx

## 结构化提取
{sections}

## 证据表
| claim_id | evidence | source | short_quote_or_basis | confidence |
|---|---|---|---|---|
| C1 | verbatim/artifact/impression/inferred | Sxxx | 短摘录或依据 | high/medium/low |

## 材料不足
- 缺什么材料会影响本维度准确性。
```

要求：
- 只基于下面材料；证据不足写“材料不足”。
- 结论不要超过材料证据能支持的范围。
- 如有隐私、冒充、授权风险，在对应条目中标注风险。

## 材料
---
{chunk}
---
"""


def build_merge_prompt(config: DistillationConfig, dim: DimensionDef, partials: list[str]) -> str:
    joined = "\n\n--- PARTIAL ---\n\n".join(partials)
    return f"""# 合并任务：{dim.title}

目标人物：{config.name} / {config.role}

下面是同一维度从多个材料分块提取出的结果。请合并为最终 `{dim.filename}`：
- 去重但不要丢证据。
- 同级矛盾按时间/场景并列或进入冲突说明。
- 保留 source_id 和 evidence 等级。
- 输出 Markdown，结构与原维度一致。

---
{joined}
---
"""


def prompt_pack(dim: DimensionDef, prompts: list[str]) -> str:
    body = [
        f"# {dim.title}",
        "",
        "> status: needs_ai",
        "> 当前为 dry-run / prompt-pack 模式：尚未调用模型。请将下面提示词交给 AI，或配置 `DISTILL_API_KEY` + `DISTILL_MODEL` 后重新运行。",
        "",
    ]
    for idx, prompt in enumerate(prompts, 1):
        body.extend([f"## Prompt {idx}", "", "```text", prompt, "```", ""])
    return "\n".join(body).strip() + "\n"


def provider_default_base_url(provider: str) -> str:
    return PROVIDER_DEFAULT_BASE_URLS.get(provider, "https://api.openai.com/v1")


def normalize_provider_settings(settings: ProviderSettings, provider: str) -> ProviderSettings:
    default_openai = PROVIDER_DEFAULT_BASE_URLS["openai-compatible"]
    if not settings.base_url or (settings.base_url == default_openai and provider in PROVIDER_DEFAULT_BASE_URLS):
        settings.base_url = provider_default_base_url(provider)
    return settings


def choose_provider(settings: ProviderSettings, force_dry_run: bool = False) -> tuple[Optional[BaseLLMClient], str, bool]:
    if force_dry_run or settings.provider == "dry-run":
        return None, "dry-run", True

    provider = settings.provider
    if provider == "auto":
        provider = "openai-compatible" if settings.api_key else "dry-run"

    if provider == "dry-run":
        return None, "dry-run", True
    if provider not in SUPPORTED_PROVIDERS:
        raise DistillError(f"未知 provider: {settings.provider}")
    if not settings.api_key:
        return None, "dry-run", True
    if not settings.model:
        return None, "dry-run", True

    settings = normalize_provider_settings(settings, provider)
    if provider == "openai-compatible":
        return OpenAIChatClient(settings, provider_name="openai-compatible"), provider, False
    if provider == "openai-chat":
        return OpenAIChatClient(settings, provider_name="openai-chat"), provider, False
    if provider == "openai-responses":
        return OpenAIResponsesClient(settings), provider, False
    if provider == "anthropic":
        return AnthropicMessagesClient(settings), provider, False
    if provider == "google-gemini":
        return GoogleGeminiClient(settings), provider, False

    raise DistillError(f"未知 provider: {settings.provider}")


def extract_dimension(
    config: DistillationConfig,
    dim_key: str,
    docs: list[CorpusDocument],
    client: Optional[OpenAICompatibleClient],
    dry_run: bool,
) -> str:
    dim = DIMENSION_DEFS[dim_key]
    source_catalog = build_source_catalog(docs)
    corpus_text = build_corpus_text(docs)
    chunks = chunk_text(corpus_text, config.provider.max_chars_per_chunk)
    prompts = [build_dimension_prompt(config, dim, source_catalog, chunk, i + 1, len(chunks)) for i, chunk in enumerate(chunks)]

    if dry_run or client is None:
        return prompt_pack(dim, prompts)

    partials: list[str] = []
    for prompt in prompts:
        partials.append(client.complete(SYSTEM_PROMPT, prompt))

    if len(partials) == 1:
        return partials[0].strip() + "\n"

    merged = client.complete(SYSTEM_PROMPT, build_merge_prompt(config, dim, partials))
    return merged.strip() + "\n"


# ---------------------------------------------------------------------------
# Output generation and quality checks
# ---------------------------------------------------------------------------


def role_ethics_note(role: str) -> str:
    notes = {
        "self": "自我备份用途；注意聊天中第三方发言脱敏，不把他人的隐私并入人格。",
        "colleague": "仅限团队内部对齐、交接和培训；不得冒充真人，不得伪造其承诺或审批。",
        "mentor": "仅限学习回顾和指导风格参考；不得伪造学术观点、署名或授权。",
        "family": "偏纪念和家庭回忆；建议家人知情同意，避免公开传播隐私材料。",
        "partner": "高敏关系材料；必须脱敏且只保留正当、非骚扰、非操控用途。",
        "friend": "友谊回忆和互动参考；须保护第三方隐私，不用于跟踪、骚扰或欺骗。",
        "public-figure": "仅限公开资料和方法论演练；不模拟私人对话，不代表本人立场或授权。",
    }
    return notes.get(role, "不得冒充真人；缺材料时说明不确定。")


def read_order(dimensions: list[str]) -> list[str]:
    priority = [
        "negative_calibration",
        "speech_style",
        "interaction",
        "personality_anchors",
        "personality",
        "procedure",
        "working_style",
        "key_memories",
        "memory",
        "stances",
        "emotion_patterns",
        "contradictions",
    ]
    return [d for d in priority if d in dimensions] + [d for d in dimensions if d not in priority]


def evidence_counts(markdown_by_dim: dict[str, str]) -> dict[str, int]:
    counts = {"verbatim": 0, "artifact": 0, "impression": 0, "inferred": 0}
    for content in markdown_by_dim.values():
        for key in counts:
            counts[key] += len(re.findall(rf"(?i)\b{re.escape(key)}\b", content))
        # Chinese prompt compatibility.
        counts["verbatim"] += content.count("[原文]")
        counts["inferred"] += content.count("[推断]")
    return counts


def scan_sensitive_documents(docs: list[CorpusDocument]) -> dict[str, Any]:
    patterns = {
        "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        "phone_cn": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
        "api_key_like": re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[^\s'\"]{8,}"),
        "id_card_cn_like": re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)"),
    }
    findings: dict[str, int] = {k: 0 for k in patterns}
    touched_sources: set[str] = set()
    for doc in docs:
        for name, pattern in patterns.items():
            matches = pattern.findall(doc.text)
            count = len(matches)
            if count:
                findings[name] += count
                touched_sources.add(doc.source_id)
    return {
        "counts": findings,
        "sources_with_sensitive_hits": sorted(touched_sources),
        "has_sensitive_hits": any(findings.values()),
    }


def quality_report(
    config: DistillationConfig,
    docs: list[CorpusDocument],
    markdown_by_dim: dict[str, str],
    provider_used: str,
    dry_run: bool,
    load_warnings: list[str],
) -> dict[str, Any]:
    counts = {"verbatim": 0, "artifact": 0, "impression": 0, "inferred": 0} if dry_run else evidence_counts(markdown_by_dim)
    high_conf = counts["verbatim"] + counts["artifact"]
    total_chars = sum(doc.chars for doc in docs)
    warnings = list(load_warnings)
    if dry_run:
        warnings.append("dry-run 模式仅生成 prompt-pack，尚未形成真实蒸馏结论。")
    if total_chars < 1000:
        warnings.append("材料少于 1000 字，蒸馏结果会非常不稳定。")
    if high_conf < 5 and not dry_run:
        warnings.append("高证据条目少于 5 条，建议补充原话/文档材料。")
    if "negative_calibration" not in config.dimensions:
        warnings.append("未启用 negative_calibration，运行时更容易出现跑偏或冒充风险。")

    sensitive = scan_sensitive_documents(docs) if config.scan_sensitive else {"skipped": True}
    if sensitive.get("has_sensitive_hits"):
        warnings.append("检测到疑似隐私/密钥/身份信息，请先脱敏再对外分享输出。")

    source_summaries = [
        {
            "source_id": doc.source_id,
            "path": doc.path,
            "title": doc.title,
            "kind": doc.kind,
            "chars": doc.chars,
            "sha256": doc.sha256,
        }
        for doc in docs
    ]

    denominator = max(1, len(config.dimensions) * 5)
    coverage_score = 0.0 if dry_run else min(1.0, high_conf / denominator)
    return {
        "schema": SCHEMA_VERSION,
        "target": {"name": config.name, "slug": config.slug, "role": config.role},
        "provider_used": provider_used,
        "dry_run": dry_run,
        "generated_at_utc": utc_now_iso(),
        "source_count": len(docs),
        "total_source_chars": total_chars,
        "dimensions": config.dimensions,
        "evidence_counts": counts,
        "coverage_score": round(coverage_score, 3),
        "sensitive_scan": sensitive,
        "warnings": warnings,
        "sources": source_summaries,
    }


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text on POSIX filesystems used by Linux/macOS."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}-{time.time_ns()}")
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def write_json(path: Path, data: dict[str, Any]) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def create_staging_dir(output_base: str, slug: str) -> tuple[Path, Path]:
    base = Path(output_base).expanduser().resolve()
    base.mkdir(parents=True, exist_ok=True)
    final_dir = base / slug
    staging_dir = base / f".{slug}.tmp-{os.getpid()}-{time.time_ns()}"
    staging_dir.mkdir(parents=True, exist_ok=False)
    return final_dir, staging_dir


def promote_staging_dir(staging_dir: Path, final_dir: Path) -> Optional[Path]:
    """Promote a complete staging directory without exposing partial file writes.

    If a previous output exists, keep it as a timestamped backup instead of
    deleting it. This is intentionally conservative for commercial workflows:
    a failed promote attempts to restore the previous directory.
    """
    backup_dir: Optional[Path] = None
    if final_dir.exists():
        backup_dir = final_dir.with_name(f".{final_dir.name}.bak-{os.getpid()}-{time.time_ns()}")
        final_dir.rename(backup_dir)
    try:
        staging_dir.rename(final_dir)
    except Exception:
        if backup_dir and backup_dir.exists() and not final_dir.exists():
            backup_dir.rename(final_dir)
        raise
    return backup_dir


def cleanup_staging_dir(staging_dir: Path) -> None:
    if staging_dir.exists() and staging_dir.name.startswith('.') and '.tmp-' in staging_dir.name:
        shutil.rmtree(staging_dir, ignore_errors=True)


def generate_skill_md(config: DistillationConfig, quality: dict[str, Any]) -> str:
    dim_links = [f"- [`{DIMENSION_DEFS[d].filename}`]({DIMENSION_DEFS[d].filename}) — {DIMENSION_DEFS[d].title}" for d in config.dimensions]
    ordered = read_order(config.dimensions)
    ordered_links = [f"{idx}. `{DIMENSION_DEFS[d].filename}` — {DIMENSION_DEFS[d].title}" for idx, d in enumerate(ordered, 1)]
    metadata = {
        "schema": SCHEMA_VERSION,
        "kit": "distill-project",
        "persona": config.role,
        "mode": config.mode,
        "evidence": quality.get("evidence_counts", {}),
        "coverage_score": quality.get("coverage_score", 0),
        "dry_run": quality.get("dry_run", False),
    }
    ethics = role_ethics_note(config.role)
    limitations = quality.get("warnings", [])[:6]
    limitation_lines = "\n".join(f"- {w}" for w in limitations) or "- 当前没有自动检测到明显风险；仍需人工复核。"
    return f"""---
name: {config.slug}
description: "{config.name} 的数字分身 / 方法论 Skill（{config.role}, {config.mode}）"
version: "2.0.0"
created: {datetime.now().strftime('%Y-%m-%d')}
role: {config.role}
metadata: {json.dumps(metadata, ensure_ascii=False, separators=(',', ':'))}
---

# {config.name}

本 Skill 由 `{SCHEMA_VERSION}` 蒸馏引擎生成，用于在有限材料范围内复现/参考 TA 的表达、边界、记忆和做事方式。

## 运行规则

1. **最高优先级：先读反面校准**。如果存在 `negative_calibration.md`，它优先于所有正向人格描述。
2. 根据任务场景按以下顺序读取维度文件：
{chr(10).join(ordered_links)}
3. 缺材料时必须明确说“不确定/材料不足”，不得补完没有证据的人格细节。
4. 不得伪造可归因于真人的承诺、授权、签名、审批、亲密关系或本人实时观点。
5. 发现冲突时读取 `conflicts.md` / `contradictions.md`，按场景并列保留，不强行统一。
6. 伦理边界：{ethics}

## 维度文件

{chr(10).join(dim_links)}
- [`manifest.json`](manifest.json) — 机器可读元数据
- [`evidence.json`](evidence.json) — 证据与来源统计
- [`quality_report.json`](quality_report.json) — 质量、风险与覆盖度报告

## 局限

{limitation_lines}

使用时请结合现实判断；本 Skill 不是本人，也不代表本人授权或实时立场。
"""


def generate_conflicts_md(config: DistillationConfig, has_contradictions: bool) -> str:
    link = "详见 `contradictions.md`，并将未裁定冲突同步到本文件。" if has_contradictions else "当前未启用 `contradictions` 维度；人工复核时请把冲突写入本文件。"
    return f"""# 冲突记录

此文件记录材料中的矛盾之处，保留原始冲突以体现人格的复杂性。

{link}

## 待决冲突表

```markdown
## C1：<冲突主题>
- 说法 A：...（source: Sxxx, evidence: verbatim/artifact/impression, date: ...）
- 说法 B：...（source: Syyy, evidence: verbatim/artifact/impression, date: ...）
- 临时裁定：采用 A / 采用 B / 并列 / 待用户决定
- 裁定理由：时间较新 / 场景更匹配 / 用户指定 / 证据不足
```
"""


def build_manifest(config: DistillationConfig, quality: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    fingerprints: dict[str, str] = {}
    for p in sorted(output_dir.iterdir()):
        if p.is_file() and p.name != "manifest.json":
            fingerprints[p.name] = file_sha256(p)
    return {
        "schema": SCHEMA_VERSION,
        "name": config.slug,
        "display_name": config.name,
        "description": f"{config.name} 的数字分身 / 方法论 Skill",
        "role": config.role,
        "mode": config.mode,
        "version": "2.0.0",
        "created_utc": utc_now_iso(),
        "language": config.language,
        "timezone": config.timezone,
        "dimensions": config.dimensions,
        "provider_used": quality.get("provider_used"),
        "provider_config": {
            "provider": quality.get("provider_used"),
            "base_url": config.provider.base_url if not quality.get("dry_run") else "",
            "model": config.provider.model if not quality.get("dry_run") else "",
            "max_tokens": config.provider.max_tokens,
        },
        "dry_run": quality.get("dry_run"),
        "sources": quality.get("sources", []),
        "evidence_counts": quality.get("evidence_counts", {}),
        "coverage_score": quality.get("coverage_score"),
        "warnings": quality.get("warnings", []),
        "fingerprints": fingerprints,
    }


def run_full_distillation(
    config: DistillationConfig,
    api_key: str = "",
    force_dry_run: bool = False,
    inline_documents: Optional[list[CorpusDocument]] = None,
) -> DistillationResult:
    if api_key:
        config.provider.api_key = api_key
    validate_slug(config.slug)
    config.dimensions = resolve_dimensions(config.mode, config.role, config.dimensions)

    print(f"\n♾️  Distill v2: {config.name} ({config.slug}) role={config.role} mode={config.mode}")

    load_warnings: list[str] = []
    if inline_documents is not None:
        docs = inline_documents
    else:
        docs, load_warnings = load_corpus(config.sources, config.exclude_patterns)
    if not docs:
        raise DistillError("未找到可蒸馏材料。请向 corpus/ 放入 txt/md/json/csv/log/html，或使用 --text。")
    print(f"📂 loaded {len(docs)} source(s), {sum(d.chars for d in docs)} chars")

    client, provider_used, dry_run = choose_provider(config.provider, force_dry_run)
    if dry_run:
        print("🧪 provider=dry-run: generating prompt-pack files")
    else:
        print(f"🤖 provider={provider_used}, model={config.provider.model}")

    final_output_dir, staging_dir = create_staging_dir(config.output_base, config.slug)
    backup_dir: Optional[Path] = None

    try:
        markdown_by_dim: dict[str, str] = {}
        for dim_key in config.dimensions:
            dim = DIMENSION_DEFS[dim_key]
            print(f"🔍 extracting {dim_key} -> {dim.filename}")
            content = extract_dimension(config, dim_key, docs, client, dry_run)
            # Guard against runaway provider output.
            if config.provider.max_output_chars and len(content) > config.provider.max_output_chars * 4:
                content = content[: config.provider.max_output_chars * 4] + "\n\n<!-- truncated_by_distill_engine -->\n"
            markdown_by_dim[dim_key] = content
            atomic_write_text(staging_dir / dim.filename, content)

        quality = quality_report(config, docs, markdown_by_dim, provider_used, dry_run, load_warnings)
        write_json(staging_dir / "quality_report.json", quality)

        evidence = {
            "schema": SCHEMA_VERSION,
            "target": quality["target"],
            "evidence_counts": quality["evidence_counts"],
            "sources": quality["sources"],
            "sensitive_scan": quality["sensitive_scan"],
        }
        write_json(staging_dir / "evidence.json", evidence)

        atomic_write_text(staging_dir / "conflicts.md", generate_conflicts_md(config, "contradictions" in config.dimensions))
        atomic_write_text(staging_dir / "SKILL.md", generate_skill_md(config, quality))
        manifest = build_manifest(config, quality, staging_dir)
        write_json(staging_dir / "manifest.json", manifest)

        backup_dir = promote_staging_dir(staging_dir, final_output_dir)
        if backup_dir:
            manifest["previous_output_backup"] = str(backup_dir)
            write_json(final_output_dir / "manifest.json", manifest)
        output_dir = final_output_dir
    except Exception:
        cleanup_staging_dir(staging_dir)
        raise

    print(f"✅ wrote {output_dir}")
    if backup_dir:
        print(f"🧷 previous output preserved at {backup_dir}")
    if quality["warnings"]:
        print("⚠️  warnings:")
        for warning in quality["warnings"]:
            print(f"   - {warning}")
    return DistillationResult(output_dir=output_dir, manifest=manifest, quality=quality, provider_used=provider_used, dry_run=dry_run)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def find_config(path: str) -> Optional[str]:
    candidates = [path, "./config.yaml", "../config.yaml", str(Path(__file__).resolve().parent.parent / "config.yaml")]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return None


def build_default_config(overrides: argparse.Namespace) -> DistillationConfig:
    role = getattr(overrides, "role", None) or "self"
    mode = getattr(overrides, "mode", None) or "hybrid"
    dims = resolve_dimensions(mode, role, coerce_list(getattr(overrides, "dimensions", "")) or None)
    provider = ProviderSettings(
        provider=getattr(overrides, "provider", None) or os.getenv("DISTILL_PROVIDER", "auto"),
        base_url=getattr(overrides, "base_url", None) or os.getenv("DISTILL_BASE_URL", "https://api.openai.com/v1"),
        api_key=getattr(overrides, "api_key", None) or os.getenv("DISTILL_API_KEY", os.getenv("OPENAI_API_KEY", "")),
        model=getattr(overrides, "model", None) or os.getenv("DISTILL_MODEL", ""),
        max_tokens=getattr(overrides, "max_tokens", None) or int(os.getenv("DISTILL_MAX_TOKENS", "4096")),
        max_chars_per_chunk=getattr(overrides, "max_chars_per_chunk", None) or 12000,
    )
    return DistillationConfig(
        name=getattr(overrides, "name", None) or "待定义",
        slug=getattr(overrides, "slug", None) or "unnamed",
        role=role,
        sources=["./corpus"],
        dimensions=dims,
        output_base=getattr(overrides, "output_base", None) or "./output",
        mode=mode,
        provider=provider,
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="数字永生 / 人格蒸馏 v2 引擎")
    parser.add_argument("--config", "-c", default="config.yaml", help="配置文件路径")
    parser.add_argument("--step", "-s", choices=["load", "extract", "merge", "all"], default="all", help="兼容旧版参数；v2 始终执行 all")
    parser.add_argument("--mode", choices=["four_dim", "seven_dim", "hybrid"], help="蒸馏模式")
    parser.add_argument("--dimensions", help="逗号分隔维度列表；默认按 mode/role 选择")
    parser.add_argument("--name", help="目标人物名称/代号（无 config 时使用）")
    parser.add_argument("--slug", help="输出 slug（无 config 时使用）")
    parser.add_argument("--role", choices=sorted(SUPPORTED_ROLES), help="角色（无 config 时使用）")
    parser.add_argument("--output-base", help="输出根目录")
    parser.add_argument("--text", help="直接传入一段材料，不读取 corpus")
    parser.add_argument("--text-file", help="直接读取一个文本文件作为材料")
    parser.add_argument("--provider", choices=sorted(SUPPORTED_PROVIDERS), help="AI provider")
    parser.add_argument("--api-key", help="AI API Key；也可用 DISTILL_API_KEY/OPENAI_API_KEY")
    parser.add_argument("--model", help="模型名；也可用 DISTILL_MODEL")
    parser.add_argument("--base-url", help="OpenAI-compatible base URL；默认 https://api.openai.com/v1")
    parser.add_argument("--max-chars-per-chunk", type=int, help="单次模型输入最大材料字符数")
    parser.add_argument("--max-tokens", type=int, help="模型单次最大输出 token 数")
    parser.add_argument("--dry-run", action="store_true", help="强制只生成 prompt-pack，不调用模型")

    args = parser.parse_args(argv)

    try:
        cfg_path = find_config(args.config)
        if cfg_path:
            config = load_config(cfg_path, args)
            print(f"✓ loaded config: {cfg_path}")
        else:
            config = build_default_config(args)
            print("⚠️  no config found, using CLI/default config")

        inline_docs: Optional[list[CorpusDocument]] = None
        if args.text_file:
            text_path = Path(args.text_file).expanduser()
            text = text_path.read_text(encoding="utf-8")
            inline_docs = [document_from_text(text, title=str(text_path), kind="artifact")]
        elif args.text:
            inline_docs = [document_from_text(args.text, title="cli-inline-text", kind="verbatim")]

        run_full_distillation(config, api_key=args.api_key or "", force_dry_run=args.dry_run, inline_documents=inline_docs)
        return 0
    except DistillError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ncancelled", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
