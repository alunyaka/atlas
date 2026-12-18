"""SP-initiated SAML 2.0 sign-in for a configured AD FS or Entra tenant."""

import base64
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import xmlsec
from onelogin.saml2.auth import OneLogin_Saml2_Auth as Auth
from onelogin.saml2.constants import OneLogin_Saml2_Constants as SAML
from onelogin.saml2.response import OneLogin_Saml2_Response as Response
from onelogin.saml2.settings import OneLogin_Saml2_Settings as Settings

from tools.plugins import Identity

ATLAS_PLUGIN_API = 1
REQUIRED = {"base_url", "sp_entity_id", "idp_entity_id", "sso_url", "certificate_file"}
NAME_FORMATS = {
    SAML.NAMEID_PERSISTENT, SAML.NAMEID_UNSPECIFIED,
    SAML.NAMEID_EMAIL_ADDRESS, SAML.NAMEID_WINDOWS_DOMAIN_QUALIFIED_NAME,
}
EXCLUSIVE_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
GROUP_OVERAGE = {
    "http://schemas.microsoft.com/claims/groups.link",
    "http://schemas.microsoft.com/ws/2008/06/identity/claims/groups.link",
    "http://schemas.microsoft.com/claims/hasgroups",
    "http://schemas.microsoft.com/ws/2008/06/identity/claims/hasgroups",
    "groups.link", "hasgroups", "_claim_names", "_claim_sources",
}


def _require(condition):
    if not condition:
        raise ValueError("Invalid SAML data")


def _endpoint(url):
    parts = urlsplit(url)
    _require(url.startswith("https://") and parts.hostname and parts.port != 0)
    _require(parts.username is None and not any(c in url for c in "\\?#"))
    return parts


def _certificate(filename):
    path = Path(filename)
    _require(path.is_absolute() and path.is_file() and path.stat().st_size <= 65536)
    pem = path.read_text(encoding="ascii").strip()
    _require(re.fullmatch(r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE-----", pem))
    # Reject a malformed pin at startup. No lookup of IdP metadata or signing keys.
    xmlsec.Key.from_memory(pem, xmlsec.KeyFormat.CERT_PEM)
    return pem


def _one(parent, path):
    node, = parent.findall(path, SAML.NSMAP)
    return node


def _instant(node, key):
    value = node.attrib[key]
    _require(value.endswith("Z"))
    return datetime.fromisoformat(value).timestamp()


def _signature(node):
    """Constrain XMLDSig before xmlsec processes any reference or transform."""
    signature = _one(node, "ds:Signature")
    info = _one(signature, "ds:SignedInfo")
    reference = _one(info, "ds:Reference")
    _require(node.get("ID") and reference.get("URI") == "#" + node.get("ID"))
    _require(_one(info, "ds:CanonicalizationMethod").get("Algorithm") == EXCLUSIVE_C14N)
    _require(_one(info, "ds:SignatureMethod").get("Algorithm") == SAML.RSA_SHA256)
    _require(_one(reference, "ds:DigestMethod").get("Algorithm") == SAML.SHA256)
    transforms = reference.findall("ds:Transforms/ds:Transform", SAML.NSMAP)
    _require([t.get("Algorithm") for t in transforms] == [SAML.NS_DS + "enveloped-signature", EXCLUSIVE_C14N])


def _signed_pair(root):
    _require(root.tag == "{" + SAML.NS_SAMLP + "}Response")
    assertion = _one(root, "saml:Assertion")
    _require(_one(root, ".//saml:Assertion") is assertion)
    _require(root.find(".//samlp:Response", SAML.NSMAP) is None)
    _require(root.find(".//ds:RetrievalMethod", SAML.NSMAP) is None)
    _require(root.find(".//ds:Object", SAML.NSMAP) is None)
    for path in (".//ds:Signature", ".//ds:Reference"):
        _require(len(root.findall(path, SAML.NSMAP)) == 2)
    ids = root.xpath("//@ID | //@xml:id")
    _require(len(ids) == len(set(ids)))
    for node in (root, assertion):
        _require(node.get("Version") == "2.0")
        _signature(node)
    return assertion


def _claim(value):
    return isinstance(value, str) and 0 < len(value) <= 512 and value.isprintable() and value == value.strip()


def _groups(assertion, name):
    """Read one exact attribute from the verified assertion. Never follow overage links."""
    if name is None:
        return ()
    attribute = None
    for node in assertion.findall("saml:AttributeStatement/saml:Attribute", SAML.NSMAP):
        key = node.get("Name")
        if key in GROUP_OVERAGE or key == name + ".link":
            return ()
        if key == name:
            if attribute is not None:
                return ()
            attribute = node

    if attribute is None or len(attribute) > 256:
        return ()
    values = []
    for node in attribute:
        if (node.tag != "{" + SAML.NS_SAML + "}AttributeValue" or len(node)
                or node.get("{" + SAML.NS_XSI + "}nil", "false") not in ("false", "0")
                or not _claim(node.text)):
            return ()  # A partial list must not preserve even a single grant.
        values.append(node.text)
    return tuple(dict.fromkeys(values))


class Provider:
    def __init__(self, callback, config):
        _require(REQUIRED <= config.keys() <= REQUIRED | {"nameid_format", "groups_attribute"})
        # The toolkit interpolates the configured identifiers into XML templates.
        for key in REQUIRED - {"certificate_file"}:
            value = config[key]
            _require(isinstance(value, str) and value and value.isprintable())
            _require(not re.search(r"""[\s<>&"']""", value))
        base = _endpoint(config["base_url"])
        _require(base.path in ("", "/"))
        _endpoint(config["sso_url"])
        self.acs = config["base_url"].rstrip("/") + callback
        self.request = {"https": "on", "http_host": base.netloc, "script_name": callback}
        self.issuer = config["idp_entity_id"]
        _require(len(self.issuer) <= 2048)
        self.entity = config["sp_entity_id"]
        self.groups_attribute = config.get("groups_attribute")
        if "groups_attribute" in config:
            _require(_claim(self.groups_attribute) and self.groups_attribute not in GROUP_OVERAGE)
        self.name_format = config.get("nameid_format")
        if "nameid_format" in config:
            _require(self.name_format in NAME_FORMATS)
        self.settings = Settings({
            "strict": True,
            "debug": False,
            "sp": {
                "entityId": self.entity,
                "assertionConsumerService": {"url": self.acs, "binding": SAML.BINDING_HTTP_POST},
                "NameIDFormat": self.name_format or SAML.NAMEID_UNSPECIFIED,
            },
            "idp": {
                "entityId": self.issuer,
                "singleSignOnService": {"url": config["sso_url"], "binding": SAML.BINDING_HTTP_REDIRECT},
                "x509cert": _certificate(config["certificate_file"]),
            },
            "security": {
                "wantMessagesSigned": True,
                "wantAssertionsSigned": True,
                "rejectDeprecatedAlgorithm": True,
                "requestedAuthnContext": False,
                "wantAttributeStatement": False,
                "wantNameId": True,
                "metadataCacheDuration": 3600,
            },
        })

    def metadata(self):
        xml = self.settings.get_sp_metadata()
        return xml.encode("utf-8") if isinstance(xml, str) else xml

    def begin(self, state):
        # Auth carries per-request state. Never share it between workers or logins.
        auth = Auth(self.request, self.settings)
        url = auth.login(return_to=state, set_nameid_policy=self.name_format is not None)
        return url, auth.get_last_request_id()

    def verify(self, fields, request_id):
        try:
            _require(request_id and "SAMLRequest" not in fields)
            encoded = re.sub(r"[\r\n\t ]", "", fields["SAMLResponse"])
            base64.b64decode(encoded, validate=True)
            response = Response(self.settings, encoded)
            root = response.document
            assertion = _signed_pair(root)
            _require(response.is_valid(self.request, request_id=request_id))
            self._check_claims(root, assertion, request_id)
            name = _one(assertion, "saml:Subject/saml:NameID")
            fmt = name.get("Format", SAML.NAMEID_UNSPECIFIED)
            _require(fmt != SAML.NAMEID_TRANSIENT and (not self.name_format or fmt == self.name_format))
            subject = response.get_nameid()
            _require(_claim(subject) and subject == name.text)
            return Identity(subject=subject, issuer=self.issuer, groups=_groups(assertion, self.groups_attribute))
        except Exception:
            # Neither the IdP's error text nor any assertions belong in server logs.
            raise ValueError("SAML sign-in rejected") from None

    def _check_claims(self, root, assertion, request_id):
        # Strict toolkit validation still permits missing fields and URL prefixes.
        now = time.time()
        for node in (root, assertion):
            _require(_one(node, "saml:Issuer").text == self.issuer)
            _require(now - 300 <= _instant(node, "IssueInstant") <= now + 60)
        _require(root.get("Destination") == self.acs and root.get("InResponseTo") == request_id)
        conditions = _one(assertion, "saml:Conditions")
        start, end = _instant(conditions, "NotBefore"), _instant(conditions, "NotOnOrAfter")
        _require(start < end and start <= now + 60 and end > now)
        restriction = _one(conditions, "saml:AudienceRestriction")
        _require(_one(restriction, "saml:Audience").text == self.entity)
        confirmation = _one(assertion, "saml:Subject/saml:SubjectConfirmation")
        _require(confirmation.get("Method") == SAML.CM_BEARER)
        data = _one(confirmation, "saml:SubjectConfirmationData")
        _require(data.get("InResponseTo") == request_id and data.get("Recipient") == self.acs)
        _require(_instant(data, "NotOnOrAfter") > now)
        statement = _one(assertion, "saml:AuthnStatement")
        _require(_instant(statement, "AuthnInstant") <= now + 60)
        if "SessionNotOnOrAfter" in statement.attrib:
            _require(_instant(statement, "SessionNotOnOrAfter") > now)


def register(api, settings):
    try:
        provider = Provider(api.callback_path, settings)
    except Exception:
        raise ValueError("Invalid SAML provider configuration") from None
    api.auth(provider)
