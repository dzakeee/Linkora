"""Input validation for URLs and custom aliases.

Everything a visitor or administrator can type passes through here. The rules
are intentionally strict because a URL shortener is a classic vehicle for
phishing and open-redirect abuse.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit, urlunsplit

from app.errors import AliasTakenError, UnsafeURLError, ValidationError
from app.models import ALIAS_PATTERN

#: Schemes Linkora will never redirect to. Only http/https are permitted, so
#: this list exists purely to produce a helpful error message.
DANGEROUS_SCHEMES = frozenset(
    {
        "javascript", "data", "vbscript", "file", "ftp", "ftps", "gopher",
        "blob", "about", "chrome", "ssh", "telnet", "ws", "wss", "jar",
        "mailto", "tel", "sms",
    }
)

#: Hostnames that must never be a redirect target on a public deployment.
BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "instance-data",
    }
)

#: A hostname that is not obviously a public FQDN is rejected. This accepts
#: unicode labels (IDN) as long as they contain a dot and a plausible TLD.
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[^\s./](?:[^\s/]{0,61}[^\s./])?"
    r"(?:\.(?!-)[^\s./]{1,63}(?<!-))+$"
)

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def normalize_url(raw: str) -> str:
    """Validate and canonicalise a destination URL.

    Steps performed:

    1. Reject empty/oversized input and control characters (header injection).
    2. Add an ``https://`` scheme when the user typed a bare domain.
    3. Reject any scheme other than http/https.
    4. Reject embedded credentials (``https://user:pass@host``) which are used
       to disguise the real destination.
    5. Reject loopback/private/link-local hosts to prevent using Linkora as a
       pivot into internal networks.
    6. Preserve the exact path/query/fragment the administrator entered.

    Returns the normalised absolute URL.
    """
    if raw is None:
        raise UnsafeURLError("URL wajib diisi.")

    url = raw.strip()

    if not url:
        raise UnsafeURLError("URL wajib diisi.")

    if _CONTROL_CHARS_RE.search(url):
        raise UnsafeURLError("URL mengandung karakter yang tidak diizinkan.")

    if len(url) > 4096:
        raise UnsafeURLError("URL terlalu panjang.")

    # A bare "example.com/path" is a common paste; assume HTTPS.
    if "://" not in url:
        if url.lower().startswith(tuple(f"{s}:" for s in DANGEROUS_SCHEMES)):
            raise UnsafeURLError("Skema URL tersebut tidak diizinkan.")
        url = "https://" + url

    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise UnsafeURLError("URL tidak dapat diparse.") from exc

    scheme = (parts.scheme or "").lower()

    if scheme in DANGEROUS_SCHEMES:
        raise UnsafeURLError(
            f"Skema '{scheme}:' tidak diizinkan. Gunakan http atau https."
        )
    if scheme not in {"http", "https"}:
        raise UnsafeURLError("Hanya URL http:// dan https:// yang diizinkan.")

    if parts.username or parts.password:
        raise UnsafeURLError("URL dengan kredensial (user:pass@host) diblokir.")

    hostname = (parts.hostname or "").strip().rstrip(".")

    if not hostname:
        raise UnsafeURLError("URL harus memiliki hostname yang valid.")

    _assert_public_hostname(hostname)

    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("Port pada URL tidak valid.") from exc

    netloc = hostname
    if ":" in hostname and not hostname.startswith("["):
        netloc = f"[{hostname}]"  # re-bracket IPv6 literals
    if port is not None and port not in (80, 443):
        netloc = f"{netloc}:{port}"

    return urlunsplit((scheme, netloc, parts.path, parts.query, parts.fragment))


def _assert_public_hostname(hostname: str) -> None:
    """Reject loopback, private, link-local and metadata hosts."""
    lowered = hostname.lower()

    if lowered in BLOCKED_HOSTNAMES or lowered.endswith(".localhost"):
        raise UnsafeURLError("Host lokal tidak diizinkan untuk URL publik.")

    # IP literal?
    try:
        ip = ipaddress.ip_address(lowered)
    except ValueError:
        ip = None

    if ip is not None:
        if not ip.is_global:
            raise UnsafeURLError("Alamat IP privat/loopback tidak diizinkan.")
        return

    if not _HOSTNAME_RE.match(hostname):
        raise UnsafeURLError("Hostname pada URL tidak valid.")

    # A single label ("intranet") is not reachable from the public internet.
    if "." not in hostname:
        raise UnsafeURLError("Hostname harus berupa domain publik (contoh: example.com).")


def resolve_hostname(hostname: str) -> list[str]:
    """Best-effort DNS resolution returning all A/AAAA addresses.

    Used only when :data:`app.config.Config.BLOCK_PRIVATE_DNS` is enabled, to
    catch domains that point at internal IP ranges. Failure to resolve is not
    an error: the redirect will simply fail in the visitor's browser.
    """
    try:
        infos = socket.getaddrinfo(hostname, None)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    addresses = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            addresses.append(sockaddr[0])
    return addresses


def validate_alias(
    raw: str,
    *,
    min_length: int,
    max_length: int,
    reserved: frozenset[str],
) -> str:
    """Validate a user-supplied custom alias.

    Rules:

    * 3-32 characters, letters/digits plus ``-`` and ``_``.
    * Must start and end with a letter or digit.
    * Case is preserved but uniqueness is case-insensitive.
    * Reserved route names (``admin``, ``static``, ...) are rejected so a link
      can never shadow an application route.
    """
    if raw is None:
        raise ValidationError("Alias wajib diisi.", field="alias")

    alias = raw.strip()

    if not alias:
        raise ValidationError("Alias wajib diisi.", field="alias")

    if len(alias) < min_length:
        raise ValidationError(
            f"Alias minimal {min_length} karakter.", field="alias"
        )

    if len(alias) > max_length:
        raise ValidationError(
            f"Alias maksimal {max_length} karakter.", field="alias"
        )

    if not ALIAS_PATTERN.match(alias):
        raise ValidationError(
            "Alias hanya boleh berisi huruf, angka, tanda hubung (-), dan "
            "garis bawah (_), serta harus diawali dan diakhiri huruf atau angka.",
            field="alias",
        )

    if alias.lower() in reserved:
        raise ValidationError(
            f"Alias '{alias}' tidak tersedia karena digunakan sistem.",
            field="alias",
        )

    return alias


def ensure_alias_available(alias: str, *, exclude_id: int | None = None) -> None:
    """Raise :class:`AliasTakenError` when the alias is already in use.

    Comparison is case-insensitive so ``Dzaky`` and ``dzaky`` collide.
    """
    from sqlalchemy import func

    from app.extensions import db
    from app.models import Link

    query = Link.query.filter(func.lower(Link.alias) == alias.lower())
    if exclude_id is not None:
        query = query.filter(Link.id != exclude_id)

    if db.session.query(query.exists()).scalar():
        raise AliasTakenError(f"Alias '{alias}' sudah digunakan. Pilih yang lain.")


def looks_like_own_short_url(url: str, base_url: str) -> bool:
    """Detect a self-referencing short URL (redirect loop prevention)."""
    if not base_url:
        return False
    try:
        target = urlsplit(url)
        base = urlsplit(base_url)
    except ValueError:
        return False
    return (
        target.netloc.lower() == base.netloc.lower()
        and target.scheme in {"http", "https"}
    )
