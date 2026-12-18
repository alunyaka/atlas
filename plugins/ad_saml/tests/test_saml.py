"""Offline SP-initiated login through the real WSGI app, python3-saml and xmlsec."""

import base64
import json
import os
import secrets
import subprocess
import time
import unittest
import zlib
from copy import deepcopy
from http.cookies import SimpleCookie
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit
from wsgiref.headers import Headers
from wsgiref.util import setup_testing_defaults

from lxml import etree
from onelogin.saml2.constants import OneLogin_Saml2_Constants as SAML
from onelogin.saml2.utils import OneLogin_Saml2_Utils

from tools.admin import Store, digest
from tools.company import App


BASE = "https://atlas.example.org"
METADATA = "/auth/corporate/metadata"
CALLBACK = "/auth/corporate/callback"
RETURN = "/?project=desk#/architecture?zoom=2"
SUBJECT = "Exact-ID-42"
GROUPS = "http://schemas.microsoft.com/ws/2008/06/identity/claims/groups"
GROUP_RULES = {
    "Desk QA": {"desk": "qa"},
    "Desk developers": {"desk": "developer"},
    "Partners": {"private": "guest"},
}
FLOW = "__Host-atlas-flow"
SESSION = "__Host-atlas"
NS = {"saml": SAML.NS_SAML, "samlp": SAML.NS_SAMLP, "md": SAML.NS_MD}


class Flow(NamedTuple):
    request_id: str
    state: str
    cookie: str


def timestamp(offset=0):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + offset))


def certificate(folder, name):
    key, cert = folder / (name + ".key"), folder / (name + ".pem")
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-days", "1",
            "-nodes", "-subj", f"/CN={name}.example.org", "-keyout", key, "-out", cert,
        ],
        check=True,
        stderr=subprocess.PIPE,
    )
    return key.read_bytes(), cert.read_bytes()


class SamlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.trusted = certificate(cls.folder, "idp")
        cls.other = certificate(cls.folder, "other")

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / "plugins.json"
        env = patch.dict(os.environ, ATLAS_PLUGINS_FILE=str(self.config), ATLAS_HTTP_LOCAL="0", ATLAS_LOCAL_DEMO="0")
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(Path(temp.name) / "data")
        self.password = secrets.token_urlsafe(24)
        self.store.account("member", self.password, "member@example.org")
        for project in ("desk", "private"):
            self.store.register(project, f"https://git.example.org/{project}.git", "atlas", "main")
        self.store.grant("member", "desk", "viewer")
        self.settings = {
            "base_url": BASE,
            "sp_entity_id": BASE + METADATA,
            "idp_entity_id": "http://idp.example.org/adfs/services/trust",
            "sso_url": "https://idp.example.org/adfs/ls/",
            "certificate_file": str(self.folder / "idp.pem"),
        }
        self.configure()

    def configure(self, *, policy=None, **changes):
        if policy is None:
            policy = {"users": {SUBJECT: "member", "Removed-ID": "removed"}}
        plugin = {
            "id": "corporate", "module": "plugins.ad_saml", "label": "Active Directory",
            "settings": {**self.settings, **changes},
            **policy,
        }
        self.config.write_text(json.dumps({"version": 1, "plugins": [plugin]}), encoding="utf-8")
        self.app = App(self.store)

    def request(self, path, *, status=200, cookie="", payload=None, csrf="", form=None):
        env = {
            "REQUEST_METHOD": "GET", "PATH_INFO": path, "HTTP_COOKIE": cookie,
            "wsgi.url_scheme": "https", "HTTP_HOST": "internal.example.org",
            "HTTP_X_FORWARDED_HOST": "proxy.example.org",
        }
        if payload is not None:
            env.update(CONTENT_TYPE="application/json", HTTP_X_ATLAS="1", HTTP_X_ATLAS_CSRF=csrf)
            raw = json.dumps(payload).encode()
        if form is not None:
            env.update(CONTENT_TYPE="application/x-www-form-urlencoded", HTTP_SEC_FETCH_SITE="cross-site")
            raw = urlencode(form).encode()
        if payload is not None or form is not None:
            env.update(REQUEST_METHOD="POST", CONTENT_LENGTH=str(len(raw)))
            env["wsgi.input"] = BytesIO(raw)
        setup_testing_defaults(env)
        sent = []
        body = b"".join(self.app(env, lambda code, fields: sent.append((code, Headers(fields)))))
        (code, headers), = sent
        self.assertEqual(int(code.split()[0]), status)
        cookies = SimpleCookie()
        for item in headers.get_all("Set-Cookie"):
            cookies.load(item)
        return headers, cookies, body

    def begin(self):
        _, cookies, body = self.request(
            "/api/auth-start", payload={"provider": "corporate", "return_to": RETURN}
        )
        redirect = urlsplit(json.loads(body)["url"])
        self.assertEqual(redirect._replace(query="").geturl(), self.settings["sso_url"])
        params = parse_qs(redirect.query)
        xml = zlib.decompress(base64.b64decode(params["SAMLRequest"][0]), -15)
        request = etree.fromstring(xml)
        self.assertEqual(request.tag, f"{{{SAML.NS_SAMLP}}}AuthnRequest")
        self.assertEqual(request.get("Destination"), self.settings["sso_url"])
        self.assertEqual(request.get("AssertionConsumerServiceURL"), BASE + CALLBACK)
        self.assertEqual(request.get("ProtocolBinding"), SAML.BINDING_HTTP_POST)
        self.assertEqual(request.findtext("saml:Issuer", namespaces=NS), BASE + METADATA)
        item = cookies[FLOW]
        self.assertTrue(item["secure"] and item["httponly"] and item.value)
        self.assertEqual((item["samesite"], item["path"], item["max-age"]), ("None", "/", "300"))
        self.assertNotEqual(params["RelayState"][0], item.value)
        return Flow(request.attrib["ID"], params["RelayState"][0], FLOW + "=" + item.value)

    def message(self, flow, *, subject=SUBJECT, attributes=()):
        # Only the synthetic IdP, local test constants and the SP's own request ID.
        issuer = self.settings["idp_entity_id"]
        now, expiry = timestamp(), timestamp(180)
        root = etree.fromstring(f"""
          <samlp:Response xmlns:samlp="{SAML.NS_SAMLP}" xmlns:saml="{SAML.NS_SAML}"
            ID="_{secrets.token_hex(16)}" Version="2.0" IssueInstant="{now}"
            Destination="{BASE + CALLBACK}" InResponseTo="{flow.request_id}">
            <saml:Issuer>{issuer}</saml:Issuer>
            <samlp:Status><samlp:StatusCode Value="{SAML.STATUS_SUCCESS}"/></samlp:Status>
            <saml:Assertion ID="_{secrets.token_hex(16)}" Version="2.0" IssueInstant="{now}">
              <saml:Issuer>{issuer}</saml:Issuer>
              <saml:Subject>
                <saml:NameID Format="{SAML.NAMEID_PERSISTENT}"/>
                <saml:SubjectConfirmation Method="{SAML.CM_BEARER}">
                  <saml:SubjectConfirmationData Recipient="{BASE + CALLBACK}"
                    InResponseTo="{flow.request_id}" NotOnOrAfter="{expiry}"/>
                </saml:SubjectConfirmation>
              </saml:Subject>
              <saml:Conditions NotBefore="{timestamp(-30)}" NotOnOrAfter="{expiry}">
                <saml:AudienceRestriction><saml:Audience>{BASE + METADATA}</saml:Audience></saml:AudienceRestriction>
              </saml:Conditions>
              <saml:AuthnStatement AuthnInstant="{now}" SessionIndex="_session">
                <saml:AuthnContext><saml:AuthnContextClassRef>{SAML.AC_PASSWORD_PROTECTED}</saml:AuthnContextClassRef></saml:AuthnContext>
              </saml:AuthnStatement>
              <saml:AttributeStatement>
                <saml:Attribute Name="role"><saml:AttributeValue>administrator</saml:AttributeValue></saml:Attribute>
              </saml:AttributeStatement>
            </saml:Assertion>
          </samlp:Response>""")
        root.find(".//saml:NameID", NS).text = subject
        statement = root.find(".//saml:AttributeStatement", NS)
        for name, values in attributes:
            attribute = etree.SubElement(statement, f"{{{SAML.NS_SAML}}}Attribute", Name=name)
            for value in values:
                etree.SubElement(attribute, f"{{{SAML.NS_SAML}}}AttributeValue").text = value
        return root

    def signed(self, root, *, assertion="trusted", response="trusted"):
        def sign(element, signer):
            keys = {"trusted": self.trusted, "other": self.other}
            return OneLogin_Saml2_Utils.add_sign(etree.tostring(element), *keys[signer])

        if assertion:
            child = root.find("saml:Assertion", NS)
            root.replace(child, etree.fromstring(sign(child, assertion)))
        return sign(root, response) if response else etree.tostring(root)

    def exchange(self, flow, xml, *, reject=False):
        form = {"RelayState": flow.state, "SAMLResponse": base64.b64encode(xml).decode()}
        headers, cookies, body = self.request(CALLBACK, status=303, cookie=flow.cookie, form=form)
        if reject:
            self.assertEqual(headers["Location"], "/?auth_error=1")
            self.assertNotIn(SESSION, cookies)
            for sensitive in (SUBJECT, form["SAMLResponse"], "Traceback"):
                self.assertNotIn(sensitive.encode(), body)
            with self.store.db() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)
            return
        self.assertEqual(headers["Location"], RETURN)
        session = cookies[SESSION]
        self.assertTrue(session["secure"] and session["httponly"] and session.value)
        self.assertEqual((session["samesite"], session["max-age"]), ("Lax", "28800"))
        return SESSION + "=" + session.value

    def callback(self, flow, xml, *, reject=False):
        cookie = self.exchange(flow, xml, reject=reject)
        if reject:
            return
        info = json.loads(self.request("/api/session", cookie=cookie)[2])
        self.assertEqual(info["user"], "member")
        self.assertFalse(info["administrator"])
        self.assertEqual([project["id"] for project in info["projects"]], ["desk"])
        self.request("/api/catalog", status=403, cookie=cookie)
        self.request("/api/logout", status=403, payload={}, cookie=cookie)
        self.request("/api/logout", payload={}, cookie=cookie, csrf=info["csrf"])
        self.request("/api/session", status=401, cookie=cookie)

    def test_adfs_login(self):
        providers = json.loads(self.request("/api/auth-providers")[2])
        self.assertEqual(providers, {"providers": [{"id": "corporate", "label": "Active Directory"}]})
        metadata = etree.fromstring(self.request(METADATA)[2])
        self.assertEqual(metadata.get("entityID"), BASE + METADATA)
        acs = metadata.find(".//md:AssertionConsumerService", NS)
        self.assertEqual(acs.get("Location"), BASE + CALLBACK)
        self.assertEqual(acs.get("Binding"), SAML.BINDING_HTTP_POST)
        flow = self.begin()
        xml = self.signed(self.message(flow))
        self.callback(flow, xml)
        self.callback(flow, xml, reject=True)
        with self.store.db() as db:
            rows = db.execute("SELECT user FROM audit WHERE action='login:corporate'").fetchall()
            self.assertEqual([row["user"] for row in rows], ["member"])
        _, cookies, _ = self.request("/api/login", payload={"name": "member", "password": self.password})
        self.assertTrue(cookies[SESSION].value)

    def test_entra_login_without_attributes(self):
        self.settings.update(
            idp_entity_id="https://sts.windows.net/00000000-0000-0000-0000-000000000001/",
            sso_url="https://login.microsoftonline.com/00000000-0000-0000-0000-000000000001/saml2",
            nameid_format=SAML.NAMEID_PERSISTENT,
        )
        self.configure()
        flow = self.begin()
        root = self.message(flow)
        attrs = root.find(".//saml:AttributeStatement", NS)
        attrs.getparent().remove(attrs)
        self.callback(flow, self.signed(root))
        flow = self.begin()
        root = self.message(flow)
        root.find(".//saml:NameID", NS).set("Format", SAML.NAMEID_EMAIL_ADDRESS)
        self.callback(flow, self.signed(root), reject=True)

    def test_explicit_subject_and_existing_account(self):
        for name in ("member", "member@example.org", SUBJECT.lower(), " " + SUBJECT, "Removed-ID"):
            with self.subTest(name=name):
                flow = self.begin()
                root = self.message(flow)
                root.find(".//saml:NameID", NS).text = name
                self.callback(flow, self.signed(root), reject=True)
        with self.store.db() as db:
            self.assertEqual([row["id"] for row in db.execute("SELECT id FROM users")], ["member"])

    def test_both_signatures_required(self):
        for options in (
            {"assertion": None}, {"response": None}, {"response": None, "assertion": None},
            {"assertion": "other"}, {"response": "other"}, {"response": "other", "assertion": "other"},
        ):
            with self.subTest(changes=options):
                flow = self.begin()
                self.callback(flow, self.signed(self.message(flow), **options), reject=True)
        flow = self.begin()
        xml = self.signed(self.message(flow))
        # Attribute claims are ignored by Atlas. Only the signature detects this change.
        self.assertIn(b"administrator", xml)
        self.callback(flow, xml.replace(b"administrator", b"viewer"), reject=True)
        self.callback(flow, xml, reject=True)

    def test_signed_conditions(self):
        # Each bad claim is signed by the trusted IdP, isolating semantic checks.
        for element, attribute, value in (
            ("Response", "Destination", BASE + CALLBACK + "/other"),
            ("Response", "Destination", None),
            ("Response", "InResponseTo", "_other"),
            ("Response", "InResponseTo", None),
            ("Response", "IssueInstant", timestamp(-900)),
            ("Assertion", "IssueInstant", timestamp(600)),
            ("SubjectConfirmationData", "InResponseTo", "_other"),
            ("SubjectConfirmationData", "InResponseTo", None),
            ("SubjectConfirmationData", "Recipient", BASE + CALLBACK + "/other"),
            ("SubjectConfirmationData", "Recipient", None),
            ("SubjectConfirmationData", "NotOnOrAfter", timestamp(-600)),
            ("Conditions", "NotBefore", timestamp(600)),
            ("Conditions", "NotOnOrAfter", timestamp(-600)),
            ("Conditions", "NotBefore", None),
            ("AuthnStatement", "AuthnInstant", timestamp(600)),
            ("AuthnStatement", "SessionNotOnOrAfter", timestamp(-600)),
            ("NameID", "Format", SAML.NAMEID_TRANSIENT),
        ):
            with self.subTest(element=element, attribute=attribute, value=value):
                flow = self.begin()
                root = self.message(flow)
                node = root if element == "Response" else root.find(".//saml:" + element, NS)
                if value is None:
                    del node.attrib[attribute]
                else:
                    node.set(attribute, value)
                self.callback(flow, self.signed(root), reject=True)
        for path in ("saml:Issuer", "saml:Assertion/saml:Issuer", ".//saml:Audience"):
            with self.subTest(path=path):
                flow = self.begin()
                root = self.message(flow)
                root.find(path, NS).text += "/other"
                self.callback(flow, self.signed(root), reject=True)
        flow = self.begin()
        root = self.message(flow)
        restriction = root.find(".//saml:AudienceRestriction", NS)
        etree.SubElement(restriction, f"{{{SAML.NS_SAML}}}Audience").text = BASE + "/other"
        self.callback(flow, self.signed(root), reject=True)

    def test_browser_and_request_binding(self):
        first, second = self.begin(), self.begin()
        self.assertNotEqual(first.request_id, second.request_id)
        self.assertNotEqual(first.state, second.state)
        xml = self.signed(self.message(first))
        self.callback(first._replace(cookie=second.cookie), xml, reject=True)
        self.callback(second, xml, reject=True)
        flow = self.begin()
        self.callback(flow, b"not an XML document", reject=True)

    def test_invalid_settings(self):
        for changes in (
            {"base_url": "http://atlas.example.org"},
            {"sso_url": "http://idp.example.org/adfs/ls/"},
            {"certificate_file": str(self.folder / "missing.pem")},
            {"nameid_format": SAML.NAMEID_TRANSIENT},
            {"groups_attribute": ""},
            {"groups_attribute": GROUPS + " "},
            {"groups_attribute": "g" * 513},
            {"groups_attribute": [GROUPS]},
            {"groups_attribute": "http://schemas.microsoft.com/claims/groups.link"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.configure(**changes)

    def grants(self, cookie):
        info = json.loads(self.request("/api/session", cookie=cookie)[2])
        self.assertFalse(info["administrator"])
        self.request("/api/catalog", cookie=cookie, status=403)
        token = digest(SimpleCookie(cookie)[SESSION].value)
        with self.store.db() as db:
            rows = self.store.access(db, info["user"], token)
        rights = {row["id"]: row["rights"] for row in rows}
        self.assertEqual({p["id"] for p in info["projects"]}, set(rights))
        return info["user"], rights

    def group_login(self, subject, *attributes):
        flow = self.begin()
        root = self.message(flow, subject=subject, attributes=attributes)
        return self.exchange(flow, self.signed(root))

    def test_auto_provision_signed_groups(self):
        self.configure(policy={"auto_provision": True, "group_grants": GROUP_RULES}, groups_attribute=GROUPS)
        # The IdP's subject matches a local login. The two identities must stay separate.
        first = self.group_login("member", (GROUPS, ["Desk QA", "Desk developers", "Partners", "Unknown"]))
        user, rights = self.grants(first)
        self.assertRegex(user, r"^ext-[0-9a-f]{32}$")
        self.assertEqual(rights, {
            "desk": {"analysis": "read", "code": "edit", "tests": "edit"},
            "private": {"analysis": "read", "code": "none", "tests": "none"},
        })
        self.request("/api/login", payload={"name": user, "password": self.password}, status=401)
        second = self.group_login("member")
        self.assertEqual(self.grants(second), (user, {}))
        self.request("/api/session", cookie=first, status=401)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM users").fetchone()[0], 2)
            email = db.execute("SELECT email FROM users WHERE id=?", (user,)).fetchone()[0]
            self.assertTrue(email.endswith("@users.invalid"))
            self.assertFalse(db.execute("SELECT 1 FROM grants WHERE user=?", (user,)).fetchone())
            rows = [dict(row) for row in db.execute("SELECT * FROM audit WHERE user=?", (user,))]
        actions = [row["action"] for row in rows]
        self.assertEqual(actions.count("provision:corporate"), 1)
        self.assertIn("groups:corporate", actions)
        for raw in ("member", "Desk QA", "Desk developers", "Partners", "Unknown"):
            self.assertNotIn(raw, str(rows))
        self.settings.update(idp_entity_id="https://sts.windows.net/00000000-0000-0000-0000-000000000001/")
        self.configure(policy={"auto_provision": True, "group_grants": GROUP_RULES}, groups_attribute=GROUPS)
        other_user, other_rights = self.grants(self.group_login("member"))
        self.assertNotEqual(other_user, user)
        self.assertEqual(other_rights, {})

    def test_explicit_mapping_keeps_manual_access(self):
        self.store.grant("member", "desk", "analyst")
        policy = {"auto_provision": True, "users": {SUBJECT: "member", "Missing": "removed"},
                  "group_grants": GROUP_RULES}
        self.configure(policy=policy, groups_attribute=GROUPS)
        flow = self.begin()
        self.exchange(flow, self.signed(self.message(flow, subject="Missing")), reject=True)
        _, cookies, _ = self.request("/api/login", payload={"name": "member", "password": self.password})
        password_cookie = SESSION + "=" + cookies[SESSION].value
        manual = {"desk": {"analysis": "edit", "code": "read", "tests": "read"}}
        first = self.group_login(SUBJECT, (GROUPS, ["Desk QA", "Partners"]))
        self.assertEqual(self.grants(first), ("member", {
            "desk": {"analysis": "edit", "code": "read", "tests": "edit"},
            "private": {"analysis": "read", "code": "none", "tests": "none"},
        }))
        self.assertEqual(self.grants(password_cookie), ("member", manual))
        overage = ("http://schemas.microsoft.com/claims/groups.link", ["https://directory.example.org/groups"])
        second = self.group_login(SUBJECT, (GROUPS, ["Desk QA"]), overage)
        self.request("/api/session", cookie=first, status=401)
        self.assertEqual(self.grants(second), ("member", manual))
        self.assertEqual(self.grants(password_cookie), ("member", manual))
        with self.store.db() as db:
            self.assertEqual([row["id"] for row in db.execute("SELECT id FROM users")], ["member"])

    def test_group_claim_limits(self):
        policy = {"auto_provision": True, "group_grants": GROUP_RULES}
        self.configure(policy=policy)
        first = self.group_login(SUBJECT, (GROUPS, ["Desk QA"]))
        user, rights = self.grants(first)
        self.assertEqual(rights, {})
        self.configure(policy=policy, groups_attribute=GROUPS)
        values = ["Desk QA", "g" * 512] + ["Other"] * 254
        previous = self.group_login(SUBJECT, (GROUPS, values))
        self.assertEqual(self.grants(previous), (user, {
            "desk": {"analysis": "read", "code": "read", "tests": "edit"},
        }))
        for case, attributes in {
            "attribute name is case sensitive": ((GROUPS.upper(), ["Desk QA"]),),
            "group value is case sensitive": ((GROUPS, ["desk qa"]),),
            "duplicate attributes": ((GROUPS, ["Desk QA"]), (GROUPS, ["Partners"])),
            "empty value": ((GROUPS, ["Desk QA", ""]),),
            "untrimmed value": ((GROUPS, ["Desk QA", " Partners"]),),
            "oversized value": ((GROUPS, ["Desk QA", "g" * 513]),),
            "too many values": ((GROUPS, values + ["Other"]),),
            "overage": ((GROUPS, ["Desk QA"]), ("hasgroups", ["true"])),
        }.items():
            with self.subTest(case=case):
                current = self.group_login(SUBJECT, *attributes)
                self.assertEqual(self.grants(current), (user, {}))
                self.request("/api/session", cookie=previous, status=401)
                previous = current
        for case in ("nil", "nested"):
            with self.subTest(case=case):
                flow = self.begin()
                root = self.message(flow, attributes=((GROUPS, ["Desk QA", ""]),))
                value = root.findall(".//saml:AttributeValue", NS)[-1]
                if case == "nil":
                    value.set(f"{{{SAML.NS_XSI}}}nil", "true")
                else:
                    etree.SubElement(value, "Group").text = "Partners"
                cookie = self.exchange(flow, self.signed(root))
                self.assertEqual(self.grants(cookie), (user, {}))

    def test_rejected_proof_never_provisions(self):
        self.configure(policy={"auto_provision": True, "group_grants": GROUP_RULES}, groups_attribute=GROUPS)
        for case in ("untrusted", "tampered", "wrong audience", "duplicate assertion"):
            with self.subTest(case=case):
                flow = self.begin()
                root = self.message(flow, attributes=((GROUPS, ["Desk QA"]),))
                if case == "wrong audience":
                    root.find(".//saml:Audience", NS).text = BASE + "/other"
                if case == "duplicate assertion":
                    duplicate = deepcopy(root.find("saml:Assertion", NS))
                    duplicate.set("ID", "_second")
                    root.append(duplicate)
                xml = self.signed(root, assertion="other" if case == "untrusted" else "trusted")
                if case == "tampered":
                    self.assertIn(b"Desk QA", xml)
                    xml = xml.replace(b"Desk QA", b"Partners")
                self.exchange(flow, xml, reject=True)
                with self.store.db() as db:
                    self.assertEqual([row["id"] for row in db.execute("SELECT id FROM users")], ["member"])
                    self.assertFalse(db.execute("SELECT 1 FROM audit WHERE action LIKE '%:corporate'").fetchone())
