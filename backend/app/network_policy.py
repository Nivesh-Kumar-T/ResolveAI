"""Outbound endpoints are administrator configuration, never request or tool arguments."""
from ipaddress import ip_address
from socket import getaddrinfo, SOCK_STREAM
from urllib.parse import urlsplit


def validate_endpoint(value: str, hosts: list[str], *, https: bool, resolve: bool = False) -> str:
    try:
        url = urlsplit(value)
        host = url.hostname
        port = url.port
    except ValueError:
        raise ValueError("Invalid provider endpoint") from None
    if (not host or host not in {item.lower() for item in hosts} or url.username is not None
            or url.password is not None or url.query or url.fragment or "\\" in value
            or any(char.isspace() for char in value) or url.scheme not in ({"https"} if https else {"http", "https"})):
        raise ValueError("Provider endpoint is outside the configured allowlist")
    if https:
        if port not in (None, 443):
            raise ValueError("External provider must use HTTPS port 443")
        try:
            literal = ip_address(host)
        except ValueError:
            literal = None
        if literal is not None and not literal.is_global:
            raise ValueError("External provider address is not public")
        if resolve:
            addresses = getaddrinfo(host, 443, type=SOCK_STREAM)
            if not addresses or any(not ip_address(str(row[4][0]).split("%")[0]).is_global for row in addresses):
                raise ValueError("External provider resolves to a non-public address")
    return value.rstrip("/")
