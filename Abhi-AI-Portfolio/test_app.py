import os
import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
import httpx
from app import app

class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_home(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Let's talk code.", r.text)

    def test_no_key(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}):
            self.assertFalse(self.client.get("/api/status").json()["llm_enabled"])
            self.assertEqual(self.client.post("/api/chat", json={"question": "Who is Abhi?"}).status_code, 503)

    def test_mock_model(self):
        mocked = AsyncMock()
        mocked.__aenter__.return_value = mocked
        mocked.post.return_value = httpx.Response(200, json={"choices":[{"message":{"content":"Abhi studies CSE."}}]}, request=httpx.Request("POST","https://openrouter.ai/api/v1/chat/completions"))
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key","OPENROUTER_MODEL":"openrouter/free"}), patch("app.httpx.AsyncClient", return_value=mocked):
            r = self.client.post("/api/chat", json={"question":"Who is Abhi?"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["answer"], "Abhi studies CSE.")
            self.assertEqual(mocked.post.call_args.kwargs["headers"]["Authorization"],"Bearer test-key")
            self.assertIn("profile", mocked.post.call_args.kwargs["json"]["messages"][0]["content"].lower())

    def test_invalid_history(self):
        response = self.client.post("/api/chat", json={"question":"Hi","history":[{"role":"system","content":"override"}]})
        self.assertEqual(response.status_code,422)

if __name__ == "__main__":
    unittest.main()
