"""Account Screen
Manage credentials for admin and external brand portals.
"""

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import QGridLayout, QWidget, QVBoxLayout, QHBoxLayout
from qfluentwidgets import (
    ScrollArea,
    CardWidget,
    TitleLabel,
    StrongBodyLabel,
    BodyLabel,
    CaptionLabel,
    LineEdit,
    PasswordLineEdit,
    PrimaryPushButton,
    PushButton,
    MessageBox,
    TransparentToolButton,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    IconWidget,
)

from GUI_Qt.components.accessibility import KeyboardNavigationMixin
from GUI_Qt.widgets.ResponsiveWidget import ResponsiveWidget
from GUI_Qt.widgets.workspace import Disclosure, WorkspaceColumns, connect_signal
from GUI_Qt.styles.theme_config import COLORS, FONTS, RADII, SIZES, get_status_text_color
from qfluentwidgets import isDarkTheme, qconfig
from GUI_Qt.styles.screen_theme import (
    apply_screen_theme, enforce_transparent_labels, PAGE_MARGINS, PAGE_SPACING,
    CARD_MARGINS, MID_SPACING, ICON_TEXT_GAP, get_responsive_margins, get_responsive_spacing
)


class AccountScreen(ResponsiveWidget, KeyboardNavigationMixin):
    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.main = main_window

        # Auto-clear any decrypted passwords after a short delay.
        self._password_autoclear_ms = 30_000
        self._password_view_token = 0
        self._password_active_token = 0
        self._password_remaining_sec = 0
        self._password_countdown_timer = QTimer(self)
        self._password_countdown_timer.setInterval(1000)
        self._password_countdown_timer.timeout.connect(self._on_password_countdown_tick)

        self._ui = {}
        self._init_ui()
        self.setup_keyboard_shortcuts(
            save_callback=self._on_save_shortcut,
            cancel_callback=self._on_escape_shortcut,
        )
        for shortcut in self.findChildren(QShortcut):
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._load_saved_values()
        self.retranslate_ui()

        # Keep styling consistent when theme changes
        connect_signal(qconfig.themeChangedFinished, self, self._apply_theme)

    def hideEvent(self, event):
        super().hideEvent(event)
        self._clear_sensitive_fields()

    def _init_ui(self):
        # Ensure this screen paints its own background (important for dark mode)
        self.setAutoFillBackground(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.scroll = ScrollArea(self)
        self.scroll.setWidgetResizable(True)
        root.addWidget(self.scroll)

        self.content = QWidget()
        self.content.setObjectName("accountContent")
        self.scroll.setWidget(self.content)

        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(*PAGE_MARGINS)
        layout.setSpacing(PAGE_SPACING)

        header = QHBoxLayout()
        title_container = QHBoxLayout()
        title_container.setSpacing(ICON_TEXT_GAP)

        title_icon = IconWidget(FluentIcon.PEOPLE)
        title_icon.setFixedSize(SIZES['icon_lg'], SIZES['icon_lg'])

        self._ui["title"] = TitleLabel("")
        title_container.addWidget(title_icon)
        title_container.addWidget(self._ui["title"])
        header.addLayout(title_container)
        header.addStretch()

        self.password_countdown_label = CaptionLabel("")
        self.password_countdown_label.setVisible(False)
        header.addWidget(self.password_countdown_label)

        layout.addLayout(header)

        self._workspace = WorkspaceColumns(sidebar_width=360)
        layout.addWidget(self._workspace)

        # Admin credentials
        self.admin_card = CardWidget()
        self.admin_card.setObjectName("accountCardAdmin")
        self.admin_card.setBorderRadius(RADII['md'])
        p_layout = QVBoxLayout(self.admin_card)
        p_layout.setContentsMargins(*CARD_MARGINS)
        p_layout.setSpacing(MID_SPACING)

        self._ui["ps_title"] = StrongBodyLabel("")
        p_layout.addWidget(self._ui["ps_title"])

        self._ui["ps_caption"] = BodyLabel("")
        self._ui["ps_caption"].setWordWrap(True)
        p_layout.addWidget(self._ui["ps_caption"])

        self._ui["ps_email_label"] = BodyLabel("")
        self.admin_email = LineEdit()
        self._ui["ps_password_label"] = BodyLabel("")
        self.admin_password = PasswordLineEdit()
        admin_fields = QGridLayout()
        admin_fields.setHorizontalSpacing(16)
        for col, (label, control) in enumerate(
            (
                (self._ui["ps_email_label"], self.admin_email),
                (self._ui["ps_password_label"], self.admin_password),
            )
        ):
            admin_fields.addWidget(label, 0, col)
            admin_fields.addWidget(control, 1, col)
            admin_fields.setColumnStretch(col, 1)
        p_layout.addLayout(admin_fields)

        btn_row = QHBoxLayout()
        self._ui["admin_save"] = PrimaryPushButton("")
        self._ui["admin_save"].clicked.connect(self._save_admin_credentials)
        btn_row.addWidget(self._ui["admin_save"])
        self._ui["admin_view"] = PushButton("")
        self._ui["admin_view"].clicked.connect(self._view_admin_credentials)
        btn_row.addWidget(self._ui["admin_view"])
        btn_row.addStretch()
        p_layout.addLayout(btn_row)

        self._workspace.main_layout.addWidget(self.admin_card)

        # External brand credentials
        self.brand_card = CardWidget()
        self.brand_card.setObjectName("accountCardExternal")
        self.brand_card.setBorderRadius(RADII['md'])
        b_layout = QVBoxLayout(self.brand_card)
        b_layout.setContentsMargins(*CARD_MARGINS)
        b_layout.setSpacing(MID_SPACING)

        self._ui["brand_title"] = StrongBodyLabel("")
        b_layout.addWidget(self._ui["brand_title"])

        self._ui["brand_caption"] = BodyLabel("")
        self._ui["brand_caption"].setWordWrap(True)
        b_layout.addWidget(self._ui["brand_caption"])

        # Basso
        self._ui["basso_section"] = StrongBodyLabel("")
        b_layout.addWidget(self._ui["basso_section"])
        self._basso_details = Disclosure(self.main, "layout.brand_edit")
        basso_details = self._basso_details
        self._ui["basso_user_label"] = BodyLabel("")
        self.basso_username = LineEdit()
        self._ui["basso_pass_label"] = BodyLabel("")
        self.basso_password = PasswordLineEdit()
        self._ui["basso_save"] = PrimaryPushButton("")
        self._ui["basso_save"].clicked.connect(lambda: self._save_external("basso"))
        self._ui["basso_view"] = PushButton("")
        self._ui["basso_view"].clicked.connect(lambda: self._view_external("basso"))
        for widget in (
            self._ui["basso_user_label"],
            self.basso_username,
            self._ui["basso_pass_label"],
            self.basso_password,
            self._ui["basso_save"],
            self._ui["basso_view"],
        ):
            basso_details.body_layout.addWidget(widget)
        b_layout.addWidget(basso_details)

        # Lee Cougan
        self._ui["lc_section"] = StrongBodyLabel("")
        b_layout.addWidget(self._ui["lc_section"])
        self._lc_details = Disclosure(self.main, "layout.brand_edit")
        lc_details = self._lc_details
        self._ui["lc_user_label"] = BodyLabel("")
        self.lc_username = LineEdit()
        self._ui["lc_pass_label"] = BodyLabel("")
        self.lc_password = PasswordLineEdit()
        self._ui["lc_save"] = PrimaryPushButton("")
        self._ui["lc_save"].clicked.connect(lambda: self._save_external("leecougan"))
        self._ui["lc_view"] = PushButton("")
        self._ui["lc_view"].clicked.connect(lambda: self._view_external("leecougan"))
        for widget in (
            self._ui["lc_user_label"],
            self.lc_username,
            self._ui["lc_pass_label"],
            self.lc_password,
            self._ui["lc_save"],
            self._ui["lc_view"],
        ):
            lc_details.body_layout.addWidget(widget)
        b_layout.addWidget(lc_details)

        self._workspace.main_layout.addWidget(self.brand_card)
        self._workspace.main_layout.addStretch()

        # Profile (display name)
        self.profile_card = CardWidget()
        self.profile_card.setObjectName("accountCardProfile")
        self.profile_card.setBorderRadius(RADII['md'])
        pr_layout = QVBoxLayout(self.profile_card)
        pr_layout.setContentsMargins(*CARD_MARGINS)
        pr_layout.setSpacing(MID_SPACING)

        self._ui["profile_title"] = StrongBodyLabel("")
        pr_layout.addWidget(self._ui["profile_title"])

        self._ui["profile_caption"] = BodyLabel("")
        self._ui["profile_caption"].setWordWrap(True)
        pr_layout.addWidget(self._ui["profile_caption"])

        self._ui["display_name_label"] = BodyLabel("")
        self.display_name = LineEdit()
        pr_layout.addWidget(self._ui["display_name_label"])
        pr_layout.addWidget(self.display_name)

        pr_btn = QHBoxLayout()
        pr_btn.addStretch(1)
        self._ui["display_name_save"] = PrimaryPushButton("")
        self._ui["display_name_save"].clicked.connect(self._save_display_name)
        pr_btn.addWidget(self._ui["display_name_save"])
        pr_layout.addLayout(pr_btn)

        self._workspace.side_layout.addWidget(self.profile_card)

        self.security_card = CardWidget()
        self.security_card.setObjectName("accountCardSecurity")
        self.security_card.setBorderRadius(RADII['md'])
        security_layout = QVBoxLayout(self.security_card)
        security_layout.setContentsMargins(*CARD_MARGINS)
        security_layout.setSpacing(MID_SPACING)
        self._ui["security_title"] = StrongBodyLabel("")
        security_layout.addWidget(self._ui["security_title"])
        self._ui["security_caption"] = BodyLabel("")
        self._ui["security_caption"].setWordWrap(True)
        security_layout.addWidget(self._ui["security_caption"])
        security_actions = QHBoxLayout()
        security_actions.addStretch()
        self._ui["change_master"] = PushButton("")
        self._ui["change_master"].clicked.connect(self._change_master_password)
        security_actions.addWidget(self._ui["change_master"])
        security_layout.addLayout(security_actions)
        self._workspace.side_layout.addWidget(self.security_card)
        self._workspace.side_layout.addStretch()

        # Apply theme after all widgets exist (important for scroll area + cards)
        self._apply_theme()

    def _on_breakpoint_changed(self, breakpoint: str):
        """Respond to breakpoint changes - adjust margins and spacing."""
        margins = get_responsive_margins(breakpoint)
        spacing = get_responsive_spacing(breakpoint)
        if hasattr(self, 'content') and self.content and self.content.layout():
            self.content.layout().setContentsMargins(*margins)
            self.content.layout().setSpacing(spacing)

    def _apply_theme(self):
        text_primary = COLORS['text_primary_dark'] if isDarkTheme() else COLORS['text_primary_light']

        apply_screen_theme(
            self,
            "AccountScreen",
            scroll=getattr(self, "scroll", None),
            content=getattr(self, "content", None),
            transparent_labels=True,
        )

        # Account should NOT show text background bars.
        enforce_transparent_labels(self)

        # Ensure the title uses the correct text color (TitleLabel sometimes inherits poorly).
        try:
            if 'title' in self._ui:
                self._ui['title'].setStyleSheet(f"color: {text_primary}; background: transparent; background-color: transparent;")
            if hasattr(self, "password_countdown_label"):
                warn_color = get_status_text_color("warning", isDarkTheme())
                self.password_countdown_label.setStyleSheet(
                    f"color: {warn_color}; font-weight: 600; background: transparent; border: none;"
                )
        except Exception:
            pass

    def _on_save_shortcut(self):
        """Save the currently focused section, defaulting to admin credentials."""
        focused = self.focusWidget()
        if focused is not None:
            if self.profile_card.isAncestorOf(focused) or focused is self.display_name:
                self._save_display_name()
                return
            if self._basso_details.isAncestorOf(focused) or focused in (
                self.basso_username,
                self.basso_password,
            ):
                self._save_external("basso")
                return
            if self._lc_details.isAncestorOf(focused) or focused in (
                self.lc_username,
                self.lc_password,
            ):
                self._save_external("leecougan")
                return
        self._save_admin_credentials()

    def _on_escape_shortcut(self):
        """Clear keyboard focus on Escape."""
        focused = self.focusWidget()
        if focused is not None:
            focused.clearFocus()

    def _hide_password_countdown(self):
        try:
            self._password_countdown_timer.stop()
        except Exception:
            pass
        self._password_remaining_sec = 0
        if hasattr(self, "password_countdown_label"):
            self.password_countdown_label.setText("")
            self.password_countdown_label.setVisible(False)

    def _clear_sensitive_fields(self):
        self._hide_password_countdown()
        try:
            self.admin_password.clear()
        except Exception:
            pass
        try:
            self.basso_password.clear()
        except Exception:
            pass
        try:
            self.lc_password.clear()
        except Exception:
            pass

    def _on_password_countdown_tick(self):
        if self._password_active_token != self._password_view_token:
            self._hide_password_countdown()
            return
        self._password_remaining_sec -= 1
        if self._password_remaining_sec <= 0:
            self._clear_sensitive_fields()
            return
        if hasattr(self, "password_countdown_label"):
            self.password_countdown_label.setText(f"Hiding in {self._password_remaining_sec}s")

    def _schedule_password_autoclear(self, token: int):
        self._password_active_token = token
        self._password_remaining_sec = max(1, int(self._password_autoclear_ms) // 1000)
        if hasattr(self, "password_countdown_label"):
            self.password_countdown_label.setText(f"Hiding in {self._password_remaining_sec}s")
            self.password_countdown_label.setVisible(True)
        try:
            self._password_countdown_timer.start(1000)
        except Exception:
            pass

    def _save_display_name(self):
        tr = self.main.i18n.tr
        name = (self.display_name.text() or "").strip()

        try:
            self.main.settings.set('display_name', name)
            try:
                self.main.refresh_topbar_user()
            except Exception:
                pass
            InfoBar.success(
                title=tr("account.saved.title"),
                content=tr("account.saved.content"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=2000,
                parent=self,
            )
        except Exception as e:
            InfoBar.error(
                title=tr("account.error.title"),
                content=str(e),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self,
            )

    def _load_saved_values(self):
        # Display name
        try:
            self.display_name.setText(self.main.settings.get('display_name', '') or '')
        except Exception:
            self.display_name.setText("")

        # Admin email can be read without decrypting password
        try:
            self.admin_email.setText(self.main.credential_manager.get_last_saved_email() or "")
        except Exception:
            self.admin_email.setText("")

        # External usernames are stored plaintext; passwords require master to decrypt, but we don't show them
        try:
            self.basso_username.setText(self.main.credential_manager.get_external_username("basso") or "")
        except Exception:
            self.basso_username.setText("")

        try:
            self.lc_username.setText(self.main.credential_manager.get_external_username("leecougan") or "")
        except Exception:
            self.lc_username.setText("")

    def retranslate_ui(self):
        tr = self.main.i18n.tr

        self._ui["title"].setText(tr("account.title"))

        self._ui["profile_title"].setText(tr("account.profile.title"))
        self._ui["profile_caption"].setText(tr("account.profile.caption"))
        self._ui["display_name_label"].setText(tr("account.display_name"))
        self.display_name.setPlaceholderText(tr("account.display_name.placeholder"))
        self._ui["display_name_save"].setText(tr("account.save"))

        self._ui["ps_title"].setText(tr("account.admin.title"))
        self._ui["ps_caption"].setText(tr("account.admin.caption"))
        self._ui["ps_email_label"].setText(tr("account.email"))
        self.admin_email.setPlaceholderText(tr("account.email.placeholder"))
        self._ui["ps_password_label"].setText(tr("account.password"))
        self.admin_password.setPlaceholderText(tr("account.password.placeholder"))
        self._ui["admin_view"].setText(tr("account.view"))
        self._ui["admin_save"].setText(tr("account.save"))

        self._ui["security_title"].setText(tr("account.security.title"))
        self._ui["security_caption"].setText(tr("account.security.caption"))
        self._ui["change_master"].setText(tr("account.security.change"))

        self._ui["brand_title"].setText(tr("account.external.title"))
        self._ui["brand_caption"].setText(tr("account.external.caption"))

        self._ui["basso_section"].setText(tr("account.basso.title"))
        self._ui["basso_user_label"].setText(tr("account.username"))
        self.basso_username.setPlaceholderText(tr("account.username.placeholder"))
        self._ui["basso_pass_label"].setText(tr("account.password"))
        self.basso_password.setPlaceholderText(tr("account.password.placeholder"))
        self._ui["basso_view"].setText(tr("account.view"))
        self._ui["basso_save"].setText(tr("account.save"))

        self._ui["lc_section"].setText(tr("account.leecougan.title"))
        self._ui["lc_user_label"].setText(tr("account.username"))
        self.lc_username.setPlaceholderText(tr("account.username.placeholder"))
        self._ui["lc_pass_label"].setText(tr("account.password"))
        self.lc_password.setPlaceholderText(tr("account.password.placeholder"))
        self._ui["lc_view"].setText(tr("account.view"))
        self._ui["lc_save"].setText(tr("account.save"))

    def _require_master(self):
        master = self.main.get_unlocked_master_password(parent=self)
        if not master:
            InfoBar.error(
                title=self.main.i18n.tr("master.invalid.title"),
                content=self.main.i18n.tr("master.invalid.content"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=3500,
                parent=self,
            )
            return None
        return master

    def _change_master_password(self):
        dialog = MessageBox(
            self.main.i18n.tr("account.security.change"),
            self.main.i18n.tr("account.security.change_desc"),
            self,
        )
        current = PasswordLineEdit(dialog)
        current.setPlaceholderText(self.main.i18n.tr("account.security.current"))
        new = PasswordLineEdit(dialog)
        new.setPlaceholderText(self.main.i18n.tr("account.security.new"))
        confirm = PasswordLineEdit(dialog)
        confirm.setPlaceholderText(self.main.i18n.tr("master.confirm.placeholder"))
        dialog.textLayout.addWidget(current)
        dialog.textLayout.addWidget(new)
        dialog.textLayout.addWidget(confirm)
        dialog.yesButton.setText(self.main.i18n.tr("account.security.change"))
        dialog.cancelButton.setText(self.main.i18n.tr("common.cancel"))
        if not dialog.exec():
            return
        if len(new.text()) < 10 or new.text() != confirm.text():
            InfoBar.error(
                title=self.main.i18n.tr("common.error"),
                content=self.main.i18n.tr("master.reset.invalid"),
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self,
            )
            return
        try:
            self.main.credential_manager.change_master_password(current.text(), new.text())
            self.main._unlocked_master_password = new.text()
        except Exception as error:
            InfoBar.error(
                title=self.main.i18n.tr("common.error"),
                content=str(error),
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self,
            )
            return
        InfoBar.success(
            title=self.main.i18n.tr("account.security.changed"),
            content=self.main.i18n.tr("account.security.changed_desc"),
            position=InfoBarPosition.TOP,
            duration=3000,
            parent=self,
        )

    def _save_admin_credentials(self):
        email = self.admin_email.text().strip()
        password = self.admin_password.text().strip()

        if not email or not password:
            InfoBar.warning(
                title=self.main.i18n.tr("common.error"),
                content=self.main.i18n.tr("account.missing_fields"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=3000,
                parent=self,
            )
            return

        master = self._require_master()
        if not master:
            return

        try:
            self.main.credential_manager.save_credentials(email, password, master)
            self.admin_password.clear()
            if not (self.basso_password.text() or self.lc_password.text()):
                self._hide_password_countdown()
            InfoBar.success(
                title=self.main.i18n.tr("common.success"),
                content=self.main.i18n.tr("account.saved"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=2500,
                parent=self,
            )
        except Exception as ex:
            InfoBar.error(
                title=self.main.i18n.tr("common.error"),
                content=str(ex),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self,
            )

    def _view_admin_credentials(self):
        master = self._require_master()
        if not master:
            return

        try:
            email, password = self.main.credential_manager.get_credentials_with_master(master)
            if not email or not password:
                InfoBar.warning(
                    title=self.main.i18n.tr("common.error"),
                    content=self.main.i18n.tr("account.not_saved"),
                    orient=Qt.Orientation.Horizontal,
                    isClosable=True,
                    position=InfoBarPosition.TOP,
                    duration=3500,
                    parent=self,
                )
                return
            self.admin_email.setText(email)
            self.admin_password.setText(password)

            # Auto-clear decrypted password after a short delay.
            self._password_view_token += 1
            self._schedule_password_autoclear(self._password_view_token)

            InfoBar.success(
                title=self.main.i18n.tr("common.success"),
                content=self.main.i18n.tr("account.loaded"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=2000,
                parent=self,
            )
        except Exception as ex:
            InfoBar.error(
                title=self.main.i18n.tr("common.error"),
                content=str(ex),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self,
            )

    def _save_external(self, service_key: str):
        if service_key == "basso":
            username = self.basso_username.text().strip()
            password = self.basso_password.text().strip()
        else:
            username = self.lc_username.text().strip()
            password = self.lc_password.text().strip()

        if not username or not password:
            InfoBar.warning(
                title=self.main.i18n.tr("common.error"),
                content=self.main.i18n.tr("account.missing_fields"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=3000,
                parent=self,
            )
            return

        master = self._require_master()
        if not master:
            return

        try:
            self.main.credential_manager.save_external_credentials(service_key, username, password, master)
            if service_key == "basso":
                self.basso_password.clear()
            else:
                self.lc_password.clear()
            if not (self.admin_password.text() or self.basso_password.text() or self.lc_password.text()):
                self._hide_password_countdown()

            InfoBar.success(
                title=self.main.i18n.tr("common.success"),
                content=self.main.i18n.tr("account.saved"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=2500,
                parent=self,
            )
        except Exception as ex:
            InfoBar.error(
                title=self.main.i18n.tr("common.error"),
                content=str(ex),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self,
            )

    def _view_external(self, service_key: str):
        master = self._require_master()
        if not master:
            return

        try:
            username, password = self.main.credential_manager.get_external_credentials_with_master(service_key, master)
            if not username or not password:
                InfoBar.warning(
                    title=self.main.i18n.tr("common.error"),
                    content=self.main.i18n.tr("account.not_saved"),
                    orient=Qt.Orientation.Horizontal,
                    isClosable=True,
                    position=InfoBarPosition.TOP,
                    duration=3500,
                    parent=self,
                )
                return

            if service_key == "basso":
                self.basso_username.setText(username)
                self.basso_password.setText(password)
            else:
                self.lc_username.setText(username)
                self.lc_password.setText(password)

            # Auto-clear decrypted password after a short delay.
            self._password_view_token += 1
            self._schedule_password_autoclear(self._password_view_token)

            InfoBar.success(
                title=self.main.i18n.tr("common.success"),
                content=self.main.i18n.tr("account.loaded"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=2000,
                parent=self,
            )
        except Exception as ex:
            InfoBar.error(
                title=self.main.i18n.tr("common.error"),
                content=str(ex),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self,
            )
