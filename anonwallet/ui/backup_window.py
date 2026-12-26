"""Forced recovery-seed backup window for wallets that are not yet verified."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from ..core import config
from . import util


class SeedBackupWindow(Gtk.ApplicationWindow):
    def __init__(self, app, service):
        super().__init__(application=app, title="Back up your recovery seed — AnonWallet")
        self.app = app
        self.service = service
        self._seed = ""
        self._verified = False
        self._closed = False
        self.set_default_size(720, 650)
        self.set_position(Gtk.WindowPosition.CENTER)

        header = Gtk.HeaderBar(title="Back up your seed — AnonWallet")
        header.set_show_close_button(True)
        self.set_titlebar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(24)
        box.pack_start(util.heading("Back up your recovery seed"), False, False, 0)
        box.pack_start(
            util.dim(
                f"Before opening “{service.wallet_name or 'wallet'}”, confirm that you have "
                "written down its 25-word seed."
            ),
            False, False, 0,
        )
        warning = util.label(
            "Anyone with these 25 words can spend your Monero. Write them on paper and "
            "keep them somewhere safe. Never photograph, email or type them into a website.",
            wrap=True,
        )
        warning.get_style_context().add_class("warning")
        box.pack_start(warning, False, False, 0)

        seed_scroll = Gtk.ScrolledWindow()
        seed_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        seed_scroll.set_size_request(-1, 130)
        self.seed_view = Gtk.TextView()
        self.seed_view.set_editable(False)
        self.seed_view.set_cursor_visible(False)
        self.seed_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.seed_view.get_style_context().add_class("mono")
        seed_scroll.add(self.seed_view)
        box.pack_start(seed_scroll, False, False, 0)

        self.copy_button = Gtk.Button(label="Copy seed to clipboard")
        self.copy_button.connect(
            "clicked", lambda *_: util.copy_text(self, self._seed, clear_after=90)
        )
        box.pack_start(self.copy_button, False, False, 0)

        self.confirm_check = Gtk.CheckButton(
            label="I have written down my seed and stored it safely"
        )
        self.confirm_check.connect("toggled", self._sync)
        box.pack_start(self.confirm_check, False, False, 4)

        self.status = util.dim("Loading seed…")
        box.pack_start(self.status, False, False, 0)

        self.finish_button = Gtk.Button(label="Verify backup and continue")
        self.finish_button.get_style_context().add_class("suggested-action")
        self.finish_button.set_halign(Gtk.Align.START)
        self.finish_button.set_sensitive(False)
        self.finish_button.connect("clicked", lambda *_: self._verify())
        box.pack_start(self.finish_button, False, False, 4)

        box.pack_start(
            util.dim(
                "In the next step you must enter 6 words from your written seed. This "
                "backup screen keeps appearing when you unlock until the backup is verified."
            ),
            False, False, 0,
        )
        self.add(box)
        self.connect("destroy", self._on_destroy)
        self.connect("delete-event", self._on_delete)
        self.show_all()
        util.run_async(service.seed, self._seed_loaded, self._seed_failed)

    def _seed_loaded(self, seed: str) -> None:
        if self._closed:
            return
        self._seed = seed
        self.seed_view.get_buffer().set_text(seed)
        self.status.set_text("")
        self._sync()

    def _seed_failed(self, exc: BaseException) -> None:
        if self._closed:
            return
        self.status.set_text(str(exc) or "Could not read the wallet seed.")

    def _sync(self, *_args) -> None:
        self.finish_button.set_sensitive(
            bool(self._seed) and self.confirm_check.get_active()
        )

    def _verify(self) -> None:
        if not self._seed:
            return
        seed = self._seed
        # Blank the seed behind the dialog so moving the dialog cannot reveal it.
        self.seed_view.get_buffer().set_text("")
        self.copy_button.set_sensitive(False)
        if not util.run_seed_quiz(self, seed, 6):
            self.seed_view.get_buffer().set_text(seed)
            self.copy_button.set_sensitive(True)
            return
        self._mark_and_continue()

    def _mark_and_continue(self) -> None:
        name = self.service.wallet_name or ""
        verified = list(self.app.cfg.get("backup_verified_wallets") or [])
        if name and name not in verified:
            verified.append(name)
            self.app.cfg["backup_verified_wallets"] = verified
            try:
                config.save(self.app.cfg)
            except OSError:
                pass
        self._verified = True
        self.app.show_main(self.service)
        self.destroy()

    def _on_delete(self, *_args) -> bool:
        if self._verified:
            return False
        return not util.confirm(
            self,
            "Close without verifying your backup?",
            "The wallet stays on this computer, but you will be asked to back up and "
            "verify its seed again the next time you unlock it.",
            accept_label="Close anyway",
            destructive=True,
        )

    def _on_destroy(self, _window) -> None:
        self._closed = True
