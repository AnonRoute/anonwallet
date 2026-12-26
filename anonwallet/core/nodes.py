"""Curated public Monero remote nodes.

Source: https://cebulka.in/en/posts/monero-recommended-remote-nodes/
(article dated 2026-05-05; nodes may go offline over time — users can always
type their own host and port instead of choosing a preset).

Onion addresses are listed first because they are reached through Tor and
never expose the user's IP address to the node.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any

from .net import fetch_bytes
from .paths import DATA_HOME
from .secure import write_private

SOURCE_URL = "https://cebulka.in/en/posts/monero-recommended-remote-nodes/"
MONERO_FAIL_URL = "https://monero.fail/"
MONERO_FAIL_API = "https://monero.fail/api/v1/nodes/"
CACHE_FILE = DATA_HOME / "monero_fail_nodes.json"

_RAW: list[tuple[str, str, int, bool]] = [
    # owner, host, port, onion
    ("Cake Wallet", "cakexmrl7bonq7ovjka5kuwuyd3f7qnkz6z6s6dmsy3uckwra7bvggyd.onion", 18081, True),
    ("Cake Wallet", "xmr-node.cakewallet.com", 18081, False),
    ("Unredacted", "fz2lbxvjob6ifeonngaep2xvf2ypxjjn23i3ncblcxjreovev56ubyyd.onion", 18089, True),
    ("Unredacted", "xmr.unredacted.org", 18089, False),
    ("StormyCloud", "a6orjo6aiotog3njppja5jwnd3rexzfjiejxnojvw74p3kma45fundid.onion", 18089, True),
    ("StormyCloud", "xmr.stormycloud.org", 18089, False),
    ("Saxemberg", "f5brpwb6y6sjkuxq2jt6avpufjdayqpiy3gkbmeuclw4olt7wodfexid.onion", 18089, True),
    ("Saxemberg", "xmr.saxemberg.com", 18089, False),
    ("Cryptostorm", "csxmritzk2qdgqmou2vwyrwu65xabimvmeniestaartks4fhlocfoeyd.onion", 18081, True),
    ("Cryptostorm", "xmr.cryptostorm.is", 443, False),
    ("Cryptostorm", "xmr.cryptostorm.is", 18081, False),
    ("Seth for Privacy", "sfprpc5klzs5vyitq2mrooicgk2wcs5ho2nm3niqduvzn5o6ylaslaqd.onion", 18089, True),
    ("Seth for Privacy", "node.sethforprivacy.com", 443, False),
    ("Seth for Privacy", "node.sethforprivacy.com", 18089, False),
    ("Rucknium", "rucknium757bokwv3ss35ftgc3gzb7hgbvvglbg3hisp7tsj2fkd2nyd.onion", 18081, True),
    ("Rucknium", "rucknium.me", 18081, False),
    ("plowsof", "plowsof3t5hogddwabaeiyrno25efmzfxyro2vligremt7sxpsclfaid.onion", 18089, True),
    ("plowsof", "plowsoffjexmxalw73tkjmf422gq6575fc7vicuu4javzn2ynnte6tyd.onion", 18089, True),
    ("plowsof", "plowsofe6cleftfmk2raiw5h2x66atrik3nja4bfd3zrfa2hdlgworad.onion", 18089, True),
    ("plowsof", "node.monerodevs.org", 18089, False),
    ("plowsof", "node2.monerodevs.org", 18089, False),
    ("plowsof", "node3.monerodevs.org", 18089, False),
    ("Boldsuck", "i4jsfwmw22yjzzmzkoc7aahiaqlyhnykn5wxel43u3o5ibz2k4275jqd.onion", 18081, True),
    ("Boldsuck", "6dsdenp6vjkvqzy4wzsnzn6wixkdzihx3khiumyzieauxuxslmcaeiad.onion", 18081, True),
    ("Boldsuck", "ip4zpbps7unk6xhlanqtw24f75akfbl3upeckfjqjks7ftfnk4i73oid.onion", 18081, True),
    ("Boldsuck", "xmr-de.boldsuck.org", 18081, False),
    ("Boldsuck", "xmr-de-2.boldsuck.org", 18081, False),
    ("Boldsuck", "crypto-01.boldsuck.org", 18081, False),
    ("Baz", "loveanvthlsepingenr7opdqy6nlhn5jidwvzzxfmwsw2rry5mn2gfqd.onion", 18089, True),
    ("Baz", "dtrnd4in2igrtfx2c45ghf2drns3doddmcsfy6b5gjw5iinukd33slqd.onion", 18081, True),
    ("Baz", "node3-us.monero.love", 18081, False),
    ("Baz", "node2-eu.monero.love", 18089, False),
    ("RavFX", "ravfxmrqgd4j2o2gdc2yaij2wcmkcflu2rdnzhng5htk5hgnh6gmyeid.onion", 18081, True),
    ("RavFX", "ravfxmrzi3eet62s4nkuu5sgpq6otgtffluk3ylb2kuvimtb34sonryd.onion", 18089, True),
    ("RavFX", "ravfx.its-a-node.org", 18081, False),
    ("RavFX", "ravfx2.its-a-node.org", 443, False),
]

RECOMMENDED_NODES: tuple[dict[str, Any], ...] = tuple(
    {"owner": owner, "host": host, "port": port, "onion": onion}
    for owner, host, port, onion in sorted(
        _RAW, key=lambda item: (not item[3], item[0].lower(), item[1], item[2])
    )
)

# ---------------------------------------------------------------------------
# monero.fail clearnet nodes (live API + cached snapshot fallback)
# ---------------------------------------------------------------------------

# Snapshot fetched from https://monero.fail/api/v1/nodes/ on 2026-12-26.
# The live list is refreshed in the background over Tor when available and
# cached in ~/.local/share/anonwallet/monero_fail_nodes.json.
_MONERO_FAIL_SNAPSHOT: tuple[tuple[str, str, int], ...] = (
    ('AR', '34.95.247.125', 18081),
    ('AT', '152.53.150.12', 18081),
    ('AT', '152.53.95.190', 18089),
    ('AT', 'connect.xmr-node.org', 443),
    ('AT', 'xmr.diyarciftci.xyz', 18081),
    ('AT', 'xmr.diyarciftci.xyz', 18089),
    ('AT', 'xmr.ducks.party', 18081),
    ('AU', 'antiswap.info', 2083),
    ('AU', 'nodexmr.rctrusts.com', 18089),
    ('AU', 'suigintou.middlendian.com', 18089),
    ('AU', 'xmr-au-1.cryptovps.io', 443),
    ('BD', 'xmr.sy.st', 443),
    ('BG', '88.80.150.48', 3389),
    ('BR', '35.198.32.241', 18081),
    ('BZ', '185.66.143.190', 18081),
    ('CA', '167.17.73.106', 18089),
    ('CA', 'node1.na.monero.love', 18089),
    ('CA', 'xmr-node.rbmpool.com', 18089),
    ('CA', 'xmr.kernel-panic.me', 18193),
    ('CA', 'xmr.marritt.ca', 443),
    ('CA', 'xmr.unfit.ninja', 18089),
    ('CA', 'xmr1.doggett.tech', 18089),
    ('CH', '193.72.32.187', 18089),
    ('CH', 'xmrnode.shork.ch', 443),
    ('CL', 'xmr.nadeko.net', 18081),
    ('CL', 'xmr.okade.pro', 443),
    ('DE', '116.202.196.52', 18081),
    ('DE', '185.220.101.223', 18081),
    ('DE', '185.220.101.63', 18081),
    ('DE', '188.166.192.175', 18081),
    ('DE', '45.129.181.164', 18081),
    ('DE', '45.142.176.163', 18089),
    ('DE', '5.189.143.209', 18089),
    ('DE', '82.149.227.116', 18081),
    ('DE', '9x.ddns.net', 18081),
    ('DE', 'alucardxmr.ydns.eu', 18081),
    ('DE', 'atm.rabbithole2.net', 18089),
    ('DE', 'monero-rpc.cheems.de.box.skhron.com.ua', 443),
    ('DE', 'monero.homelinux.org', 18081),
    ('DE', 'monero.konku.rs', 18089),
    ('DE', 'monero.rs', 18081),
    ('DE', 'node.chaoswg.dev', 443),
    ('DE', 'node.media-vm.de', 18081),
    ('DE', 'node.ulmo.online', 80),
    ('DE', 'nodex.monerujo.io', 18081),
    ('DE', 'owl.lc', 18089),
    ('DE', 'static.63.34.245.188.clients.your-server.de', 18089),
    ('DE', 'tor-exit-223.for-privacy.net', 18081),
    ('DE', 'unova.kescher.at', 18081),
    ('DE', 'xmr-bhs.tari.com', 443),
    ('DE', 'xmr-gra.tari.com', 443),
    ('DE', 'xmr-in-berlin-2.boldsuck.org', 18081),
    ('DE', 'xmr-lim.tari.com', 443),
    ('DE', 'xmr.apschneider-it.eu', 443),
    ('DE', 'xmr.l0l.fi', 18089),
    ('DE', 'xmr.monero-node.com', 443),
    ('DE', 'xmr.privacygateway.io', 443),
    ('DE', 'xmr.surveillance.monster', 80),
    ('DE', 'xmr.surveillance.monster', 443),
    ('DE', 'xmr5.doggett.tech', 18089),
    ('DK', '46.32.46.171', 18081),
    ('ES', '185.132.45.117', 18089),
    ('ES', '88.3.210.198', 18081),
    ('FI', '65.108.132.166', 51234),
    ('FI', '65.108.235.49', 18089),
    ('FI', 'mainnet.xmr.kernal.eu', 18089),
    ('FI', 'node1-eu.monero.love', 18089),
    ('FI', 'xmr.carlslab.de', 443),
    ('FI', 'xmr.privex.io', 80),
    ('FR', '82.64.166.200', 18081),
    ('FR', '82.67.7.32', 18089),
    ('FR', 'mail.guetta.io', 18081),
    ('FR', 'node.mon3ro.com', 443),
    ('FR', 'node.monerosafe.com', 443),
    ('FR', 'node.xmr.indst.eu', 443),
    ('FR', 'node0.eu.monero.love', 18089),
    ('FR', 'rpc.monerosafe.com', 443),
    ('FR', 'xmr-full.p2pool.uk', 18089),
    ('FR', 'xmr.aechronis.net', 18089),
    ('FR', 'xmr.ducks.party', 443),
    ('FR', 'xmr.vidaliafarms.com', 18089),
    ('GB', '0x255.xyz', 18081),
    ('GB', '91.224.92.48', 18089),
    ('GB', 'anstee.dev', 18081),
    ('GB', 'ldn1.derp.anstee.dev', 18081),
    ('GB', 'node.sd.ai', 18089),
    ('GB', 'pinodexmr.hopto.org', 18081),
    ('GB', 'xmr-berlin.privacyfirst.digital', 18089),
    ('HK', 'xmr.privacy.cash', 18081),
    ('IN', '139.59.89.227', 18089),
    ('IN', '49.206.194.53', 18089),
    ('IR', 'kuk.fan', 443),
    ('IR', 'kuk.fan', 18089),
    ('IS', 'node.wagyu.xyz', 443),
    ('IT', 'edge7.servebeer.com', 18089),
    ('IT', 'nodes.hashvault.pro', 18081),
    ('LT', 'xmr.hexide.com', 443),
    ('LV', 'proxmox.izvne.com', 18081),
    ('LV', 'proxmox.izvne.com', 18089),
    ('LV', 'xmr.izvne.com', 18089),
    ('MD', '176.123.6.130', 18081),
    ('NL', '195.16.73.12', 18089),
    ('NL', '204.10.194.186', 18081),
    ('NL', '38533.airdns.org', 38533),
    ('NL', 'dewitte.fiatfaucet.com', 443),
    ('NL', 'kowalski.fiatfaucet.com', 443),
    ('NL', 'mony.st', 18081),
    ('NL', 'xmr-node.airdns.org', 11929),
    ('NL', 'xmr.mony.st', 80),
    ('NL', 'xmr.mony.st', 443),
    ('NL', 'xmr.secretdrop.network', 18089),
    ('PL', 'xmr.kret.dev', 443),
    ('PL', 'xmr.visnova.pl', 443),
    ('RO', '193.168.141.4', 18081),
    ('RO', '193.168.143.9', 18081),
    ('RO', 'monero.anycolo.net', 18081),
    ('RU', 'corny.cc', 443),
    ('SE', 'monero.mullvad.net', 18081),
    ('SE', 'xmr.subgenius.finance', 443),
    ('SG', '185.132.53.199', 18089),
    ('SI', 'monero.heki.me', 18089),
    ('TR', 'main.monero.raubritter.org', 443),
    ('TW', 'node1.getmonero.us', 18081),
    ('TW', 'node1.xmr-tw.org', 18081),
    ('US', '109.199.98.74', 18081),
    ('US', '13.140.209.25', 18089),
    ('US', '141.98.153.205', 18089),
    ('US', '154.12.229.22', 18081),
    ('US', '162.251.5.90', 18089),
    ('US', '206.206.78.182', 18081),
    ('US', '40.160.139.239', 18081),
    ('US', '69.30.225.138', 18089),
    ('US', '75.143.26.248', 18089),
    ('US', 'chad.fiatfaucet.com', 443),
    ('US', 'guestvm.com', 18089),
    ('US', 'monero.bowlman.net', 18081),
    ('US', 'monero.ceo', 18089),
    ('US', 'monero.ceo', 18090),
    ('US', 'monero.dyni.net', 18081),
    ('US', 'monero.dyni.net', 18089),
    ('US', 'monero.econanon.com', 443),
    ('US', 'monero.fail', 18081),
    ('US', 'monero.forked.net', 18089),
    ('US', 'monero.kaythomas.dev', 18089),
    ('US', 'monero.sphinxlogic.com', 18089),
    ('US', 'monero.stackwallet.com', 18081),
    ('US', 'monero.zafts.com', 18089),
    ('US', 'monerod.foolsump.com', 18089),
    ('US', 'monerodice.pro', 18089),
    ('US', 'node.kyc.rip', 443),
    ('US', 'node.privacyx.co', 443),
    ('US', 'node.richfowler.net', 18089),
    ('US', 'node.xmr.surf', 443),
    ('US', 'node.xrpc.cl', 18081),
    ('US', 'suchwow.xyz', 18081),
    ('US', 'wakkawakka.duckdns.org', 6977),
    ('US', 'xmr-01.tari.com', 443),
    ('US', 'xmr-node.ddns.net', 18081),
    ('US', 'xmr-node.huggins.us', 18089),
    ('US', 'xmr.4d2.org', 18081),
    ('US', 'xmr.eganfam.net', 18089),
    ('US', 'xmr.monerodice.pro', 18089),
    ('US', 'xmr.pants-on.net', 18089),
    ('US', 'xmr.schraads.com', 18089),
    ('US', 'xmr.support', 18081),
    ('US', 'xmr.support', 18089),
    ('US', 'xmr.thinhhv.com', 443),
    ('US', 'xmr.unshakled.net', 443),
    ('US', 'xmr.yemmy.online', 443),
    ('US', 'xmr2.doggett.tech', 18089),
    ('US', 'xmr3.doggett.tech', 18089),
    ('US', 'xmr4.doggett.tech', 18089),
    ('US', 'xmrbandwagon.hopto.org', 18081),
    ('US', 'xmrnode.bitmixlist.org', 443),
    ('US', 'xmrnode.bitmixlist.org', 18089),
    ('VN', 'monero.hexalink.xyz', 18081),
    ('', 'xmr.vvv.systems', 443),
)

_MONERO_FAIL_LABEL = "monero.fail"
_HOST_RE = re.compile(r"^[a-z0-9.-]+$")
_EXTRA: list[dict[str, Any]] = [
    {"owner": _MONERO_FAIL_LABEL, "country": country, "host": host, "port": int(port),
     "onion": False, "source": "monero.fail"}
    for country, host, port in _MONERO_FAIL_SNAPSHOT
]
_VERSION = 0


def all_nodes() -> list[dict[str, Any]]:
    return list(RECOMMENDED_NODES) + list(_EXTRA)


def version() -> int:
    return _VERSION


def node_preset_id(node: dict[str, Any]) -> str:
    kind = "onion" if node.get("onion") else "clearnet"
    return f"{kind}:{node['host']}:{node['port']}"


def node_preset_label(node: dict[str, Any]) -> str:
    owner = node["owner"]
    host = node["host"]
    port = node["port"]
    if node.get("source") == "monero.fail":
        country = node.get("country") or "??"
        return f"monero.fail · {country} · {host}:{port}"
    if node.get("onion"):
        short = host[:10] + "…" + host[-8:] if len(host) > 22 else host
        return f"{owner} · Onion (Tor) · {short}:{port}"
    return f"{owner} · Clearnet · {host}:{port}"


def find_preset_by_id(preset_id: str | None) -> dict[str, Any] | None:
    if not preset_id:
        return None
    for node in all_nodes():
        if node_preset_id(node) == preset_id:
            return node
    return None


def match_preset(host: str, port: int) -> str | None:
    host = (host or "").strip().lower()
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    for node in all_nodes():
        if str(node["host"]).lower() == host and int(node["port"]) == port:
            return node_preset_id(node)
    return None


def _curated_keys() -> set[tuple[str, int]]:
    return {
        (str(node["host"]).lower(), int(node["port"])) for node in RECOMMENDED_NODES
    }


def _filter_api_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    curated = _curated_keys()
    seen: set[tuple[str, int]] = set()
    extras: list[dict[str, Any]] = []
    for entry in nodes:
        if not isinstance(entry, dict):
            continue
        if not entry.get("available") or entry.get("nettype") != "mainnet":
            continue
        if entry.get("is_tor") or entry.get("is_i2p"):
            continue
        url = str(entry.get("url") or "")
        try:
            parts = urllib.parse.urlsplit(url)
        except ValueError:
            continue
        if parts.scheme not in ("http", "https") or not parts.hostname:
            continue
        host = parts.hostname.lower()
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if not _HOST_RE.fullmatch(host) or ":" in host or not 1 <= port <= 65535:
            continue
        key = (host, port)
        if key in curated or key in seen:
            continue
        seen.add(key)
        extras.append({
            "owner": _MONERO_FAIL_LABEL,
            "country": str(entry.get("country_code") or ""),
            "host": host,
            "port": port,
            "onion": False,
            "source": "monero.fail",
        })
    extras.sort(key=lambda item: (item.get("country") or "ZZ", item["host"], item["port"]))
    return extras


def load_cache() -> bool:
    """Load the cached monero.fail clearnet list (if a valid file exists)."""
    global _EXTRA, _VERSION
    try:
        raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        nodes = raw.get("nodes") if isinstance(raw, dict) else None
        if not isinstance(nodes, list):
            return False
        curated = _curated_keys()
        extras: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for entry in nodes:
            if not isinstance(entry, dict):
                continue
            host = str(entry.get("host") or "").lower()
            try:
                port = int(entry.get("port"))
            except (TypeError, ValueError):
                continue
            if not _HOST_RE.fullmatch(host) or ":" in host or not 1 <= port <= 65535:
                continue
            if (host, port) in curated or (host, port) in seen:
                continue
            seen.add((host, port))
            extras.append({
                "owner": _MONERO_FAIL_LABEL,
                "country": str(entry.get("country") or ""),
                "host": host,
                "port": port,
                "onion": False,
                "source": "monero.fail",
            })
        if not extras:
            return False
        extras.sort(key=lambda item: (item.get("country") or "ZZ", item["host"], item["port"]))
        _EXTRA = extras
        _VERSION += 1
        return True
    except (OSError, ValueError, AttributeError):
        return False


def _save_cache(extras: list[dict[str, Any]]) -> None:
    payload = {
        "source": MONERO_FAIL_API,
        "nodes": [
            {"country": node.get("country") or "", "host": node["host"], "port": node["port"]}
            for node in extras
        ],
    }
    write_private(CACHE_FILE, json.dumps(payload).encode("utf-8"))


def _get_json(url: str, socks: tuple[str, int] | None, timeout: float) -> dict[str, Any]:
    _, raw = fetch_bytes(url, socks=socks, timeout=timeout)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("unexpected monero.fail response")
    return data


def refresh_extra(socks: tuple[str, int] | None = None, timeout: float = 20.0) -> int:
    """Refresh clearnet nodes from monero.fail; raises on network failure."""
    global _EXTRA, _VERSION
    first = _get_json(MONERO_FAIL_API + "?page=1&per_page=100", socks, timeout)
    pages = int(first.get("pages") or 1)
    nodes = list(first.get("nodes") or [])
    for page in range(2, min(pages, 12) + 1):
        more = _get_json(MONERO_FAIL_API + f"?page={page}&per_page=100", socks, timeout)
        nodes.extend(more.get("nodes") or [])
    extras = _filter_api_nodes(nodes)
    if not extras:
        raise RuntimeError("monero.fail returned no available clearnet nodes")
    _EXTRA = extras
    _VERSION += 1
    try:
        _save_cache(extras)
    except OSError:
        pass
    return len(extras)


def probe_node(node: dict[str, Any], socks: tuple[str, int] | None = None,
               timeout: float = 5.0) -> dict[str, Any] | None:
    """Return latency/height for a node, or None when unreachable."""
    import time

    from .daemon import get_info

    start = time.monotonic()
    try:
        info = get_info(str(node["host"]), int(node["port"]), socks=socks, timeout=timeout)
    except Exception:  # noqa: BLE001
        return None
    elapsed = time.monotonic() - start
    if not isinstance(info, dict) or not info.get("height"):
        return None
    return {
        "latency": elapsed,
        "height": int(info.get("height") or 0),
        "target": int(info.get("target_height") or 0),
    }


def find_fastest(nodes_list: list[dict[str, Any]], socks: tuple[str, int] | None = None,
                 limit: int = 10, timeout: float = 5.0) -> dict[str, Any] | None:
    """Probe up to *limit* nodes concurrently and pick a fast, up-to-date one."""
    import concurrent.futures

    candidates = list(nodes_list)[:max(1, limit)]
    if not candidates:
        return None

    def task(node):
        return node, probe_node(node, socks=socks, timeout=timeout)

    results: list[tuple[dict[str, Any], dict[str, Any]]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(candidates))) as pool:
        futures = [pool.submit(task, node) for node in candidates]
        for future in concurrent.futures.as_completed(futures):
            try:
                node, info = future.result()
            except Exception:  # noqa: BLE001
                continue
            if info is not None:
                results.append((node, info))
    if not results:
        return None
    max_height = max(info["height"] for _, info in results)
    good = [(node, info) for node, info in results if info["height"] >= max_height - 25]
    good.sort(key=lambda item: item[1]["latency"])
    best, info = good[0]
    return {
        "node": best,
        "latency": info["latency"],
        "height": info["height"],
        "target": info.get("target", 0),
        "tested": len(candidates),
        "healthy": len(results),
    }
