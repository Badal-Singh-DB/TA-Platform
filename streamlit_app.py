"""Run TA Platform on Streamlit Community Cloud."""

from contextlib import asynccontextmanager, suppress

import streamlit as st
from starlette.middleware import Middleware

# Load Cloud secrets before the backend reads its environment settings.
with suppress(FileNotFoundError):
    st.secrets.to_dict()

from backend.app.ta import app as ta_app


class WorkspaceRoutes:
    """Send workspace requests to FastAPI on the same origin."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] == "http" and (path == "/" or path.startswith(("/assets/", "/api/ta/"))):
            await ta_app(scope, receive, send)
        else:
            await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_):
    async with ta_app.router.lifespan_context(ta_app):
        yield


app = st.App(__file__, middleware=[Middleware(WorkspaceRoutes)], lifespan=lifespan)
