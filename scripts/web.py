#!/usr/bin/env python3
"""Local Web UI for distill-project.

No external web framework is required. The server binds to 127.0.0.1 by default and
uses the same v2 engine as scripts/distill.py.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
from dataclasses import asdict, dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from distill import (  # noqa: E402
    DistillationConfig,
    DistillError,
    ProviderSettings,
    SUPPORTED_ROLES,
    SUPPORTED_PROVIDERS,
    document_from_text,
    resolve_dimensions,
    run_full_distillation,
    validate_slug,
)

MAX_BODY_BYTES = 2 * 1024 * 1024


@dataclass
class Job:
    id: str
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    request: dict[str, Any] = field(default_factory=dict)
    output_dir: str = ""
    dry_run: bool = True
    provider_used: str = ""
    quality: dict[str, Any] = field(default_factory=dict)
    manifest: dict[str, Any] = field(default_factory=dict)
    error: str = ""


class JobStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}

    def create(self, request: dict[str, Any]) -> Job:
        job = Job(id=str(uuid.uuid4()), request=request)
        with self._lock:
            self._jobs[job.id] = job
        return job

    def update(self, job_id: str, **kwargs: Any) -> None:
        with self._lock:
            job = self._jobs[job_id]
            for key, value in kwargs.items():
                setattr(job, key, value)
            job.updated_at = time.time()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_recent(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)[:50]


STORE = JobStore()


HTML_PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Distill Project v2 Web</title>
  <style>
    :root { color-scheme: light dark; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    body { margin: 0; background: #0f172a; color: #e5e7eb; }
    main { max-width: 1080px; margin: 0 auto; padding: 32px 20px 64px; }
    .hero { display: grid; gap: 10px; margin-bottom: 24px; }
    h1 { font-size: 34px; margin: 0; }
    p { color: #cbd5e1; line-height: 1.65; }
    form, .panel { background: rgba(15, 23, 42, .8); border: 1px solid #334155; border-radius: 18px; padding: 22px; box-shadow: 0 20px 60px rgba(0,0,0,.25); }
    .grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
    label { display: grid; gap: 7px; font-weight: 650; font-size: 14px; color: #e2e8f0; }
    input, select, textarea { width: 100%; box-sizing: border-box; border: 1px solid #475569; border-radius: 12px; padding: 11px 12px; background: #111827; color: #f8fafc; font: inherit; }
    textarea { min-height: 260px; resize: vertical; line-height: 1.5; }
    .full { grid-column: 1 / -1; }
    .row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
    .check { display: flex; gap: 10px; align-items: flex-start; font-weight: 500; color: #cbd5e1; }
    .check input { width: auto; margin-top: 4px; }
    button { border: 0; border-radius: 14px; padding: 12px 18px; background: linear-gradient(135deg,#22c55e,#06b6d4); color: #04111d; font-weight: 800; cursor: pointer; }
    button:disabled { filter: grayscale(1); cursor: not-allowed; opacity: .65; }
    code, pre { background: #020617; color: #d1fae5; border-radius: 10px; }
    pre { overflow: auto; padding: 14px; border: 1px solid #334155; }
    .muted { color: #94a3b8; font-size: 13px; }
    .status { margin-top: 18px; }
    .pill { display: inline-block; padding: 3px 9px; border-radius: 999px; background: #1e293b; border: 1px solid #475569; font-size: 12px; }
    @media (max-width: 820px) { .grid { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
<main>
  <section class="hero">
    <div class="pill">distill-project v2 · local-first</div>
    <h1>人格 / 方法论蒸馏 Web 界面</h1>
    <p>提交目标信息和材料，后台生成 <code>SKILL.md</code>、七维/混合维度文件、证据索引、质量报告与 manifest。默认 dry-run 不调用外部模型；配置 API Key + Model 后可自动蒸馏。</p>
  </section>

  <form id="distill-form">
    <div class="grid">
      <label>目标名称/代号
        <input name="name" required placeholder="例如：李工 / grandma / me">
      </label>
      <label>slug
        <input name="slug" required pattern="[a-z0-9]+(-[a-z0-9]+)*" placeholder="li-gong">
      </label>
      <label>角色
        <select name="role">
          <option value="self">self 自己</option>
          <option value="colleague" selected>colleague 同事</option>
          <option value="mentor">mentor 导师</option>
          <option value="family">family 亲人</option>
          <option value="partner">partner 伴侣/前任</option>
          <option value="friend">friend 朋友</option>
          <option value="public-figure">public-figure 公众人物</option>
        </select>
      </label>
      <label>模式
        <select name="mode">
          <option value="hybrid" selected>hybrid 四维+七维</option>
          <option value="seven_dim">seven_dim 七维</option>
          <option value="four_dim">four_dim 四维</option>
        </select>
      </label>
      <label>Provider
        <select name="provider">
          <option value="dry-run" selected>dry-run 只生成 prompts</option>
          <option value="auto">auto 有 Key 才调用</option>
          <option value="openai-compatible">自定义 ChatGPT / OpenAI-compatible</option>
          <option value="openai-chat">OpenAI Chat Completions</option>
          <option value="openai-responses">OpenAI Responses</option>
          <option value="anthropic">Claude / Anthropic Messages</option>
          <option value="google-gemini">Google Gemini Native</option>
        </select>
      </label>
      <label>模型名（可选）
        <input name="model" placeholder="也可用 DISTILL_MODEL">
      </label>
      <label class="full">Base URL（可选）
        <input name="base_url" placeholder="默认按 provider 选择；自定义协议可填 https://your-host/v1">
      </label>
      <label>最大输出 tokens
        <input name="max_tokens" type="number" min="256" max="200000" value="4096">
      </label>
      <label class="full">材料内容
        <textarea name="corpus_text" required placeholder="粘贴聊天记录、邮件、文档、公开访谈节选等。建议先脱敏。"></textarea>
      </label>
      <label class="full">API Key（可选；仅本地进程使用，不写入输出）
        <input name="api_key" type="password" autocomplete="off" placeholder="也可在启动前设置 DISTILL_API_KEY / OPENAI_API_KEY">
      </label>
      <label class="full check">
        <input name="consent" type="checkbox" required>
        <span>我确认有权处理这些材料，已考虑知情同意、隐私脱敏和非冒充用途。</span>
      </label>
    </div>
    <div class="row" style="margin-top:18px">
      <button id="submit-btn" type="submit">开始蒸馏</button>
      <span class="muted">输出默认写入 <code>output/&lt;slug&gt;/</code></span>
    </div>
  </form>

  <section class="panel status" id="status" hidden>
    <h2>任务状态</h2>
    <div id="status-text" class="muted">等待提交...</div>
    <pre id="job-json"></pre>
  </section>
</main>
<script>
const form = document.getElementById('distill-form');
const statusPanel = document.getElementById('status');
const statusText = document.getElementById('status-text');
const jobJson = document.getElementById('job-json');
const btn = document.getElementById('submit-btn');
let timer = null;
async function poll(jobId) {
  const res = await fetch(`/api/jobs/${jobId}`);
  const data = await res.json();
  statusText.textContent = `job=${jobId} status=${data.status} output=${data.output_dir || '-'}`;
  jobJson.textContent = JSON.stringify(data, null, 2);
  if (!['done','failed'].includes(data.status)) timer = setTimeout(() => poll(jobId), 1200);
  else btn.disabled = false;
}
form.addEventListener('submit', async (e) => {
  e.preventDefault();
  btn.disabled = true;
  statusPanel.hidden = false;
  statusText.textContent = '提交中...';
  const fd = new FormData(form);
  const payload = Object.fromEntries(fd.entries());
  payload.consent = fd.get('consent') === 'on';
  try {
    const res = await fetch('/api/distill', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || res.statusText);
    if (timer) clearTimeout(timer);
    poll(data.job_id);
  } catch (err) {
    statusText.textContent = '提交失败';
    jobJson.textContent = String(err);
    btn.disabled = false;
  }
});
</script>
</body>
</html>
"""


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def text_response(handler: BaseHTTPRequestHandler, status: int, text: str, content_type: str = "text/html; charset=utf-8") -> None:
    data = text.encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def parse_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    if length > MAX_BODY_BYTES:
        raise DistillError("请求体过大；当前 Web UI 限制为 2MB")
    raw = handler.rfile.read(length)
    ctype = handler.headers.get("Content-Type", "")
    if "application/json" in ctype:
        return json.loads(raw.decode("utf-8") or "{}")
    parsed = urllib.parse.parse_qs(raw.decode("utf-8"), keep_blank_values=True)
    return {k: v[-1] if v else "" for k, v in parsed.items()}


def public_job(job: Job) -> dict[str, Any]:
    data = asdict(job)
    # Avoid echoing secrets back to the browser.
    if "api_key" in data.get("request", {}):
        data["request"]["api_key"] = "***" if data["request"].get("api_key") else ""
    return data


def build_config_from_payload(payload: dict[str, Any], output_base: str) -> tuple[DistillationConfig, str]:
    if not payload.get("consent"):
        raise DistillError("必须确认有权处理材料并已考虑隐私/授权边界")
    name = str(payload.get("name", "")).strip()
    slug = str(payload.get("slug", "")).strip()
    role = str(payload.get("role", "colleague")).strip()
    mode = str(payload.get("mode", "hybrid")).strip()
    corpus_text = str(payload.get("corpus_text", "")).strip()
    provider = str(payload.get("provider", "dry-run")).strip() or "dry-run"
    model = str(payload.get("model", "")).strip() or os.getenv("DISTILL_MODEL", "")
    api_key = str(payload.get("api_key", "")).strip() or os.getenv("DISTILL_API_KEY", os.getenv("OPENAI_API_KEY", ""))
    base_url = str(payload.get("base_url", "")).strip() or os.getenv("DISTILL_BASE_URL", "")
    try:
        max_tokens = int(payload.get("max_tokens", "") or os.getenv("DISTILL_MAX_TOKENS", "4096"))
    except ValueError as exc:
        raise DistillError("max_tokens 必须是整数") from exc

    if not name:
        raise DistillError("name 不能为空")
    validate_slug(slug)
    if role not in SUPPORTED_ROLES:
        raise DistillError(f"未知角色: {role}")
    if not corpus_text:
        raise DistillError("材料内容不能为空")
    if len(corpus_text.encode("utf-8")) > MAX_BODY_BYTES:
        raise DistillError("材料过大；当前 Web UI 限制为 2MB")
    if provider not in SUPPORTED_PROVIDERS:
        raise DistillError(f"未知 provider: {provider}")
    if provider not in {"dry-run", "auto"} and (not api_key or not model):
        raise DistillError(f"{provider} provider 需要同时提供 API Key 和模型名；否则请选择 dry-run 或 auto")

    dimensions = resolve_dimensions(mode, role, None)
    cfg = DistillationConfig(
        name=name,
        slug=slug,
        role=role,
        sources=[],
        dimensions=dimensions,
        output_base=output_base,
        mode=mode,
        provider=ProviderSettings(provider=provider, api_key=api_key, model=model, base_url=base_url, max_tokens=max_tokens),
    )
    return cfg, corpus_text


def run_job(job: Job, output_base: str, payload: dict[str, Any]) -> None:
    STORE.update(job.id, status="running")
    try:
        cfg, corpus_text = build_config_from_payload(payload, output_base)
        doc = document_from_text(corpus_text, title="web-submission.txt", kind="verbatim")
        force_dry_run = cfg.provider.provider == "dry-run"
        result = run_full_distillation(cfg, force_dry_run=force_dry_run, inline_documents=[doc])
        STORE.update(
            job.id,
            status="done",
            output_dir=str(result.output_dir),
            dry_run=result.dry_run,
            provider_used=result.provider_used,
            quality=result.quality,
            manifest=result.manifest,
        )
    except Exception as exc:  # keep UI robust; detailed traceback stays server-side
        traceback.print_exc()
        STORE.update(job.id, status="failed", error=str(exc))


class Handler(BaseHTTPRequestHandler):
    server_version = "DistillProjectWeb/2.0"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/" or self.path.startswith("/?"):
            text_response(self, HTTPStatus.OK, HTML_PAGE)
            return
        if self.path == "/api/health":
            json_response(self, HTTPStatus.OK, {"ok": True, "service": "distill-project-web"})
            return
        if self.path == "/api/jobs":
            json_response(self, HTTPStatus.OK, {"jobs": [public_job(j) for j in STORE.list_recent()]})
            return
        if self.path.startswith("/api/jobs/"):
            job_id = self.path.rsplit("/", 1)[-1]
            job = STORE.get(job_id)
            if not job:
                json_response(self, HTTPStatus.NOT_FOUND, {"error": "job not found"})
                return
            json_response(self, HTTPStatus.OK, public_job(job))
            return
        text_response(self, HTTPStatus.NOT_FOUND, "not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/distill":
            json_response(self, HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        try:
            payload = parse_body(self)
            # Validate early enough to fail fast before background thread.
            build_config_from_payload(payload, self.server.output_base)  # type: ignore[attr-defined]
            safe_payload = dict(payload)
            if "api_key" in safe_payload:
                safe_payload["api_key_provided"] = bool(safe_payload.get("api_key"))
                safe_payload.pop("api_key", None)
            job = STORE.create(safe_payload)
            # The raw payload is handed directly to the worker thread and is not
            # stored in JobStore, so API keys are not exposed by /api/jobs.
            t = threading.Thread(target=run_job, args=(job, self.server.output_base, payload), daemon=True)  # type: ignore[attr-defined]
            t.start()
            json_response(self, HTTPStatus.ACCEPTED, {"job_id": job.id, "status": job.status})
        except Exception as exc:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": str(exc)})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="distill-project 本地 Web UI")
    parser.add_argument("--host", default="127.0.0.1", help="绑定地址，默认仅本机")
    parser.add_argument("--port", type=int, default=8787, help="端口")
    parser.add_argument("--output-base", default="./output", help="输出根目录")
    args = parser.parse_args(argv)

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.output_base = args.output_base  # type: ignore[attr-defined]
    print(f"🌐 distill web listening on http://{args.host}:{args.port}")
    print("   Press Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
