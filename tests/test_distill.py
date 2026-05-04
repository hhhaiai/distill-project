import json
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from distill import (  # noqa: E402
    DistillationConfig,
    ProviderSettings,
    OpenAIChatClient,
    OpenAIResponsesClient,
    AnthropicMessagesClient,
    GoogleGeminiClient,
    choose_provider,
    document_from_text,
    load_corpus,
    resolve_dimensions,
    run_full_distillation,
    scan_sensitive_documents,
    redact_secrets,
)
from web import build_config_from_payload  # noqa: E402


class DistillEngineTests(unittest.TestCase):
    def make_config(self, output_base: str, slug: str = "li-gong") -> DistillationConfig:
        return DistillationConfig(
            name="李工",
            slug=slug,
            role="colleague",
            sources=[],
            dimensions=resolve_dimensions("hybrid", "colleague", None),
            output_base=output_base,
            mode="hybrid",
            provider=ProviderSettings(provider="dry-run"),
        )

    def test_role_dimensions_are_stable(self):
        colleague = resolve_dimensions("hybrid", "colleague", None)
        self.assertIn("negative_calibration", colleague)
        self.assertIn("procedure", colleague)
        self.assertIn("interaction", colleague)
        self.assertNotIn("key_memories", colleague)
        seven = resolve_dimensions("seven_dim", "self", None)
        self.assertEqual(seven[0], "speech_style")
        self.assertIn("contradictions", seven)

    def test_corpus_loader_excludes_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "README.md").write_text("说明文档，不应被蒸馏", encoding="utf-8")
            (corpus / "chat.txt").write_text("李工：没有监控等于没上线。", encoding="utf-8")
            docs, warnings = load_corpus([str(corpus)], ["README.md"])
            self.assertEqual(warnings, [])
            self.assertEqual(len(docs), 1)
            self.assertEqual(docs[0].title, "chat.txt")

    def test_dry_run_writes_expected_skill_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = self.make_config(tmp, "li-gong")
            doc = document_from_text("李工：没有监控等于没上线。先写 RFC，再讨论方案。", title="inline")
            result = run_full_distillation(config, force_dry_run=True, inline_documents=[doc])
            out = Path(result.output_dir)
            self.assertTrue((out / "SKILL.md").is_file())
            self.assertTrue((out / "manifest.json").is_file())
            self.assertTrue((out / "quality_report.json").is_file())
            self.assertTrue((out / "negative_calibration.md").is_file())
            quality = json.loads((out / "quality_report.json").read_text(encoding="utf-8"))
            self.assertTrue(quality["dry_run"])
            self.assertEqual(quality["evidence_counts"], {"verbatim": 0, "artifact": 0, "impression": 0, "inferred": 0})

    def test_promote_preserves_previous_output_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = self.make_config(tmp, "stable-person")
            doc = document_from_text("第一次材料", title="inline")
            first = run_full_distillation(config, force_dry_run=True, inline_documents=[doc])
            (Path(first.output_dir) / "operator-note.txt").write_text("keep me", encoding="utf-8")
            second = run_full_distillation(config, force_dry_run=True, inline_documents=[document_from_text("第二次材料", title="inline")])
            self.assertTrue(Path(second.output_dir).is_dir())
            backups = list(Path(tmp).glob(".stable-person.bak-*"))
            self.assertTrue(backups)
            self.assertTrue(any((backup / "operator-note.txt").exists() for backup in backups))

    def test_sensitive_scan_flags_common_secrets(self):
        docs = [document_from_text("mail a@example.com token=sk-test1234567890 phone 13800138000", title="inline")]
        scan = scan_sensitive_documents(docs)
        self.assertTrue(scan["has_sensitive_hits"])
        self.assertGreaterEqual(scan["counts"]["email"], 1)
        self.assertGreaterEqual(scan["counts"]["phone_cn"], 1)
        self.assertGreaterEqual(scan["counts"]["api_key_like"], 1)


    def test_redact_secrets_removes_provider_secret(self):
        text = 'Incorrect API key provided: secret-test-key and token=abc123456789.'
        redacted = redact_secrets(text, ['secret-test-key'])
        self.assertNotIn('secret-test-key', redacted)
        self.assertNotIn('abc123456789', redacted)


    def test_openai_chat_payload_and_response_parser(self):
        client = OpenAIChatClient(ProviderSettings(provider="openai-chat", api_key="k", model="m"))
        payload = client.build_payload("sys", "user")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertEqual(client.parse_response({"choices": [{"message": {"content": "ok"}}]}), "ok")

    def test_openai_responses_payload_and_response_parser(self):
        client = OpenAIResponsesClient(ProviderSettings(provider="openai-responses", api_key="k", model="m"))
        payload = client.build_payload("sys", "user")
        self.assertEqual(payload["instructions"], "sys")
        self.assertEqual(payload["input"], "user")
        self.assertEqual(client.parse_response({"output_text": "ok"}), "ok")
        nested = {"output": [{"content": [{"type": "output_text", "text": "nested"}]}]}
        self.assertEqual(client.parse_response(nested), "nested")

    def test_anthropic_payload_and_response_parser(self):
        client = AnthropicMessagesClient(ProviderSettings(provider="anthropic", api_key="k", model="claude-test"))
        payload = client.build_payload("sys", "user")
        self.assertEqual(payload["system"], "sys")
        self.assertEqual(payload["messages"][0]["content"], "user")
        self.assertEqual(client.parse_response({"content": [{"type": "text", "text": "ok"}]}), "ok")

    def test_google_gemini_payload_and_response_parser(self):
        client = GoogleGeminiClient(ProviderSettings(provider="google-gemini", api_key="k", model="gemini-test"))
        payload = client.build_payload("sys", "user")
        self.assertEqual(payload["systemInstruction"]["parts"][0]["text"], "sys")
        self.assertIn("/models/gemini-test:generateContent", client.endpoint())
        response = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
        self.assertEqual(client.parse_response(response), "ok")

    def test_choose_provider_supports_all_native_protocols(self):
        cases = {
            "openai-compatible": OpenAIChatClient,
            "openai-chat": OpenAIChatClient,
            "openai-responses": OpenAIResponsesClient,
            "anthropic": AnthropicMessagesClient,
            "google-gemini": GoogleGeminiClient,
        }
        for provider, cls in cases.items():
            with self.subTest(provider=provider):
                client, used, dry = choose_provider(ProviderSettings(provider=provider, api_key="k", model="m"))
                self.assertFalse(dry)
                self.assertEqual(used, provider)
                self.assertIsInstance(client, cls)

    def test_web_requires_key_and_model_for_explicit_provider(self):
        payload = {
            "name": "王老师",
            "slug": "wang-teacher",
            "role": "mentor",
            "mode": "hybrid",
            "provider": "openai-compatible",
            "corpus_text": "材料",
            "consent": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(Exception):
                build_config_from_payload(payload, tmp)


if __name__ == "__main__":
    unittest.main()
