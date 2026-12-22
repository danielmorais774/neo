"""Formato dos pedidos de STT para OpenRouter e gateways compatíveis."""
import asyncio
import base64
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))
import neo_voice_server as voice


class CloudFormatTests(unittest.TestCase):
    def test_audio_formats(self):
        async def run(fmt):
            seen = {}

            def handler(request):
                seen["request"] = request
                return httpx.Response(200, json={"text": "teste"})

            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                with patch.multiple(voice, _http=client, OPENROUTER_API_KEY="test-key",
                                    OPENROUTER_STT_FORMAT=fmt, OPENROUTER_STT_MODEL="deepgram/nova-3",
                                    OPENROUTER_STT_LANGUAGE="pt"):
                    result = await voice._engine_transcribe_openrouter(b"\0\0" * 1600, 16000)
            self.assertEqual(result["text"], "teste")
            request = seen["request"]
            self.assertEqual(request.headers["authorization"], "Bearer test-key")
            if fmt == "json":
                data = json.loads(request.content)
                self.assertTrue(base64.b64decode(data["input_audio"]["data"]).startswith(b"RIFF"))
                self.assertEqual(data["model"], "deepgram/nova-3")
            else:
                self.assertTrue(request.headers["content-type"].startswith("multipart/form-data;"))
                self.assertIn(b'name="file"; filename="audio.wav"', request.content)
                self.assertIn(b"RIFF", request.content)
                self.assertIn(b"deepgram/nova-3", request.content)

        for fmt in ("json", "multipart"):
            with self.subTest(fmt=fmt):
                asyncio.run(run(fmt))


if __name__ == "__main__":
    unittest.main()
