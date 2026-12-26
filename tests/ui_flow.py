"""Drive the UI through real screens and capture screenshots under Xvfb."""

from __future__ import annotations

import os
import tempfile
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "vendor"))

MODE = sys.argv[1] if len(sys.argv) > 1 else "flow"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.gettempdir()) / "anonwallet-screenshots"

os.environ.setdefault("XDG_DATA_HOME", str(Path(tempfile.gettempdir()) / "anonwallet-ui-test" / "data"))
os.environ.setdefault("XDG_CONFIG_HOME", str(Path(tempfile.gettempdir()) / "anonwallet-ui-test" / "config"))
os.environ.setdefault("XDG_STATE_HOME", str(Path(tempfile.gettempdir()) / "anonwallet-ui-test" / "state"))

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib  # noqa: E402

from anonwallet.core import config  # noqa: E402
from anonwallet.core.paths import WALLET_DIR, ensure_dirs  # noqa: E402
from anonwallet.ui.app import WalletApplication  # noqa: E402

ensure_dirs()


def prepare_wallet(node_mode: str = "remote", verified: bool = True) -> None:
    if (WALLET_DIR / "smoke").exists():
        return
    from anonwallet.core.binaries import find_installed
    from anonwallet.core.wallet import WalletService

    binaries = find_installed()
    if not binaries:
        raise SystemExit("Monero binaries not found; run the app once first.")
    service = WalletService(binaries)
    service.start(None)
    try:
        service.create("smoke", "correcthorse9")
    finally:
        service.stop()
    cfg = config.load()
    cfg.update({
        "onboarded": True,
        "wallet_name": "smoke",
        "last_wallet": "smoke",
        "node_mode": node_mode,
        "remote_host": "127.0.0.1",
        "remote_port": 1,
        "use_tor": False,
        "local_prune": True,
        "backup_verified_wallets": ["smoke"] if verified else [],
    })
    config.save(cfg)


def force_offline_node() -> None:
    """Run the test's local node without touching the network."""
    from anonwallet.core import daemon

    original = daemon.NodeService.start

    def offline_start(self, prune=True, wait=40.0, offline=False):
        return original(self, prune=prune, wait=wait, offline=True)

    daemon.NodeService.start = offline_start


if MODE == "node":
    force_offline_node()
    prepare_wallet("local")
elif MODE == "flow":
    prepare_wallet("remote")


def screenshot(app, tag: str) -> None:
    for window in app.get_windows():
        if not window.get_mapped():
            continue
        gdk_window = window.get_window()
        if gdk_window is None:
            continue
        pixbuf = Gdk.pixbuf_get_from_window(
            gdk_window, 0, 0, gdk_window.get_width(), gdk_window.get_height()
        )
        if pixbuf is not None:
            path = OUT / f"{MODE}-{tag}.png"
            pixbuf.savev(str(path), "png", [], [])
            print("SHOT", path)


def wait_until(app, condition, action, timeout=50.0, label="wait"):
    import time

    deadline = time.monotonic() + timeout

    def poll():
        try:
            ok = bool(condition())
        except Exception:  # noqa: BLE001
            ok = False
        if ok:
            action()
            return False
        if time.monotonic() > deadline:
            print("TIMEOUT_WAIT", label)
            app.quit()
            return False
        return True

    GLib.timeout_add(200, poll)


def step_flow(app):
    def start():
        screenshot(app, "1-unlock")
        window = app.unlock_win
        if window is not None:
            window.password_entry.set_text("correcthorse9")
            window._unlock()
        return False

    def main_ready(main):
        screenshot(app, "2-main-receive")
        main.stack.set_visible_child_name("send")
        GLib.timeout_add(700, send_view)

    def send_view():
        screenshot(app, "3-send")
        main = app.main_win
        if main is not None:
            main.address_entry.set_text("4invalid")
            main.amount_entry.set_text("1")
            main._on_review(None)
            GLib.timeout_add(700, after_validation)
        return False

    def after_validation():
        screenshot(app, "4-send-error")
        main = app.main_win
        if main is not None:
            main.stack.set_visible_child_name("history")
            GLib.timeout_add(900, history_view)
        return False

    def history_view():
        screenshot(app, "5-history")
        main = app.main_win
        if main is not None:
            main.stack.set_visible_child_name("node")
            GLib.timeout_add(700, remote_node_view)
        return False

    def remote_node_view():
        screenshot(app, "6-node-remote")
        if app.main_win is not None:
            app.main_win._on_toggle_theme()
        GLib.timeout_add(500, light_view)
        return False

    def light_view():
        screenshot(app, "7-light-theme")
        app.quit()
        return False

    GLib.timeout_add(1200, start)
    wait_until(
        app,
        lambda: app.main_win is not None and not app.main_win._polling and bool(app.main_win._address),
        lambda: main_ready(app.main_win),
        timeout=50, label="main window",
    )


def step_pages(app):
    def node_page():
        window = app.setup_win
        if window is not None:
            window._go(1)
        return False

    def shot_node():
        screenshot(app, "1-node")
        if app.setup_win is not None:
            app.setup_win._go(2)
        return False

    def shot_wallet():
        screenshot(app, "2-wallet")
        if app.setup_win is not None:
            app.setup_win.action_combo.set_active_id("restore")
        return False

    def shot_restore():
        screenshot(app, "3-restore")
        if app.setup_win is not None:
            app.setup_win.action_combo.set_active_id("watch")
        return False

    def shot_watch():
        screenshot(app, "4-watch")
        if app.setup_win is not None:
            app.setup_win._go(3)
            app.setup_win.progress_error.set_text(
                "Example error: the node could not be reached."
            )
        return False

    def shot_progress():
        screenshot(app, "5-progress")
        app.quit()
        return False

    GLib.timeout_add(900, node_page)
    GLib.timeout_add(1600, shot_node)
    GLib.timeout_add(2400, shot_wallet)
    GLib.timeout_add(3200, shot_restore)
    GLib.timeout_add(3900, shot_watch)
    GLib.timeout_add(4600, shot_progress)


def step_create(app):
    def fill():
        window = app.setup_win
        if window is None:
            return False
        window._go(1)
        window.remote_radio.set_active(True)
        window.host_entry.set_text("127.0.0.1")
        window.port_spin.set_value(1)
        window.tor_switch.set_active(False)
        window._go(2)
        window.name_entry.set_text("uitest")
        window.password_entry.set_text("correcthorse9")
        window.confirm_entry.set_text("correcthorse9")
        window._start_setup()
        return False

    def check():
        window = app.setup_win
        if window is not None:
            print("PAGE", window._page)
            print("SEED_WORDS", len(window._seed_for_display.split()))
            print("SEED_PAGE_SHOWN", window._page == 4)
        app.quit()
        return False

    GLib.timeout_add(800, fill)
    GLib.timeout_add(9000, check)


def step_node(app):
    import time

    state = {"stage": "unlock", "deadline": None}

    def start():
        screenshot(app, "0-unlock")
        window = app.unlock_win
        if window is not None:
            window.password_entry.set_text("correcthorse9")
            window._unlock()
        return False

    def poll():
        if state["deadline"] is None:
            state["deadline"] = time.monotonic() + 90
        if time.monotonic() > state["deadline"]:
            print("TIMEOUT_NODE", state["stage"])
            app.quit()
            return False
        stage = state["stage"]
        main = app.main_win
        if stage == "unlock":
            if main is not None and not main._polling and main._address:
                main.stack.set_visible_child_name("node")
                if main.nd_status.get_text().startswith("Running"):
                    state["stage"] = "stopped"
                    screenshot(app, "1-node-running")
                    print("NODE_STATUS", main.nd_status.get_text())
                    main._node_action("stop")
            return True
        if stage == "stopped":
            if main is not None and main.nd_status.get_text() == "Stopped":
                state["stage"] = "restarted"
                screenshot(app, "2-node-stopped")
                main._node_action("start")
            return True
        if stage == "restarted":
            if main is not None and main.nd_status.get_text().startswith("Running") and main.nd_height.get_text() not in ("—", ""):
                state["stage"] = "to_remote"
                screenshot(app, "3-node-restarted")
                print("RESTARTED_STATUS", main.nd_status.get_text(), main.nd_height.get_text())
                print("LOCK_WINDOWS_BEFORE", app.unlock_win is not None)
                main._switch_node_mode("remote", host="127.0.0.1", port=1, use_tor=False)
            return True
        if stage == "to_remote":
            if main is not None and not main._node_busy and app.cfg.get("node_mode") == "remote":
                state["stage"] = "to_local"
                screenshot(app, "4-node-remote-live")
                print("REMOTE_SWITCHED_WITHOUT_LOGIN", app.unlock_win is None, "MAIN", main is not None, "MODE", app.cfg.get("node_mode"))
                main._switch_node_mode("local")
            return True
        if stage == "to_local":
            if main is not None and not main._node_busy and app.cfg.get("node_mode") == "local":
                main.stack.set_visible_child_name("node")
                if main.nd_status.get_text().startswith("Running"):
                    state["stage"] = "done"
                    def finish():
                        screenshot(app, "5-node-back-local")
                        print("LOCAL_SWITCHED_WITHOUT_LOGIN", app.unlock_win is None, "|", main.nd_status.get_text(), main.nd_height.get_text())
                        app.quit()
                        return False
                    GLib.timeout_add(500, finish)
                    return False
            return True
        return True

    GLib.timeout_add(1000, start)
    GLib.timeout_add(300, poll)


def step_tabs(app):
    import time

    state = {"stage": "unlock", "deadline": None}

    def start():
        window = app.unlock_win
        if window is not None:
            window.password_entry.set_text("correcthorse9")
            window._unlock()
        return False

    def poll():
        main = app.main_win
        if state["deadline"] is None:
            state["deadline"] = time.monotonic() + 80
        if time.monotonic() > state["deadline"]:
            status = main.swap_page.status.get_text() if main is not None else "no main"
            print("TIMEOUT_TABS", state["stage"], "|", status)
            app.quit()
            return False
        if main is None:
            return True
        if state["stage"] == "unlock":
            state["stage"] = "market"
            main.stack.set_visible_child_name("market")
            return True
        if state["stage"] == "market":
            mp = main.market_page
            if mp._data is not None or mp.error_label.get_text():
                screenshot(app, "1-market")
                print("MARKET_PRICE", repr(mp.price_label.get_text()), "|", mp.summary.get_text())
                print("MARKET_BALANCE", mp.balance_label.get_text())
                main.stack.set_visible_child_name("swap")
                state["stage"] = "quotes"
            return True
        sp = main.swap_page
        if state["stage"] == "quotes":
            if sp._coins_busy:
                return True
            if sp._last_info is None and not sp.status.get_text():
                return True
            # The test wallet has no funds; pretend there is spendable XMR so
            # the quote and order UI can be exercised.
            main._balance_unlocked = 10 * 10 ** 12
            sp.set_balance(main._balance_unlocked)
            sp.amount_entry.set_text("0.1")
            sp._on_get_quotes(None)
            state["stage"] = "routes"
            return True
        if state["stage"] == "routes":
            if sp._quotes_busy:
                return True
            if sp._last_routes:
                state["stage"] = "order_wait"
                screenshot(app, "2-swap-quotes")
                print("SWAP_STATUS", sp.status.get_text())
                print("ROUTES_RENDERED", len(sp.results_box.get_children()))
                route = sp._last_routes[0]
                print("CREATING_ORDER_VIA", route.get("provider"))
                # Live order with the Bitcoin genesis address as destination and
                # no funds sent (test only); the order expires on its own.
                sp._create_order(route, "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", "", "")
                return True
            print("QUOTE_FAILED", sp.status.get_text())
            app.quit()
            return False
        if state["stage"] == "order_wait":
            order = sp._order or {}
            if order.get("depositAddress"):
                state["stage"] = "done"
                screenshot(app, "3-swap-order")
                print(
                    "ORDER_STATUS", order.get("status"),
                    "| provider", order.get("provider"),
                    "| deposit", bool(order.get("depositAddress")),
                )
                GLib.timeout_add(400, lambda: (app.quit(), False)[1])
                return False
            return True
        return True

    GLib.timeout_add(1200, start)
    GLib.timeout_add(300, poll)


def step_backup(app):
    import time

    state = {"stage": "unlock", "deadline": None}

    def start():
        window = app.unlock_win
        if window is not None:
            window.password_entry.set_text("correcthorse9")
            window._unlock()
        return False

    def poll():
        if state["deadline"] is None:
            state["deadline"] = time.monotonic() + 60
        if time.monotonic() > state["deadline"]:
            print("TIMEOUT_BACKUP", state["stage"])
            app.quit()
            return False
        if state["stage"] == "unlock":
            if app.backup_win is not None and app.main_win is None:
                state["stage"] = "verified_required"
                GLib.timeout_add(500, shot_required)
            return True
        return True

    def shot_required():
        window = app.backup_win
        screenshot(app, "1-forced-backup")
        print("BACKUP_WINDOW", window is not None, "MAIN", app.main_win is not None)
        if window is not None:
            print("SEED_LOADED", len(window._seed.split()))
            window._mark_and_continue()
        GLib.timeout_add(700, shot_main)
        return False

    def shot_main():
        screenshot(app, "2-main-after-backup")
        main = app.main_win
        verified = app.cfg.get("backup_verified_wallets") or []
        print("MAIN_AFTER_BACKUP", main is not None, "VERIFIED", "smoke" in verified)
        app.quit()
        return False

    GLib.timeout_add(1200, start)
    GLib.timeout_add(300, poll)


def step_invoice(app):
    import time

    state = {"stage": "unlock", "deadline": None}

    def start():
        window = app.unlock_win
        if window is not None:
            window.password_entry.set_text("correcthorse9")
            window._unlock()
        return False

    def poll():
        if state["deadline"] is None:
            state["deadline"] = time.monotonic() + 70
        if time.monotonic() > state["deadline"]:
            print("TIMEOUT_INVOICE", state["stage"])
            app.quit()
            return False
        main = app.main_win
        if main is None:
            return True
        page = main.invoice_page
        if state["stage"] == "unlock":
            if not main._polling and main._address:
                state["stage"] = "create"
                main.stack.set_visible_child_name("invoice")
                page.amount_entry.set_text("0.5")
                page.note_entry.set_text("Test invoice")
                page._on_create()
            return True
        if state["stage"] == "create":
            if not page._busy and page._invoices():
                state["stage"] = "paid"
                inv = page._invoices()[0]
                page._selected_id = inv["id"]
                page.refresh()
                screenshot(app, "1-invoice-open")
                print("INVOICE_CREATED", inv["amount"], "addr8", inv["address"][0] == "8", "index", inv["address_index"], "status", inv["status"])
                main._reconcile_invoices([{
                    "txid": "a" * 64, "direction": "in", "address": inv["address"],
                    "amount": int(500_000_000_000), "height": 123, "confirmations": 2,
                }])
                GLib.timeout_add(400, after_paid)
            return True
        return True

    def after_paid():
        main = app.main_win
        page = main.invoice_page
        page.refresh()
        screenshot(app, "2-invoice-paid")
        inv = page._invoices()[0]
        print("INVOICE_PAID", inv["status"], inv.get("paid_txid", "")[:4], inv.get("paid_amount"))
        print("RECEIVE_CLEAN", not hasattr(main, "request_amount"), not hasattr(main, "payment_uri_label"))
        from anonwallet.core.vault import Vault
        v2 = Vault.open("correcthorse9")
        print("VAULT_INVOICES", len(v2.invoices()), v2.invoices()[0]["status"])
        main.stack.set_visible_child_name("receive")
        GLib.timeout_add(300, finish)
        return False

    def finish():
        screenshot(app, "3-receive-clean")
        app.quit()
        return False

    GLib.timeout_add(1200, start)
    GLib.timeout_add(300, poll)


app = WalletApplication()
if MODE == "pages":
    step_pages(app)
elif MODE == "create":
    step_create(app)
elif MODE == "node":
    step_node(app)
elif MODE == "tabs":
    prepare_wallet("remote")
    step_tabs(app)
elif MODE == "backup":
    prepare_wallet("remote", verified=False)
    step_backup(app)
elif MODE == "invoice":
    prepare_wallet("remote")
    step_invoice(app)
else:
    step_flow(app)
app.run([sys.argv[0]])
