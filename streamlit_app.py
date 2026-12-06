"""Streamlit Community Cloud entry point for TA Platform."""

import logging
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import declare_component
from streamlit.errors import StreamlitSecretNotFoundError

ASSETS = Path(__file__).resolve().parent / "frontend" / "streamlit_dist"
LOGGER = logging.getLogger(__name__)


@st.cache_resource
def workspace_backend():
    try:
        st.secrets.to_dict()
    except StreamlitSecretNotFoundError:
        LOGGER.debug("Streamlit is running without a secrets file.")

    from backend.app.ta import app, initialize_workspace

    initialize_workspace()
    return app


def handle_request():
    request = st.session_state.get("ta_workspace")
    if not isinstance(request, dict) or not isinstance(request.get("id"), str):
        return
    request_id = request["id"]
    previous = st.session_state.get("workspace_reply")
    if previous and previous["id"] == request_id:
        return

    from backend.app.streamlit_bridge import reply

    status, payload, token = reply(
        workspace_backend(), request,
        token=st.session_state.get("workspace_token"),
        client_ip=st.context.ip_address or "127.0.0.1",
    )
    st.session_state.workspace_token = token
    st.session_state.workspace_reply = {"id": request_id, "status": status, "payload": payload}


def main():
    st.set_page_config(page_title="TA Platform", layout="wide")
    if not (ASSETS / "index.html").is_file():
        st.error("The React workspace bundle is missing. Run npm --prefix frontend run build:streamlit.")
        st.stop()

    try:
        workspace_backend()
    except Exception:
        LOGGER.exception("TA Platform backend startup failed")
        st.error("TA Platform could not start. See the deployment logs for details.")
        st.stop()

    st.html("""
    <style>
    .stMainBlockContainer { max-width: none; padding: 0; }
    .stAppHeader { display: none; }
    iframe[title$=".ta_workspace"] { display: block; height: 100dvh !important; }
    </style>
    """)
    component = declare_component("ta_workspace", path=ASSETS)
    component(reply=st.session_state.get("workspace_reply"), key="ta_workspace", on_change=handle_request)


if __name__ == "__main__":
    main()
