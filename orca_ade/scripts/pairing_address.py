"""Choose a host address from Supervisor without advertising the app container."""
from ipaddress import IPv4Interface
import json
import sys


def host_address(response):
    interfaces = response["data"]["interfaces"]
    if not isinstance(interfaces, list):
        return None
    candidates = (item for item in interfaces if isinstance(item, dict))
    for item in sorted(candidates, key=lambda entry: entry.get("primary") is not True):
        name = item.get("interface")
        if (item.get("type") not in ("ethernet", "wireless")
                or item.get("enabled") is False or item.get("connected") is False
                or not isinstance(name, str) or not name
                or name.startswith(("hassio", "docker", "veth", "br-", "tailscale"))):
            continue
        ipv4 = item.get("ipv4")
        if (not isinstance(ipv4, dict) or ipv4.get("method") == "disabled"
                or not isinstance(ipv4.get("address"), list)):
            continue
        for address in ipv4["address"]:
            if not isinstance(address, str):
                continue
            try:
                ip = IPv4Interface(address).ip
            except ValueError:
                continue
            if not (ip.is_unspecified or ip.is_loopback or ip.is_link_local
                    or ip.is_multicast or ip.is_reserved):
                return ip
    return None


if __name__ == "__main__":
    try:
        result = host_address(json.load(sys.stdin))
    except (ValueError, KeyError, TypeError):
        sys.exit(1)
    if result is None:
        sys.exit(1)
    print(result)
