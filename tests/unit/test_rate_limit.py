from starlette.requests import Request

from app.rate_limit import client_ip


def request_from(peer: str, headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "client": (peer, 1234), "headers": raw})


def test_uses_the_socket_peer_by_default() -> None:
    request = request_from("10.0.0.5", {"fly-client-ip": "1.2.3.4"})
    assert client_ip(request, trust_fly_header=False) == "10.0.0.5"


def test_uses_fly_client_ip_when_running_behind_fly() -> None:
    request = request_from("172.16.0.2", {"fly-client-ip": "102.89.1.7"})
    assert client_ip(request, trust_fly_header=True) == "102.89.1.7"


def test_falls_back_to_the_peer_when_the_header_is_missing() -> None:
    assert client_ip(request_from("172.16.0.2", {}), trust_fly_header=True) == "172.16.0.2"
