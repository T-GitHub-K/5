import base64
import os
from pathlib import Path
from urllib.parse import quote

import streamlit as st
import streamlit.components.v1 as components
from screen_capture import select_screen_region

st.set_page_config(page_title="事故略図作成ツール", layout="wide", initial_sidebar_state="collapsed")
st.markdown(
    """
    <style>
    [data-testid="stAppViewBlockContainer"] { padding-top: 0 !important; }
    [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] { display: none !important; }
    </style>
    """,
    unsafe_allow_html=True,
)


def show(html, height):
    """新しいStreamlitは st.iframe、古い版は components.html を使う"""
    if hasattr(st, "iframe"):
        st.iframe(html, height=height)
    else:
        components.html(html, height=height, scrolling=True)


def open_editor():
    st.query_params.clear()
    st.session_state["page"] = "editor"


def return_to_map():
    st.session_state.pop("map_image_bytes", None)
    st.session_state["page"] = "map"


page = st.session_state.get("page", "map")

if page == "map":
    address_column, cut_column = st.columns([5, 1.7])
    address = address_column.text_input(
        "住所・施設名・交差点名",
        "静岡市清水区天神1丁目",
        key="address",
    )
    cut_button_area = cut_column.empty()
    controls_column, edit_button_column = st.columns([5, 1.7])
    zoom_column, kind_column = controls_column.columns(2)
    zoom = zoom_column.slider("拡大率", 15, 21, 19)
    kind = kind_column.radio("表示", ["地図", "航空写真"], horizontal=True)
    edit_button_column.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    edit_button_column.button("略図を編集する", on_click=open_editor, type="primary", width="content")
    st.info("「地図を切り取る」を押し、表示中の地図上で範囲をドラッグしてください。終点付近に出る「コピー」「キャンセル」を選べます。範囲は枠内を移動したり、丸いハンドルで大きさを調整できます。")

    with cut_button_area.container():
        st.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
        if os.name == "nt":
            if st.button("地図を切り取る", type="primary"):
                captured_image = select_screen_region()
                if captured_image:
                    st.session_state["map_image_bytes"] = captured_image
                    st.success("選択した地図をコピーしました。「略図を編集する」を押し、編集画面で「切り取った地図を読み込む」を押してください。")
                else:
                    st.info("地図の切り取りをキャンセルしました。")
        else:
            st.warning("画面切り取りはWindowsで利用できます。")

    selected_map = st.session_state.get("map_image_bytes")
    if selected_map:
        st.image(selected_map, caption="切り取った地図")
    elif address:
        t = "k" if kind == "航空写真" else "m"
        url = f"https://maps.google.com/maps?q={quote(address)}&z={zoom}&t={t}&hl=ja&output=embed"
        show(f'<iframe src="{url}" width="100%" height="600" style="border:0"></iframe>', 620)
elif page == "editor":
    editor_path = Path(__file__).with_name("editor.html")
    editor_html = editor_path.read_text(encoding="utf-8")
    asset_dir = editor_path.parent / "assets"
    motorcycle_data = base64.b64encode((asset_dir / "motorcycle.png").read_bytes()).decode("ascii")
    fabric_data = base64.b64encode((asset_dir / "fabric.min.js").read_bytes()).decode("ascii")
    jspdf_data = base64.b64encode((asset_dir / "jspdf.umd.min.js").read_bytes()).decode("ascii")
    captured_map_data = base64.b64encode(st.session_state.get("map_image_bytes", b"")).decode("ascii")
    replacements = {
        "__MOTORCYCLE_IMAGE_DATA__": motorcycle_data,
        "__FABRIC_JS_DATA__": fabric_data,
        "__JSPDF_JS_DATA__": jspdf_data,
        "__CAPTURED_MAP_DATA__": captured_map_data,
    }
    for placeholder, data in replacements.items():
        editor_html = editor_html.replace(placeholder, data)
    st.markdown(
        '<style>.st-key-map-return-trigger { display: none; }</style>',
        unsafe_allow_html=True,
    )
    show(editor_html, 900)
    with st.container(key="map-return-trigger"):
        st.button("地図選択に戻る", on_click=return_to_map)
else:
    st.query_params.clear()
    st.rerun()
