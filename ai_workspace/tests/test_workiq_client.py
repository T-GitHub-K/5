import subprocess
import unittest
from unittest.mock import patch

from company_agent import workiq_client


class WorkIQClientTests(unittest.TestCase):
    def test_missing_cli_has_setup_guidance(self):
        with patch.object(workiq_client.shutil, "which", return_value=None):
            self.assertFalse(workiq_client.is_configured())
            with self.assertRaisesRegex(
                workiq_client.WorkIQConfigurationError, "npm install -g"
            ):
                workiq_client.ask("question")

    def test_ask_invokes_cli_and_returns_answer(self):
        response = subprocess.CompletedProcess(
            args=["workiq"], returncode=0, stdout="  Work IQ answer\n", stderr=""
        )
        with patch.dict("os.environ", {"COPILOT_CLIENT_SECRET": "sensitive-value"}):
            with (
                patch.object(workiq_client.shutil, "which", return_value="workiq.exe"),
                patch.object(
                    workiq_client.subprocess, "run", return_value=response
                ) as run,
            ):
                answer = workiq_client.ask("question with spaces")

        self.assertEqual(answer, "Work IQ answer")
        self.assertEqual(
            run.call_args.args[0],
            ["workiq.exe", "ask", "-q", "question with spaces"],
        )
        self.assertFalse(run.call_args.kwargs["check"])
        self.assertNotIn("COPILOT_CLIENT_SECRET", run.call_args.kwargs["env"])

    def test_cli_error_is_reported(self):
        response = subprocess.CompletedProcess(
            args=["workiq"], returncode=1, stdout="", stderr="admin consent required"
        )
        with (
            patch.object(workiq_client.shutil, "which", return_value="workiq.exe"),
            patch.object(workiq_client.subprocess, "run", return_value=response),
        ):
            with self.assertRaisesRegex(workiq_client.WorkIQError, "admin consent"):
                workiq_client.ask("question")

    def test_timeout_is_reported(self):
        with (
            patch.object(workiq_client.shutil, "which", return_value="workiq.exe"),
            patch.object(
                workiq_client.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired("workiq", 180),
            ),
        ):
            with self.assertRaisesRegex(workiq_client.WorkIQError, "初回認証"):
                workiq_client.ask("question")


if __name__ == "__main__":
    unittest.main()
