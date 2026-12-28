import os
import shutil
import subprocess
from pathlib import Path

_ALLOWED_ENVIRONMENT = {
    "APPDATA",
    "HOME",
    "HOMEDRIVE",
    "HOMEPATH",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "LANG",
    "LC_ALL",
    "LOCALAPPDATA",
    "NO_PROXY",
    "PATH",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "WINDIR",
}


class WorkIQConfigurationError(ValueError):
    pass


class WorkIQError(RuntimeError):
    pass


def _command() -> list[str]:
    executable = shutil.which("workiq")
    if not executable:
        raise WorkIQConfigurationError(
            "Work IQ CLIが見つかりません。Node.jsを用意し、"
            "`npm install -g @microsoft/workiq`を実行してください。"
        )

    executable_path = Path(executable)
    if os.name == "nt" and executable_path.suffix.lower() in {".cmd", ".bat"}:
        node = shutil.which("node")
        cli_script = (
            executable_path.parent
            / "node_modules"
            / "@microsoft"
            / "workiq"
            / "bin"
            / "workiq.js"
        )
        if not node or not cli_script.is_file():
            raise WorkIQConfigurationError(
                "Work IQ CLIのNode.js実行ファイルを特定できません。"
                "Node.jsとWork IQ CLIを再インストールしてください。"
            )
        return [node, str(cli_script)]

    return [executable]


def is_configured() -> bool:
    try:
        _command()
    except WorkIQConfigurationError:
        return False
    return True


def _workiq_environment() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() in _ALLOWED_ENVIRONMENT
    }


def ask(question: str) -> str:
    command = _command()
    try:
        result = subprocess.run(
            [*command, "ask", "-q", question],
            capture_output=True,
            check=False,
            encoding="utf-8",
            errors="replace",
            env=_workiq_environment(),
            timeout=180,
        )
    except subprocess.TimeoutExpired as exc:
        raise WorkIQError(
            "Work IQの応答がタイムアウトしました。初回認証が未完了の場合は、"
            "ターミナルでWork IQ CLIのサインインと同意を完了してください。"
        ) from exc
    except OSError as exc:
        raise WorkIQError(f"Work IQ CLIを起動できませんでした: {exc}") from exc

    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        if len(detail) > 1000:
            detail = detail[:1000] + "..."
        if not detail:
            detail = f"終了コード {result.returncode}"
        raise WorkIQError(f"Work IQ CLIでエラーが発生しました: {detail}")

    answer = result.stdout.strip()
    if not answer:
        raise WorkIQError("Work IQ CLIから回答が返されませんでした。")
    return answer
