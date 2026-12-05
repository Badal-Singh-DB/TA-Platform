"""Workspace identity, session management and role administration."""
import hashlib
import re
import time
from secrets import compare_digest, token_urlsafe
from typing import Annotated
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from .ta_data import Account, AccountInput, LoginSession, LoginThrottle, Session, settings
from .ta_workflow import account_data, lock, lookup, password_hash, password_matches

router = APIRouter(prefix="/api/ta")
SESSION_COOKIE = "ta_platform_session"
SESSION_SECONDS = 8 * 3600


def database():
    with Session() as db:
        yield db


Db = Annotated[Session.class_, Depends(database)]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def commit(db):
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "A matching value already exists or its related record has changed.") from error


def current_actor(request: Request, db: Db):
    cookie = request.cookies.get(SESSION_COOKIE, "")
    session = db.get(LoginSession, digest(cookie)) if cookie and len(cookie) < 150 else None
    actor = db.get(Account, session.account_id) if session and session.expires > int(time.time()) else None
    if not actor or not actor.active:
        raise HTTPException(401, "Sign in to continue.")
    return actor


Actor = Annotated[Account, Depends(current_actor)]


def set_session(db, actor, response):
    now = int(time.time())
    token = token_urlsafe(32)
    db.execute(delete(LoginSession).where(LoginSession.expires <= now))
    db.add(LoginSession(id=digest(token), account_id=actor.id, expires=now + SESSION_SECONDS))
    db.commit()
    response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=settings.ta_secure_cookies,
                        samesite="lax", max_age=SESSION_SECONDS, path="/")


def external_url(value, host=None):
    if not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or (
            host and parsed.hostname != host):
        return None
    return value


def entra_enabled():
    return bool(re.fullmatch(r"[a-fA-F0-9-]{36}", settings.ta_entra_tenant)
                and settings.ta_entra_client and settings.ta_entra_redirect
                and settings.ta_entra_secret.get_secret_value())


@router.get("/config")
def config():
    return {"demo": settings.ta_demo, "entra": entra_enabled()}


@router.post("/login")
def login(payload: dict, request: Request, response: Response, db: Db):
    email, password = payload.get("email"), payload.get("password")
    if not isinstance(email, str) or not isinstance(password, str) or len(email) > 180 or len(password) > 256:
        raise HTTPException(422, "Enter a valid email and password.")
    email = email.strip().lower()
    now = int(time.time())
    throttle_id = digest(f"client:{request.client.host if request.client else 'unknown'}")
    lock(db)
    db.execute(delete(LoginThrottle).where(LoginThrottle.expires <= now))
    throttle = db.get(LoginThrottle, throttle_id)
    if throttle and throttle.attempts >= 12:
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    actor = db.scalar(select(Account).where(Account.email == email))
    valid = password_matches(password, actor.password if actor else "")
    if not valid or not actor or not actor.active or (entra_enabled() and actor.role != "Agency"):
        if throttle:
            throttle.attempts += 1
        else:
            db.add(LoginThrottle(id=throttle_id, expires=now + 900, attempts=1))
        db.commit()
        raise HTTPException(401, "Email or password is incorrect.")
    set_session(db, actor, response)
    return account_data(actor)


@router.get("/auth/entra")
def entra_signin():
    if not entra_enabled():
        raise HTTPException(503, "Microsoft sign-in is not configured.")
    state = token_urlsafe(32)
    params = {"client_id": settings.ta_entra_client, "response_type": "code",
              "redirect_uri": settings.ta_entra_redirect, "scope": "openid https://graph.microsoft.com/User.Read",
              "state": state, "response_mode": "query"}
    login_url = f"https://login.microsoftonline.com/{settings.ta_entra_tenant}/oauth2/v2.0/authorize"
    response = RedirectResponse(f"{login_url}?{urlencode(params)}")
    response.set_cookie("ta_platform_oauth_state", state, max_age=300, secure=settings.ta_secure_cookies,
                        httponly=True, samesite="lax", path="/api/ta/auth")
    return response


@router.get("/auth/callback")
def entra_callback(request: Request, db: Db, code: str = "", state: str = ""):
    expected = request.cookies.get("ta_platform_oauth_state", "")
    if not entra_enabled() or not code or len(state) > 128 or not expected or not compare_digest(expected, state):
        raise HTTPException(400, "Microsoft sign-in could not be verified.")
    endpoint = f"https://login.microsoftonline.com/{settings.ta_entra_tenant}/oauth2/v2.0/token"
    try:
        with httpx.Client(timeout=12) as client:
            exchange = client.post(endpoint, data={"client_id": settings.ta_entra_client, "code": code,
                "client_secret": settings.ta_entra_secret.get_secret_value(), "grant_type": "authorization_code",
                "redirect_uri": settings.ta_entra_redirect})
            exchange.raise_for_status()
            profile = client.get("https://graph.microsoft.com/v1.0/me?$select=id",
                                 headers={"Authorization": f"Bearer {exchange.json()['access_token']}"})
            profile.raise_for_status()
            subject = profile.json()["id"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise HTTPException(502, "Microsoft sign-in is unavailable.") from error
    actor = db.scalar(select(Account).where(Account.entra_subject == subject, Account.active.is_(True)))
    if not actor or actor.role == "Agency":
        raise HTTPException(403, "This Microsoft account is not assigned to the workspace.")
    response = RedirectResponse("/")
    response.delete_cookie("ta_platform_oauth_state", path="/api/ta/auth")
    set_session(db, actor, response)
    return response


@router.get("/me")
def me(actor: Actor):
    return account_data(actor)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Db, actor: Actor):
    db.execute(delete(LoginSession).where(LoginSession.id == digest(request.cookies[SESSION_COOKIE])))
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.status_code = 204
    return response


def require_admin(actor):
    if actor.role != "Admin":
        raise HTTPException(403, "Administrator access is required.")


@router.get("/users")
def users(db: Db, actor: Actor):
    require_admin(actor)
    return [account_data(account) for account in db.scalars(select(Account).order_by(Account.name))]


def write_account(payload, db, actor, target=None):
    require_admin(actor)
    lock(db)
    if target and target == actor.id and (payload.role != "Admin" or not payload.active):
        raise HTTPException(409, "Keep your own administrator access active.")
    record = db.get(Account, target) if target else Account()
    if not record:
        raise HTTPException(404, "User not found.")
    if payload.agency_id:
        lookup(db, "agencies", payload.agency_id)
    if (payload.role == "Agency") != bool(payload.agency_id):
        raise HTTPException(422, "Agency accounts require an agency.")
    for project_id in payload.project_ids:
        lookup(db, "projects", project_id)
    password = payload.password.get_secret_value()
    if payload.active and not (password or payload.entra_subject or record.password):
        raise HTTPException(422, "Set a password or a Microsoft directory object ID.")
    for key, value in payload.model_dump(exclude={"password"}).items():
        setattr(record, key, value)
    if password:
        record.password = password_hash(password)
    db.add(record)
    if target:
        db.execute(delete(LoginSession).where(LoginSession.account_id == target))
    commit(db)
    return account_data(record)


@router.post("/users", status_code=201)
def create_user(payload: AccountInput, db: Db, actor: Actor):
    return write_account(payload, db, actor)


@router.put("/users/{target}")
def update_user(target: str, payload: AccountInput, db: Db, actor: Actor):
    return write_account(payload, db, actor, target)

