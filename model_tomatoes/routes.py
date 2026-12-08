"""The reviewer's page in the hosted app: GET /review?invite=<token> shows the form, POST /review saves it.

No API key is involved: the invite token is the reviewer's credential (see invites.py). The review lands in the
same store the API's commands use, so `scores` counts it straight away.
"""

from __future__ import annotations

import html
import threading
from urllib.parse import parse_qs

from .collect import Store
from .invites import form_page, query_token

STORE_FILE = "model-tomatoes-reviews-store.json"  # the same file the API's commands use
MAX_FORM = 20_000
_lock = threading.Lock()
HTML = "text/html; charset=utf-8"


def _store(handler) -> Store:
    return Store(str(handler.data_dir / STORE_FILE))


def show(handler):
    token = query_token(handler.path)
    if not token:
        return 400, HTML, b"<p>This page needs the invite link you were sent.</p>"
    with _lock:
        doc = _store(handler).doc
    return 200, HTML, form_page(doc, token).encode("utf-8")


def submit(handler, body: bytes):
    if len(body) > MAX_FORM:
        return 413, HTML, b"<p>That review is too long.</p>"
    form = {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}
    token = form.get("invite", "")
    if not token:
        return 400, HTML, b"<p>This page needs the invite link you were sent.</p>"
    with _lock:
        st = _store(handler)
        try:
            rating, hours = float(form.get("rating", "")), float(form.get("hours") or 0)
            msg = st.add_review(
                form.get("model", ""), form.get("reviewer", ""), rating, form.get("text", ""), (), hours, token
            )
            st.save()
        except ValueError as e:
            text = str(e) if "could not convert" not in str(e) else "rating and hours must be numbers"
            page = form_page(st.doc, token, f'<p class="err">{html.escape(text)}</p>', form)
            return 400, HTML, page.encode("utf-8")
    page = form_page(st.doc, token, f"<p><b>Thank you.</b> {html.escape(msg)}. You can review another model below.</p>")
    return 200, HTML, page.encode("utf-8")


GET_ROUTES = {"/review": show}
ROUTES = {"/review": submit}
