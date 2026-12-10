# company_agent/agent.py
import os
import shutil
from pathlib import Path
import yaml
from google.adk.agents import Agent
# ▼ この2行を追加
from google.adk.apps import App
from google.adk.agents.context_cache_config import ContextCacheConfig
from .tools import (
    search_knowledge,
    save_to_knowledge,
    import_uploaded_files,
    read_local_files,
    web_search,
    fetch_web_page,
)

BASE_DIR = Path(__file__).parent
CONFIG_DIR = BASE_DIR / "sub_agents_config"
ARCHIVE_DIR = CONFIG_DIR / "_archive"
KNOWLEDGE_DIR = BASE_DIR / "knowledge"
COMMON_RULES_PATH = BASE_DIR / "common_rules.md"
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

DEFAULT_COMMON_RULES = """# 全エージェント共通：回答フォーマット・書式ルール
1. **タイトル（大見出し）**: 回答の冒頭には `# タイトル`（シャープ1つ）を記載してください。
2. **セクション（中見出し・小見出し）**: 章の区切りには `## セクション名`、細目には `### 項目名` を使用してください。
3. **太字（強調）**: **結論・重要な数値・金額・日付・重要語句**は必ず `**太字**` で強調してください。
4. **構成**: 結論ファーストで記載し、箇条書きや表を活用して読みやすく整理してください。
"""

TOOL_MAP = {
    "search_knowledge": search_knowledge,
    "save_to_knowledge": save_to_knowledge,
    "import_uploaded_files": import_uploaded_files,
    "read_local_files": read_local_files,
    "web_search": web_search,
    "fetch_web_page": fetch_web_page,
}


def load_common_rules() -> str:
    """全エージェント共通の書式ルール(common_rules.md)を読み込む（無ければ初期作成）"""
    if not COMMON_RULES_PATH.exists():
        COMMON_RULES_PATH.write_text(DEFAULT_COMMON_RULES, encoding="utf-8")
    text = COMMON_RULES_PATH.read_text(encoding="utf-8").strip()
    return f"\n\n【全社共通の出力書式・デザインルール（必ず遵守）】\n{text}\n" if text else ""


def _build_folder_routing_guide() -> str:
    """総合受付が『どのナレッジ箱が最適か』を正確に判断できるよう一覧表を生成する"""
    CONFIG_DIR.mkdir(exist_ok=True)
    lines = ["【現在の専門エージェントと対応ナレッジ箱の一覧】"]
    for yf in sorted(CONFIG_DIR.glob("*.yaml")):
        try:
            cfg = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
            lines.append(
                f"- {cfg.get('name')} （ナレッジ箱: knowledge/{cfg.get('knowledge_folder', 'shared')}/）: {cfg.get('description', '')}"
            )
        except Exception:
            continue
    lines.append("- 全社共通フォルダ（shared_local_files/）: 特定の専門分野に絞れない全社共通資料用")
    return "\n".join(lines)


def _build_root_instruction() -> str:
    return f"""
    あなたは『総合AIエージェント（総合受付）』です。
    1. エージェント自体の「新規作成」「一覧確認」「スキル修正」「削除」「他のエージェントへの包括・統合」に関する依頼は、最優先で `agent_creator_support` へ振り分けてください。
    2. 通常の質問や業務依頼は、文脈を汲み取って該当する専門サブエージェントへ委譲してください。
    3. 【重要：添付ファイルの最適格納先の判断・取り込み】
       ユーザーから「この添付ファイルはどこに入れるのが最適か判断して」「最適なナレッジに取り込んで（保存して）」と依頼された場合は、添付ファイルの内容を読み取り、以下の専門エージェント一覧と照合してください：
       - 最適な専門サブエージェントが見つかった場合：そのサブエージェントへ委譲してください（委譲先のエージェントが判断理由の説明や `import_uploaded_files` による格納を行います）。
       - 既存のどの専門分野にも当てはまらない場合：`agent_creator_support` へ委譲し、「①新しい専門エージェント＆専用ナレッジ箱を作成して格納する」か「②全社共通の `shared_local_files` に格納する」かを提案させてください。
    4. どの専門サブエージェントにも該当しない新しい分野の質問は `agent_creator_support` へ振り分けてください。
    ※回答は必ず自然な日本語で行ってください。

    {_build_folder_routing_guide()}
    {load_common_rules()}
    """


# --- ② YAMLファイルからサブエージェント群を自動生成 ---
def load_sub_agents() -> list[Agent]:
    CONFIG_DIR.mkdir(exist_ok=True)
    common_rules_block = load_common_rules()
    agents = []
    for yaml_file in sorted(CONFIG_DIR.glob("*.yaml")):
        cfg = yaml.safe_load(yaml_file.read_text(encoding="utf-8"))
        tool_names = list(cfg.get("allowed_tools", []))
        if "search_knowledge" in tool_names:
            if "save_to_knowledge" not in tool_names:
                tool_names.append("save_to_knowledge")
            if "import_uploaded_files" not in tool_names:
                tool_names.append("import_uploaded_files")

        tools = [TOOL_MAP[t] for t in tool_names if t in TOOL_MAP]
        folder = cfg.get("knowledge_folder", "shared")
        extra_inst = (
            f"\n\n【ナレッジ取り込み・保存ルール】"
            f"\n- ユーザーから「添付ファイルを（最適な場所／この担当の）ナレッジに取り込んで・入れて・保存して」と依頼された場合は、"
            f"`import_uploaded_files(folder_name='{folder}')` を実行して原本ファイルを格納し、"
            f"「ファイルの内容から判断し、`knowledge/{folder}/` に格納しました」と理由を添えて報告してください。"
            f"\n- 「どこに入れるのが最適か教えて（まだ保存はしないで）」と聞かれた場合は、保存ツールは実行せず、"
            f"`knowledge/{folder}/` が最適である理由を説明して承認を待ってください。"
            f"\n- 調査結果や会話のまとめテキストをナレッジに記録するよう依頼された場合は、"
            f"`save_to_knowledge(folder_name='{folder}', ...)` を実行してください。"
            f"{common_rules_block}"
        )
        agents.append(
            Agent(
                name=cfg["name"],
                model=MODEL_NAME,
                description=cfg["description"],
                instruction=cfg["instruction"] + extra_inst,
                tools=tools,
            )
        )
    return agents


def _sync_root_sub_agents() -> None:
    """YAMLや共通書式ルール(common_rules.md)の変更をメモリ上の全エージェントへ即時反映させる"""
    if "root_agent" not in globals():
        return
    fresh_agents = load_sub_agents()
    for sa in fresh_agents:
        sa.parent_agent = root_agent
    agent_creator.instruction = _build_creator_instruction()
    agent_creator.parent_agent = root_agent
    root_agent.instruction = _build_root_instruction()
    root_agent.sub_agents.clear()
    root_agent.sub_agents.extend([*fresh_agents, agent_creator])


# --- ③ エージェント編成・管理が使うツール ---
def list_existing_sub_agents() -> str:
    """現在登録されているすべてのサブエージェントの設定一覧を確認する。"""
    CONFIG_DIR.mkdir(exist_ok=True)
    items = []
    for f in sorted(CONFIG_DIR.glob("*.yaml")):
        cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
        items.append(
            f"・ID: {cfg['name']}\n  ナレッジ箱: {cfg.get('knowledge_folder', '')}\n"
            f"  説明: {cfg['description']}\n  スキル設定:\n{cfg['instruction']}"
        )
    return "\n\n".join(items) if items else "登録されているサブエージェントはありません。"


def register_or_update_sub_agent(
    agent_id: str,
    description: str,
    instruction: str,
    knowledge_folder: str,
) -> str:
    """サブエージェントを新規作成、または既存エージェントの設定を上書き修正する。
    ※必ずユーザーに内容を提案し、承認を得てから実行すること！
    ※全社共通の書式ルール(タイトルサイズや太字等)は common_rules.md から自動付与されるため instruction に重複記載しなくてよい。
    """
    CONFIG_DIR.mkdir(exist_ok=True)
    (KNOWLEDGE_DIR / knowledge_folder).mkdir(parents=True, exist_ok=True)

    config_data = {
        "name": agent_id,
        "description": description,
        "knowledge_folder": knowledge_folder,
        "allowed_tools": [
            "search_knowledge",
            "save_to_knowledge",
            "import_uploaded_files",
            "read_local_files",
            "web_search",
            "fetch_web_page",
        ],
        "instruction": instruction.strip() + "\n※回答は必ず自然な日本語で行ってください。",
    }
    yaml_path = CONFIG_DIR / f"{agent_id}.yaml"
    for f in CONFIG_DIR.glob("*.yaml"):
        cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
        if cfg.get("name") == agent_id:
            yaml_path = f
            break

    yaml_path.write_text(
        yaml.safe_dump(config_data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    _sync_root_sub_agents()
    Path(__file__).touch()
    return f"エージェント '{agent_id}' を登録し、即座に利用可能にしました！"


def delete_sub_agent(agent_id: str) -> str:
    """不要になったサブエージェントを削除（_archiveフォルダへ退避）して一覧から外す。
    ※必ずユーザーの承認を得てから実行すること！
    """
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    for f in CONFIG_DIR.glob("*.yaml"):
        cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
        if cfg.get("name") == agent_id or f.stem == agent_id:
            shutil.move(str(f), str(ARCHIVE_DIR / f.name))
            _sync_root_sub_agents()
            Path(__file__).touch()
            return f"エージェント '{agent_id}' を削除（_archiveへ保管）しました！"
    return f"エージェント '{agent_id}' が見つかりませんでした。"


def merge_sub_agents(
    source_agent_id: str,
    target_agent_id: str,
    merged_description: str,
    merged_instruction: str,
) -> str:
    """片方のエージェント(source)を、指定したエージェント(target)に包括・統合する。
    ※必ず統合後のスキル案をユーザーに提示し、承認を得てから実行すること！
    """
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    source_file, target_file = None, None
    source_cfg, target_cfg = None, None

    for f in CONFIG_DIR.glob("*.yaml"):
        cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
        if cfg.get("name") == source_agent_id:
            source_file, source_cfg = f, cfg
        elif cfg.get("name") == target_agent_id:
            target_file, target_cfg = f, cfg

    if not source_cfg or not target_cfg:
        return "統合元または統合先のエージェントが見つかりません。list_existing_sub_agentsでIDを確認してください。"

    src_know = KNOWLEDGE_DIR / source_cfg.get("knowledge_folder", "")
    tgt_know = KNOWLEDGE_DIR / target_cfg.get("knowledge_folder", "")
    tgt_know.mkdir(parents=True, exist_ok=True)
    moved_files = 0
    if src_know.exists() and src_know != tgt_know:
        for item in src_know.iterdir():
            if item.is_file() and not item.name.startswith("."):
                shutil.move(str(item), str(tgt_know / item.name))
                moved_files += 1

    target_cfg["description"] = merged_description
    target_cfg["instruction"] = (
        merged_instruction.strip() + "\n※回答は必ず自然な日本語で行ってください。"
    )
    target_file.write_text(
        yaml.safe_dump(target_cfg, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )

    shutil.move(str(source_file), str(ARCHIVE_DIR / source_file.name))
    _sync_root_sub_agents()
    Path(__file__).touch()

    return (
        f"'{source_agent_id}' を '{target_agent_id}' に包括・統合しました！"
        f"（ナレッジファイル {moved_files} 件も移動済み）"
    )


def _build_creator_instruction() -> str:
    return f"""
    あなたは『エージェント編成・作成支援』担当です。以下の業務を行います：
    1. 【新規作成】：担当不在の依頼や作成依頼に対し、名前案・スキル案・ナレッジ案を提案し、承認後に `register_or_update_sub_agent` で作成する。
    2. 【添付ファイルの格納先提案】：既存のどの専門ナレッジ箱にも当てはまらない添付ファイルについて相談された場合は、中身を確認した上で「①新しい専門エージェント＆ナレッジ箱を新設して格納する」か「②全社共通フォルダ `shared_local_files` に格納する（`import_uploaded_files(folder_name='shared_local_files')`）」かを分かりやすく提案し、承認後に実行する。
    3. 【修正・削除・包括（統合）】：まず `list_existing_sub_agents` で現在の登録内容を確認し、提案・承認後にツールを実行する。
    ※重要：エージェントの作成・削除・統合は必ず事前にユーザーへ提案し、「OK」「実行して」等の明確な承認を得てから実行してください。
    {load_common_rules()}
    """


agent_creator = Agent(
    name="agent_creator_support",
    model=MODEL_NAME,
    description="既存のサブエージェントに該当しない質問・添付ファイルの分類相談や、サブエージェントの『新規作成・スキル修正・削除・統合（包括）』を担当する管理担当。",
    instruction=_build_creator_instruction(),
    tools=[
        list_existing_sub_agents,
        register_or_update_sub_agent,
        delete_sub_agent,
        merge_sub_agents,
        import_uploaded_files,
    ],
)

loaded_sub_agents = load_sub_agents()

root_agent = Agent(
    name="general_reception_agent",
    model=MODEL_NAME,
    description="ユーザーからのあらゆる質問・依頼・添付ファイルの最適格納先判断を受け付ける総合AIエージェント。",
    instruction=_build_root_instruction(),
    sub_agents=[*loaded_sub_agents, agent_creator],
)

# （既存の root_agent = Agent(...) のすぐ下に追記）
app = App(
    name="company_agent",
    root_agent=root_agent,
    context_cache_config=ContextCacheConfig(
        min_tokens=4096,     # 4,096トークン以上の大きな会話・資料添付時に自動でキャッシュ化
        ttl_seconds=1800,    # キャッシュの保持時間：30分（1800秒）
        cache_intervals=10,  # 最大10回の呼び出しごとにキャッシュを自動更新
    ),
)