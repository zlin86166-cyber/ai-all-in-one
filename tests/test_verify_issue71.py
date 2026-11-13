from pathlib import Path
import unittest
from ai_hub.application import AIHubApplication


class ProviderStrictnessTests(unittest.TestCase):
    def setUp(self):
        self.app = AIHubApplication(Path(".").resolve())

    def test_status_strictly_codex_and_gemini(self):
        items = self.app.providers.status(force=True)
        provider_ids = [item["id"] for item in items]
        self.assertEqual(provider_ids, ["codex", "gemini"])
        self.assertNotIn("compatible", provider_ids)
        self.assertFalse(any("ollama" in pid for pid in provider_ids))

    def test_public_providers_strictly_codex_and_gemini(self):
        providers = self.app.providers.providers()
        self.assertEqual(set(providers.keys()), {"codex", "gemini"})


if __name__ == "__main__":
    unittest.main()
