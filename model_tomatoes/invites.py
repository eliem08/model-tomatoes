"""Reviewer invite links and verified reviews.

The operator invites each reviewer: `invite-create --note "Ana, ML lead at Acme"` (or `--role critic`) prints a
private link, `<PUBLIC_URL>/review?invite=<token>`, or just the token without PUBLIC_URL. The first review sent
with an invite binds it to the reviewer's name; after that the invite belongs to that person only. Reviews
sent with an invite are marked verified; a critic invite makes them critic reviews.

- `invites` lists every invite, who used it and how many reviews it carries; `invite-revoke ID` cancels one, and
  that reviewer's reviews stop counting (a fake account found later is removed from every score at once).
- `invites-required on` refuses any review without an invite, so only people you invited can score models.
- `scores --verified-only` counts invited reviewers only.

Only a hash of each token is stored, so the store file alone cannot be used to post reviews.
"""

from __future__ import annotations

import hashlib
import html
import secrets
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

ROLES = ("audience", "critic")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create(doc: dict, role: str = "audience", note: str = "", days: int = 30, today: date | None = None):
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if not 1 <= days <= 365:
        raise ValueError("--days must be between 1 and 365")
    invites = doc.setdefault("invites", {})
    iid = f"INV{len(invites) + 1:03d}"
    token = secrets.token_urlsafe(18)
    invites[iid] = {
        "hash": _hash(token),
        "role": role,
        "note": " ".join(note.split())[:200],
        "expires": ((today or date.today()) + timedelta(days=days)).isoformat(),
        "reviewer": "",
        "revoked": False,
    }
    return iid, token


def redeem(doc: dict, token: str, reviewer: str, today: date | None = None) -> tuple[str, dict]:
    """(invite id, invite) for a valid token; binds it to `reviewer` on first use."""
    h = _hash(token or "")
    match = [(i, v) for i, v in doc.get("invites", {}).items() if secrets.compare_digest(v["hash"], h)]
    if not match:
        raise ValueError("this invite link is not valid")
    iid, inv = match[0]
    if inv["revoked"]:
        raise ValueError("this invite was cancelled")
    if not inv["reviewer"] and (today or date.today()).isoformat() > inv["expires"]:
        raise ValueError("this invite has expired; ask for a new one")
    if inv["reviewer"] and reviewer and inv["reviewer"] != reviewer:
        raise ValueError(f"this invite belongs to {inv['reviewer']}")
    if not inv["reviewer"]:
        if not reviewer:
            raise ValueError("give your name with the first review")
        taken = {i["reviewer"] for i in doc["invites"].values() if i["reviewer"]}
        if reviewer in taken:
            raise ValueError("that name is already used by another invited reviewer")
        inv["reviewer"] = reviewer
    return iid, inv


def revoke(doc: dict, iid: str) -> dict:
    inv = doc.get("invites", {}).get(iid)
    if not inv:
        raise ValueError(f"no invite {iid!r}")
    inv["revoked"] = True
    return inv


def counted(doc: dict, verified_only: bool = False) -> list[dict]:
    """The reviews that count: never those from a cancelled invite; only invited ones with verified_only."""
    invites = doc.get("invites", {})
    out = []
    for r in doc["reviews"]:
        iid = r.get("invite")
        if iid and invites.get(iid, {}).get("revoked", True):
            continue
        if verified_only and not iid:
            continue
        out.append({k: v for k, v in r.items() if k != "invite"})
    return out


# --- the reviewer's page, served by the hosted app (GET /review, POST /review) ---

FORM = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Write a review</title><style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:560px;margin:32px auto;padding:0 16px;color:#1d232a}}
label{{display:block;margin:14px 0 4px;font-weight:600}}input,textarea,select{{width:100%;box-sizing:border-box;
padding:8px;font:inherit;border:1px solid #c5ccd3;border-radius:6px}}textarea{{min-height:140px}}
button{{margin-top:18px;padding:10px 18px;font:inherit;border:0;border-radius:6px;background:#2f6f4f;color:#fff}}
.note{{color:#5b6670;font-size:14px}}.err{{color:#a12c2c}}</style></head><body>
<h1>Write a review</h1>{message}
<form method="post" action="/review">
<input type="hidden" name="invite" value="{token}">
<label for="reviewer">Your name</label>{reviewer}
<label for="model">Model</label><input id="model" name="model" required maxlength="80" value="{model}">
<label for="rating">Rating, 0 to 5</label><input id="rating" name="rating" type="number" min="0" max="5"
step="0.5" required value="{rating}">
<label for="hours">Hours you have used it</label><input id="hours" name="hours" type="number" min="0" step="1"
value="{hours}">
<label for="text">Your review</label><textarea id="text" name="text" maxlength="2000">{text}</textarea>
<button type="submit">Send review</button></form>
<p class="note">This link is yours: reviews sent with it are marked verified{critic}. Sending a second review of
the same model replaces your first.</p></body></html>"""


def form_page(doc: dict, token: str, message: str = "", values: dict | None = None) -> str:
    v = values or {}
    inv = None
    h = _hash(token or "")
    for i in doc.get("invites", {}).values():
        if secrets.compare_digest(i["hash"], h):
            inv = i
    if inv and inv["reviewer"]:
        reviewer = f'<input id="reviewer" value="{html.escape(inv["reviewer"])}" disabled>'
    else:
        reviewer = (
            f'<input id="reviewer" name="reviewer" required maxlength="60" '
            f'value="{html.escape(v.get("reviewer", ""))}">'
        )
    return FORM.format(
        message=message,
        token=html.escape(token or ""),
        reviewer=reviewer,
        model=html.escape(v.get("model", "")),
        rating=html.escape(v.get("rating", "")),
        hours=html.escape(v.get("hours", "")),
        text=html.escape(v.get("text", "")),
        critic=" as a critic review" if inv and inv["role"] == "critic" else "",
    )


def query_token(path: str) -> str:
    return (parse_qs(urlsplit(path).query).get("invite") or [""])[0]
