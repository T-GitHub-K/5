# ui_app.py（完全日本語・ファイル添付・社内LAN共有対応チャットポータル）
import asyncio
import io
import uuid
from pathlib import Path
import openpyxl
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


# --- 添付ファイルをGeminiが読める形式(Part)に変換する関数 ---
def convert_uploaded_file_to_part(uploaded_file) -> types.Part:
    """添付されたExcel・CSV・TXT・PDF・画像を解析してAIへの入力データに変換する"""
    raw_bytes = uploaded_file.getvalue()
    fname = uploaded_file.name
    suffix = Path(fname).suffix.lower()
    mime = uploaded_file.type or ""

    # 1. 画像ファイル（スクショ・写真等）はそのまま視覚データとして渡す
    if suffix in (".png", ".jpg", ".jpeg", ".webp") or mime.startswith("image/"):
        actual_mime = mime if mime.startswith("image/") else "image/png"
        return types.Part.from_bytes(data=raw_bytes, mime_type=actual_mime)

    # 2. PDFファイルは図表・スキャン文書も読めるようバイナリで直接渡す
    if suffix == ".pdf" or mime == "application/pdf":
        return types.Part.from_bytes(data=raw_bytes, mime_type="application/pdf")

    # 3. Excelファイル(.xlsx / .xlsm)は全シートを展開してテキスト化
    if suffix in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
        lines = [f"【添付Excelファイル: {fname}】"]
        for sheet in wb.sheetnames:
            ws = wb[sheet]
            lines.append(f"--- シート: {sheet} ---")
            for row in ws.iter_rows(values_only=True):
                if any(row):
                    lines.append(" | ".join(str(c) if c is not None else "" for c in row))
        text_data = "\n".join(lines)
        if len(text_data) > 30000:
            text_data = text_data[:30000] + "\n...(※データが大きいため先頭30,000文字を抜粋)"
        return types.Part(text=text_data)

    # 4. CSV・TXT・その他テキスト系（UTF-8 / Shift-JIS 自動判別）
    decoded = None
    for enc in ("utf-8-sig", "cp932"):
        try:
            decoded = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        decoded = raw_bytes.decode("utf-8", errors="ignore")

    if len(decoded) > 30000:
        decoded = decoded[:30000] + "\n...(※データが大きいため先頭30,000文字を抜粋)"
    return types.Part(text=f"【添付ファイル: {fname}】\n{decoded}")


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
    "質問や業務依頼を入力すると、総合受付が自動的に専門エージェントへ振り分けて回答します。"
    "チャット欄左の「📎（＋）」から Excel・CSV・PDF・テキスト・画像ファイルを添付して質問することも可能です。"
)

current_id = st.session_state.current_session_id
current_sess = st.session_state.sessions[current_id]

# これまでの会話ログを描画
for msg in current_sess["messages"]:
    with st.chat_message(msg["role"]):
        if msg.get("files"):
            st.caption("📎 添付ファイル: " + " / ".join(f"`{fn}`" for fn in msg["files"]))
        if msg.get("images"):
            st.image(msg["images"], width=260)
        if msg.get("steps"):
            with st.expander("🔍 振り分け・実行ログを見る", expanded=False):
                for step in msg["steps"]:
                    st.markdown(step)
        st.markdown(msg["content"])

# ★ ファイル添付対応のチャット入力欄（複数ファイル同時添付OK）
submission = st.chat_input(
    "質問や依頼を入力（左のクリップから Excel / CSV / PDF / TXT / 画像を添付できます）",
    accept_file="multiple",
    file_type=["xlsx", "xlsm", "csv", "txt", "pdf", "md", "png", "jpg", "jpeg", "webp"],
)

if submission:
    user_text = submission.text.strip()
    uploaded_files = submission.files or []

    # ファイルだけ添付して無言で送信された場合の補完メッセージ
    display_text = user_text if user_text else "添付したファイルの内容を確認して要約してください。"

    if current_sess["title"] == "新しいチャット":
        title_src = user_text or (uploaded_files[0].name if uploaded_files else "新しいチャット")
        current_sess["title"] = title_src[:16] + ("..." if len(title_src) > 16 else "")

    file_names = [f.name for f in uploaded_files]
    image_previews = [
        f.getvalue()
        for f in uploaded_files
        if Path(f.name).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
    ]

    current_sess["messages"].append(
        {
            "role": "user",
            "content": display_text,
            "files": file_names,
            "images": image_previews,
        }
    )

    with st.chat_message("user"):
        if file_names:
            st.caption("📎 添付ファイル: " + " / ".join(f"`{fn}`" for fn in file_names))
        if image_previews:
            st.image(image_previews, width=260)
        st.markdown(display_text)

    # AIへ送るパーツ（添付ファイル群 ＋ 質問文）を組み立てる
    message_parts = []
    for uf in uploaded_files:
        try:
            message_parts.append(convert_uploaded_file_to_part(uf))
        except Exception as e:
            message_parts.append(types.Part(text=f"【添付ファイル読込エラー ({uf.name}): {e}】"))

    if file_names:
        file_list_note = "（添付ファイル名: " + ", ".join(file_names) + "）\n"
        message_parts.append(types.Part(text=file_list_note + display_text))
    else:
        message_parts.append(types.Part(text=display_text))

    with st.chat_message("assistant"):
        steps_log = []
        final_chunks = []

        async def _run_turn():
            user_msg = types.Content(role="user", parts=message_parts)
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

        with st.spinner("添付ファイルの解析・担当エージェントでの調査を行っています..."):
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