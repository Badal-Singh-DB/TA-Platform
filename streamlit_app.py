"""Run TA Platform on Streamlit Community Cloud."""

from contextlib import asynccontextmanager, suppress
from pathlib import Path

import streamlit as st
from starlette.datastructures import MutableHeaders
from starlette.middleware import Middleware

# Load Cloud secrets before the backend reads its environment settings.
with suppress(FileNotFoundError):
    st.secrets.to_dict()

from backend.app.ta import app as ta_app


class WorkspaceRoutes:
    """Serve the React workspace and its API alongside the Streamlit home page."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http":
            await self.app(scope, receive, send)
        elif path == "/workspace":
            await self.serve_workspace(scope, receive, send)
        elif path.startswith(("/assets/", "/api/ta/")):
            await ta_app(scope, receive, send)
        else:
            await self.app(scope, receive, send)

    @staticmethod
    async def serve_workspace(scope, receive, send):
        async def allow_same_origin_frame(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                policy = headers.get("Content-Security-Policy")
                if policy:
                    headers["X-Frame-Options"] = "SAMEORIGIN"
                    headers["Content-Security-Policy"] = policy.replace(
                        "frame-ancestors 'none'", "frame-ancestors 'self'"
                    )
            await send(message)

        await ta_app({**scope, "path": "/", "raw_path": b"/"}, receive, allow_same_origin_frame)


@asynccontextmanager
async def lifespan(_):
    print("TA Platform: starting workspace backend", flush=True)
    async with ta_app.router.lifespan_context(ta_app):
        print("TA Platform: workspace backend ready", flush=True)
        yield


app = st.App(
    str(Path(__file__).with_name("streamlit_home.py")),
    middleware=[Middleware(WorkspaceRoutes)],
    lifespan=lifespan,
)
