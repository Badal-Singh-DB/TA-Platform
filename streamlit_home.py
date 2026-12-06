"""Display the workspace within a native Streamlit session."""

import streamlit as st

st.set_page_config(page_title="TA Platform", layout="wide")
st.markdown("[Open full-screen workspace](/workspace)")
st.iframe("/workspace", height=820, alt="TA Platform workspace")
