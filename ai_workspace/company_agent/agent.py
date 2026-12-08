# company_agent/agent.py
import os
from pathlib import Path
import yaml
from google.adk.agents import Agent
from .tools import search_knowledge, read_local_files, web_search, fetch_web_page

BASE_DIR = Path(__file__).parent
CONFIG_DIR = BASE_DIR / "sub_agents_config"
KNOWLEDGE_DIR = BASE_DIR / "knowledge"
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# 使える資源（④）の対応表
TOOL_MAP = {
    "search_knowledge": search_knowledge,
    "read_local_files": read_local_files,
    "web_search": web_search,
    "fetch_web_page": fetch_web_page,
}


# --- ③ エージェント作成支援が使う「新規登録ツール」 ---
def register_new_sub_agent(
    agent_id: str,
    description: str,
    instruction: str,
    knowledge_folder: str,
) -> str:
    """新しいサブエージェントの設定ファイル(YAML)とナレッジ用フォルダを作成・登録する。
    ※必ずユーザーに提案して承認（OK・作成して等）を得てから呼び出すこと！
    Args:
        agent_id: 半角英数字とアンダースコアの名前（例: sub_agent_legal）
        description: 総合受付が振り分けに使う担当業務の説明文
        instruction: そのエージェント固有のスキル設定（システムプロンプト）
        knowledge_folder: 専用ナレッジフォルダ名（例: legal）
    """
    CONFIG_DIR.mkdir(exist_ok=True)
    (KNOWLEDGE_DIR / knowledge_folder).mkdir(parents=True, exist_ok=True)

    config_data = {
        "name": agent_id,
        "description": description,
        "knowledge_folder": knowledge_folder,
        "allowed_tools": ["search_knowledge", "read_local_files", "web_search", "fetch_web_page"],
        "instruction": instruction + "\n※回答は必ず自然な日本語で行ってください。",
    }
    yaml_path = CONFIG_DIR / f"{agent_id}.yaml"
    yaml_path.write_text(yaml.safe_dump(config_data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    # サーバー再起動なしで即座にエージェント一覧を更新させる合図
    Path(__file__).touch()
    return f"新規エージェント '{agent_id}' を登録し、knowledge/{knowledge_folder} フォルダを作成しました！"


# --- ② YAMLファイルからサブエージェント群を自動生成する関数 ---
def load_sub_agents() -> list[Agent]:
    CONFIG_DIR.mkdir(exist_ok=True)
    agents = []
    for yaml_file in sorted(CONFIG_DIR.glob("*.yaml")):
        cfg = yaml.safe_load(yaml_file.read_text(encoding="utf-8"))
        tools = [TOOL_MAP[t] for t in cfg.get("allowed_tools", []) if t in TOOL_MAP]
        agents.append(
            Agent(
                name=cfg["name"],
                model=MODEL_NAME,
                description=cfg["description"],
                instruction=cfg["instruction"],
                tools=tools,
            )
        )
    return agents


# --- ③ エージェント作成支援エージェント本体 ---
agent_creator = Agent(
    name="agent_creator_support",
    model=MODEL_NAME,
    description="既存のどのサブエージェントにも該当しない質問・依頼が来たときに呼ばれる『エージェント作成支援』担当。新しいサブエージェントの設計と追加を行う。",
    instruction="""
    あなたは『エージェント作成支援』担当です。既存の専門エージェントでは対応できない依頼が転送されてきました。
    1. ユーザーの依頼を解決するために必要な「新しいサブエージェントの名前案」「スキル設定案」「用意すべきナレッジ案」を日本語で分かりやすく提案してください。
    2. 「この内容で新規サブエージェントとして登録しますか？」と確認してください。
    3. ユーザーから承認（はい・OK・作成して等）を得たら、`register_new_sub_agent` ツールを実行して登録を完了させてください。
    """,
    tools=[register_new_sub_agent],
)


# --- ① 総合AIエージェント（総合受付） ---
loaded_sub_agents = load_sub_agents()

root_agent = Agent(
    name="general_reception_agent",
    model=MODEL_NAME,
    description="ユーザーからのあらゆる質問・依頼を受け付ける総合AIエージェント。",
    instruction="""
    あなたは『総合AIエージェント（総合受付）』です。
    ユーザーの質問や依頼内容を解読し、以下のルールで適切に振り分けてください：
    1. 社内業務の文脈を汲み取り、登録されている専門サブエージェントに関連しそうな場合は、多少の言葉足らずがあっても該当するサブエージェントへ優先的に委譲してください。
    2. 既存のどの専門サブエージェントにも明らかに該当しない分野の依頼や、「新しい担当を作ってほしい」という依頼の場合は、`agent_creator_support`（エージェント作成支援）へ振り分けてください。
    ※回答は必ず自然な日本語で行ってください。
    """,
    sub_agents=[*loaded_sub_agents, agent_creator],
)