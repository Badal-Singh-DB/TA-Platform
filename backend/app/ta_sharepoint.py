"""Persist managed recruiting documents to an approved SharePoint library."""

from hashlib import sha256
from pathlib import Path
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from .ta_data import Document, Session, SharePointDocument, settings, sqlite
from .ta_workflow import lock

GRAPH = "https://graph.microsoft.com/v1.0"
MAX_DOCUMENT_BYTES = 8 * 1024 * 1024


class GraphRepository:
    def __init__(self, client):
        self.client = client
        self.token = ""

    def authorization(self):
        if not self.token:
            try:
                tenant = UUID(settings.ta_entra_tenant)
                client_id = UUID(settings.ta_sharepoint_client)
            except ValueError as error:
                raise HTTPException(503, "SharePoint identity is not configured.") from error
            if not settings.ta_sharepoint_secret.get_secret_value():
                raise HTTPException(503, "SharePoint identity is not configured.")
            endpoint = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
            response = self.client.post(endpoint, data={
                "client_id": str(client_id),
                "client_secret": settings.ta_sharepoint_secret.get_secret_value(),
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            })
            response.raise_for_status()
            self.token = response.json()["access_token"]
        return {"Authorization": f"Bearer {self.token}"}

    def upload(self, document):
        drive = settings.ta_sharepoint_drive
        folder = settings.ta_sharepoint_folder
        if not drive or not folder:
            raise HTTPException(503, "SharePoint library and folder are not configured.")
        filename = document.id + Path(document.filename).suffix.lower()
        target = f"{GRAPH}/drives/{quote(drive, safe='')}/items/{quote(folder, safe='')}:/{filename}:/content"
        response = self.client.put(target, headers={**self.authorization(), "Content-Type": "application/octet-stream"},
                                   content=document.payload)
        response.raise_for_status()
        return response.json()["id"]

    def download(self, replica):
        target = f"{GRAPH}/drives/{quote(replica.drive_id, safe='')}/items/{quote(replica.item_id, safe='')}/content"
        with self.client.stream("GET", target, headers=self.authorization(), follow_redirects=False) as response:
            if response.status_code == 302:
                location = response.headers["location"]
            else:
                return self.read_content(response, replica.checksum)
        uri = urlsplit(location)
        host = uri.hostname or ""
        if (uri.scheme != "https" or uri.username or uri.port not in {None, 443}
                or not host.endswith((".sharepoint.com", ".1drv.com", ".sharepointonline.com"))):
            raise HTTPException(502, "SharePoint returned an unsupported document address.")
        with self.client.stream("GET", location, follow_redirects=False) as content:
            return self.read_content(content, replica.checksum)

    @staticmethod
    def read_content(response, checksum):
        response.raise_for_status()
        contents = bytearray()
        for chunk in response.iter_bytes(chunk_size=65536):
            contents.extend(chunk)
            if len(contents) > MAX_DOCUMENT_BYTES:
                raise HTTPException(502, "The stored SharePoint document is larger than expected.")
        if sha256(contents).hexdigest() != checksum:
            raise HTTPException(502, "The stored SharePoint document has changed.")
        return bytes(contents)


def fetch_payload(db, document):
    if document.payload:
        return document.payload
    replica = db.get(SharePointDocument, document.id)
    if not replica:
        raise HTTPException(404, "Document content is unavailable.")
    try:
        with httpx.Client(timeout=15) as client:
            return GraphRepository(client).download(replica)
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise HTTPException(502, "Could not read the SharePoint document.") from error


def synchronize(repository, limit=100):
    target_drive = settings.ta_sharepoint_drive
    if not target_drive or not settings.ta_sharepoint_folder:
        raise HTTPException(503, "SharePoint library and folder are not configured.")
    with Session() as db:
        pending = list(db.scalars(select(Document.id).where(
            ~select(SharePointDocument.document_id).where(
                SharePointDocument.document_id == Document.id).exists()
        ).order_by(Document.created_at, Document.id).limit(limit)))
    synced, failed = 0, 0
    for document_id in pending:
        with Session.begin() as db:
            if sqlite:
                lock(db)
            document = db.scalar(select(Document).where(Document.id == document_id)
                                 .with_for_update(skip_locked=True))
            if not document or db.get(SharePointDocument, document_id):
                continue
            try:
                item_id = repository.upload(document)
            except (HTTPException, httpx.HTTPError, KeyError, ValueError):
                failed += 1
                continue
            db.add(SharePointDocument(document_id=document.id, drive_id=target_drive, item_id=item_id,
                                      checksum=sha256(document.payload).hexdigest()))
            document.payload = b""
            synced += 1
    return synced, failed


def main():
    try:
        with httpx.Client(timeout=18) as client:
            synced, failed = synchronize(GraphRepository(client))
    except HTTPException as error:
        print(error.detail)
        return 1
    print(f"SharePoint documents synchronized: {synced}; pending retry: {failed}")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())

