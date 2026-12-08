# ui_app.py（完全日本語・社内LAN共有対応チャットポータル）
import asyncio
import uuid
from pathlib import Path
import yaml
import streamlit as st
from dotenv import load_dotenv

# 1. APIキー(.env)をエージェント読み込みより先にセットする
BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / "company_agent" / ".env", override=True)

from google.adk.runners import InMemoryRunner
from google.genai import types
import company_agent.agent as agent_module

st.set_page_config(
    page_title="社内総合AIエージェント",
    page_icon="🏢",
    layout="wide",
)

# --- ブラウザ（利用者）ごとの専用ランナーとセッション初期化 ---
if "event_loop" not in st.session_state:
    st.session_state.event_loop = asyncio.new_event_loop()

if "user_id" not in st.session_state:
    st.session_state.user_id = f"user_{uuid.uuid4().hex[:8]}"


def refresh_agents_and_runner(rebuild_runner: bool = False):
    """最新のYAML構成をメモリ上のroot_agentへ同期する"""
    agent_module._sync_root_sub_agents()
    if rebuild_runner or "runner" not in st.session_state:
        st.session_state.runner = InMemoryRunner(
            agent=agent_module.root_agent,
            app_name="company_agent",
        )


refresh_agents_and_runner()


def create_new_chat_session() -> str:
    """新しいチャットセッションを作成してIDを返す"""
    new_id = str(uuid.uuid4())
    st.session_state.event_loop.run_until_complete(
        st.session_state.runner.session_service.create_session(
            app_name="company_agent",
            user_id=st.session_state.user_id,
            session_id=new_id,
        )
    )
    return new_id


if "sessions" not in st.session_state:
    first_id = create_new_chat_session()
    st.session_state.sessions = {first_id: {"title": "新しいチャット", "messages": []}}
    st.session_state.current_session_id = first_id


# --- 左サイドバー（完全日本語メニュー） ---
with st.sidebar:
    st.title("🏢 総合AIメニュー")

    if st.button("➕ 新しいチャットを始める", use_container_width=True, type="primary"):
        new_id = create_new_chat_session()
        st.session_state.sessions[new_id] = {"title": "新しいチャット", "messages": []}
        st.session_state.current_session_id = new_id
        st.rerun()

    st.divider()
    st.subheader("💬 チャット履歴")
    for sid, sdata in list(st.session_state.sessions.items())[::-1]:
        is_current = sid == st.session_state.current_session_id
        prefix = "🟢 " if is_current else "⚪ "
        if st.button(f"{prefix}{sdata['title']}", key=f"sess_{sid}", use_container_width=True):
            st.session_state.current_session_id = sid
            st.rerun()

    st.divider()
    col1, col2 = st.columns([3, 1])
    col1.subheader("🤖 稼働中の担当AI")
    if col2.button("🔄", help="フォルダに追加・変更されたエージェント構成を再読み込みします"):
        refresh_agents_and_runner()
        st.toast("最新のエージェント構成を反映しました！")
        st.rerun()

    # 現在登録されているサブエージェント一覧をカード表示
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


# --- メイン画面（チャットエリア） ---
st.header("💁 社内総合AIエージェント（総合受付）")
st.caption(
    "質問や業務依頼を入力すると、総合受付が自動的に最適な専門エージェントへ振り分けて回答します。"
    "担当が存在しない分野の新規作成・統合・ナレッジ保存もチャットから指示できます。"
)

current_id = st.session_state.current_session_id
current_sess = st.session_state.sessions[current_id]

# これまでの会話ログを描画
for msg in current_sess["messages"]:
    with st.chat_message(msg["role"]):
        if msg.get("steps"):
            with st.expander("🔍 振り分け・実行ログを見る", expanded=False):
                for step in msg["steps"]:
                    st.markdown(step)
        st.markdown(msg["content"])

# チャット入力欄
prompt = st.chat_input(
    "質問や依頼を入力してください（例：交通費のルールを教えて ／ 名古屋のタクシー動向を調べてナレッジに保存して）"
)

if prompt:
    if current_sess["title"] == "新しいチャット":
        current_sess["title"] = prompt[:16] + ("..." if len(prompt) > 16 else "")

    current_sess["messages"].append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        steps_log = []
        final_chunks = []

        async def _run_turn():
            user_msg = types.Content(role="user", parts=[types.Part(text=prompt)])
            async for event in st.session_state.runner.run_async(
                user_id=st.session_state.user_id,
                session_id=current_id,
                new_message=user_msg,
            ):
                author = getattr(event, "author", "agent")
                if event.content and event.content.parts:
                    for part in event.content.parts:
                        fc = getattr(part, "function_call", None)
                        if fc:
                            if fc.name == "transfer_to_agent":
                                target = (fc.args or {}).get("agent_name", "")
                                steps_log.append(f"🔀 **{author}** ──▶ **{target}** へ担当を振り分け")
                            else:
                                steps_log.append(f"🔧 **{author}** がツール `{fc.name}` を実行")

                if event.is_final_response() and event.content and event.content.parts:
                    texts = [p.text for p in event.content.parts if getattr(p, "text", None)]
                    if texts:
                        final_chunks.append("\n".join(texts))
                        steps_log.append(f"✅ **{author}** が回答を作成完了")

        with st.spinner("担当エージェントが調査・処理しています..."):
            try:
                st.session_state.event_loop.run_until_complete(_run_turn())
                answer_text = "\n\n".join(final_chunks) if final_chunks else "処理が完了しました。"
            except Exception as e:
                answer_text = f"⚠️ エラーが発生しました: `{e}`\n\n左メニューの「➕ 新しいチャットを始める」から再度お試しください。"

        if steps_log:
            with st.expander("🔍 振り分け・実行ログを見る", expanded=False):
                for s in steps_log:
                    st.markdown(s)

        st.markdown(answer_text)
        current_sess["messages"].append(
            {"role": "assistant", "content": answer_text, "steps": steps_log}
        )

        # エージェントの追加・削除・統合が行われた場合は左メニューの一覧を即時更新
        if any(
            kw in s
            for s in steps_log
            for kw in ("register_or_update_sub_agent", "delete_sub_agent", "merge_sub_agents")
        ):
            refresh_agents_and_runner()
            st.rerun()