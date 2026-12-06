"""Route Streamlit component requests through the existing workspace API."""

import asyncio
import base64
import binascii
import logging
import re

import httpx

from .ta_auth import SESSION_COOKIE
from .ta_sharepoint import MAX_DOCUMENT_BYTES

LOGGER = logging.getLogger(__name__)
MAX_ENCODED_DOCUMENT = 4 * ((MAX_DOCUMENT_BYTES + 2) // 3)
API_PATH = re.compile(
    r"/(?:(?:config|login|logout|me|access|agency|overview|audit|notifications)"
    r"|(?:users|screen|records|matching)(?:/[a-zA-Z0-9_-]+)*)"
)
UPLOAD_PATH = re.compile(r"/records/[a-z_]+/[a-zA-Z0-9_-]+/documents")


def reply(app, request, *, token=None, client_ip="127.0.0.1"):
    method, path = request.get("method"), request.get("path")
    body, upload = request.get("body"), request.get("upload")
    if not isinstance(path, str) or len(path) > 4096 or method not in ("GET", "POST", "PUT"):
        return 400, {"detail": "Invalid workspace request."}, token

    route = path.partition("?")[0]
    if "#" in path or not API_PATH.fullmatch(route):
        return 400, {"detail": "Invalid workspace request."}, token
    if body is not None and (not isinstance(body, str) or len(body) > 256_000):
        return 400, {"detail": "Invalid workspace request body."}, token

    files = None
    if upload is not None:
        if method != "POST" or not UPLOAD_PATH.fullmatch(route) or body is not None:
            return 400, {"detail": "Invalid attachment request."}, token
        try:
            filename, encoded = upload["filename"], upload["data"]
            if not isinstance(filename, str) or not 1 <= len(filename) <= 180 or not isinstance(encoded, str):
                raise ValueError("Invalid attachment metadata")
            if len(encoded) > MAX_ENCODED_DOCUMENT:
                return 413, {"detail": "Attachments may be up to 8 MB."}, token
            data = base64.b64decode(encoded, validate=True)
        except (KeyError, TypeError, ValueError, binascii.Error):
            return 400, {"detail": "Invalid attachment data."}, token
        if len(data) > MAX_DOCUMENT_BYTES:
            return 413, {"detail": "Attachments may be up to 8 MB."}, token
        files = {"file": (filename, data)}

    try:
        response = asyncio.run(send_to_workspace(app, method, path, body, files, token, client_ip))
        status = response.status_code
        if response.is_success and method == "POST":
            if route == "/login":
                token = response.cookies.get(SESSION_COOKIE)
            elif route == "/logout":
                token = None
        if status == 204:
            payload = None
        elif response.headers.get("Content-Type", "").startswith("application/json"):
            payload = response.json()
            if route == "/config":
                # Microsoft OAuth requires the standalone HTTP entry point.
                payload["entra"] = False
        elif response.is_success and response.headers.get("Content-Disposition", "").startswith("attachment"):
            payload = {"data": base64.b64encode(response.content).decode("ascii")}
        else:
            payload = {"detail": "The workspace could not complete the request."}
        return status, payload, token
    except (httpx.HTTPError, ValueError):
        LOGGER.exception("Workspace component API request failed")
        return 503, {"detail": "The workspace API is unavailable. Try again."}, token


async def send_to_workspace(app, method, path, body, files, token, client_ip):
    transport = httpx.ASGITransport(app=app, client=(client_ip, 0), raise_app_exceptions=False)
    headers = {"X-TA-Client": "workspace"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Cookie"] = f"{SESSION_COOKIE}={token}"
    async with httpx.AsyncClient(transport=transport, base_url="https://ta-workspace.internal") as client:
        return await client.request(method, "/api/ta" + path, content=body, files=files, headers=headers)
