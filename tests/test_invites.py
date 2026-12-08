"""Reviewer invite links, verified reviews and the reviewer's page in the hosted app."""

import contextlib
import io
import os
import pathlib
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from model_tomatoes.__main__ import main
from model_tomatoes.collect import Store
from model_tomatoes.invites import counted, create, redeem, revoke


class InviteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.st = Store(os.path.join(self.tmp.name, "s.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_use_binds_the_name(self):
        _, token = create(self.st.doc, "critic", "Ana")
        self.assertNotIn(token, str(self.st.doc))  # only a hash is stored
        self.assertIn("critic review of Nova (verified)", self.st.add_review("Nova", "Ana", 4.5, invite=token))
        self.st.add_review("Nova", "", 4.0, invite=token)  # later reviews need no name
        self.assertEqual(len(self.st.doc["reviews"]), 1)  # the second replaced the first
        with self.assertRaisesRegex(ValueError, "belongs to ana"):
            redeem(self.st.doc, token, "mallory")
        with self.assertRaisesRegex(ValueError, "invited reviewer"):
            self.st.add_review("Nova", "ana", 0.5)  # the name without the link
        with self.assertRaisesRegex(ValueError, "not valid"):
            self.st.add_review("Nova", "x", 3, invite="guess")

    def test_expiry_names_and_required(self):
        _, old = create(self.st.doc, days=1, today=date(2026, 1, 1))
        with self.assertRaisesRegex(ValueError, "expired"):
            redeem(self.st.doc, old, "bo", today=date(2026, 1, 3))
        _, a = create(self.st.doc)
        _, b = create(self.st.doc)
        self.st.add_review("Nova", "Cy", 3, invite=a)
        with self.assertRaisesRegex(ValueError, "already used by another"):
            self.st.add_review("Nova", "cy", 3, invite=b)
        with self.assertRaisesRegex(ValueError, "give your name"):
            self.st.add_review("Nova", "", 3, invite=b)
        self.st.doc["invites_required"] = True
        with self.assertRaisesRegex(ValueError, "need an invite"):
            self.st.add_review("Nova", "dee", 3)

    def test_revoked_reviews_stop_counting(self):
        iid, token = create(self.st.doc)
        self.st.add_review("Nova", "ana", 5, invite=token)
        self.st.add_review("Nova", "bob", 1)
        self.assertEqual([r["reviewer"] for r in counted(self.st.doc, verified_only=True)], ["ana"])
        self.assertEqual(len(counted(self.st.doc)), 2)
        revoke(self.st.doc, iid)
        self.assertEqual([r["reviewer"] for r in counted(self.st.doc)], ["bob"])
        self.assertEqual(counted(self.st.doc, verified_only=True), [])

    def test_cli(self):
        store = os.path.join(self.tmp.name, "c.json")

        def cli(*argv):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = main([*argv, "--store", store])
            return code, out.getvalue()

        _, out = cli("invite-create", "--note", "Ana")
        token = re.search(r"token: (\S+)", out).group(1)
        self.assertEqual(cli("review", "Nova", "--reviewer", "Ana", "--rating", "4", "--invite", token)[0], 0)
        self.assertIn("used by ana", cli("invites")[1])
        self.assertIn("1 review(s) by ana no longer count", cli("invite-revoke", "INV001")[1])
        self.assertIn("only invited", cli("invites-required", "on")[1])


class PageTests(unittest.TestCase):
    def setUp(self):
        from model_tomatoes.web import make_server

        self.tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self.tmp.name)
        self.store = str(self.data / "model-tomatoes-reviews-store.json")
        st = Store(self.store)
        _, self.token = create(st.doc, "critic", "Ana")
        st.save()
        self.srv = make_server("127.0.0.1", 0, self.data, "sk_x")
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def call(self, path, form=None):
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, data=data), timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def test_form_and_submit_without_an_api_key(self):
        code, page = self.call("/review?invite=" + self.token)
        self.assertEqual(code, 200)
        self.assertIn('name="reviewer"', page)
        form = {
            "invite": self.token,
            "reviewer": "Ana",
            "model": "Nova-3",
            "rating": "4.5",
            "hours": "120",
            "text": "<b>solid</b>",
        }
        code, page = self.call("/review", form)
        self.assertEqual(code, 200, page)
        self.assertIn("critic review of Nova-3 (verified)", page)
        self.assertNotIn("<b>solid</b>", page)
        self.assertEqual(Store(self.store).doc["reviews"][0]["reviewer"], "ana")
        code, page = self.call("/review?invite=" + self.token)
        self.assertIn('value="ana" disabled', page)  # the name is fixed after the first review

    def test_bad_token_and_bad_number(self):
        code, page = self.call("/review", {"invite": "nope", "reviewer": "x", "model": "m", "rating": "3"})
        self.assertEqual(code, 400)
        self.assertIn("not valid", page)
        code, page = self.call("/review", {"invite": self.token, "reviewer": "x", "model": "m", "rating": "lots"})
        self.assertIn("must be numbers", page)
        self.assertEqual(self.call("/review")[0], 400)
        self.assertEqual(Store(self.store).doc["reviews"], [])


if __name__ == "__main__":
    unittest.main()
