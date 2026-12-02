"""Authentication, session bootstrap, and master-password orchestration."""

from __future__ import annotations

from PySide6.QtCore import Qt
from qfluentwidgets import InfoBar, InfoBarPosition

from GUI_Qt.styles.theme_config import SIZES


class AuthFlowService:
    """Orchestrates master-password prompts, auto-login, login screen, and logout."""

    def __init__(self, main_window):
        self.main = main_window

    def check_session(self) -> None:
        """Check for valid session and show the appropriate auth screen."""
        if self.main.credential_manager.has_master_password():
            if self.main.credential_manager.session_manager.validate_session():
                email, password = self.main.credential_manager.get_saved_credentials()
                if email and password:
                    self.auto_login(email, password)
                    return

            self.show_master_password_prompt()
        else:
            self.show_master_password_setup()

    def get_unlocked_master_password(self, parent=None):
        """Return cached master password, or prompt the user to unlock."""
        try:
            cached = self.main._unlocked_master_password
            if cached and self.main.credential_manager.verify_master_password(cached):
                return cached
        except Exception:
            pass

        if not self.main.credential_manager.has_master_password():
            return None

        try:
            from qfluentwidgets import MessageBox, PasswordLineEdit

            dialog_parent = parent if parent is not None else self.main
            dialog = MessageBox(
                self.main.i18n.tr("master.prompt.title"),
                self.main.i18n.tr("master.prompt.subtitle"),
                dialog_parent,
            )

            pw = PasswordLineEdit()
            pw.setPlaceholderText(self.main.i18n.tr("master.password.placeholder"))
            pw.setMinimumWidth(SIZES["dialog_min_width"])
            pw.returnPressed.connect(lambda: dialog.accept())
            dialog.textLayout.addWidget(pw)
            dialog.yesButton.setText(self.main.i18n.tr("master.unlock"))
            dialog.cancelButton.setText(self.main.i18n.tr("common.cancel"))

            if not dialog.exec():
                return None

            candidate = pw.text()
            if self.main.credential_manager.verify_master_password(candidate):
                self.main._unlocked_master_password = candidate
                return candidate

            return None
        except Exception:
            return None

    def replace_auth_dialog(self, attr_name: str, widget) -> None:
        previous = getattr(self.main, attr_name, None)
        if previous is not None and previous is not widget:
            try:
                self.main.stackedWidget.removeWidget(previous)
            except Exception:
                pass
            try:
                previous.deleteLater()
            except Exception:
                pass
        setattr(self.main, attr_name, widget)
        self.main.stackedWidget.addWidget(widget)
        self.main.stackedWidget.setCurrentWidget(widget)
        self.main._polish_screen(widget)

    def show_master_password_setup(self) -> None:
        """Show master password setup screen (first run)."""
        from GUI_Qt.dialogs.MasterPasswordDialog import MasterPasswordSetupDialog

        def on_complete(master_password):
            self.main._unlocked_master_password = master_password
            self.main.show_login()

        setup_screen = MasterPasswordSetupDialog(self.main, on_complete)
        self.replace_auth_dialog("_master_setup_screen", setup_screen)

    def show_master_password_prompt(self) -> None:
        """Show master password prompt (session expired)."""
        from GUI_Qt.dialogs.MasterPasswordDialog import MasterPasswordPromptDialog

        def on_success(email, password):
            if email and password:
                self.main._auto_login(email, password)
            else:
                self.main.show_login(prefill_email=email or "")

        prompt_screen = MasterPasswordPromptDialog(self.main, on_success)
        self.replace_auth_dialog("_master_prompt_screen", prompt_screen)

    def auto_login(self, email: str, password: str) -> None:
        """Auto-login with saved credentials."""
        from GUI_Qt.workers.login_workers import PimboLoginWorker

        self.main._show_loading(self.main.i18n.tr("loading.connecting"))

        # While the Selenium login thread runs, build heavy screens so
        # switching later doesn't stutter.
        try:
            self.main.start_screen_preload()
        except Exception:
            pass

        worker = PimboLoginWorker(
            email,
            password,
            self.main.settings.get_browser_choice() or "Chrome",
            self.main.credential_manager,
            self.main.i18n.tr,
        )

        def on_complete(success, _message, driver):
            if success:
                self.main.current_user = email
                self.main.driver = driver
                self.main.credential_manager.create_session(email, password)
                self.main.show_main()
            else:
                try:
                    self.main.cancel_screen_preload()
                except Exception:
                    pass
                self.main.show_login(
                    prefill_email=email,
                    saved_login_failed=True,
                )

        worker.result.connect(on_complete)
        worker.start()
        # Keep worker reference on MainWindow so ShutdownService discovers it.
        self.main._auto_login_worker = worker

    def show_login(
        self,
        prefill_email: str = "",
        prefill_password: str = "",
        saved_login_failed: bool = False,
    ) -> None:
        """Show login screen."""
        from GUI_Qt.screens.LoginScreen import LoginScreen

        self.main._set_authenticated_shell_visible(False)
        if not self.main.login_screen:
            self.main.login_screen = LoginScreen(self.main)

        if self.main.stackedWidget.indexOf(self.main.login_screen) < 0:
            self.main.stackedWidget.addWidget(self.main.login_screen)
        self.main.stackedWidget.setCurrentWidget(self.main.login_screen)
        self.main._polish_screen(self.main.login_screen)
        try:
            self.main.login_screen.prefill_credentials(prefill_email, prefill_password)
            if saved_login_failed:
                self.main.login_screen.show_saved_login_failed_message()
        except Exception:
            pass

    def on_login_success(self, email: str, driver) -> None:
        """Called when login succeeds."""
        self.main.current_user = email
        self.main.driver = driver

        if hasattr(self.main, "login_screen") and self.main.login_screen:
            password = getattr(self.main.login_screen, "password", None)
            if password:
                self.main.credential_manager.create_session(email, password)

                master = self.main.get_unlocked_master_password(
                    parent=self.main.login_screen
                )
                if master:
                    try:
                        self.main.credential_manager.save_credentials(
                            email, password, master
                        )
                    except Exception:
                        pass
                try:
                    self.main.login_screen.password = ""
                except Exception:
                    pass

        self.main.show_main()

    def logout(self) -> None:
        """Logout and return to login screen."""
        if not self.main.navigation_service.confirm_unsaved_edits():
            self.main._restore_current_navigation_selection()
            return
        if not self.main._confirm_stop_active_work():
            return
        if not self.main._stop_orbea_automation_for_shutdown():
            InfoBar.warning(
                title=self.main.i18n.tr("orbea.shutdown.title"),
                content=self.main.i18n.tr("orbea.shutdown.wait"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=5000,
                parent=self.main,
            )
            return
        if not self.main._stop_background_work():
            InfoBar.warning(
                title=self.main.i18n.tr("shutdown.wait.title"),
                content=self.main.i18n.tr("shutdown.wait.content"),
                position=InfoBarPosition.TOP,
                duration=5000,
                parent=self.main,
            )
            return
        self.main.browser_session_service.close_driver(timeout=3.0)
        self.main.current_user = None
        self.main._current_route = None
        self.main._unlocked_master_password = None
        try:
            session_mgr = getattr(self.main, "session_manager", None) or getattr(
                self.main.credential_manager, "session_manager", None
            )
            if session_mgr is not None:
                session_mgr.clear_session()
        except Exception:
            pass
        if getattr(self.main, "login_screen", None) is not None:
            try:
                self.main.login_screen.password = ""
            except Exception:
                pass

        self.main._set_authenticated_shell_visible(False)
        self.main.show_login()
