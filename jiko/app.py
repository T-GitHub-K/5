import base64
from pathlib import Path
from urllib.parse import quote

import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="事故略図作成ツール", layout="wide")


def show(html, height):
    """新しいStreamlitは st.iframe、古い版は components.html を使う"""
    if hasattr(st, "iframe"):
        st.iframe(html, height=height)
    else:
        components.html(html, height=height, scrolling=True)


st.title("事故略図作成ツール")
map_tab, edit_tab = st.tabs(["1. 地図を切り取る", "2. 略図を編集する"])

with map_tab:
    address = st.text_input("住所・施設名・交差点名", "大阪市北区梅田1丁目")
    c1, c2 = st.columns(2)
    zoom = c1.slider("拡大率", 15, 21, 19)
    kind = c2.radio("表示", ["地図", "航空写真"], horizontal=True)
    st.info("Windowsキー + Shift + S を押して地図を範囲選択すると、クリップボードにコピーされます。"
            "次に「2. 略図を編集する」で編集画面をクリックし、Ctrl + V で貼り付けます。")
    if address:
        t = "k" if kind == "航空写真" else "m"
        url = f"https://maps.google.com/maps?q={quote(address)}&z={zoom}&t={t}&hl=ja&output=embed"
        show(f'<iframe src="{url}" width="100%" height="600" style="border:0"></iframe>', 620)

with edit_tab:
    editor_path = Path(__file__).with_name("editor.html")
    editor_html = editor_path.read_text(encoding="utf-8")
    motorcycle_image = editor_path.parent / "assets" / "motorcycle.jpg"
    image_data = base64.b64encode(motorcycle_image.read_bytes()).decode("ascii")
    show(editor_html.replace("__MOTORCYCLE_IMAGE_DATA__", image_data), 860)
