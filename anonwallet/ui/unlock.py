"""Unlock screen for an existing wallet."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from ..core import backup, config
from ..core.vault import Vault
from ..core.wallet import WalletError
from . import util
from .app import available_wallets


class UnlockWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="AnonWallet")
        self.app = app
        self.set_default_size(480, 500)
        self.set_position(Gtk.WindowPosition.CENTER)
        header = Gtk.HeaderBar(title="AnonWallet")
        header.set_show_close_button(True)
        self.set_titlebar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(28)
        box.set_valign(Gtk.Align.CENTER)

        title = Gtk.Label(label="Unlock your wallet", xalign=0)
        title.get_style_context().add_class("welcome-title")
        box.pack_start(title, False, False, 0)
        box.pack_start(
            util.dim("Your password decrypts the wallet file on this computer."),
            False, False, 0,
        )

        self.wallets = available_wallets()
        self.wallet_combo = Gtk.ComboBoxText()
        for name in self.wallets:
            self.wallet_combo.append_text(name)
        preferred = self.app.cfg.get("wallet_name") or self.app.cfg.get("last_wallet")
        if preferred in self.wallets:
            self.wallet_combo.set_active(self.wallets.index(preferred))
        elif self.wallets:
            self.wallet_combo.set_active(0)
        box.pack_start(self.wallet_combo, False, False, 6)

        self.password_entry = Gtk.Entry()
        self.password_entry.set_visibility(False)
        self.password_entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        self.password_entry.set_placeholder_text("Wallet password")
        self.password_entry.connect("activate", lambda *_: self._unlock())
        box.pack_start(self.password_entry, False, False, 0)

        self.show_password = Gtk.CheckButton(label="Show password")
        self.show_password.connect(
            "toggled",
            lambda check: self.password_entry.set_visibility(check.get_active()),
        )
        box.pack_start(self.show_password, False, False, 0)

        self.unlock_button = Gtk.Button(label="Unlock")
        self.unlock_button.get_style_context().add_class("suggested-action")
        self.unlock_button.connect("clicked", lambda *_: self._unlock())
        box.pack_start(self.unlock_button, True, True, 6)
        self.unlock_button.set_can_default(True)
        self.set_default(self.unlock_button)

        self.status = util.dim("")
        box.pack_start(self.status, False, False, 0)
        self.error = util.label("")
        self.error.get_style_context().add_class("error-text")
        self.error.set_line_wrap(True)
        box.pack_start(self.error, False, False, 0)

        create_button = Gtk.Button(label="Create or restore another wallet")
        create_button.set_relief(Gtk.ReliefStyle.NONE)
        create_button.connect("clicked", self._open_setup)
        box.pack_start(create_button, False, False, 0)

        backup_button = Gtk.Button(label="Restore encrypted backup…")
        backup_button.set_relief(Gtk.ReliefStyle.NONE)
        backup_button.connect("clicked", self._restore_backup)
        box.pack_start(backup_button, False, False, 0)

        self.add(box)
        self.show_all()
        self.password_entry.grab_focus()
        if not self.wallets:
            self.unlock_button.set_sensitive(False)
            self.status.set_text("No wallets found. Create or restore one to begin.")

    def _open_setup(self, _button) -> None:
        self.app.show_setup()
        self.destroy()

    def _busy(self, busy: bool, text: str = "") -> None:
        for widget in (self.unlock_button, self.password_entry, self.wallet_combo):
            widget.set_sensitive(not busy)
        self.status.set_text(text)
        if not busy:
            self.password_entry.grab_focus()

    def _unlock(self) -> None:
        name = self.wallets[self.wallet_combo.get_active()] if self.wallets else ""
        password = self.password_entry.get_text()
        if not name:
            self.error.set_text("No wallet selected.")
            return
        if not password:
            self.error.set_text("Enter the wallet password.")
            return
        self.error.set_text("")
        self._busy(True, "Starting the node…" if self.app.cfg.get("node_mode") == "local"
                    else "Connecting to the wallet…")

        def work():
            service = self.app.service
            if service is None or not service.running:
                service = self.app.start_backend(self.app.cfg)
            service.open(name, password)
            return service

        util.run_async(work, lambda service: self._opened(service, name, password), self._failed)

    def _opened(self, service, name: str, password: str) -> None:
        self.password_entry.set_text("")
        self.app.cfg["wallet_name"] = name
        self.app.cfg["last_wallet"] = name
        try:
            config.save(self.app.cfg)
        except OSError:
            pass
        try:
            self.app.vault = Vault.open(password)
        except Exception:  # noqa: BLE001 - encrypted vault is optional
            self.app.vault = None
        verified = name in (self.app.cfg.get("backup_verified_wallets") or [])
        if not service.watch_only and not verified:
            # The seed backup was never confirmed: force it before opening.
            self.app.show_seed_backup(service)
        else:
            self.app.show_main(service)

    def _failed(self, exc: BaseException) -> None:
        self._busy(False)
        self.error.set_text(
            str(exc) if isinstance(exc, WalletError) else f"Could not open the wallet: {exc}"
        )

    # -- encrypted backup restore --------------------------------------------

    def _restore_backup(self, _button) -> None:
        chooser = Gtk.FileChooserDialog(
            title="Choose an AnonWallet backup",
            transient_for=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.ACCEPT)
        backup_filter = Gtk.FileFilter()
        backup_filter.set_name("AnonWallet backups (*.anonbackup)")
        backup_filter.add_pattern("*.anonbackup")
        chooser.add_filter(backup_filter)
        all_filter = Gtk.FileFilter()
        all_filter.set_name("All files")
        all_filter.add_pattern("*")
        chooser.add_filter(all_filter)
        if chooser.run() != Gtk.ResponseType.ACCEPT:
            chooser.destroy()
            return
        path = chooser.get_filename()
        chooser.destroy()
        if not path:
            return

        passphrase = self._ask_passphrase(path)
        if passphrase is None:
            return
        self.error.set_text("")
        self._busy(True, "Decrypting backup…")

        def work():
            return backup.read_backup(path, passphrase)

        util.run_async(work, self._backup_decrypted, self._backup_failed)

    def _ask_passphrase(self, path: str) -> str | None:
        dialog = Gtk.Dialog(title="Backup passphrase", transient_for=self, modal=True)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Decrypt the backup"), False, False, 0)
        content.pack_start(
            util.dim("Enter the passphrase you chose when creating “" + path.rsplit("/", 1)[-1] + "”."),
            False, False, 0,
        )
        entry = Gtk.Entry()
        entry.set_visibility(False)
        entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        entry.set_width_chars(32)
        entry.connect("activate", lambda *_: dialog.response(Gtk.ResponseType.OK))
        content.pack_start(entry, False, False, 0)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok = dialog.add_button("Decrypt", Gtk.ResponseType.OK)
        ok.get_style_context().add_class("suggested-action")
        dialog.show_all()
        entry.grab_focus()
        response = dialog.run()
        value = entry.get_text()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return None
        if not value:
            util.show_error(self, "Passphrase required", "Enter the backup passphrase.")
            return None
        return value

    def _backup_failed(self, exc: BaseException) -> None:
        self._busy(False)
        self.error.set_text(str(exc) or "Could not decrypt the backup.")
        util.show_error(self, "Could not open the backup", str(exc) or "Decryption failed.")

    def _backup_decrypted(self, payload: dict) -> None:
        self._busy(False)
        original = str(payload.get("wallet_name") or "wallet")
        default_name = (original + "-restored")[:64]

        dialog = Gtk.Dialog(title="Restore from backup", transient_for=self, modal=True)
        dialog.set_default_size(500, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Choose a new wallet name and password"), False, False, 0)
        content.pack_start(
            util.dim(
                f"Backup address: {payload.get('address', '')}\n"
                f"Created: {util.format_timestamp(payload.get('created_at'))}"
            ),
            False, False, 0,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        name_entry = Gtk.Entry()
        name_entry.set_text(default_name)
        name_entry.set_width_chars(28)
        password_entry = Gtk.Entry()
        password_entry.set_visibility(False)
        password_entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        password_entry.set_width_chars(28)
        confirm_entry = Gtk.Entry()
        confirm_entry.set_visibility(False)
        confirm_entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        confirm_entry.set_width_chars(28)
        grid.attach(util.label("New wallet name"), 0, 0, 1, 1)
        grid.attach(name_entry, 1, 0, 1, 1)
        grid.attach(util.label("New password"), 0, 1, 1, 1)
        grid.attach(password_entry, 1, 1, 1, 1)
        grid.attach(util.label("Confirm password"), 0, 2, 1, 1)
        grid.attach(confirm_entry, 1, 2, 1, 1)
        content.pack_start(grid, False, False, 0)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        restore_button = dialog.add_button("Restore wallet", Gtk.ResponseType.OK)
        restore_button.get_style_context().add_class("suggested-action")
        dialog.show_all()

        import re

        selected = None
        while True:
            response = dialog.run()
            if response != Gtk.ResponseType.OK:
                break
            name = name_entry.get_text().strip()
            password = password_entry.get_text()
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
                util.show_error(dialog, "Invalid name", "Wallet name must be 1–64 letters, digits, dots, dashes or underscores.")
                continue
            if (self.app.cfg.get("wallet_name") and name == self.app.cfg.get("wallet_name")) or name in self.wallets:
                util.show_error(dialog, "Name in use", "Choose a new wallet name for the restored copy.")
                continue
            if len(password) < 10:
                util.show_error(dialog, "Weak password", "Choose a password of at least 10 characters.")
                continue
            if password != confirm_entry.get_text():
                util.show_error(dialog, "Passwords differ", "The passwords do not match.")
                continue
            selected = (name, password)
            break
        dialog.destroy()
        if selected is None:
            return
        name, password = selected
        height = int(payload.get("restore_height") or 0)
        self._busy(True, "Restoring the wallet from backup…")

        def work():
            service = self.app.service
            if service is None or not service.running:
                service = self.app.start_backend(self.app.cfg)
            service.restore(name, password, str(payload["seed"]), height)
            return service

        util.run_async(work, lambda service: self._backup_restored(service, name, password, height), self._backup_failed)

    def _backup_restored(self, service, name: str, password: str, height: int) -> None:
        self.app.cfg["wallet_name"] = name
        self.app.cfg["last_wallet"] = name
        self.app.cfg["wallet_restore_height"] = int(height or 0)
        verified = list(self.app.cfg.get("backup_verified_wallets") or [])
        if name not in verified:
            verified.append(name)
        self.app.cfg["backup_verified_wallets"] = verified
        try:
            config.save(self.app.cfg)
        except OSError:
            pass
        try:
            self.app.vault = Vault.open(password)
        except Exception:  # noqa: BLE001
            self.app.vault = None
        util.show_info(
            self,
            "Wallet restored",
            f"Restored “{name}” from the encrypted backup. Keep the backup file and its passphrase safe.",
        )
        self.app.show_main(service)
