# ui_app.py（完全日本語・ファイル添付・右スライド式ツリーグラフ・社内LAN共有対応）
import asyncio
import io
import json
import uuid
from pathlib import Path
import openpyxl
import yaml
import streamlit as st
import streamlit.components.v1 as components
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

# --- 右端フローティングボタン＆右側スティッキーパネル用CSS ---
st.markdown(
    """
    <style>
    /* 普段は右端に控えめに張り付く「ツリー表示」タブボタン */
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

    /* 展開時の右側ツリーパネル（スクロールしても右側に追従） */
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

# --- ブラウザ（利用者）ごとの専用ランナーとセッション初期化 ---
if "event_loop" not in st.session_state:
    st.session_state.event_loop = asyncio.new_event_loop()

if "user_id" not in st.session_state:
    st.session_state.user_id = f"user_{uuid.uuid4().hex[:8]}"

# ★ 初期状態は右側に隠しておく（False）
if "show_tree_drawer" not in st.session_state:
    st.session_state.show_tree_drawer = False

if "show_knowledge_layer" not in st.session_state:
    st.session_state.show_knowledge_layer = True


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
    st.session_state.sessions = {
        first_id: {"title": "新しいチャット", "messages": [], "invocations": []}
    }
    st.session_state.current_session_id = first_id


# --- ツリーグラフ用データ構築（エージェント・ツール・ナレッジ箱・ファイル一覧） ---
def _extract_tool_meta(tool_obj) -> tuple[str, str]:
    """ADKのAgentToolおよびPython関数ツールから名前と説明文を取得する"""
    t_name = getattr(tool_obj, "name", None) or getattr(tool_obj, "__name__", None) or str(tool_obj)
    desc = getattr(tool_obj, "description", None)
    if not desc:
        doc = (getattr(tool_obj, "__doc__", None) or "").strip()
        desc = doc.splitlines()[0] if doc else ""
    return t_name, desc


def build_tree_graph_data(invocation: dict | None, include_knowledge: bool = True) -> dict:
    """現在のエージェント組織・ツール・ナレッジフォルダ構成と実行ハイライト情報を組み立てる"""
    root = agent_module.root_agent
    config_dir = BASE_DIR / "company_agent" / "sub_agents_config"
    knowledge_root = BASE_DIR / "company_agent" / "knowledge"
    shared_local_dir = BASE_DIR / "company_agent" / "shared_local_files"

    # YAML設定から各サブエージェントのナレッジ箱対応表を取得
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

    # Layer 0: 総合受付エージェント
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

    # Layer 1: サブエージェント群（左にYAML専門担当、右端に編成管理担当を配置）
    sub_agents = list(getattr(root, "sub_agents", []) or [])
    yaml_subs = [sa for sa in sub_agents if sa.name != "agent_creator_support"]
    creator_subs = [sa for sa in sub_agents if sa.name == "agent_creator_support"]
    ordered_subs = [*yaml_subs, *creator_subs]

    tool_registry = {}  # tool_name -> {"desc": str, "parents": list[int]}
    knowledge_registry = {}  # folder_name -> {"parents": list[str]}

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

        # サブエージェントが持つツールを走査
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

    # Layer 2: ツール群（親エージェントの横位置平均で自動整列 → 添付画像と同じく左右に綺麗に分離）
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
            f"・{c['agent']} が実行: args={json.dumps(c['args'], ensure_ascii=False)}"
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

    # Layer 3: ナレッジフォルダ＆共有ローカルファイル階層（表示ON時）
    if include_knowledge:
        if knowledge_root.exists():
            for d in sorted(knowledge_root.iterdir()):
                if d.is_dir() and not d.name.startswith("_"):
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
                file_list = sorted([f.name for f in folder_path.iterdir() if f.is_file()])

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

            # search_knowledge / save_to_knowledge からナレッジ箱へ結線
            for kn_tool in ("search_knowledge", "save_to_knowledge"):
                if kn_tool in tool_registry:
                    src_t = f"tool:{kn_tool}"
                    e_key = f"{src_t}->{k_id}"
                    edges.append(
                        {"source": src_t, "target": k_id, "active": e_key in active_edge_set}
                    )

        # shared_local_files フォルダも表示
        if "read_local_files" in tool_registry:
            shared_files = []
            if shared_local_dir.exists():
                shared_files = sorted([f.name for f in shared_local_dir.iterdir() if f.is_file()])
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
            sh_edge = f"tool:read_local_files->{sh_id}"
            edges.append(
                {
                    "source": "tool:read_local_files",
                    "target": sh_id,
                    "active": sh_edge in active_edge_set,
                }
            )

    return {"nodes": nodes, "edges": edges}


def render_interactive_tree_svg(graph_data: dict, height_px: int = 540):
    """ADK Web風のダークテーマ・ズーム/ドラッグ/全画面対応SVGツリーグラフを描画する"""
    safe_json = json.dumps(graph_data, ensure_ascii=False).replace("</", "<\\/")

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

      /* 右上コントロールボタン群（添付画像の[⛶]ボタン＋ズーム操作） */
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

      /* 左上凡例バッジ */
      .legend {{
        position: absolute; top: 10px; left: 12px; display: flex; gap: 10px;
        font-size: 11px; color: #8b949e; pointer-events: none; z-index: 15;
        background: rgba(9, 11, 16, 0.72); padding: 4px 8px; border-radius: 6px;
      }}
      .dot {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }}

      /* ノードクリック時の下部詳細ドロワー */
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
        <span><i class="dot" style="background:#198754;border:1px solid #3fb950;"></i>実行・参照パス</span>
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

      // レイヤーごとにグループ化し、テキスト幅に応じて横座標を計算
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

      // エッジ描画（緑のアクティブ線を常に前面に描画）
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

      // ノード描画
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

      // ズーム＆ドラッグパン制御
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
    """添付されたExcel・CSV・TXT・PDF・画像を解析してAIへの入力データに変換する"""
    raw_bytes = uploaded_file.getvalue()
    fname = uploaded_file.name
    suffix = Path(fname).suffix.lower()
    mime = uploaded_file.type or ""

    if suffix in (".png", ".jpg", ".jpeg", ".webp") or mime.startswith("image/"):
        actual_mime = mime if mime.startswith("image/") else "image/png"
        return types.Part.from_bytes(data=raw_bytes, mime_type=actual_mime)

    if suffix == ".pdf" or mime == "application/pdf":
        return types.Part.from_bytes(data=raw_bytes, mime_type="application/pdf")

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
        st.session_state.sessions[new_id] = {
            "title": "新しいチャット",
            "messages": [],
            "invocations": [],
        }
        st.session_state.current_session_id = new_id
        st.rerun()

    # サイドバーからも右側ツリーグラフを開閉可能
    drawer_btn_label = (
        "▶ 右側のツリーグラフを隠す"
        if st.session_state.show_tree_drawer
        else "◀ 🕸️ ツリーグラフを表示"
    )
    if st.button(drawer_btn_label, use_container_width=True):
        st.session_state.show_tree_drawer = not st.session_state.show_tree_drawer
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


# --- 右端に隠れている時のフローティング展開タブボタン ---
if not st.session_state.show_tree_drawer:
    with st.container(key="floating_tree_open_btn"):
        if st.button("◀ 🕸️ ツリー表示", help="エージェント＆ナレッジのツリーグラフを右側に表示します"):
            st.session_state.show_tree_drawer = True
            st.rerun()

# --- チャット入力欄（画面下部に固定） ---
submission = st.chat_input(
    "質問や依頼を入力（左のクリップから Excel / CSV / PDF / TXT / 画像を添付できます）",
    accept_file="multiple",
    file_type=["xlsx", "xlsm", "csv", "txt", "pdf", "md", "png", "jpg", "jpeg", "webp"],
)

current_id = st.session_state.current_session_id
current_sess = st.session_state.sessions[current_id]
current_sess.setdefault("invocations", [])

# --- メインレイアウト：普段は1カラム全幅、ツリー表示ON時のみ左右2カラムに分割 ---
if st.session_state.show_tree_drawer:
    chat_col, tree_col = st.columns([5.5, 4.5], gap="medium")
else:
    chat_col = st.container()
    tree_col = None

# ================= 左（メイン）：チャットエリア =================
with chat_col:
    st.header("💁 社内総合AIエージェント（総合受付）")
    st.caption(
        "質問や業務依頼を入力すると、総合受付が自動的に専門エージェントへ振り分けて回答します。"
        "チャット欄左の「📎（＋）」から Excel・CSV・PDF・テキスト・画像ファイルを添付して質問することも可能です。"
    )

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

    # 新規メッセージ送信時の処理
    if submission:
        user_text = submission.text.strip()
        uploaded_files = submission.files or []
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

            # ★ ツリーグラフハイライト用の実行トレース記録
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
                        # サブエージェントが直接応答した場合も総合受付からの経路を緑で結ぶ
                        if author in sub_names:
                            active_edges.add((f"agent:{root_name}", f"agent:{author}"))

                    if event.content and event.content.parts:
                        for part in event.content.parts:
                            fc = getattr(part, "function_call", None)
                            if fc:
                                fc_args = dict(fc.args or {})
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

                                    # ナレッジ検索・保存・新規作成時は該当ナレッジ箱も緑に点灯
                                    folder_arg = fc_args.get("knowledge_folder") or fc_args.get(
                                        "folder_name"
                                    )
                                    if folder_arg and fc.name in (
                                        "search_knowledge",
                                        "save_to_knowledge",
                                        "register_or_update_sub_agent",
                                    ):
                                        k_node = f"know:{folder_arg}"
                                        active_nodes.add(k_node)
                                        active_edges.add((t_node, k_node))
                                    elif fc.name == "read_local_files":
                                        sh_node = "know:__shared_local__"
                                        active_nodes.add(sh_node)
                                        active_edges.add((t_node, sh_node))

                                    steps_log.append(
                                        f"🔧 **{author}** がツール `{fc.name}` を実行"
                                    )

                    if event.is_final_response() and event.content and event.content.parts:
                        texts = [p.text for p in event.content.parts if getattr(p, "text", None)]
                        if texts:
                            final_chunks.append("\n".join(texts))
                            steps_log.append(f"✅ **{author}** が回答を作成完了")

            with st.spinner("添付ファイルの解析・担当エージェントでの調査を行っています..."):
                try:
                    st.session_state.event_loop.run_until_complete(_run_turn())
                    answer_text = (
                        "\n\n".join(final_chunks) if final_chunks else "処理が完了しました。"
                    )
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

            # Invocation履歴に今回の実行ルートを保存し、セレクタを最新ターンへ合わせる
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

            # エージェントの追加・削除・統合が行われた場合は組織図を即時更新
            if any(
                kw in s
                for s in steps_log
                for kw in (
                    "register_or_update_sub_agent",
                    "delete_sub_agent",
                    "merge_sub_agents",
                )
            ):
                refresh_agents_and_runner()
                st.rerun()


# ================= 右（ドロワー展開時のみ）：ツリーグラフパネル =================
if tree_col is not None:
    with tree_col:
        with st.container(key="right_tree_drawer"):
            # 上部ヘッダー（タイトル・拡大モーダルボタン・右へ隠すボタン）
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