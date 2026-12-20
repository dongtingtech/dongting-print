"""Deployment-specific values are supplied at runtime only."""

import ipaddress
import os
from pathlib import Path

HOST = str(ipaddress.IPv4Address(os.environ["DT_HOST"]))
PORT = int(os.getenv("DT_PORT", "8888"))
LAN = ipaddress.IPv4Network(os.environ["DT_LAN"])
if (
    not 1 <= PORT <= 65535
    or ipaddress.ip_address(HOST) not in LAN
    or LAN.prefixlen == 0
):
    raise ValueError("Check DT_HOST, DT_PORT and DT_LAN")
SCAN_PIN = os.getenv("DT_SCAN_PIN", "")
BRANDING = Path("/branding")
