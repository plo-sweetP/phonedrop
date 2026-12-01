"""Secure mode: PhoneDrop's own little certificate authority (CA) for https on the home Wi-Fi.

Public certificate authorities can't issue certificates for "phonedrop-my-pc.local"
(it isn't a real internet name), so PhoneDrop makes its own CA once. The iPhone
trusts that CA one time (Settings -> install profile -> Certificate Trust Settings).
The server certificate is then re-issued whenever needed (e.g. the PC's network
address changed) and the phone keeps trusting it, because it trusts the CA.

With https, iPhone Safari allows the share sheet's "Save N Items" straight from
the page, so saving to Photos doesn't need the Shortcuts app.
"""

import datetime
import hashlib
import ipaddress
import plistlib
import ssl
import uuid
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

SERVER_DAYS = 390          # keep safely under Apple's 398-day limit for server certificates
RENEW_WITHIN = datetime.timedelta(days=30)


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _write_key(key, path):
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))


class LocalTLS:
    def __init__(self, data_dir, pc_name):
        self.dir = Path(data_dir) / "tls"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pc_name = pc_name
        self.ca_cert_path = self.dir / "phonedrop-ca.pem"
        self.ca_key_path = self.dir / "phonedrop-ca.key"
        self.cert_path = self.dir / "server.pem"
        self.key_path = self.dir / "server.key"
        self.context = None

    # ------------------------------------------------------------ CA

    def _ensure_ca(self):
        if self.ca_cert_path.exists() and self.ca_key_path.exists():
            return
        key = _key()
        name = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, "PhoneDrop on {}".format(self.pc_name)),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PhoneDrop (this PC only)"),
        ])
        now = _now()
        cert = (x509.CertificateBuilder()
                .subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                             content_commitment=False, key_encipherment=False,
                                             data_encipherment=False, key_agreement=False,
                                             encipher_only=False, decipher_only=False), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .sign(key, hashes.SHA256()))
        _write_key(key, self.ca_key_path)
        self.ca_cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    def ca_cert(self):
        self._ensure_ca()
        return x509.load_pem_x509_certificate(self.ca_cert_path.read_bytes())

    # ------------------------------------------------------------ server certificate

    def _server_ok(self, hostnames, ips):
        if not (self.cert_path.exists() and self.key_path.exists()):
            return False
        try:
            cert = x509.load_pem_x509_certificate(self.cert_path.read_bytes())
            san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            have_dns = set(san.get_values_for_type(x509.DNSName))
            have_ips = {str(i) for i in san.get_values_for_type(x509.IPAddress)}
            expires = getattr(cert, "not_valid_after_utc", None) or \
                cert.not_valid_after.replace(tzinfo=datetime.timezone.utc)
            ca = self.ca_cert()
            return (set(hostnames) <= have_dns and set(ips) <= have_ips
                    and expires - _now() > RENEW_WITHIN and cert.issuer == ca.subject)
        except Exception:
            return False

    def ensure_server_cert(self, hostnames, ips):
        """(Re)issue the https certificate for these names/addresses if needed. Returns True if re-issued."""
        self._ensure_ca()
        if self._server_ok(hostnames, ips):
            return False
        ca = self.ca_cert()
        ca_key = serialization.load_pem_private_key(self.ca_key_path.read_bytes(), password=None)
        key = _key()
        now = _now()
        san = [x509.DNSName(h) for h in hostnames] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostnames[0])]))
                .issuer_name(ca.subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=SERVER_DAYS))
                .add_extension(x509.SubjectAlternativeName(san), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True,
                                             content_commitment=False, data_encipherment=False,
                                             key_agreement=False, key_cert_sign=False, crl_sign=False,
                                             encipher_only=False, decipher_only=False), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
                .sign(ca_key, hashes.SHA256()))
        _write_key(key, self.key_path)
        # Full chain (server + CA) so every client can build the path.
        self.cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + self.ca_cert_path.read_bytes())
        if self.context:
            self.context.load_cert_chain(str(self.cert_path), str(self.key_path))  # new handshakes use it
        return True

    def ssl_context(self):
        if not self.context:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(str(self.cert_path), str(self.key_path))
            self.context = ctx
        return self.context

    # ------------------------------------------------------------ iPhone profile

    def mobileconfig(self):
        """An iOS configuration profile that installs PhoneDrop's CA certificate."""
        der = self.ca_cert().public_bytes(serialization.Encoding.DER)
        fp = hashlib.sha256(der).hexdigest()[:16]
        ident = "local.phonedrop.ca." + fp
        payload = {
            "PayloadType": "Configuration", "PayloadVersion": 1,
            "PayloadIdentifier": ident, "PayloadUUID": str(uuid.uuid5(uuid.NAMESPACE_DNS, ident)).upper(),
            "PayloadDisplayName": "PhoneDrop secure mode ({})".format(self.pc_name),
            "PayloadDescription": "Lets PhoneDrop on {} use a secure (https) connection on your Wi-Fi, "
                                  "so photos can be saved straight to Photos.".format(self.pc_name),
            "PayloadOrganization": "PhoneDrop",
            "PayloadContent": [{
                "PayloadType": "com.apple.security.root", "PayloadVersion": 1,
                "PayloadIdentifier": ident + ".cert",
                "PayloadUUID": str(uuid.uuid5(uuid.NAMESPACE_DNS, ident + ".cert")).upper(),
                "PayloadDisplayName": "PhoneDrop on {}".format(self.pc_name),
                "PayloadCertificateFileName": "PhoneDrop.cer",
                "PayloadContent": der,
            }],
        }
        return plistlib.dumps(payload, fmt=plistlib.FMT_XML)
