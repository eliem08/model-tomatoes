import argparse
import csv
import json
import os
import sys

from .collect import Store
from .core import load_reviews, scores
from .invites import counted, create, revoke


def _fmt(v):
    return "--" if v is None else f"{v}%"


def build_parser():
    ap = argparse.ArgumentParser(prog="model-tomatoes")
    sub = ap.add_subparsers(dest="cmd", required=True)
    store = os.environ.get("MODEL_TOMATOES_STORE", "reviews-store.json")
    src = "a reviews JSON file; omit to score the collected store"
    s = sub.add_parser("scores")
    s.add_argument("reviews", nargs="?", help=src)
    s.add_argument("--verified-only", action="store_true", help="count invited reviewers only")
    m = sub.add_parser("model")
    m.add_argument("name")
    m.add_argument("reviews", nargs="?", help=src)
    m.add_argument("--verified-only", action="store_true", help="count invited reviewers only")
    r = sub.add_parser("review", help="collect one review (one per reviewer per model; a repeat updates it)")
    r.add_argument("model")
    r.add_argument("--reviewer", required=True)
    r.add_argument("--rating", type=float, required=True, help="0-5")
    r.add_argument("--text", default="")
    r.add_argument("--tags", nargs="*", default=[])
    r.add_argument("--hours", type=float, default=0, help="hours of real use")
    r.add_argument("--invite", default="", help="your invite token: makes the review verified")
    c = sub.add_parser("critic-add", help="grant critic status (only the operator can, reviewers cannot claim it)")
    c.add_argument("name")
    ic = sub.add_parser("invite-create", help="a private review link for one reviewer")
    ic.add_argument("--role", choices=["audience", "critic"], default="audience")
    ic.add_argument("--note", default="", help="who it is for, for your records")
    ic.add_argument("--days", type=int, default=30, help="days to use it the first time")
    il = sub.add_parser("invites", help="every invite, who used it and their reviews")
    ir = sub.add_parser("invite-revoke", help="cancel an invite; that reviewer's reviews stop counting")
    ir.add_argument("invite_id")
    iq = sub.add_parser("invites-required", help="on: only invited reviewers can review")
    iq.add_argument("state", choices=["on", "off"])
    for p in (s, m, r, c, ic, il, ir, iq):
        p.add_argument("--store", default=store)
    return ap


def _run(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.cmd in ("invite-create", "invites", "invite-revoke", "invites-required"):
        return _invites(a)
    if a.cmd in ("review", "critic-add"):
        st = Store(a.store)
        if a.cmd == "review":
            msg = st.add_review(a.model, a.reviewer, a.rating, a.text, a.tags, a.hours, a.invite)
        else:
            msg = f"{a.name}: {'now a critic' if st.add_critic(a.name) else 'already a critic'}"
        st.save()
        print(msg)
        return 0
    if a.reviews:
        with open(a.reviews, encoding="utf-8-sig") as fh:
            items = json.load(fh)
    else:
        items = counted(Store(a.store).doc, a.verified_only)
    sc = scores(load_reviews(items))
    if a.cmd == "scores":
        print(f"{'model':<14}{'tomatometer':>12}{'audience':>10}  label")
        for name, s in sorted(sc.items(), key=lambda kv: -(kv[1]["tomatometer"] or 0)):
            badge = "CERTIFIED FRESH" if s["certified_fresh"] else (s["label"] or "").upper()
            print(f"{name:<14}{_fmt(s['tomatometer']):>12}{_fmt(s['audience']):>10}  {badge}")
        return 0
    s = sc.get(a.name)
    if not s:
        print("no reviews", file=sys.stderr)
        return 1
    print(json.dumps(s, indent=2))
    return 0


def _invites(a) -> int:
    st = Store(a.store)
    doc = st.doc
    if a.cmd == "invite-create":
        iid, token = create(doc, a.role, a.note, a.days)
        base = os.environ.get("PUBLIC_URL", "").rstrip("/")
        print(f"{iid}: {a.role} invite" + (f" for {a.note}" if a.note else "") + f", first use within {a.days} days")
        print(f"  {base}/review?invite={token}" if base else f"  token: {token}  (set PUBLIC_URL to print a link)")
        print("  send it privately: whoever has it can review as this reviewer")
    elif a.cmd == "invites":
        reviews = {}
        for r in doc["reviews"]:
            if r.get("invite"):
                reviews[r["invite"]] = reviews.get(r["invite"], 0) + 1
        for iid, inv in doc.get("invites", {}).items():
            state = (
                "cancelled"
                if inv["revoked"]
                else (f"used by {inv['reviewer']}" if inv["reviewer"] else f"unused, expires {inv['expires']}")
            )
            print(f"{iid}  {inv['role']:<9}{state:<34}{reviews.get(iid, 0):>3} review(s)  {inv['note']}")
        if not doc.get("invites"):
            print("no invites yet: invite-create makes one")
        print(f"invites required: {'on' if doc.get('invites_required') else 'off'}")
    elif a.cmd == "invite-revoke":
        inv = revoke(doc, a.invite_id)
        n = sum(1 for r in doc["reviews"] if r.get("invite") == a.invite_id)
        print(f"{a.invite_id} cancelled" + (f"; {n} review(s) by {inv['reviewer']} no longer count" if n else ""))
    else:
        doc["invites_required"] = a.state == "on"
        print(
            "only invited reviewers can review now"
            if a.state == "on"
            else "anyone can review; invited ones are marked verified"
        )
    st.save()
    return 0


def main(argv=None):
    """Run the CLI; a bad input file or argument exits 2 with a one-line error instead of a traceback.

    Set AGENT_ECONOMY_DEBUG=1 to see the full traceback.
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        return _run(argv)
    except (OSError, ValueError, KeyError, csv.Error) as e:
        if os.environ.get("AGENT_ECONOMY_DEBUG"):
            raise
        msg = e.args[0] if isinstance(e, KeyError) and e.args else e
        print(f"error: {msg}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
