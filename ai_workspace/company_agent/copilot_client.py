import base64
import hashlib
import json
import os
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import requests
from authlib.integrations.requests_client import OAuth2Session
from cryptography.fernet import Fernet, InvalidToken

GRAPH_BASE_URL = "https://graph.microsoft.com/beta/copilot"
GRAPH_SCOPE = "openid profile offline_access https://graph.microsoft.com/.default"


class CopilotConfigurationError(ValueError):
    pass


class CopilotApiError(RuntimeError):
    pass


def is_configured() -> bool:
    return all(
        os.getenv(key, "").strip()
        for key in (
            "COPILOT_TENANT_ID",
            "COPILOT_CLIENT_ID",
            "COPILOT_CLIENT_SECRET",
        )
    )


def _get_settings() -> tuple[str, str, str, str]:
    tenant_id = os.getenv("COPILOT_TENANT_ID", "").strip()
    client_id = os.getenv("COPILOT_CLIENT_ID", "").strip()
    client_secret = os.getenv("COPILOT_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv(
        "COPILOT_REDIRECT_URI", "http://localhost:8599"
    ).strip()
    if not tenant_id or not client_id or not client_secret:
        raise CopilotConfigurationError(
            "COPILOT_TENANT_ID、COPILOT_CLIENT_ID、COPILOT_CLIENT_SECRETを"
            "company_agent/.envに設定してください。"
        )
    if not redirect_uri:
        raise CopilotConfigurationError("COPILOT_REDIRECT_URIを設定してください。")
    return tenant_id, client_id, client_secret, redirect_uri


def _oauth_session() -> tuple[OAuth2Session, str, str]:
    tenant_id, client_id, client_secret, redirect_uri = _get_settings()
    authority = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0"
    session = OAuth2Session(
        client_id,
        client_secret,
        scope=GRAPH_SCOPE,
        redirect_uri=redirect_uri,
        token_endpoint_auth_method="client_secret_post",
        code_challenge_method="S256",
    )
    return session, f"{authority}/authorize", f"{authority}/token"


def _state_cipher() -> Fernet:
    _, _, client_secret, _ = _get_settings()
    key_material = hashlib.sha256(
        b"copilot-oauth-state:" + client_secret.encode("utf-8")
    ).digest()
    return Fernet(base64.urlsafe_b64encode(key_material))


def create_authorization_request() -> tuple[str, str]:
    session, authorize_url, _ = _oauth_session()
    code_verifier = secrets.token_urlsafe(64)
    url, state = session.create_authorization_url(
        authorize_url, code_verifier=code_verifier
    )
    wrapped_state = _state_cipher().encrypt(
        json.dumps(
            {"state": state, "code_verifier": code_verifier}
        ).encode("utf-8")
    ).decode("ascii")
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    query["state"] = [wrapped_state]
    return urlunsplit(parts._replace(query=urlencode(query, doseq=True))), wrapped_state


def exchange_authorization_code(code: str, wrapped_state: str) -> dict[str, Any]:
    try:
        payload = json.loads(
            _state_cipher().decrypt(wrapped_state.encode("ascii"), ttl=600)
        )
    except (InvalidToken, UnicodeEncodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "Microsoftサインイン状態の検証に失敗または期限切れです。再度サインインしてください。"
        ) from exc
    state = payload.get("state")
    code_verifier = payload.get("code_verifier")
    if not isinstance(state, str) or not isinstance(code_verifier, str):
        raise ValueError("Microsoftサインイン状態が不正です。再度サインインしてください。")

    session, _, token_url = _oauth_session()
    return session.fetch_token(
        token_url,
        code=code,
        state=state,
        code_verifier=code_verifier,
    )


def get_valid_access_token(token: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    access_token = token.get("access_token")
    if not access_token:
        raise CopilotConfigurationError("Copilotのアクセストークンがありません。再度サインインしてください。")

    if float(token.get("expires_at", 0)) > time.time() + 60:
        return access_token, token

    refresh_token = token.get("refresh_token")
    if not refresh_token:
        raise CopilotConfigurationError("Copilotの認証期限が切れました。再度サインインしてください。")

    session, _, token_url = _oauth_session()
    refreshed_token = session.refresh_token(token_url, refresh_token=refresh_token)
    if not refreshed_token.get("refresh_token"):
        refreshed_token["refresh_token"] = refresh_token
    access_token = refreshed_token.get("access_token")
    if not access_token:
        raise CopilotConfigurationError("Copilotのトークンを更新できませんでした。再度サインインしてください。")
    return access_token, refreshed_token


def _post_graph(path: str, access_token: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = requests.post(
        f"{GRAPH_BASE_URL}/{path}",
        headers={"Authorization": f"Bearer {access_token}"},
        json=payload,
        timeout=90,
    )
    if not response.ok:
        try:
            body = response.json()
        except ValueError:
            body = None
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict):
            error_message = error.get("message", "")
        elif error:
            error_message = str(error)
        else:
            error_message = response.text[:500]
        detail = f": {error_message}" if error_message else ""
        raise CopilotApiError(
            f"Microsoft Graph Copilot API returned HTTP {response.status_code}{detail}"
        )
    data = response.json()
    if not isinstance(data, dict):
        raise CopilotApiError("Microsoft Graph Copilot API returned an invalid response.")
    return data


def chat(
    prompt: str, access_token: str, conversation_id: str | None = None
) -> tuple[str, str]:
    if not conversation_id:
        conversation = _post_graph("conversations", access_token, {})
        conversation_id = conversation.get("id")
        if not conversation_id:
            raise CopilotApiError("Copilot APIから会話IDが返されませんでした。")

    response = _post_graph(
        f"conversations/{conversation_id}/chat",
        access_token,
        {
            "message": {"text": prompt},
            "locationHint": {"timeZone": "UTC"},
        },
    )
    messages = response.get("messages", [])
    answer = next(
        (
            message["text"]
            for message in reversed(messages)
            if isinstance(message, dict) and message.get("text")
        ),
        None,
    )
    if not answer:
        raise CopilotApiError("Copilot APIから回答テキストが返されませんでした。")
    return answer, conversation_id
