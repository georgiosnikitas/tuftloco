import hashlib
import ssl

import pytest

from loco import roots

# Host -> (SHA-256, common name) of each pinned root, as documented in roots.py.
PINNED = {
    "api.spotify.com": [
        ("CB3CCBB76031E5E0138F8DD39A23F9DE47FFC35E43C1144CEA27D46A5AB1CB5F", "DigiCert Global Root G2"),
    ],
    "accounts.spotify.com": [
        (
            "2CE1CB0BF9D2F9E102993FBE215152C3B2DD0CABDE1C68E5319B839154DBB7F5",
            "Starfield Root Certificate Authority - G2",
        ),
        ("77B82CD8644C4305F7ACC5CB156B45675004033D51C60C6202A8E0C33467D3A0", "Certainly Root R1"),
    ],
    "i.scdn.co": [
        ("018E13F0772532CF809BD1B17281867283FC48C6E13BE9C69812854A490C1B05", "DigiCert TLS ECC P384 Root G5"),
        ("31AD6648F8104138C738F39EA4320133393E3A18CC02296EF97C2AC9EF6731D0", "DigiCert Global Root G3"),
    ],
}


def common_name(der):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=der)
    (cert,) = context.get_ca_certs()
    return dict(field for rdn in cert["subject"] for field in rdn)["commonName"]


@pytest.mark.parametrize("host", sorted(PINNED))
def test_each_spotify_host_trusts_exactly_its_documented_roots(host):
    ders = roots.roots_for(host)
    assert [hashlib.sha256(der).hexdigest().upper() for der in ders] == [sha for sha, _ in PINNED[host]]


@pytest.mark.parametrize("host", sorted(PINNED))
def test_roots_decode_to_complete_der_certificates(host):
    for der in roots.roots_for(host):
        assert isinstance(der, bytes)
        # One DER SEQUENCE with a two-byte length spanning the whole blob.
        assert der[:2] == b"\x30\x82"
        assert int.from_bytes(der[2:4], "big") + 4 == len(der)


@pytest.mark.parametrize("host", sorted(PINNED))
def test_roots_are_ca_certificates_with_the_documented_names(host):
    assert [common_name(der) for der in roots.roots_for(host)] == [name for _, name in PINNED[host]]


@pytest.mark.parametrize(
    "host",
    ["", "example.com", "spotify.com", "evil.api.spotify.com", "api.spotify.com.evil.net"],
)
def test_unknown_hosts_trust_nothing(host):
    assert roots.roots_for(host) == []


def test_callers_get_a_fresh_list_each_time():
    first = roots.roots_for("i.scdn.co")
    first.clear()
    assert len(roots.roots_for("i.scdn.co")) == 2


def test_every_pinned_root_is_used_by_some_host():
    used = {text for texts in roots.HOSTS.values() for text in texts}
    defined = {value for name, value in vars(roots).items() if name.startswith("ROOT_")}
    assert used == defined
