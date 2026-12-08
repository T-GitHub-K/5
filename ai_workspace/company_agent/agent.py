# company_agent/agent.py
import os
import shutil
from pathlib import Path
import yaml
from google.adk.agents import Agent
from .tools import (
    search_knowledge,
    read_local_files,
    web_search,
    fetch_web_page,
    save_to_knowledge,
)

BASE_DIR = Path(__file__).parent
CONFIG_DIR = BASE_DIR / "sub_agents_config"
ARCHIVE_DIR = CONFIG_DIR / "_archive"
KNOWLEDGE_DIR = BASE_DIR / "knowledge"
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

TOOL_MAP = {
    "search_knowledge": search_knowledge,
    "save_to_knowledge": save_to_knowledge,
    "read_local_files": read_local_files,
    "web_search": web_search,
    "fetch_web_page": fetch_web_page,
}


# --- ② YAMLファイルからサブエージェント群を自動生成 ---
def load_sub_agents() -> list[Agent]:
    CONFIG_DIR.mkdir(exist_ok=True)
    agents = []
    for yaml_file in sorted(CONFIG_DIR.glob("*.yaml")):
        cfg = yaml.safe_load(yaml_file.read_text(encoding="utf-8"))
        tool_names = list(cfg.get("allowed_tools", []))
        if "search_knowledge" in tool_names and "save_to_knowledge" not in tool_names:
            tool_names.append("save_to_knowledge")

        tools = [TOOL_MAP[t] for t in tool_names if t in TOOL_MAP]
        folder = cfg.get("knowledge_folder", "shared")
        extra_inst = (
            f"\n※ユーザーから「ナレッジに保存して」「記録して」と依頼された場合は、"
            f"`save_to_knowledge(folder_name='{folder}', ...)` を実行してファイル保存してください。"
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
    """YAMLの変更を実行中のメモリ上のroot_agentへ即座に反映させる（同一ターンでの転送エラー防止）"""
    if "root_agent" not in globals():
        return
    fresh_agents = load_sub_agents()
    for sa in fresh_agents:
        sa.parent_agent = root_agent
    agent_creator.parent_agent = root_agent
    root_agent.sub_agents.clear()
    root_agent.sub_agents.extend([*fresh_agents, agent_creator])


# --- ③ エージェント編成・管理が使う4つのツール ---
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

    yaml_path.write_text(yaml.safe_dump(config_data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    _sync_root_sub_agents()  # ★メモリ上の組織図へ即座に組み込む！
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
            _sync_root_sub_agents()  # ★メモリ上から即座に除外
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
            if item.is_file():
                shutil.move(str(item), str(tgt_know / item.name))
                moved_files += 1

    target_cfg["description"] = merged_description
    target_cfg["instruction"] = merged_instruction.strip() + "\n※回答は必ず自然な日本語で行ってください。"
    target_file.write_text(yaml.safe_dump(target_cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")

    shutil.move(str(source_file), str(ARCHIVE_DIR / source_file.name))
    _sync_root_sub_agents()  # ★メモリ上の組織図を即座に更新
    Path(__file__).touch()

    return (
        f"'{source_agent_id}' を '{target_agent_id}' に包括・統合しました！"
        f"（ナレッジファイル {moved_files} 件も移動済み）"
    )


# --- ③ エージェント編成・作成支援エージェント ---
agent_creator = Agent(
    name="agent_creator_support",
    model=MODEL_NAME,
    description="既存のサブエージェントに該当しない質問が来たときや、サブエージェントの『新規作成・スキル修正・削除・統合（包括）』の指示が来たときに担当するエージェント管理担当。",
    instruction="""
    あなたは『エージェント編成・作成支援』担当です。以下の業務を行います：
    1. 【新規作成】：担当不在の依頼や作成依頼に対し、名前案・スキル案・ナレッジ案を提案し、承認後に `register_or_update_sub_agent` で作成する。作成完了後、元の質問の調査も求められている場合は、作成したサブエージェントへ転送して引き継いでよい。
    2. 【修正・削除・包括（統合）】：まず `list_existing_sub_agents` で現在の登録内容を確認し、提案・承認後に `delete_sub_agent` または `merge_sub_agents` を実行する。
    ※重要：どの操作も必ず事前にユーザーへ提案し、「OK」「実行して」等の明確な承認を得てからツールを実行してください。
    """,
    tools=[
        list_existing_sub_agents,
        register_or_update_sub_agent,
        delete_sub_agent,
        merge_sub_agents,
    ],
)


# --- ① 総合AIエージェント（総合受付） ---
loaded_sub_agents = load_sub_agents()

root_agent = Agent(
    name="general_reception_agent",
    model=MODEL_NAME,
    description="ユーザーからのあらゆる質問・依頼を受け付ける総合AIエージェント。",
    instruction="""
    あなたは『総合AIエージェント（総合受付）』です。
    1. エージェント自体の「新規作成」「一覧確認」「スキル修正」「削除」「他のエージェントへの包括・統合」に関する依頼は、最優先で `agent_creator_support` へ振り分けてください。
    2. 通常の質問や業務依頼は、文脈を汲み取って該当する専門サブエージェントへ委譲してください。
    3. どの専門サブエージェントにも該当しない新しい分野の質問は `agent_creator_support` へ振り分けてください。
    ※回答は必ず自然な日本語で行ってください。
    """,
    sub_agents=[*loaded_sub_agents, agent_creator],
)