import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from company_agent import copilot_client


class CopilotClientTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(
            "os.environ",
            {
                "COPILOT_TENANT_ID": "tenant-id",
                "COPILOT_CLIENT_ID": "client-id",
                "COPILOT_CLIENT_SECRET": "client-secret",
                "COPILOT_REDIRECT_URI": "http://localhost:8599",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_missing_credentials_are_not_treated_as_configured(self):
        with patch.dict("os.environ", {"COPILOT_TENANT_ID": "", "COPILOT_CLIENT_ID": ""}):
            self.assertFalse(copilot_client.is_configured())
            with self.assertRaises(copilot_client.CopilotConfigurationError):
                copilot_client.create_authorization_request()

    def test_authorization_request_uses_state_and_pkce(self):
        url, state = copilot_client.create_authorization_request()
        query = parse_qs(urlparse(url).query)

        self.assertEqual(query["state"], [state])
        self.assertEqual(query["client_id"], ["client-id"])
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertTrue(query["code_challenge"][0])

    def test_authorization_state_is_encrypted_and_expires(self):
        url, state = copilot_client.create_authorization_request()
        self.assertNotIn("code_verifier", state)

        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["state"], [state])
        with patch.object(copilot_client.time, "time", return_value=1_900_000_000):
            with self.assertRaises(ValueError):
                copilot_client.exchange_authorization_code("code", state)

    def test_authorization_code_exchange_restores_pkce_values(self):
        _, wrapped_state = copilot_client.create_authorization_request()
        payload = copilot_client.json.loads(
            copilot_client._state_cipher().decrypt(wrapped_state.encode("ascii"))
        )
        with patch.object(
            copilot_client.OAuth2Session,
            "fetch_token",
            return_value={"access_token": "test-access-token"},
        ) as fetch_token:
            token = copilot_client.exchange_authorization_code(
                "authorization-code", wrapped_state
            )

        self.assertEqual(token["access_token"], "test-access-token")
        self.assertEqual(fetch_token.call_args.kwargs["code"], "authorization-code")
        self.assertEqual(fetch_token.call_args.kwargs["state"], payload["state"])
        self.assertEqual(
            fetch_token.call_args.kwargs["code_verifier"], payload["code_verifier"]
        )

    def test_chat_creates_conversation_and_extracts_answer(self):
        created = type(
            "Response",
            (),
            {"ok": True, "status_code": 201, "json": lambda self: {"id": "conversation-id"}},
        )()
        chatted = type(
            "Response",
            (),
            {
                "ok": True,
                "status_code": 200,
                "json": lambda self: {
                    "messages": [{"text": "answer from Copilot"}]
                },
            },
        )()
        with patch("company_agent.copilot_client.requests.post", side_effect=[created, chatted]) as post:
            answer, conversation_id = copilot_client.chat("question", "access-token")

        self.assertEqual(answer, "answer from Copilot")
        self.assertEqual(conversation_id, "conversation-id")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            post.call_args_list[1].kwargs["json"]["message"]["text"], "question"
        )

    def test_chat_reuses_existing_conversation(self):
        response = type(
            "Response",
            (),
            {
                "ok": True,
                "status_code": 200,
                "json": lambda self: {"messages": [{"text": "follow-up answer"}]},
            },
        )()
        with patch(
            "company_agent.copilot_client.requests.post", return_value=response
        ) as post:
            answer, conversation_id = copilot_client.chat(
                "follow-up", "access-token", "existing-conversation"
            )

        self.assertEqual(answer, "follow-up answer")
        self.assertEqual(conversation_id, "existing-conversation")
        self.assertEqual(post.call_count, 1)
        self.assertTrue(
            post.call_args.args[0].endswith("/conversations/existing-conversation/chat")
        )


if __name__ == "__main__":
    unittest.main()
