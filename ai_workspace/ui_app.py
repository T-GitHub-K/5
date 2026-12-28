# ui_app.py（社員別自動履歴保存［修正版］・全形式添付・WordマニュアルDL・右ツリー対応）
import asyncio
import base64
import hashlib
import json
import mimetypes
import re
import secrets
import uuid
from datetime import datetime
from pathlib import Path
import yaml
import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv
from authlib.integrations.base_client.errors import OAuthError
import requests

# 1. APIキー(.env)をエージェント読み込みより先にセットする
BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / "company_agent" / ".env", override=True)

from google.adk.runners import InMemoryRunner
from google.genai import types
import company_agent.agent as agent_module
from company_agent.manual_generator import generate_system_manual_docx
from company_agent.tools import extract_any_bytes_text, save_staged_uploads
from company_agent import copilot_client
from company_agent import workiq_client

HISTORY_DIR = BASE_DIR / "company_agent" / "_chat_history"

st.set_page_config(
    page_title="社内総合AIエージェント",
    page_icon="🏢",
    layout="wide",
)

# --- チャット内のタイトル・セクション文字サイズ統一 ＆ 右ドロワー用CSS ---
st.markdown(
    """
    <style>
    [data-testid="stChatMessageContent"] h1 {
        font-size: 1.45rem !important;
        font-weight: 700 !important;
        border-bottom: 2px solid #2ea043;
        padding-bottom: 0.25rem;
        margin-top: 0.4rem !important;
        margin-bottom: 0.75rem !important;
    }
    [data-testid="stChatMessageContent"] h2 {
        font-size: 1.18rem !important;
        font-weight: 700 !important;
        margin-top: 0.9rem !important;
        margin-bottom: 0.45rem !important;
    }
    [data-testid="stChatMessageContent"] h3 {
        font-size: 1.03rem !important;
        font-weight: 600 !important;
        margin-top: 0.65rem !important;
        margin-bottom: 0.3rem !important;
    }

    .st-key-floating_tree_open_btn {
        position: fixed !important;
        right: 0px !important;
        top: 92px !important;
        width: auto !important;
        z-index: 999990 !important;
    }
    .st-key-floating_tree_open_btn button {
        border-radius: 10px 0 0 10px !important;
        border: 1px solid #2ea043 !important;
        border-right: none !important;
        background: linear-gradient(135deg, #161b22 0%, #0d1117 100%) !important;
        color: #e6edf3 !important;
        padding: 0.55rem 0.85rem !important;
        box-shadow: -3px 4px 14px rgba(0, 0, 0, 0.45) !important;
        font-weight: 600 !important;
        letter-spacing: 0.03em !important;
    }
    .st-key-floating_tree_open_btn button:hover {
        background: #146c43 !important;
        color: #ffffff !important;
        border-color: #3fb950 !important;
    }

    .st-key-right_tree_drawer {
        position: sticky !important;
        top: 3.6rem !important;
        background-color: #0e1117 !important;
        border: 1px solid #30363d !important;
        border-radius: 12px !important;
        padding: 12px 14px 14px 14px !important;
        box-shadow: -4px 6px 20px rgba(0, 0, 0, 0.35) !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# =====================================================================
# 社員別チャット履歴の暗号化認証＆ディスク保存・読込ヘルパー
# =====================================================================
def _normalize_user_key(raw_name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|.\s]+', "_", raw_name.strip())
    return cleaned.lower().strip("_")


def _get_user_history_path(user_key: str) -> Path:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    return HISTORY_DIR / f"{user_key}.json"


def _hash_pin(pin: str, salt_hex: str) -> str:
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        pin.encode("utf-8"),
        bytes.fromhex(salt_hex),
        100_000,
    )
    return dk.hex()


def _to_json_safe(obj):
    """特殊なオブジェクトが含まれていても確実にJSON変換可能な基本型へ正規化する"""
    return json.loads(json.dumps(obj, ensure_ascii=False, default=str))


def _serialize_sessions(sessions: dict) -> dict:
    out = {}
    for sid, sdata in sessions.items():
        clean_msgs = []
        for m in sdata.get("messages", []):
            b64_imgs = []
            for img_bytes in m.get("images", []) or []:
                if isinstance(img_bytes, (bytes, bytearray)) and len(img_bytes) <= 500 * 1024:
                    b64_imgs.append(base64.b64encode(img_bytes).decode("ascii"))
            clean_msgs.append(
                {
                    "role": str(m.get("role", "user")),
                    "content": str(m.get("content", "")),
                    "files": [str(fn) for fn in (m.get("files") or [])],
                    "images_b64": b64_imgs,
                    "steps": [str(st_item) for st_item in (m.get("steps") or [])],
                    "engine": str(m.get("engine", "")),
                }
            )
        out[sid] = {
            "title": str(sdata.get("title", "新しいチャット")),
            "messages": clean_msgs,
            "invocations": _to_json_safe(sdata.get("invocations", [])),
        }
    return out


def _deserialize_sessions(raw_sessions: dict) -> dict:
    out = {}
    for sid, sdata in (raw_sessions or {}).items():
        restored_msgs = []
        for m in sdata.get("messages", []):
            imgs = []
            for b64 in m.get("images_b64", []) or []:
                try:
                    imgs.append(base64.b64decode(b64))
                except Exception:
                    pass
            restored_msgs.append(
                {
                    "role": m.get("role", "user"),
                    "content": m.get("content", ""),
                    "files": m.get("files", []),
                    "images": imgs,
                    "steps": m.get("steps", []),
                    "engine": m.get("engine", ""),
                }
            )
        out[sid] = {
            "title": sdata.get("title", "新しいチャット"),
            "messages": restored_msgs,
            "invocations": sdata.get("invocations", []),
            "needs_context_hydration": bool(restored_msgs),
        }
    return out


def authenticate_or_register_user(raw_name: str, pin: str) -> tuple[bool, str, dict | None]:
    user_key = _normalize_user_key(raw_name)
    if not user_key:
        return False, "お名前（または社員ID）を入力してください。", None
    if not pin:
        return False, "なりすまし防止のため、任意の暗証番号（数字など）を入力してください。", None

    fpath = _get_user_history_path(user_key)
    if not fpath.exists():
        salt_hex = secrets.token_hex(16)
        new_record = {
            "display_name": raw_name.strip(),
            "user_key": user_key,
            "auth": {"salt": salt_hex, "pin_hash": _hash_pin(pin, salt_hex)},
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "current_session_id": None,
            "sessions": {},
        }
        fpath.write_text(
            json.dumps(new_record, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        return True, f"✨ '{raw_name.strip()}' さんを新規登録しました！今後の会話は全自動で保存されます。", new_record

    try:
        record = json.loads(fpath.read_text(encoding="utf-8"))
    except Exception as e:
        return False, f"履歴ファイルの読み込みに失敗しました: {e}", None

    auth_info = record.get("auth") or {}
    salt_hex = auth_info.get("salt")
    saved_hash = auth_info.get("pin_hash")

    if not salt_hex or not saved_hash:
        new_salt = secrets.token_hex(16)
        record["auth"] = {"salt": new_salt, "pin_hash": _hash_pin(pin, new_salt)}
        fpath.write_text(
            json.dumps(record, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        return True, f"🔑 '{record.get('display_name', raw_name)}' さんの暗証番号を再設定しました！", record

    if not secrets.compare_digest(_hash_pin(pin, salt_hex), saved_hash):
        return False, "⚠️ 暗証番号が一致しません。", None

    return True, f"🔓 おかえりなさい、{record.get('display_name', raw_name.strip())} さん！前回の履歴を復元しました。", record


def save_current_user_history():
    """ログイン中の社員がいる場合、現在の全チャット履歴を確実にディスクへ書き込む"""
    user_key = st.session_state.get("logged_user_key")
    if not user_key:
        return
    fpath = _get_user_history_path(user_key)
    try:
        if fpath.exists():
            record = json.loads(fpath.read_text(encoding="utf-8"))
        else:
            record = {
                "display_name": st.session_state.get("logged_display_name", user_key),
                "user_key": user_key,
                "auth": st.session_state.get("logged_auth_backup", {}),
            }

        record["updated_at"] = datetime.now().isoformat(timespec="seconds")
        record["current_session_id"] = st.session_state.get("current_session_id")
        record["sessions"] = _serialize_sessions(st.session_state.get("sessions", {}))

        fpath.write_text(
            json.dumps(record, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        st.session_state.last_saved_at = datetime.now().strftime("%H:%M:%S")
        st.session_state.last_save_error = None
    except Exception as e:
        st.session_state.last_save_error = str(e)


# =====================================================================
# ランナー＆セッション初期化
# =====================================================================
if "event_loop" not in st.session_state:
    st.session_state.event_loop = asyncio.new_event_loop()

if "user_id" not in st.session_state:
    st.session_state.user_id = f"guest_{uuid.uuid4().hex[:8]}"

if "logged_user_key" not in st.session_state:
    st.session_state.logged_user_key = None
if "logged_display_name" not in st.session_state:
    st.session_state.logged_display_name = None
if "logged_auth_backup" not in st.session_state:
    st.session_state.logged_auth_backup = {}
if "last_saved_at" not in st.session_state:
    st.session_state.last_saved_at = None
if "last_save_error" not in st.session_state:
    st.session_state.last_save_error = None

if "created_adk_sessions" not in st.session_state:
    st.session_state.created_adk_sessions = set()

if "show_tree_drawer" not in st.session_state:
    st.session_state.show_tree_drawer = False

if "show_knowledge_layer" not in st.session_state:
    st.session_state.show_knowledge_layer = True

if "ai_engine" not in st.session_state:
    st.session_state.ai_engine = "Gemini"
if "copilot_conversation_ids" not in st.session_state:
    st.session_state.copilot_conversation_ids = {}
if "copilot_auth_error" not in st.session_state:
    st.session_state.copilot_auth_error = None


def _complete_copilot_sign_in() -> None:
    code = st.query_params.get("code")
    oauth_error = st.query_params.get("error")
    if not code and not oauth_error:
        return

    st.session_state.ai_engine = "Microsoft 365 Copilot"
    try:
        if oauth_error:
            description = st.query_params.get("error_description", oauth_error)
            raise ValueError(f"Microsoftサインインに失敗しました: {description}")

        state = st.query_params.get("state", "")
        st.session_state.copilot_token = copilot_client.exchange_authorization_code(
            code=code,
            wrapped_state=state,
        )
        st.session_state.ai_engine = "Microsoft 365 Copilot"
        st.session_state.copilot_auth_error = None
    except (OAuthError, requests.RequestException, ValueError) as exc:
        st.session_state.copilot_auth_error = str(exc)
    finally:
        st.session_state.pop("copilot_oauth_state", None)
        st.session_state.pop("copilot_code_verifier", None)
        st.session_state.pop("copilot_auth_url", None)
        st.query_params.clear()


_complete_copilot_sign_in()


def refresh_agents_and_runner(rebuild_runner: bool = False):
    agent_module._sync_root_sub_agents()
    if rebuild_runner or "runner" not in st.session_state:
        st.session_state.runner = InMemoryRunner(
            app=agent_module.app,
        )
        st.session_state.created_adk_sessions = set()


refresh_agents_and_runner()


def ensure_adk_session(session_id: str):
    pair = (st.session_state.user_id, session_id)
    if pair not in st.session_state.created_adk_sessions:
        st.session_state.event_loop.run_until_complete(
            st.session_state.runner.session_service.create_session(
                app_name="company_agent",
                user_id=st.session_state.user_id,
                session_id=session_id,
            )
        )
        st.session_state.created_adk_sessions.add(pair)


def create_new_chat_session() -> str:
    new_id = str(uuid.uuid4())
    ensure_adk_session(new_id)
    return new_id


if "sessions" not in st.session_state:
    first_id = create_new_chat_session()
    st.session_state.sessions = {
        first_id: {"title": "新しいチャット", "messages": [], "invocations": []}
    }
    st.session_state.current_session_id = first_id


# --- 共通書式ルール(common_rules.md) 編集モーダル ---
@st.dialog("📐 全エージェント共通：出力書式ルールの編集", width="large")
def open_common_rules_editor():
    st.caption(
        "ここに書いた書式ルール（`company_agent/common_rules.md`）は、**すべての専門サブエージェント＆総合受付に一括適用**されます。"
    )
    rules_path = agent_module.COMMON_RULES_PATH
    if not rules_path.exists():
        agent_module.load_common_rules()
    current_text = rules_path.read_text(encoding="utf-8")

    edited_text = st.text_area(
        "共通フォーマット・見出し・太字ルール（Markdown形式）",
        value=current_text,
        height=320,
    )
    if st.button("💾 保存して全エージェントに即時反映", type="primary", use_container_width=True):
        rules_path.write_text(edited_text.strip() + "\n", encoding="utf-8")
        refresh_agents_and_runner()
        st.toast("共通書式ルールを更新し、全エージェントに反映しました！")
        st.rerun()


# --- ツリーグラフ用データ構築 ---
def _extract_tool_meta(tool_obj) -> tuple[str, str]:
    t_name = getattr(tool_obj, "name", None) or getattr(tool_obj, "__name__", None) or str(tool_obj)
    desc = getattr(tool_obj, "description", None)
    if not desc:
        doc = (getattr(tool_obj, "__doc__", None) or "").strip()
        desc = doc.splitlines()[0] if doc else ""
    return t_name, desc


def build_tree_graph_data(invocation: dict | None, include_knowledge: bool = True) -> dict:
    root = agent_module.root_agent
    config_dir = BASE_DIR / "company_agent" / "sub_agents_config"
    knowledge_root = BASE_DIR / "company_agent" / "knowledge"
    shared_local_dir = BASE_DIR / "company_agent" / "shared_local_files"

    yaml_cfg_map = {}
    if config_dir.exists():
        for yf in sorted(config_dir.glob("*.yaml")):
            try:
                cfg = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
                if cfg.get("name"):
                    yaml_cfg_map[cfg["name"]] = cfg
            except Exception:
                continue

    active_nodes = set((invocation or {}).get("active_nodes", []))
    active_edge_set = {
        f"{src}->{dst}" for src, dst in (invocation or {}).get("active_edges", [])
    }
    tool_call_logs = (invocation or {}).get("tool_calls", [])

    nodes = []
    edges = []

    root_id = f"agent:{root.name}"
    nodes.append(
        {
            "id": root_id,
            "label": root.name,
            "kind": "agent",
            "layer": 0,
            "group_order": 0,
            "active": root_id in active_nodes,
            "title": "総合AIエージェント（総合受付）",
            "detail": (getattr(root, "description", "") or "").strip(),
            "sub_detail": (getattr(root, "instruction", "") or "").strip(),
            "files": [],
        }
    )

    sub_agents = list(getattr(root, "sub_agents", []) or [])
    yaml_subs = [sa for sa in sub_agents if sa.name != "agent_creator_support"]
    creator_subs = [sa for sa in sub_agents if sa.name == "agent_creator_support"]
    ordered_subs = [*yaml_subs, *creator_subs]

    tool_registry = {}
    knowledge_registry = {}

    for idx, sa in enumerate(ordered_subs):
        sa_id = f"agent:{sa.name}"
        cfg = yaml_cfg_map.get(sa.name, {})
        k_folder = cfg.get("knowledge_folder", "")
        nodes.append(
            {
                "id": sa_id,
                "label": sa.name,
                "kind": "agent",
                "layer": 1,
                "group_order": idx,
                "active": sa_id in active_nodes,
                "title": f"担当エージェント: {sa.name}",
                "detail": (getattr(sa, "description", "") or "").strip(),
                "sub_detail": (
                    (f"📁 ナレッジ箱: knowledge/{k_folder}\n\n" if k_folder else "")
                    + (getattr(sa, "instruction", "") or "").strip()
                ),
                "files": [],
            }
        )
        edge_key = f"{root_id}->{sa_id}"
        edges.append(
            {"source": root_id, "target": sa_id, "active": edge_key in active_edge_set}
        )

        for t in getattr(sa, "tools", []) or []:
            t_name, t_desc = _extract_tool_meta(t)
            t_id = f"tool:{t_name}"
            if t_name not in tool_registry:
                tool_registry[t_name] = {"desc": t_desc, "parent_indices": [], "users": []}
            tool_registry[t_name]["parent_indices"].append(idx)
            tool_registry[t_name]["users"].append(sa.name)

            t_edge_key = f"{sa_id}->{t_id}"
            edges.append(
                {"source": sa_id, "target": t_id, "active": t_edge_key in active_edge_set}
            )

        if k_folder:
            knowledge_registry.setdefault(k_folder, {"owners": [], "order_hints": []})
            knowledge_registry[k_folder]["owners"].append(sa.name)
            knowledge_registry[k_folder]["order_hints"].append(idx)

    sorted_tools = sorted(
        tool_registry.items(),
        key=lambda item: (
            sum(item[1]["parent_indices"]) / max(len(item[1]["parent_indices"]), 1),
            item[0],
        ),
    )
    for t_idx, (t_name, t_info) in enumerate(sorted_tools):
        t_id = f"tool:{t_name}"
        called_here = [
            f"・{c['agent']} が実行: args={json.dumps(c['args'], ensure_ascii=False, default=str)}"
            for c in tool_call_logs
            if c["tool"] == t_name
        ]
        nodes.append(
            {
                "id": t_id,
                "label": t_name,
                "kind": "tool",
                "layer": 2,
                "group_order": t_idx,
                "active": t_id in active_nodes,
                "title": f"ツール: {t_name}",
                "detail": t_info["desc"],
                "sub_detail": (
                    "【利用可能な担当AI】\n" + ", ".join(t_info["users"])
                    + ("\n\n【このターンでの実行記録】\n" + "\n".join(called_here) if called_here else "")
                ),
                "files": [],
            }
        )

    if include_knowledge:
        if knowledge_root.exists():
            for d in sorted(knowledge_root.iterdir()):
                if d.is_dir() and not d.name.startswith(("_", ".")):
                    knowledge_registry.setdefault(
                        d.name, {"owners": ["(未割当フォルダ)"], "order_hints": [50]}
                    )

        sorted_know = sorted(
            knowledge_registry.items(),
            key=lambda item: (
                sum(item[1]["order_hints"]) / max(len(item[1]["order_hints"]), 1),
                item[0],
            ),
        )

        for k_idx, (folder_name, k_info) in enumerate(sorted_know):
            k_id = f"know:{folder_name}"
            folder_path = knowledge_root / folder_name
            file_list = []
            if folder_path.exists():
                file_list = sorted(
                    [f.name for f in folder_path.iterdir() if f.is_file() and not f.name.startswith(".")]
                )

            nodes.append(
                {
                    "id": k_id,
                    "label": f"{folder_name} ({len(file_list)})",
                    "kind": "knowledge",
                    "layer": 3,
                    "group_order": k_idx,
                    "active": k_id in active_nodes,
                    "title": f"ナレッジ箱: knowledge/{folder_name}/",
                    "detail": f"担当AI: {', '.join(k_info['owners'])} ｜ 格納ファイル数: {len(file_list)} 件",
                    "sub_detail": "",
                    "files": file_list,
                }
            )

            for kn_tool in ("search_knowledge", "save_to_knowledge", "import_uploaded_files"):
                if kn_tool in tool_registry:
                    src_t = f"tool:{kn_tool}"
                    e_key = f"{src_t}->{k_id}"
                    edges.append(
                        {"source": src_t, "target": k_id, "active": e_key in active_edge_set}
                    )

        if "read_local_files" in tool_registry:
            shared_files = []
            if shared_local_dir.exists():
                shared_files = sorted(
                    [f.name for f in shared_local_dir.iterdir() if f.is_file() and not f.name.startswith(".")]
                )
            sh_id = "know:__shared_local__"
            nodes.append(
                {
                    "id": sh_id,
                    "label": f"shared_local_files ({len(shared_files)})",
                    "kind": "knowledge",
                    "layer": 3,
                    "group_order": len(sorted_know) + 1,
                    "active": sh_id in active_nodes,
                    "title": "共有ローカルフォルダ: shared_local_files/",
                    "detail": f"read_local_files 参照先 ｜ 格納ファイル数: {len(shared_files)} 件",
                    "sub_detail": "",
                    "files": shared_files,
                }
            )
            for l_tool in ("read_local_files", "import_uploaded_files"):
                if l_tool in tool_registry:
                    sh_edge = f"tool:{l_tool}->{sh_id}"
                    edges.append(
                        {
                            "source": f"tool:{l_tool}",
                            "target": sh_id,
                            "active": sh_edge in active_edge_set,
                        }
                    )

    return {"nodes": nodes, "edges": edges}


def render_interactive_tree_svg(graph_data: dict, height_px: int = 540):
    safe_json = json.dumps(graph_data, ensure_ascii=False, default=str).replace("</", "<\\/")

    html_code = f"""
    <!DOCTYPE html>
    <html lang="ja">
    <head>
    <meta charset="utf-8" />
    <style>
      * {{ box-sizing: border-box; user-select: none; font-family: "Segoe UI", "Meiryo", sans-serif; }}
      html, body {{
        margin: 0; padding: 0; width: 100%; height: 100%;
        background: #090b10; color: #e6edf3; overflow: hidden;
      }}
      #wrap {{
        position: relative; width: 100%; height: 100%;
        background: radial-gradient(circle at 50% 35%, #111622 0%, #090b10 75%);
        border: 1px solid #262c36; border-radius: 10px; overflow: hidden;
      }}
      #wrap:fullscreen {{ border-radius: 0; border: none; }}
      svg {{ width: 100%; height: 100%; cursor: grab; display: block; }}
      svg:active {{ cursor: grabbing; }}
      .toolbar {{
        position: absolute; top: 10px; right: 10px; display: flex; gap: 6px; z-index: 20;
      }}
      .tool-btn {{
        background: rgba(22, 27, 34, 0.88); color: #c9d1d9;
        border: 1px solid #30363d; border-radius: 6px;
        padding: 5px 9px; font-size: 13px; cursor: pointer;
        transition: all 0.15s ease;
      }}
      .tool-btn:hover {{ background: #2ea043; color: #fff; border-color: #3fb950; }}
      .legend {{
        position: absolute; top: 10px; left: 12px; display: flex; gap: 10px;
        font-size: 11px; color: #8b949e; pointer-events: none; z-index: 15;
        background: rgba(9, 11, 16, 0.72); padding: 4px 8px; border-radius: 6px;
      }}
      .dot {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }}
      #inspector {{
        position: absolute; left: 10px; right: 10px; bottom: 10px;
        max-height: 44%; overflow-y: auto;
        background: rgba(18, 23, 33, 0.96); border: 1px solid #3fb950;
        border-radius: 8px; padding: 10px 14px; font-size: 12px; line-height: 1.5;
        box-shadow: 0 -4px 18px rgba(0,0,0,0.6); display: none; z-index: 30;
        user-select: text;
      }}
      #inspector h4 {{ margin: 0 0 4px 0; font-size: 13px; color: #58a6ff; }}
      #inspector .close-ins {{
        float: right; cursor: pointer; color: #8b949e; font-size: 14px; padding: 0 4px;
      }}
      #inspector .close-ins:hover {{ color: #fff; }}
      .file-pill {{
        display: inline-block; background: #1f2937; border: 1px solid #374151;
        border-radius: 4px; padding: 2px 7px; margin: 2px 4px 2px 0; font-size: 11px; color: #e5e7eb;
      }}
      .node-group {{ cursor: pointer; }}
      .node-group:hover rect {{ filter: brightness(1.22); stroke-width: 2.2px; }}
    </style>
    </head>
    <body>
    <div id="wrap">
      <div class="legend">
        <span><i class="dot" style="background:#198754;border:1px solid #3fb950;"></i>実行・参照・取込パス</span>
        <span><i class="dot" style="background:#262b35;border:1px solid #525965;"></i>待機ノード</span>
        <span>🖱️ ホイール拡大 / ドラッグ移動 / ノードクリックで詳細</span>
      </div>
      <div class="toolbar">
        <button class="tool-btn" onclick="zoomBy(1.2)" title="拡大">＋</button>
        <button class="tool-btn" onclick="zoomBy(0.82)" title="縮小">－</button>
        <button class="tool-btn" onclick="fitToScreen()" title="全体表示にリセット">全体</button>
        <button class="tool-btn" onclick="toggleFull()" title="全画面切替">⛶</button>
      </div>
      <svg id="canvas">
        <defs>
          <marker id="arrow-idle" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
            <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#636c76"/>
          </marker>
          <marker id="arrow-active" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
            <path d="M 0 1 L 9.5 5 L 0 9 z" fill="#3fb950"/>
          </marker>
          <filter id="glow-green" x="-20%" y="-20%" width="140%" height="140%">
            <feDropShadow dx="0" dy="0" stdDeviation="4" flood-color="#2ea043" flood-opacity="0.65"/>
          </filter>
        </defs>
        <g id="viewport">
          <g id="edges-idle"></g>
          <g id="edges-active"></g>
          <g id="nodes-layer"></g>
        </g>
      </svg>
      <div id="inspector">
        <span class="close-ins" onclick="document.getElementById('inspector').style.display='none'">✖</span>
        <h4 id="ins-title"></h4>
        <div id="ins-detail" style="color:#d0d7de;margin-bottom:6px;"></div>
        <div id="ins-files"></div>
        <pre id="ins-sub" style="white-space:pre-wrap;background:#0d1117;padding:8px;border-radius:6px;border:1px solid #30363d;color:#8b949e;margin:6px 0 0 0;font-size:11px;display:none;"></pre>
      </div>
    </div>

    <script>
      const DATA = {safe_json};
      const svg = document.getElementById("canvas");
      const vp = document.getElementById("viewport");
      const gIdle = document.getElementById("edges-idle");
      const gActive = document.getElementById("edges-active");
      const gNodes = document.getElementById("nodes-layer");

      const ICONS = {{ agent: "🤖 ", tool: "🔧 ", knowledge: "📁 " }};
      const LAYER_Y = {{ 0: 60, 1: 185, 2: 320, 3: 455 }};
      const NODE_H = 34;

      const layers = {{}};
      DATA.nodes.forEach(n => {{
        if (!layers[n.layer]) layers[n.layer] = [];
        const charW = [...n.label].reduce((acc, ch) => acc + (ch.charCodeAt(0) > 255 ? 13 : 7.6), 0);
        n.w = Math.max(138, Math.min(270, Math.round(charW + 46)));
        n.h = NODE_H;
        layers[n.layer].push(n);
      }});

      const GAP_X = 22;
      let maxRowWidth = 800;
      Object.keys(layers).forEach(lk => {{
        const row = layers[lk];
        const totalW = row.reduce((s, n) => s + n.w, 0) + GAP_X * Math.max(0, row.length - 1);
        if (totalW > maxRowWidth) maxRowWidth = totalW;
      }});

      const posMap = {{}};
      Object.keys(layers).forEach(lk => {{
        const row = layers[lk];
        const totalW = row.reduce((s, n) => s + n.w, 0) + GAP_X * Math.max(0, row.length - 1);
        let curX = (maxRowWidth - totalW) / 2;
        const y = LAYER_Y[lk] || (60 + lk * 130);
        row.forEach(n => {{
          n.x = curX + n.w / 2;
          n.y = y;
          posMap[n.id] = n;
          curX += n.w + GAP_X;
        }});
      }});

      DATA.edges.forEach(e => {{
        const s = posMap[e.source];
        const t = posMap[e.target];
        if (!s || !t) return;
        const x1 = s.x, y1 = s.y + s.h / 2;
        const x2 = t.x, y2 = t.y - t.h / 2 - 2;
        const path = document.createElementNS("http://www.w3.org/2000/svg", "line");
        path.setAttribute("x1", x1);
        path.setAttribute("y1", y1);
        path.setAttribute("x2", x2);
        path.setAttribute("y2", y2);
        if (e.active) {{
          path.setAttribute("stroke", "#3fb950");
          path.setAttribute("stroke-width", "2.4");
          path.setAttribute("marker-end", "url(#arrow-active)");
          gActive.appendChild(path);
        }} else {{
          path.setAttribute("stroke", "#586069");
          path.setAttribute("stroke-width", "1.15");
          path.setAttribute("stroke-opacity", "0.62");
          path.setAttribute("marker-end", "url(#arrow-idle)");
          gIdle.appendChild(path);
        }}
      }});

      DATA.nodes.forEach(n => {{
        const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
        g.setAttribute("class", "node-group");
        g.setAttribute("transform", `translate(${{n.x - n.w / 2}}, ${{n.y - n.h / 2}})`);

        const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        rect.setAttribute("width", n.w);
        rect.setAttribute("height", n.h);
        rect.setAttribute("rx", n.kind === "knowledge" ? "8" : "16");

        if (n.active) {{
          rect.setAttribute("fill", "#146c43");
          rect.setAttribute("stroke", "#3fb950");
          rect.setAttribute("stroke-width", "1.9");
          rect.setAttribute("filter", "url(#glow-green)");
        }} else if (n.kind === "knowledge") {{
          rect.setAttribute("fill", "#1d2432");
          rect.setAttribute("stroke", "#4b5563");
          rect.setAttribute("stroke-width", "1.2");
          rect.setAttribute("stroke-dasharray", "4,2");
        }} else {{
          rect.setAttribute("fill", "#262b33");
          rect.setAttribute("stroke", "#484f58");
          rect.setAttribute("stroke-width", "1.2");
        }}

        const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
        text.setAttribute("x", n.w / 2);
        text.setAttribute("y", n.h / 2 + 4.5);
        text.setAttribute("text-anchor", "middle");
        text.setAttribute("font-size", "12.5");
        text.setAttribute("font-weight", n.active ? "600" : "500");
        text.setAttribute("fill", n.active ? "#ffffff" : "#c9d1d9");
        const disp = n.label.length > 27 ? n.label.slice(0, 26) + "…" : n.label;
        text.textContent = (ICONS[n.kind] || "") + disp;

        g.appendChild(rect);
        g.appendChild(text);
        g.addEventListener("click", (ev) => {{
          ev.stopPropagation();
          showInspector(n);
        }});
        gNodes.appendChild(g);
      }});

      function showInspector(n) {{
        document.getElementById("ins-title").textContent = (ICONS[n.kind] || "") + n.title;
        document.getElementById("ins-detail").textContent = n.detail || "";
        const filesDiv = document.getElementById("ins-files");
        filesDiv.innerHTML = "";
        if (n.files && n.files.length > 0) {{
          const header = document.createElement("div");
          header.style.cssText = "color:#3fb950;font-weight:600;margin:4px 0;";
          header.textContent = "📄 格納されているナレッジファイル一覧:";
          filesDiv.appendChild(header);
          n.files.forEach(fn => {{
            const sp = document.createElement("span");
            sp.className = "file-pill";
            sp.textContent = fn;
            filesDiv.appendChild(sp);
          }});
        }} else if (n.kind === "knowledge") {{
          filesDiv.innerHTML = "<span style='color:#8b949e;'>（まだファイルは格納されていません）</span>";
        }}
        const pre = document.getElementById("ins-sub");
        if (n.sub_detail) {{
          pre.style.display = "block";
          pre.textContent = n.sub_detail;
        }} else {{
          pre.style.display = "none";
        }}
        document.getElementById("inspector").style.display = "block";
      }}

      svg.addEventListener("click", () => {{
        document.getElementById("inspector").style.display = "none";
      }});

      let scale = 1, tx = 0, ty = 0, dragging = false, startX = 0, startY = 0;
      function applyTransform() {{
        vp.setAttribute("transform", `translate(${{tx}}, ${{ty}}) scale(${{scale}})`);
      }}

      function fitToScreen() {{
        const rect = svg.getBoundingClientRect();
        const maxLayer = Math.max(...DATA.nodes.map(n => n.layer), 2);
        const graphH = (LAYER_Y[maxLayer] || 450) + 70;
        const graphW = maxRowWidth + 80;
        scale = Math.min(rect.width / graphW, rect.height / graphH, 1.05);
        scale = Math.max(scale, 0.28);
        tx = (rect.width - maxRowWidth * scale) / 2;
        ty = Math.max(18, (rect.height - graphH * scale) / 2);
        applyTransform();
      }}

      function zoomBy(factor) {{
        const rect = svg.getBoundingClientRect();
        const cx = rect.width / 2, cy = rect.height / 2;
        const newScale = Math.min(2.6, Math.max(0.2, scale * factor));
        tx = cx - (cx - tx) * (newScale / scale);
        ty = cy - (cy - ty) * (newScale / scale);
        scale = newScale;
        applyTransform();
      }}

      svg.addEventListener("wheel", (e) => {{
        e.preventDefault();
        const rect = svg.getBoundingClientRect();
        const mx = e.clientX - rect.left;
        const my = e.clientY - rect.top;
        const factor = e.deltaY < 0 ? 1.12 : 0.89;
        const newScale = Math.min(2.8, Math.max(0.2, scale * factor));
        tx = mx - (mx - tx) * (newScale / scale);
        ty = my - (my - ty) * (newScale / scale);
        scale = newScale;
        applyTransform();
      }}, {{ passive: false }});

      svg.addEventListener("mousedown", (e) => {{
        dragging = true;
        startX = e.clientX - tx;
        startY = e.clientY - ty;
      }});
      window.addEventListener("mousemove", (e) => {{
        if (!dragging) return;
        tx = e.clientX - startX;
        ty = e.clientY - startY;
        applyTransform();
      }});
      window.addEventListener("mouseup", () => {{ dragging = false; }});

      function toggleFull() {{
        const wrap = document.getElementById("wrap");
        if (!document.fullscreenElement) {{
          wrap.requestFullscreen().then(() => setTimeout(fitToScreen, 180)).catch(() => {{}});
        }} else {{
          document.exitFullscreen();
        }}
      }}
      document.addEventListener("fullscreenchange", () => setTimeout(fitToScreen, 180));
      window.addEventListener("resize", fitToScreen);
      setTimeout(fitToScreen, 60);
    </script>
    </body>
    </html>
    """
    components.html(html_code, height=height_px, scrolling=False)


@st.dialog("🕸️ エージェント＆ナレッジ ツリーグラフ（拡大表示）", width="large")
def open_tree_modal(graph_data: dict, inv_label: str):
    st.caption(f"表示中の実行履歴: **{inv_label}** （ノードをクリックすると設定・ナレッジ内ファイルを表示）")
    render_interactive_tree_svg(graph_data, height_px=680)


# --- 添付ファイルをGeminiが読める形式(Part)に変換する関数 ---
def convert_uploaded_file_to_part(uploaded_file) -> types.Part:
    raw_bytes = uploaded_file.getvalue()
    fname = uploaded_file.name
    suffix = Path(fname).suffix.lower()
    guessed_mime, _ = mimetypes.guess_type(fname)
    mime = uploaded_file.type or guessed_mime or ""

    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp") or mime.startswith("image/"):
        actual_mime = mime if mime.startswith("image/") else "image/png"
        return types.Part.from_bytes(data=raw_bytes, mime_type=actual_mime)

    if suffix == ".pdf" or mime == "application/pdf":
        return types.Part.from_bytes(data=raw_bytes, mime_type="application/pdf")

    if suffix in (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".mp4", ".webm", ".mov") or mime.startswith(
        ("audio/", "video/")
    ):
        actual_mime = mime or ("audio/mp3" if suffix == ".mp3" else "video/mp4")
        return types.Part.from_bytes(data=raw_bytes, mime_type=actual_mime)

    extracted = extract_any_bytes_text(fname, raw_bytes)
    if len(extracted) > 40000:
        extracted = extracted[:40000] + "\n...(※データが大きいため先頭40,000文字を抜粋)"
    return types.Part(text=f"【添付ファイル: {fname}】\n{extracted}")


# =====================================================================
# 左サイドバー（社員別ログイン・自動保存インジケーター・履歴管理）
# =====================================================================
with st.sidebar:
    st.title("🏢 総合AIメニュー")

    st.subheader("🔎 検索・診断エンジン")
    st.radio(
        "回答に使用するAI",
        options=("Gemini", "Microsoft 365 Copilot", "Microsoft Work IQ"),
        key="ai_engine",
    )
    if st.session_state.ai_engine == "Microsoft 365 Copilot":
        if not copilot_client.is_configured():
            st.warning(
                "Copilot接続にはcompany_agent/.envのTenant ID、Client ID、"
                "Client Secretの設定が必要です。"
            )
        elif st.session_state.get("copilot_token"):
            st.success("Microsoft 365 Copilotにサインイン済み")
            if st.button("Microsoftサインインを解除", use_container_width=True):
                st.session_state.pop("copilot_token", None)
                st.session_state.copilot_conversation_ids.clear()
                st.rerun()
        else:
            st.caption("Microsoft 365 Copilot Chat API（プレビュー）を利用します。")
            if st.button("Microsoft 365 Copilotにサインイン", use_container_width=True):
                try:
                    auth_url, _ = (
                        copilot_client.create_authorization_request()
                    )
                    st.session_state.copilot_auth_url = auth_url
                    st.session_state.copilot_auth_error = None
                except copilot_client.CopilotConfigurationError as exc:
                    st.session_state.copilot_auth_error = str(exc)

            if st.session_state.get("copilot_auth_url"):
                st.link_button(
                    "Microsoftで認証を続ける",
                    st.session_state.copilot_auth_url,
                    use_container_width=True,
                )

        if st.session_state.copilot_auth_error:
            st.error(f"Copilot認証エラー: {st.session_state.copilot_auth_error}")
    elif st.session_state.ai_engine == "Microsoft Work IQ":
        if workiq_client.is_configured():
            st.caption("Microsoft Work IQ CLIを使ってMicrosoft 365の情報を検索します。")
        else:
            st.warning(
                "Work IQを利用するにはNode.jsとMicrosoft Work IQ CLIが必要です。"
                "詳細はcompany_agent/COPILOT_SETUP.mdを確認してください。"
            )

    if st.session_state.logged_user_key:
        st.success(f"🟢 **{st.session_state.logged_display_name}** さん（自動保存ON）")
        saved_count = sum(1 for s in st.session_state.sessions.values() if s.get("messages"))
        if st.session_state.last_save_error:
            st.error(f"保存エラー: {st.session_state.last_save_error}")
        elif st.session_state.last_saved_at:
            st.caption(f"💾 自動保存済み: {st.session_state.last_saved_at}（保存履歴 {saved_count} 件）")

        if st.button("🚪 ログアウト（ゲストへ戻る）", use_container_width=True):
            save_current_user_history()
            st.session_state.logged_user_key = None
            st.session_state.logged_display_name = None
            st.session_state.logged_auth_backup = {}
            st.session_state.last_saved_at = None
            st.session_state.user_id = f"guest_{uuid.uuid4().hex[:8]}"
            fresh_id = create_new_chat_session()
            st.session_state.sessions = {
                fresh_id: {"title": "新しいチャット", "messages": [], "invocations": []}
            }
            st.session_state.current_session_id = fresh_id
            st.query_params.clear()
            st.rerun()
    else:
        st.info("👤 **ゲスト利用中**（一時利用・保存なし）")
        url_prefill_name = st.query_params.get("user", "")
        with st.expander("🔐 社員ログイン（履歴の保存・引継ぎ）", expanded=bool(url_prefill_name)):
            st.caption("名前と暗証番号を入れて下のボタンを押すと、以降の会話はすべて自動保存されます。")
            with st.form("employee_login_form", clear_on_submit=False):
                inp_name = st.text_input("お名前 / 社員ID", value=url_prefill_name, placeholder="例: kawamura")
                inp_pin = st.text_input("暗証番号（任意の数字等）", type="password", placeholder="例: 1234")
                keep_name_in_url = st.checkbox("次回用に名前だけURLに残す（番号は残しません）", value=False)
                login_submitted = st.form_submit_button("🔓 履歴読込 / 新規登録", use_container_width=True)

            if login_submitted:
                ok, msg, record = authenticate_or_register_user(inp_name, inp_pin)
                if not ok:
                    st.error(msg)
                else:
                    guest_non_empty = {
                        sid: sdata
                        for sid, sdata in st.session_state.sessions.items()
                        if sdata.get("messages")
                    }

                    st.session_state.logged_user_key = record["user_key"]
                    st.session_state.logged_display_name = record["display_name"]
                    st.session_state.logged_auth_backup = record.get("auth", {})
                    st.session_state.user_id = f"emp_{record['user_key']}"

                    restored = _deserialize_sessions(record.get("sessions", {}))
                    restored.update(guest_non_empty)

                    if not restored:
                        first_emp_sid = create_new_chat_session()
                        restored = {
                            first_emp_sid: {"title": "新しいチャット", "messages": [], "invocations": []}
                        }
                        target_sid = first_emp_sid
                    else:
                        for sid in restored:
                            ensure_adk_session(sid)
                        saved_curr = record.get("current_session_id")
                        if guest_non_empty:
                            target_sid = list(guest_non_empty.keys())[-1]
                        elif saved_curr in restored:
                            target_sid = saved_curr
                        else:
                            target_sid = list(restored.keys())[-1]

                    st.session_state.sessions = restored
                    st.session_state.current_session_id = target_sid
                    save_current_user_history()

                    st.query_params.clear()
                    if keep_name_in_url:
                        st.query_params["user"] = record["display_name"]

                    st.toast(msg)
                    st.rerun()

    if st.button("➕ 新しいチャットを始める", use_container_width=True, type="primary"):
        new_id = create_new_chat_session()
        st.session_state.sessions[new_id] = {
            "title": "新しいチャット",
            "messages": [],
            "invocations": [],
        }
        st.session_state.current_session_id = new_id
        save_current_user_history()
        st.rerun()

    drawer_btn_label = (
        "▶ 右側のツリーグラフを隠す"
        if st.session_state.show_tree_drawer
        else "◀ 🕸️ ツリーグラフを表示"
    )
    if st.button(drawer_btn_label, use_container_width=True):
        st.session_state.show_tree_drawer = not st.session_state.show_tree_drawer
        st.rerun()

    if st.button("📐 共通書式ルールを編集", use_container_width=True):
        open_common_rules_editor()

    st.download_button(
        label="📥 運用マニュアル (.docx) をDL",
        data=generate_system_manual_docx(),
        file_name="社内総合AIエージェント_運用マニュアル.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        use_container_width=True,
    )

    st.divider()
    st.subheader("💬 チャット履歴")
    for sid, sdata in list(st.session_state.sessions.items())[::-1]:
        is_current = sid == st.session_state.current_session_id
        prefix = "🟢 " if is_current else "⚪ "
        msg_cnt = len(sdata.get("messages", []))
        cnt_suffix = f" ({msg_cnt})" if msg_cnt > 0 else ""
        c_sel, c_del = st.columns([5, 1])
        if c_sel.button(
            f"{prefix}{sdata['title']}{cnt_suffix}",
            key=f"sess_{sid}",
            use_container_width=True,
        ):
            ensure_adk_session(sid)
            st.session_state.current_session_id = sid
            save_current_user_history()
            st.rerun()
        if c_del.button("🗑️", key=f"del_{sid}", help="このチャット履歴を削除します"):
            st.session_state.sessions.pop(sid, None)
            if not st.session_state.sessions:
                fallback_id = create_new_chat_session()
                st.session_state.sessions[fallback_id] = {
                    "title": "新しいチャット",
                    "messages": [],
                    "invocations": [],
                }
                st.session_state.current_session_id = fallback_id
            elif st.session_state.current_session_id == sid:
                st.session_state.current_session_id = list(st.session_state.sessions.keys())[-1]
            save_current_user_history()
            st.rerun()

    st.divider()
    col1, col2 = st.columns([3, 1])
    col1.subheader("🤖 稼働中の担当AI")
    if col2.button("🔄", help="フォルダに追加・変更されたエージェント構成と共通書式を再読み込みします"):
        refresh_agents_and_runner()
        st.toast("最新のエージェント構成・共通書式を反映しました！")
        st.rerun()

    config_dir = BASE_DIR / "company_agent" / "sub_agents_config"
    if config_dir.exists():
        yaml_files = sorted(config_dir.glob("*.yaml"))
        if not yaml_files:
            st.caption("登録されている担当AIはありません")
        for yf in yaml_files:
            cfg = yaml.safe_load(yf.read_text(encoding="utf-8"))
            with st.expander(f"📌 {cfg.get('name', yf.stem)}"):
                st.write(cfg.get("description", ""))
                st.caption(f"📁 ナレッジ箱: `knowledge/{cfg.get('knowledge_folder', '-')}`")


# --- 右端フローティング展開タブボタン ---
if not st.session_state.show_tree_drawer:
    with st.container(key="floating_tree_open_btn"):
        if st.button("◀ 🕸️ ツリー表示", help="エージェント＆ナレッジのツリーグラフを右側に表示します"):
            st.session_state.show_tree_drawer = True
            st.rerun()

submission = st.chat_input(
    "質問や依頼を入力（左の「＋」から全形式ファイルを添付し「最適なナレッジに取り込んで」と指示も可能）",
    accept_file="multiple",
)

current_id = st.session_state.current_session_id
ensure_adk_session(current_id)
current_sess = st.session_state.sessions[current_id]
current_sess.setdefault("invocations", [])

if st.session_state.show_tree_drawer:
    chat_col, tree_col = st.columns([5.5, 4.5], gap="medium")
else:
    chat_col = st.container()
    tree_col = None

# ================= 左（メイン）：チャットエリア =================
with chat_col:
    st.header("💁 社内総合AIエージェント（総合受付）")
    
    # ★ ここを追加：タイトルのすぐ下に小さく控えめなグレー文字で現在稼働中のモデル名を表示
    engine_detail = (
        f" ({agent_module.MODEL_NAME})"
        if st.session_state.ai_engine == "Gemini"
        else ""
    )
    st.markdown(
        f'<div style="font-size: 0.75rem; color: rgba(128, 134, 139, 0.88); '
        f'margin-top: -14px; margin-bottom: 8px; letter-spacing: 0.03em;">'
        f'利用エンジン: {st.session_state.ai_engine}{engine_detail}</div>',
        unsafe_allow_html=True,
    )

    st.caption(
        "左の「＋」からあらゆる形式のファイルを添付できます。"
        "入れる場所に迷う場合は **「このファイルはどこに入れるのが最適か判断して、そのナレッジに取り込んで」** と入力してください。"
    )

    for msg in current_sess["messages"]:
        with st.chat_message(msg["role"]):
            if msg["role"] == "assistant" and msg.get("engine"):
                st.caption(f"回答エンジン: {msg['engine']}")
            if msg.get("files"):
                st.caption("📎 添付ファイル: " + " / ".join(f"`{fn}`" for fn in msg["files"]))
            if msg.get("images"):
                st.image(msg["images"], width=260)
            if msg.get("steps"):
                with st.expander("🔍 振り分け・実行ログを見る", expanded=False):
                    for step in msg["steps"]:
                        st.markdown(step)
            st.markdown(msg["content"])

    if submission:
        user_text = submission.text.strip()
        uploaded_files = submission.files or []
        display_text = user_text if user_text else "添付したファイルの内容を確認して要約してください。"

        if uploaded_files:
            save_staged_uploads(uploaded_files)

        if current_sess["title"] == "新しいチャット":
            title_src = user_text or (uploaded_files[0].name if uploaded_files else "新しいチャット")
            current_sess["title"] = title_src[:16] + ("..." if len(title_src) > 16 else "")

        file_names = [f.name for f in uploaded_files]
        image_previews = [
            f.getvalue()
            for f in uploaded_files
            if Path(f.name).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
        ]

        prior_context_prefix = ""
        if current_sess.get("needs_context_hydration") and current_sess["messages"]:
            recent_logs = current_sess["messages"][-10:]
            transcript = "\n".join(
                f"{'ユーザー' if m['role'] == 'user' else 'AI'}: {m['content'][:800]}"
                for m in recent_logs
            )
            prior_context_prefix = (
                f"【※前回までの会話履歴（引き継ぎコンテキスト）】\n{transcript}\n"
                f"---\n【今回のユーザーからの発言】\n"
            )
            current_sess["needs_context_hydration"] = False

        current_sess["messages"].append(
            {
                "role": "user",
                "content": display_text,
                "files": file_names,
                "images": image_previews,
            }
        )
        # ユーザー発言時点でも先に一度ディスクへ保存
        save_current_user_history()

        with st.chat_message("user"):
            if file_names:
                st.caption("📎 添付ファイル: " + " / ".join(f"`{fn}`" for fn in file_names))
            if image_previews:
                st.image(image_previews, width=260)
            st.markdown(display_text)

        message_parts = []
        for uf in uploaded_files:
            try:
                message_parts.append(convert_uploaded_file_to_part(uf))
            except Exception as e:
                message_parts.append(types.Part(text=f"【添付ファイル読込エラー ({uf.name}): {e}】"))

        file_note = (
            "（今回チャットに添付されたファイル名: "
            + ", ".join(file_names)
            + " ※ナレッジへ原本保存を求められた場合は `import_uploaded_files` を使用可能）\n"
            if file_names
            else ""
        )
        message_parts.append(types.Part(text=prior_context_prefix + file_note + display_text))

        with st.chat_message("assistant"):
            engine = st.session_state.ai_engine
            st.caption(f"回答エンジン: {engine}")
            steps_log = []
            final_chunks = []

            root_name = agent_module.root_agent.name
            sub_names = {sa.name for sa in getattr(agent_module.root_agent, "sub_agents", [])}
            active_nodes = {f"agent:{root_name}"}
            active_edges = set()
            tool_calls_record = []

            async def _run_turn():
                user_msg = types.Content(role="user", parts=message_parts)
                async for event in st.session_state.runner.run_async(
                    user_id=st.session_state.user_id,
                    session_id=current_id,
                    new_message=user_msg,
                ):
                    author = getattr(event, "author", "agent")
                    if author and author != "user":
                        active_nodes.add(f"agent:{author}")
                        if author in sub_names:
                            active_edges.add((f"agent:{root_name}", f"agent:{author}"))

                    if event.content and event.content.parts:
                        for part in event.content.parts:
                            fc = getattr(part, "function_call", None)
                            if fc:
                                fc_args = _to_json_safe(dict(fc.args or {}))
                                if fc.name == "transfer_to_agent":
                                    target = fc_args.get("agent_name", "")
                                    if target:
                                        active_nodes.add(f"agent:{target}")
                                        active_edges.add((f"agent:{author}", f"agent:{target}"))
                                    steps_log.append(
                                        f"🔀 **{author}** ──▶ **{target}** へ担当を振り分け"
                                    )
                                else:
                                    t_node = f"tool:{fc.name}"
                                    active_nodes.add(t_node)
                                    active_edges.add((f"agent:{author}", t_node))
                                    tool_calls_record.append(
                                        {"agent": author, "tool": fc.name, "args": fc_args}
                                    )

                                    folder_arg = fc_args.get("knowledge_folder") or fc_args.get(
                                        "folder_name"
                                    )
                                    if folder_arg == "shared_local_files" or fc.name == "read_local_files":
                                        sh_node = "know:__shared_local__"
                                        active_nodes.add(sh_node)
                                        active_edges.add((t_node, sh_node))
                                    elif folder_arg and fc.name in (
                                        "search_knowledge",
                                        "save_to_knowledge",
                                        "import_uploaded_files",
                                        "register_or_update_sub_agent",
                                    ):
                                        k_node = f"know:{folder_arg}"
                                        active_nodes.add(k_node)
                                        active_edges.add((t_node, k_node))

                                    steps_log.append(
                                        f"🔧 **{author}** がツール `{fc.name}` を実行"
                                    )

                    if event.is_final_response() and event.content and event.content.parts:
                        texts = [p.text for p in event.content.parts if getattr(p, "text", None)]
                        if texts:
                            final_chunks.append("\n".join(texts))
                            steps_log.append(f"✅ **{author}** が回答を作成完了")

            with st.spinner(f"{engine}で検索・診断を実行しています..."):
                if engine == "Microsoft 365 Copilot":
                    try:
                        if uploaded_files:
                            raise copilot_client.CopilotConfigurationError(
                                "Microsoft 365 Copilot Chat APIは添付ファイルに対応していません。"
                                "添付ファイルを使う場合はGeminiに切り替えてください。"
                            )
                        token = st.session_state.get("copilot_token")
                        if not token:
                            raise copilot_client.CopilotConfigurationError(
                                "サイドバーからMicrosoft 365 Copilotにサインインしてください。"
                            )
                        access_token, refreshed_token = (
                            copilot_client.get_valid_access_token(token)
                        )
                        st.session_state.copilot_token = refreshed_token
                        answer_text, conversation_id = copilot_client.chat(
                            display_text,
                            access_token,
                            st.session_state.copilot_conversation_ids.get(current_id),
                        )
                        st.session_state.copilot_conversation_ids[current_id] = (
                            conversation_id
                        )
                        steps_log.append("✅ Microsoft 365 Copilot Chat APIが回答を作成")
                    except (
                        OAuthError,
                        requests.RequestException,
                        copilot_client.CopilotApiError,
                        copilot_client.CopilotConfigurationError,
                    ) as exc:
                        answer_text = f"⚠️ Microsoft 365 Copilotを利用できません: {exc}"
                        steps_log.append("⚠️ Microsoft 365 Copilotの処理に失敗")
                elif engine == "Microsoft Work IQ":
                    try:
                        if uploaded_files:
                            raise workiq_client.WorkIQError(
                                "Work IQにはこのアプリからファイルを添付できません。"
                                "Microsoft 365上のデータを指定して質問してください。"
                            )
                        answer_text = workiq_client.ask(display_text)
                        steps_log.append("✅ Microsoft Work IQが回答を作成")
                    except workiq_client.WorkIQConfigurationError as exc:
                        answer_text = f"⚠️ Microsoft Work IQを利用できません: {exc}"
                        steps_log.append("⚠️ Microsoft Work IQの設定を確認してください")
                    except workiq_client.WorkIQError as exc:
                        answer_text = f"⚠️ Microsoft Work IQを利用できません: {exc}"
                        steps_log.append("⚠️ Microsoft Work IQの処理に失敗")
                else:
                    try:
                        st.session_state.event_loop.run_until_complete(_run_turn())
                        answer_text = (
                            "\n\n".join(final_chunks) if final_chunks else "処理が完了しました。"
                        )
                    except Exception as e:
                        answer_text = f"⚠️ エラーが発生しました: `{e}`\n\n左メニューの「➕ 新しいチャットを始める」から再度お試しください。"

            current_sess["messages"].append(
                {
                    "role": "assistant",
                    "content": answer_text,
                    "steps": steps_log,
                    "engine": engine,
                }
            )

            inv_num = len(current_sess["invocations"]) + 1
            short_prompt = display_text.replace("\n", " ")[:18] + (
                "…" if len(display_text) > 18 else ""
            )
            inv_label = f"#{inv_num} ({short_prompt})"
            current_sess["invocations"].append(
                {
                    "label": inv_label,
                    "active_nodes": list(active_nodes),
                    "active_edges": [list(edge) for edge in active_edges],
                    "tool_calls": tool_calls_record,
                }
            )
            st.session_state[f"inv_select_{current_id}"] = inv_label

            # ★ 回答完了時に確実に自動保存！
            save_current_user_history()

            if any(
                kw in s
                for s in steps_log
                for kw in (
                    "register_or_update_sub_agent",
                    "delete_sub_agent",
                    "merge_sub_agents",
                    "import_uploaded_files",
                    "save_to_knowledge",
                )
            ):
                refresh_agents_and_runner()

            # ★ 左メニューの履歴タイトル・件数・保存時刻を即座に最新化する
            st.rerun()


# ================= 右（ドロワー展開時のみ）：ツリーグラフパネル =================
if tree_col is not None:
    with tree_col:
        with st.container(key="right_tree_drawer"):
            h_col1, h_col2, h_col3 = st.columns([5.2, 2.2, 2.2])
            h_col1.markdown("##### 🕸️ 実行＆ナレッジ ツリー")

            inv_list = current_sess["invocations"]
            if inv_list:
                inv_options = [inv["label"] for inv in inv_list]
                sel_key = f"inv_select_{current_id}"
                if st.session_state.get(sel_key) not in inv_options:
                    st.session_state[sel_key] = inv_options[-1]
                selected_label = st.selectbox(
                    "Invocation:",
                    options=inv_options,
                    key=sel_key,
                )
                selected_inv = next(
                    (inv for inv in inv_list if inv["label"] == selected_label), inv_list[-1]
                )
            else:
                selected_label = "#0 (待機中・全体構成)"
                st.selectbox("Invocation:", options=[selected_label], disabled=True)
                selected_inv = None

            include_know = st.toggle(
                "📁 ナレッジ箱・共有ファイル階層も表示",
                key="show_knowledge_layer",
            )

            graph_payload = build_tree_graph_data(
                invocation=selected_inv,
                include_knowledge=include_know,
            )

            if h_col2.button("🔍 拡大", use_container_width=True, help="大きな画面でツリーを確認します"):
                open_tree_modal(graph_payload, selected_label)

            if h_col3.button("▶ 隠す", use_container_width=True, help="パネルを右端へ収納します"):
                st.session_state.show_tree_drawer = False
                st.rerun()

            render_interactive_tree_svg(graph_payload, height_px=520)