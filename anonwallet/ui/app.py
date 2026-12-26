"""GTK application object: owns configuration and backend processes."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from ..core import config, nodes as node_catalog, policy, tor
from ..core.binaries import find_installed
from ..core.daemon import NodeService
from ..core.paths import WALLET_DIR, ensure_dirs
from ..core.secure import harden_umask
from ..core.tor import configured_proxy
from ..core.wallet import WalletError, WalletService

THEME_COLORS = {
    "dark": {
        "bg": "#0b0f14", "panel": "#111821", "panel2": "#16202b", "input": "#0a0f15",
        "border": "#243244", "fg": "#e6edf3", "dimfg": "#8b9bb0",
        "accent": "#2dd4bf", "accent2": "#60a5fa", "accent_fg": "#04211d",
        "danger": "#f87171", "success": "#34d399", "sel": "#12332e", "hov": "#1b2837",
        "dis_bg": "#0e151d", "dis_fg": "#4b5c70",
    },
    "light": {
        "bg": "#f3f5f8", "panel": "#ffffff", "panel2": "#e9eef4", "input": "#ffffff",
        "border": "#cfd8e3", "fg": "#1a2330", "dimfg": "#5a6a7d",
        "accent": "#0f766e", "accent2": "#1d4ed8", "accent_fg": "#ffffff",
        "danger": "#b91c1c", "success": "#15803d", "sel": "#d7f2ec", "hov": "#dde7f0",
        "dis_bg": "#eef2f6", "dis_fg": "#9aa7b5",
    },
}

_CSS_TEMPLATE = """
* { color: $fg; }
window, dialog, .background { background-color: $bg; color: $fg; }
window { border-radius: 20px; border: 1px solid $border; }
dialog { border-radius: 18px; }
headerbar { background: $panel; background-image: none; border-bottom: 1px solid $border; border-top-left-radius: 20px; border-top-right-radius: 20px; box-shadow: none; color: $fg; }
headerbar .title { color: $fg; font-family: Monospace; font-weight: 700; }
headerbar .subtitle { color: $dimfg; }
.heading { color: $fg; font-family: Monospace; font-size: 18px; font-weight: 700; }
.welcome-title { color: $accent; font-family: Monospace; font-size: 24px; font-weight: 700; }
.title-large { color: $accent2; font-weight: 700; }
.balance { color: $accent; font-family: Monospace; font-size: 34px; font-weight: 700; }
.dim { color: $dimfg; }
.mono, .big-address { font-family: Monospace; color: $fg; }
.card { background-color: $panel; border: 1px solid $border; border-radius: 16px; padding: 13px 16px; }
.warning { color: $danger; }
.success { color: $success; }
.error-text { color: $danger; }
button { background-image: none; background-color: $panel2; color: $fg; border: 1px solid $border; border-radius: 11px; box-shadow: none; text-shadow: none; -gtk-icon-shadow: none; padding: 6px 14px; }
button:hover { background-color: $hov; border-color: $accent2; color: $fg; }
button:active, button:checked { background-color: $sel; border-color: $accent; color: $accent; }
button:disabled { background-color: $dis_bg; color: $dis_fg; border-color: $border; }
button.suggested-action { background-color: $accent; color: $accent_fg; border-color: $accent; font-weight: 700; }
button.suggested-action:hover { background-color: $accent2; color: $accent_fg; border-color: $accent2; }
button.suggested-action:disabled { background-color: $dis_bg; color: $dis_fg; border-color: $border; }
button.flat, button.menuitem { background-color: transparent; border-color: transparent; }
button.menuitem:hover { background-color: $panel2; border-color: $border; }
entry, spinbutton, textview text, treeview.view { background-color: $input; color: $fg; border: 1px solid $border; border-radius: 11px; box-shadow: none; caret-color: $accent; }
entry:focus, spinbutton:focus, textview:focus { border-color: $accent; }
entry:disabled { color: $dis_fg; }
combobox button { background-color: $input; border: 1px solid $border; border-radius: 11px; }
combobox arrow { color: $accent2; }
combobox window.popup, popover, menu, .menu { background-color: $panel; border: 1px solid $border; border-radius: 14px; color: $fg; }
stackswitcher button { background-color: $panel; border: 1px solid $border; border-radius: 0; padding: 7px 16px; color: $dimfg; }
stackswitcher button:first-child { border-top-left-radius: 13px; border-bottom-left-radius: 13px; }
stackswitcher button:last-child { border-top-right-radius: 13px; border-bottom-right-radius: 13px; }
stackswitcher button:checked { background-color: $sel; color: $accent; border-color: $accent; font-weight: 700; }
stackswitcher button:hover { color: $fg; }
treeview.view { background-color: $input; }
treeview.view:selected { background-color: $sel; color: $accent; }
treeview.view header button { background-color: $panel; border-radius: 0; border-color: $border; color: $accent2; font-family: Monospace; padding: 6px 10px; }
progressbar trough { background-color: $panel2; border-radius: 7px; min-height: 7px; border: 1px solid $border; }
progressbar progress { background-color: $accent; border-radius: 7px; min-height: 7px; }
separator { background-color: $border; min-height: 1px; }
scrollbar slider { background-color: $border; border-radius: 6px; min-width: 7px; min-height: 7px; }
scrollbar slider:hover { background-color: $accent2; }
checkbutton check { background-color: $input; border: 1px solid $border; border-radius: 5px; }
radiobutton radio { background-color: $input; border: 1px solid $border; border-radius: 10px; }
checkbutton check:checked, radiobutton radio:checked { background-color: $accent; border-color: $accent; color: $accent_fg; }
tooltip { background-color: $panel; color: $fg; border: 1px solid $border; }
.destructive-action { background-color: $panel2; border-color: $danger; color: $danger; }
.destructive-action:hover { background-color: $danger; color: $accent_fg; }
"""


def build_css(name: str) -> bytes:
    from string import Template

    colors = THEME_COLORS.get(name, THEME_COLORS["dark"])
    return Template(_CSS_TEMPLATE).substitute(colors).encode("utf-8")


class WalletApplication(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="org.anonwallet.AnonWallet",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.cfg: dict = {}
        self.binaries: dict[str, str] | None = None
        self.service: WalletService | None = None
        self.node: NodeService | None = None
        self.setup_win: Gtk.Window | None = None
        self.unlock_win: Gtk.Window | None = None
        self.main_win: Gtk.Window | None = None
        self.backup_win: Gtk.Window | None = None
        self.vault = None

    # -- lifecycle ----------------------------------------------------------

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        harden_umask()
        ensure_dirs()
        self._css_provider = Gtk.CssProvider()
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, self._css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        self.cfg = config.load()
        self.theme = str(self.cfg.get("theme") or "dark")
        self.apply_theme(self.theme)
        policy.set_tor_only(bool(self.cfg.get("tor_only", False)))
        policy.set_use_tor(bool(self.cfg.get("use_tor", False)))
        policy.set_sandbox(bool(self.cfg.get("sandbox", True)))
        tor.start_background()
        try:
            node_catalog.load_cache()
        except Exception:  # noqa: BLE001 - node cache is optional
            pass
        threading.Thread(
            target=self._refresh_nodes_cache, daemon=True, name="nodes-refresh"
        ).start()
        self._install_lock_monitors()
        Gtk.Window.set_default_icon_name("anonwallet")

    def _install_lock_monitors(self) -> None:
        """Lock the wallet when the desktop locks or the machine suspends."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except Exception:  # noqa: BLE001
            return
        self._session_bus = bus

        def callback(conn, sender, path, interface, signal, params):
            try:
                value = params.unpack()[0]
            except Exception:  # noqa: BLE001
                value = True
            # PrepareForSleep(True) = suspending; ActiveChanged(True) = locked.
            if bool(value):
                GLib.idle_add(self._lock_from_system)

        for destination, path, interface, member in (
            ("org.freedesktop.login1", "/org/freedesktop/login1",
             "org.freedesktop.login1.Manager", "PrepareForSleep"),
            ("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
             "org.gnome.ScreenSaver", "ActiveChanged"),
            ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
             "org.freedesktop.ScreenSaver", "ActiveChanged"),
        ):
            try:
                bus.signal_subscribe(
                    destination, interface, member, path, None,
                    Gio.DBusSignalFlags.NONE, callback,
                )
            except Exception:  # noqa: BLE001
                pass

    def _lock_from_system(self):
        main = self.main_win
        if main is not None and not getattr(main, "_destroyed", False):
            try:
                main._on_lock()
            except Exception:  # noqa: BLE001
                pass
        return False

    def apply_theme(self, name: str) -> None:
        if name not in THEME_COLORS:
            name = "dark"
        self.theme = name
        try:
            self._css_provider.load_from_data(build_css(name))
        except Exception:  # noqa: BLE001
            pass

    def toggle_theme(self) -> str:
        new = "light" if getattr(self, "theme", "dark") == "dark" else "dark"
        self.cfg["theme"] = new
        try:
            config.save(self.cfg)
        except OSError:
            pass
        self.apply_theme(new)
        return new

    def _refresh_nodes_cache(self) -> None:
        try:
            from ..core import net

            socks = net.tor_proxy()
            if socks is None and policy.tor_only():
                return
            node_catalog.refresh_extra(socks=socks, timeout=20.0)
        except Exception:  # noqa: BLE001 - keep the bundled/cached list
            pass

    def do_activate(self) -> None:
        if self.main_win is not None:
            self.main_win.present()
            return
        if self.unlock_win is not None:
            self.unlock_win.present()
            return
        if self.setup_win is not None:
            self.setup_win.present()
            return
        if self.backup_win is not None:
            self.backup_win.present()
            return
        self.binaries = find_installed()
        wallets = available_wallets()
        if wallets and self.binaries:
            self.show_unlock()
        else:
            self.show_setup()

    def do_shutdown(self) -> None:
        self.shutdown_backend()
        try:
            tor.stop_managed()
        except Exception:  # noqa: BLE001
            pass
        Gtk.Application.do_shutdown(self)

    def shutdown_backend(self) -> None:
        if self.service is not None:
            try:
                self.service.stop()
            except Exception:  # noqa: BLE001 - never block shutdown
                pass
            self.service = None
        if self.node is not None:
            try:
                self.node.stop()
            except Exception:  # noqa: BLE001
                pass
            self.node = None

    # -- backend ------------------------------------------------------------

    def start_backend(self, cfg: dict | None = None) -> WalletService:
        """Start the node (if configured) and wallet RPC. May block."""
        cfg = cfg or self.cfg
        binaries = self.binaries or find_installed()
        if not binaries:
            raise WalletError(
                "Monero is not installed yet. Run the setup wizard to download it."
            )
        if cfg.get("node_mode") == "local":
            if self.node is None:
                self.node = NodeService(binaries["monerod"])
            if not self.node.running:
                self.node.start(prune=bool(cfg.get("local_prune", True)))
            address = self.node.address
            trusted = True
            use_tor = False
        else:
            address = config.get_node_address(cfg)
            trusted = False
            use_tor = bool(cfg.get("use_tor", False)) or bool(cfg.get("tor_only", False))
            if use_tor and configured_proxy() is None:
                import time

                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline and configured_proxy() is None:
                    time.sleep(0.25)
            if use_tor and configured_proxy() is None:
                raise WalletError(
                    "Tor is enabled (Tor-only mode) but Tor is not available. Wait "
                    "for Tor to start, or turn off Tor-only mode in Security settings."
                )

        if self.service is not None and self.service.running:
            self.service.stop()
        service = WalletService(binaries)
        service.start(address, trusted=trusted, use_tor=use_tor, deferred=True)
        self.service = service
        self.binaries = binaries
        return service

    # -- windows ------------------------------------------------------------

    def show_setup(self) -> None:
        from .setup import SetupWindow

        if self.setup_win is not None:
            self.setup_win.present()
            return
        self.setup_win = SetupWindow(self)
        self.setup_win.connect("destroy", self._on_setup_destroyed)
        self.setup_win.present()

    def _on_setup_destroyed(self, _window: Gtk.Window) -> None:
        self.setup_win = None
        if self.main_win is None and self.unlock_win is None:
            self._quit_if_idle()

    def finish_setup(self, service: WalletService) -> None:
        self.show_main(service)

    def show_unlock(self) -> None:
        from .unlock import UnlockWindow

        if self.unlock_win is not None:
            self.unlock_win.present()
            return
        self.unlock_win = UnlockWindow(self)
        self.unlock_win.connect("destroy", self._on_unlock_destroyed)
        self.unlock_win.present()

    def _on_unlock_destroyed(self, _window: Gtk.Window) -> None:
        self.unlock_win = None
        self._quit_if_idle()

    def show_seed_backup(self, service: WalletService) -> None:
        """Force the recovery-seed backup screen for an unverified wallet."""
        from .backup_window import SeedBackupWindow

        if self.backup_win is not None:
            self.backup_win.present()
            return
        backup = SeedBackupWindow(self, service)
        self.backup_win = backup
        backup.connect("destroy", self._on_backup_destroyed)
        backup.present()
        previous = self.unlock_win
        if previous is not None:
            self.unlock_win = None
            previous.destroy()

    def _on_backup_destroyed(self, _window: Gtk.Window) -> None:
        self.backup_win = None
        self._quit_if_idle()

    def show_main(self, service: WalletService) -> None:
        from .main import MainWindow

        main = MainWindow(self, service)
        previous = self.unlock_win or self.setup_win
        self.main_win = main
        main.connect("destroy", self._on_main_destroyed)
        main.present()
        if previous is not None:
            if previous is self.unlock_win:
                self.unlock_win = None
            if previous is self.setup_win:
                self.setup_win = None
            previous.destroy()

    def _on_main_destroyed(self, _window: Gtk.Window) -> None:
        self.main_win = None
        self._quit_if_idle()

    def lock_wallet(self) -> None:
        if self.service is not None and self.service.wallet_name:
            self.service.close()
        self.vault = None
        self.show_unlock()
        if self.main_win is not None:
            main = self.main_win
            self.main_win = None
            main.destroy()

    def _quit_if_idle(self) -> None:
        if (
            self.main_win is None
            and self.unlock_win is None
            and self.setup_win is None
            and self.backup_win is None
        ):
            self.quit()


def available_wallets() -> list[str]:
    names: list[str] = []
    try:
        entries = sorted(WALLET_DIR.iterdir())
    except OSError:
        return names
    for path in entries:
        if not path.is_file():
            continue
        if path.name.endswith(".keys") or path.name.endswith(".tmp"):
            continue
        if (WALLET_DIR / (path.name + ".keys")).is_file():
            names.append(path.name)
    return names
