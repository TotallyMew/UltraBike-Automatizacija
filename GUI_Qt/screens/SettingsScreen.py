"""
Settings Screen
Application settings with Fluent Design System
"""

from datetime import datetime
import sys
from pathlib import Path

from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QFileDialog, QSizePolicy, QLineEdit, QInputDialog, QApplication
from PySide6.QtCore import Qt, QPoint, QThread, Signal, QTimer, QProcess
from PySide6.QtGui import QShortcut
from qfluentwidgets import (
    CardWidget, TitleLabel, StrongBodyLabel, BodyLabel, CaptionLabel,
    ComboBox, SwitchButton, FluentIcon, InfoBar, InfoBarPosition,
    isDarkTheme, PushButton, LineEdit, ScrollArea, MessageBox,
    PrimaryPushButton, TransparentToolButton, qconfig, IconWidget
)
from GUI_Qt.widgets.ResponsiveWidget import ResponsiveWidget
from GUI_Qt.widgets.workspace import WorkspaceColumns, bind_text, connect_signal
from GUI_Qt.styles.theme_config import (
    COLORS, FONTS, RADII, SIZES, get_surface_color, get_text_color, rgba_from_hex,
    set_mode_aware_theme,
)
from GUI_Qt.styles.screen_theme import (
    PAGE_MARGINS, PAGE_SPACING, CARD_MARGINS, CARD_SPACING, ICON_TEXT_GAP, FOOTER_MARGINS,
    enforce_transparent_labels, apply_screen_theme, get_responsive_margins, get_responsive_spacing
)
from GUI_Qt.i18n import Language, normalize_language, translate
from GUI_Qt.components.accessibility import KeyboardNavigationMixin
from GUI_Qt.components.dialogs import UnsavedChangesDialog
from GUI_Qt.settings.sections import (
    build_appearance_card,
    build_browser_card,
    build_data_card,
    build_features_card,
    build_footer_bar,
    build_info_card,
    build_paths_card,
    build_updates_card,
)
from Utilities.Version import get_app_version
from Utilities.AppPaths import get_default_backups_dir
from Utilities.BackupManager import BackupManager


class SettingsScreen(ResponsiveWidget, KeyboardNavigationMixin):
    """Settings screen with language and theme options"""

    THEME_PREVIEW_DEBOUNCE_MS = 180

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.main = main_window
        self._loading = True  # Flag to prevent notifications during initial load
        self._is_dirty = False  # Track unsaved changes

        # UI elements that need retranslation
        self._ui = {}

        # Preview-only state (applies only inside this screen until Save)
        self._preview_lang_code = (
            self.main.i18n.language.code if hasattr(self.main, "i18n") else "en"
        )

        # Store references for responsive UI
        self.scroll = None
        self.content_widget = None
        self._preview_theme_is_dark = isDarkTheme()
        self._pending_theme_is_dark: bool | None = None
        self._theme_preview_timer = QTimer(self)
        self._theme_preview_timer.setSingleShot(True)
        self._theme_preview_timer.setInterval(self.THEME_PREVIEW_DEBOUNCE_MS)
        self._theme_preview_timer.timeout.connect(self._commit_queued_theme_preview)

        self._init_ui()
        self._load_settings()
        self._loading = False  # Re-enable notifications after load

        # Setup keyboard shortcuts for accessibility
        self.setup_keyboard_shortcuts(
            save_callback=self._save_all_settings,
            cancel_callback=self._cancel_changes
        )
        for shortcut in self.findChildren(QShortcut):
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

        # Connect to theme change signal
        connect_signal(qconfig.themeChangedFinished, self, self._on_theme_changed)

        # Connect to language change signal
        if hasattr(self.main, "i18n") and hasattr(self.main.i18n, "languageChanged"):
            connect_signal(
                self.main.i18n.languageChanged,
                self,
                lambda *_args: (
                    self._sync_preview_from_saved_and_retranslate(),
                    self._update_save_status(),
                ),
            )

    def showEvent(self, event):
        super().showEvent(event)
        # Theme/style refreshes can produce an additional show event after the
        # user has already changed a preview control. Preserve that pending
        # state; genuine navigation away resolves dirty settings first.
        if self._loading or self._is_dirty:
            return
        # If user navigated away without saving, reset preview state.
        self._sync_preview_from_saved_and_retranslate()

    def hideEvent(self, event):
        super().hideEvent(event)
        if self._loading:
            return
        # Leaving Settings without saving should not leak preview state.
        self._revert_preview_to_saved()

    def _get_saved_language_display(self) -> str:
        language = self.main.settings.get('language', 'English')
        if language in ("en", "lt"):
            return "English" if language == "en" else "Lithuanian"
        if language not in ("English", "Lithuanian"):
            return "English"
        return language

    def _get_saved_language_code(self) -> str:
        return normalize_language(self._get_saved_language_display(), "en")

    def _select_language_code(self, language_code: str) -> None:
        index = self.language_combo.findData(normalize_language(language_code, "en"))
        if index >= 0:
            self.language_combo.setCurrentIndex(index)

    def _get_saved_theme_is_dark(self) -> bool:
        return self.main.settings.get('theme', 'light') == 'dark'

    def _sync_preview_from_saved_and_retranslate(self) -> None:
        """Sync preview state + controls from saved settings.

        This is used when entering Settings, or after global language/theme changes.
        """
        try:
            saved_language = self._get_saved_language_code()
            self._preview_lang_code = normalize_language(saved_language, self._preview_lang_code)

            self._loading = True
            try:
                self._select_language_code(saved_language)

                saved_is_dark = self._get_saved_theme_is_dark()
                self.theme_switch.setChecked(saved_is_dark)
                self._preview_theme_is_dark = saved_is_dark
            finally:
                self._loading = False

            # Ensure the Settings screen itself is in the saved language.
            self.retranslate_ui(preview=True)

            # Ensure app chrome matches preview language when Settings is open.
            if hasattr(self.main, "apply_language_preview"):
                try:
                    self.main.apply_language_preview(self._preview_lang_code)
                except Exception:
                    pass

            # Ensure the Settings screen styling matches the currently-applied global theme.
            self._on_theme_changed()
        except Exception:
            pass

    def _apply_global_theme(self, is_dark: bool) -> bool:
        """Apply qfluentwidgets theme globally (used for preview + saved apply)."""
        try:
            self._cancel_queued_theme_preview()
            # Only flip if needed to avoid extra signals.
            if is_dark == isDarkTheme():
                return False

            # Prime the mode-aware accent and flip the theme in one QFluent
            # stylesheet pass. Lazy updates skip hidden widgets until paint.
            set_mode_aware_theme(is_dark, lazy=True)

            # Keep the main window's custom controls consistent with the preview.
            # qconfig.themeChangedFinished already refreshes container backgrounds
            # and every connected screen, including the batch table.
            try:
                from GUI_Qt.styles.global_styles import get_global_stylesheet
                stylesheet = get_global_stylesheet()
                if self.main.styleSheet() != stylesheet:
                    self.main.setStyleSheet(stylesheet)
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _cancel_queued_theme_preview(self) -> None:
        timer = getattr(self, "_theme_preview_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        self._pending_theme_is_dark = None

    def _commit_queued_theme_preview(self) -> None:
        target = self._pending_theme_is_dark
        self._pending_theme_is_dark = None
        if target is None:
            return
        self._preview_theme_is_dark = bool(target)
        # A rapid double click that returns to the active mode needs no restyle.
        if bool(target) == isDarkTheme():
            return
        self._apply_theme_preview(bool(target))

    def _revert_preview_to_saved(self) -> None:
        """Revert any preview-only state back to saved global settings."""
        try:
            saved_is_dark = self._get_saved_theme_is_dark()
            theme_changed = self._apply_global_theme(saved_is_dark)
            self._preview_theme_is_dark = saved_is_dark

            saved_language = self._get_saved_language_code()
            self._preview_lang_code = normalize_language(saved_language, self._preview_lang_code)

            self._loading = True
            try:
                self._select_language_code(saved_language)
                self.theme_switch.setChecked(saved_is_dark)
            finally:
                self._loading = False

            self.retranslate_ui(preview=True)
            if not theme_changed:
                self._on_theme_changed()

            # Restore chrome language (undo preview) when leaving Settings.
            if hasattr(self.main, "clear_language_preview"):
                try:
                    self.main.clear_language_preview()
                except Exception:
                    pass
        except Exception:
            pass

    def _init_ui(self):
        """Initialize UI"""
        # Main layout
        self.setAutoFillBackground(True)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Apply background color based on theme - using our color scheme
        is_dark = self._preview_theme_is_dark
        bg_color = get_surface_color(is_dark, 'canvas')
        text_primary = COLORS['text_primary_dark'] if is_dark else COLORS['text_primary_light']
        text_caption = get_text_color(is_dark, 'secondary')
        self.setStyleSheet(
            f"""
            SettingsScreen {{
                background-color: {bg_color};
            }}
            SettingsScreen TitleLabel,
            SettingsScreen StrongBodyLabel,
            SettingsScreen BodyLabel {{
                color: {text_primary};
            }}
            SettingsScreen CaptionLabel {{
                color: {text_caption};
            }}
            """
        )

        # Scroll area for all settings
        self.scroll = ScrollArea()

        # Apply theme before building content
        apply_screen_theme(
            self,
            "SettingsScreen",
            scroll=self.scroll
        )
        self.scroll.setWidgetResizable(True)
        self._update_scroll_style()

        # Content widget inside scroll
        self.content_widget = QWidget()
        self.content_widget.setObjectName("contentWidget")
        self.content_widget.setStyleSheet(f"#contentWidget {{ background-color: {bg_color}; }}")
        layout = QVBoxLayout(self.content_widget)
        layout.setContentsMargins(*PAGE_MARGINS)
        layout.setSpacing(PAGE_SPACING)

        # Header
        header = QHBoxLayout()

        title_container = QHBoxLayout()
        title_container.setSpacing(ICON_TEXT_GAP)

        title_icon = IconWidget(FluentIcon.SETTING)
        title_icon.setFixedSize(SIZES['icon_lg'], SIZES['icon_lg'])

        title_label = TitleLabel(translate(self._preview_lang_code, "settings.title"))
        self._ui["title_label"] = title_label

        title_container.addWidget(title_icon)
        title_container.addWidget(title_label)

        header.addLayout(title_container)
        header.addStretch()
        layout.addLayout(header)

        appearance_card = build_appearance_card(self)
        browser_card = build_browser_card(self)
        paths_card = build_paths_card(self)
        features_card = build_features_card(self)
        updates_card = build_updates_card(self)
        data_card = build_data_card(self)
        info_card = build_info_card(self)

        for card in (
            appearance_card,
            browser_card,
            paths_card,
            features_card,
            updates_card,
            data_card,
            info_card,
        ):
            layout.addWidget(card)

        # Push everything to top
        layout.addStretch()

        # Set scroll widget inside the section-navigated workspace
        self.scroll.setWidget(self.content_widget)
        body = WorkspaceColumns(sidebar_width=256, threshold=900)
        # Here the small section list sits on the left; scroll remains the wide region.
        body.columns.removeWidget(body.main)
        body.columns.addWidget(body.main, 1)
        body.side_layout.setContentsMargins(24, 24, 0, 24)
        body.main_layout.addWidget(self.scroll)
        main_layout.addWidget(body, 1)
        self._settings_workspace = body

        self._section_buttons = []
        self._section_targets = []
        self._suppress_scroll_spy = False
        section_targets = (
            ("layout.appearance", appearance_card),
            ("settings.browser.title", browser_card),
            ("settings.paths.title", paths_card),
            ("settings.features.title", features_card),
            ("settings.updates.title", updates_card),
            ("settings.data.title", data_card),
            ("settings.about.title", info_card),
        )
        for key, target in section_targets:
            button = bind_text(PushButton(), self.main, key)
            button.setCheckable(True)

            def select(_checked=False, target=target, button=button):
                self._suppress_scroll_spy = True
                try:
                    for item in self._section_buttons:
                        item.setChecked(item is button)
                    target_y = target.mapTo(self.content_widget, QPoint(0, 0)).y()
                    self.scroll.verticalScrollBar().setValue(max(0, target_y - 16))
                finally:
                    self._suppress_scroll_spy = False

            button.clicked.connect(select)
            self._section_buttons.append(button)
            self._section_targets.append((button, target))
            body.side_layout.addWidget(button)
        body.side_layout.addStretch()
        self._section_buttons[0].setChecked(True)
        self.scroll.verticalScrollBar().valueChanged.connect(
            self._update_active_section_from_scroll
        )

        # === SAVE/CANCEL BUTTONS (Fixed at bottom) ===
        main_layout.addWidget(build_footer_bar(self))

        self._update_save_status()

        # Settings should NOT show text background bars.
        enforce_transparent_labels(self)

        # Connect all controls to mark dirty when changed
        self._connect_dirty_tracking()

    def _update_active_section_from_scroll(self, _value: int | None = None) -> None:
        """Highlight whichever section card is currently nearest the top of the viewport."""
        if getattr(self, "_suppress_scroll_spy", False):
            return
        targets = getattr(self, "_section_targets", None)
        if not targets or self.scroll is None or self.content_widget is None:
            return
        bar = self.scroll.verticalScrollBar()
        scroll_y = bar.value()
        max_scroll = bar.maximum()
        if max_scroll > 0 and scroll_y >= max_scroll - 8:
            best_button = targets[-1][0]
        else:
            best_button = min(
                targets,
                key=lambda pair: abs(
                    pair[1].mapTo(self.content_widget, QPoint(0, 0)).y() - scroll_y
                ),
            )[0]
        for button in self._section_buttons:
            button.setChecked(button is best_button)

    def _update_save_status(self) -> None:
        if hasattr(self, "_save_status"):
            self._save_status.setText(
                self.main.i18n.tr("layout.unsaved" if self._is_dirty else "layout.saved")
            )

    def _connect_dirty_tracking(self):
        """Connect all form controls to mark dirty state when changed"""
        # Note: language_combo and theme_switch already mark dirty in their handlers

        # ComboBoxes
        self.browser_combo.currentTextChanged.connect(lambda: self._mark_dirty())

        # Switches
        self.update_check_switch.checkedChanged.connect(lambda: self._mark_dirty())
        # Text fields
        self.kross_path_field.textChanged.connect(lambda: self._mark_dirty())
        self.repo_path_field.textChanged.connect(lambda: self._mark_dirty())
        self.magic_title_template_field.textChanged.connect(lambda: self._mark_dirty())
        self.magic_description_template_field.textChanged.connect(lambda: self._mark_dirty())

    def _load_settings(self):
        """Load current settings from database"""
        # Load language
        language_code = self._get_saved_language_code()
        self._preview_lang_code = normalize_language(language_code, self._preview_lang_code)
        self._select_language_code(language_code)

        # Safety: ComboBox should never show placeholder when we have a saved value
        if not self.language_combo.currentText():
            self._select_language_code(language_code)

        # Load browser
        browser = self.main.settings.get('browser_choice', 'Chrome')
        index = self.browser_combo.findText(browser)
        if index >= 0:
            self.browser_combo.setCurrentIndex(index)

        # Load feature toggles
        self.magic_title_template_field.setText(
            self.main.settings.get('magicai_title_template', 'Prekės pavadinimas')
        )
        self.magic_description_template_field.setText(
            self.main.settings.get('magicai_description_template', 'Aprašymas LT')
        )

        # Load theme
        theme = self.main.settings.get('theme', 'light')
        self.theme_switch.setChecked(theme == 'dark')
        self._preview_theme_is_dark = (theme == 'dark')
        self._apply_theme_preview(self._preview_theme_is_dark)

        # Load paths
        self.kross_path_field.setText(self.main.settings.get('kross_download_path', ''))
        self.repo_path_field.setText(self.main.settings.get('repository_path', ''))
        self.update_check_switch.setChecked(self.main.settings.get('update_check_enabled', True))

    def _on_language_change(self, _language_text):
        """Handle language change (no longer auto-saves)"""
        if self._loading:
            return

        # Ignore dummy placeholder item.
        if self.language_combo.currentIndex() == 0:
            return

        # Live preview ONLY within Settings screen.
        # Live preview within Settings + app chrome (navigation) only.
        language_code = self.language_combo.currentData()
        self._preview_lang_code = normalize_language(language_code, self._preview_lang_code)

        self.retranslate_ui(preview=True)

        if hasattr(self.main, "apply_language_preview"):
            try:
                self.main.apply_language_preview(self._preview_lang_code)
            except Exception:
                pass

        # Mark as dirty
        self._mark_dirty()

    def _apply_theme_preview(self, is_dark: bool) -> None:
        """Live preview while Settings screen is visible.

        Applies the qfluentwidgets theme globally so cards/navigation look correct,
        but is reverted when leaving Settings unless Save is clicked.
        """
        self._preview_theme_is_dark = bool(is_dark)
        theme_changed = self._apply_global_theme(self._preview_theme_is_dark)
        # A real theme change synchronously emits themeChangedFinished, to which
        # this screen is already connected. Refresh manually only for same-theme
        # preview synchronization.
        if not theme_changed:
            self._on_theme_changed()

    def retranslate_ui(self, preview: bool = False):
        """Update visible strings.

        If preview=True, uses the Settings screen preview language.
        Otherwise uses the globally-applied app language.
        """
        if hasattr(self.main, "i18n"):
            lang_code = self._preview_lang_code if preview else self.main.i18n.language.code
        else:
            lang_code = self._preview_lang_code

        tr = lambda k, **kw: translate(lang_code, k, **kw)
        if "title_label" in self._ui:
            self._ui["title_label"].setText(tr("settings.title"))
        if "lang_title" in self._ui:
            self._ui["lang_title"].setText(tr("settings.language.title"))
        if "lang_desc" in self._ui:
            self._ui["lang_desc"].setText(tr("settings.language.desc"))
        if "lang_label" in self._ui:
            self._ui["lang_label"].setText(tr("settings.language.label"))

        # Placeholders
        # Update the placeholder and language names without changing their codes.
        if hasattr(self, "language_combo") and self.language_combo.count() >= 3:
            previous = self.language_combo.blockSignals(True)
            try:
                self.language_combo.setItemText(0, tr("settings.language.placeholder"))
                self.language_combo.setItemText(1, tr("settings.language.english"))
                self.language_combo.setItemText(2, tr("settings.language.lithuanian"))
            finally:
                self.language_combo.blockSignals(previous)
        if hasattr(self, "kross_path_field"):
            self.kross_path_field.setPlaceholderText(tr("settings.paths.placeholder"))
        if hasattr(self, "repo_path_field"):
            self.repo_path_field.setPlaceholderText(tr("settings.paths.placeholder"))

        if "browser_title" in self._ui:
            self._ui["browser_title"].setText(tr("settings.browser.title"))
        if "browser_desc" in self._ui:
            self._ui["browser_desc"].setText(tr("settings.browser.desc"))
        if "browser_label" in self._ui:
            self._ui["browser_label"].setText(tr("settings.browser.label"))

        if "features_title" in self._ui:
            self._ui["features_title"].setText(tr("settings.features.title"))
        if "magic_title_label" in self._ui:
            self._ui["magic_title_label"].setText(tr("settings.features.magic_title.title"))
        if "magic_title_caption" in self._ui:
            self._ui["magic_title_caption"].setText(tr("settings.features.magic_title.desc"))
        if "magic_description_label" in self._ui:
            self._ui["magic_description_label"].setText(tr("settings.features.magic_description.title"))
        if "magic_description_caption" in self._ui:
            self._ui["magic_description_caption"].setText(tr("settings.features.magic_description.desc"))


        if "theme_title" in self._ui:
            self._ui["theme_title"].setText(tr("settings.appearance.title"))
        if "theme_desc" in self._ui:
            self._ui["theme_desc"].setText(tr("settings.appearance.desc"))
        if "theme_label" in self._ui:
            self._ui["theme_label"].setText(tr("settings.appearance.dark.title"))
        if "theme_sublabel" in self._ui:
            self._ui["theme_sublabel"].setText(tr("settings.appearance.dark.desc"))

        if "paths_title" in self._ui:
            self._ui["paths_title"].setText(tr("settings.paths.title"))
        if "paths_desc" in self._ui:
            self._ui["paths_desc"].setText(tr("settings.paths.desc"))
        if "kross_label" in self._ui:
            self._ui["kross_label"].setText(tr("settings.paths.kross.title"))
        if "repo_label" in self._ui:
            self._ui["repo_label"].setText(tr("settings.paths.repo.title"))
        if "kross_browse_btn" in self._ui:
            self._ui["kross_browse_btn"].setText(tr("settings.paths.browse"))
        if "repo_browse_btn" in self._ui:
            self._ui["repo_browse_btn"].setText(tr("settings.paths.browse"))

        if "updates_title" in self._ui:
            self._ui["updates_title"].setText(tr("settings.updates.title"))
        if "updates_desc" in self._ui:
            self._ui["updates_desc"].setText(tr("settings.updates.desc"))
        if "update_auto_label" in self._ui:
            self._ui["update_auto_label"].setText(tr("settings.updates.auto"))
        if "update_version_label" in self._ui:
            self._ui["update_version_label"].setText(
                tr("settings.updates.version", version=get_app_version("0.0.0"))
            )
        if "check_updates_btn" in self._ui:
            self._ui["check_updates_btn"].setText(tr("settings.updates.check"))
        if "data_title" in self._ui:
            self._ui["data_title"].setText(tr("settings.data.title"))
        if "data_desc" in self._ui:
            self._ui["data_desc"].setText(tr("settings.data.desc"))
        if "create_backup_btn" in self._ui:
            self._ui["create_backup_btn"].setText(tr("settings.data.backup"))
        if "restore_backup_btn" in self._ui:
            self._ui["restore_backup_btn"].setText(tr("settings.data.restore"))

        if "info_title" in self._ui:
            self._ui["info_title"].setText(tr("settings.about.title"))
        if "app_name" in self._ui:
            self._ui["app_name"].setText(tr("settings.about.app"))
        if "save_btn" in self._ui:
            self._ui["save_btn"].setText(tr("settings.save"))
        if "cancel_btn" in self._ui:
            self._ui["cancel_btn"].setText(tr("settings.cancel"))

    def _update_scroll_style(self):
        """Update scroll area styling based on current theme"""
        is_dark = getattr(self, "_preview_theme_is_dark", isDarkTheme())
        bg_color = get_surface_color(is_dark, 'canvas')

        self.scroll.setStyleSheet(f"""
            QScrollArea {{
                border: none;
                background-color: {bg_color};
            }}
            QScrollArea QWidget#qt_scrollarea_viewport {{
                background-color: {bg_color};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: {SIZES['scrollbar_thickness']}px;
                margin: 0px;
            }}
            QScrollBar::handle:vertical {{
                background: {rgba_from_hex(COLORS['lavender_grey'], 0.3) if is_dark else rgba_from_hex(COLORS['space_indigo'], 0.2)};
                border-radius: {RADII['sm']}px;
                min-height: {SIZES['scrollbar_handle_min']}px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {rgba_from_hex(COLORS['lavender_grey'], 0.5) if is_dark else rgba_from_hex(COLORS['space_indigo'], 0.3)};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: none;
            }}
        """)

    def _on_theme_change(self, checked):
        """Handle theme toggle.

        The global preview is applied after a short debounce and remains
        provisional until the user saves Settings.
        """
        if self._loading:
            return

        # Coalesce rapid clicks before starting QFluent's expensive global
        # stylesheet refresh. The switch itself responds immediately.
        self._pending_theme_is_dark = bool(checked)
        self._preview_theme_is_dark = bool(checked)
        self._theme_preview_timer.start()

        # Mark as dirty
        self._mark_dirty()

    def _browse_folder(self, setting_key, text_field):
        """Browse for folder (no longer auto-saves)"""
        folder = QFileDialog.getExistingDirectory(
            self,
            translate(self._preview_lang_code, "settings.paths.select_folder.title"),
            text_field.text() or ""
        )

        if folder:
            text_field.setText(folder)
            # Path will be saved when user clicks Save button

    def _create_backup(self) -> None:
        master_password = self.main.get_unlocked_master_password(parent=self)
        if not master_password:
            return
        default = get_default_backups_dir() / f"ultrabike_{datetime.now():%Y%m%d_%H%M%S}.ubbackup"
        path, _selected = QFileDialog.getSaveFileName(
            self,
            self.main.i18n.tr("settings.data.backup"),
            str(default),
            "UltraBike backup (*.ubbackup)",
        )
        if not path:
            return
        try:
            BackupManager(self.main.db).create(path, master_password)
            InfoBar.success(
                title=self.main.i18n.tr("settings.data.backup_done"),
                content=str(path),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=5000,
            )
        except Exception as error:
            InfoBar.error(
                title=self.main.i18n.tr("common.error"),
                content=str(error),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=5000,
            )

    def _restore_backup(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            self.main.i18n.tr("settings.data.restore"),
            str(get_default_backups_dir()),
            "UltraBike backup (*.ubbackup)",
        )
        if not path:
            return
        from GUI_Qt.styles.fluent_compat import prompt_fluent_password
        password, accepted = prompt_fluent_password(
            self,
            self.main.i18n.tr("settings.data.restore"),
            self.main.i18n.tr("settings.data.password"),
            ok_text=self.main.i18n.tr("settings.data.restore"),
            cancel_text=self.main.i18n.tr("common.cancel"),
        )
        if not accepted:
            return
        manager = BackupManager(self.main.db)
        try:
            info = manager.inspect(path, password)
            dialog = MessageBox(
                self.main.i18n.tr("settings.data.restore_confirm"),
                self.main.i18n.tr(
                    "settings.data.restore_confirm_body",
                    version=info.app_version,
                    date=info.created_at,
                ),
                self,
            )
            dialog.yesButton.setText(self.main.i18n.tr("settings.data.restore"))
            dialog.cancelButton.setText(self.main.i18n.tr("common.cancel"))
            if not dialog.exec():
                return
            manager.restore(path, password)
            self.main.credential_manager.session_manager.clear_session()
            InfoBar.success(
                title=self.main.i18n.tr("settings.data.restore_done"),
                content=self.main.i18n.tr("settings.data.restart"),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=3000,
            )
            def restart_application():
                if getattr(sys, "frozen", False):
                    program = sys.executable
                    arguments = [arg for arg in sys.argv[1:] if arg != "--smoke-test"]
                else:
                    program = sys.executable
                    arguments = [str(Path(__file__).resolve().parents[2] / "main.py")]
                QProcess.startDetached(program, arguments)
                QApplication.instance().quit()

            QTimer.singleShot(750, restart_application)
        except Exception as error:
            InfoBar.error(
                title=self.main.i18n.tr("common.error"),
                content=str(error),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=5000,
            )

    def _save_all_settings(self):
        """Save all settings to database"""
        try:
            # Get current values
            language = self.language_combo.currentData() or self._get_saved_language_code()
            current_language = (
                self.main.i18n.language.code if hasattr(self.main, "i18n") else "en"
            )
            language_code = normalize_language(language, current_language)
            browser = self.browser_combo.currentText()
            magic_title_template = self.magic_title_template_field.text().strip()
            magic_description_template = self.magic_description_template_field.text().strip()
            if not magic_title_template or not magic_description_template:
                raise ValueError("MagicAI template names cannot be empty")
            theme_is_dark = self.theme_switch.isChecked()
            theme_name = 'dark' if theme_is_dark else 'light'
            kross_path = self.kross_path_field.text()
            repo_path = self.repo_path_field.text()
            update_check_enabled = self.update_check_switch.isChecked()

            # Commit the settings as one unit so a write failure cannot leave a
            # half-applied configuration behind.
            new_settings = {
                'language': Language(language_code).display,
                'browser_choice': browser,
                'magicai_title_template': magic_title_template,
                'magicai_description_template': magic_description_template,
                'theme': theme_name,
                'update_check_enabled': bool(update_check_enabled),
            }
            if kross_path:
                new_settings['kross_download_path'] = kross_path
            if repo_path:
                new_settings['repository_path'] = repo_path
            self.main.settings.set_many(new_settings)

            # Theme toggles are already applied by the live preview. Only handle
            # a programmatic mismatch here; do not reload the entire widget tree
            # merely because the user clicked Save.
            if theme_is_dark != isDarkTheme():
                self._apply_global_theme(theme_is_dark)
            self._preview_theme_is_dark = theme_is_dark

            # The language value was persisted in the transaction above. Emit a
            # global retranslation only when it actually changed, without a
            # second database write or duplicate manual screen refresh.
            if hasattr(self.main, "i18n"):
                if language_code != self.main.i18n.language.code:
                    self.main.i18n.set_language(language_code, persist=False)
                self._preview_lang_code = self.main.i18n.language.code

            # Show success message
            InfoBar.success(
                title=self.main.i18n.tr("settings.saved.title"),
                content=self.main.i18n.tr("settings.saved.content"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=3000,
                parent=self
            )

            # Clear dirty flag after successful save
            self._mark_clean()

        except Exception as e:
            InfoBar.error(
                title=translate(self._preview_lang_code, "settings.save_failed.title"),
                content=translate(self._preview_lang_code, "settings.save_failed.content", error=str(e)),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self
            )

    def _cancel_changes(self):
        """Discard changes and revert to saved settings"""
        self._discard_changes(notify=True)

    def _discard_changes(self, notify: bool = False) -> None:
        """Restore saved values, optionally confirming the action to the user."""
        # Reload settings from database
        self._loading = True
        self._load_settings()
        self._loading = False

        # Reset preview states to saved values
        self._sync_preview_from_saved_and_retranslate()

        # Clear dirty flag
        self._mark_clean()

        if notify:
            InfoBar.info(
                title=self.main.i18n.tr("settings.cancelled.title"),
                content=self.main.i18n.tr("settings.cancelled.content"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=2000,
                parent=self
            )

    def request_navigation_away(self) -> bool:
        """Protect previewed settings from being silently lost."""
        if not self._is_dirty:
            return True
        choice = UnsavedChangesDialog.ask(parent=self, tr_func=self.main.i18n.tr)
        if choice == UnsavedChangesDialog.SAVE:
            self._save_all_settings()
            return not self._is_dirty
        if choice == UnsavedChangesDialog.DISCARD:
            self._discard_changes(notify=False)
            return True
        return False

    def _mark_dirty(self):
        """Mark settings as having unsaved changes"""
        if self._loading:
            return

        self._is_dirty = True
        if hasattr(self, "_update_save_status"):
            self._update_save_status()

        # Enable Save/Cancel buttons
        if "save_btn" in self._ui:
            self._ui["save_btn"].setEnabled(True)
        if "cancel_btn" in self._ui:
            self._ui["cancel_btn"].setEnabled(True)

    def _mark_clean(self):
        """Mark settings as saved (no unsaved changes)"""
        self._is_dirty = False
        if hasattr(self, "_update_save_status"):
            self._update_save_status()

        # Disable Save/Cancel buttons
        if "save_btn" in self._ui:
            self._ui["save_btn"].setEnabled(False)
        if "cancel_btn" in self._ui:
            self._ui["cancel_btn"].setEnabled(False)

    def _on_breakpoint_changed(self, breakpoint: str):
        """Respond to breakpoint changes - adjust margins and spacing."""
        margins = get_responsive_margins(breakpoint)
        spacing = get_responsive_spacing(breakpoint)
        if hasattr(self, 'content_widget') and self.content_widget and self.content_widget.layout():
            self.content_widget.layout().setContentsMargins(*margins)
            self.content_widget.layout().setSpacing(spacing)

        compact = breakpoint in ("xs", "sm")
        field_minimum = 0 if compact else SIZES['field_min_width_md']
        for name in (
            "language_combo",
            "browser_combo",
            "magic_title_template_field",
            "magic_description_template_field",
        ):
            field = getattr(self, name, None)
            if field is not None:
                field.setMinimumWidth(field_minimum)

    def _apply_theme(self):
        """Alias for _on_theme_changed for uniform screen theming."""
        self._on_theme_changed()

    def _on_theme_changed(self):
        """Handle theme change event from other screens"""
        apply_screen_theme(
            self,
            "SettingsScreen",
            scroll=self.scroll,
            content=self.content_widget
        )

        is_dark = isDarkTheme()
        bg_color = get_surface_color(is_dark, 'canvas')

        text_primary = COLORS['text_primary_dark'] if is_dark else COLORS['text_primary_light']
        text_caption = get_text_color(is_dark, 'secondary')

        # Update main background
        self.setStyleSheet(
            f"""
            SettingsScreen {{
                background-color: {bg_color};
            }}
            SettingsScreen TitleLabel,
            SettingsScreen StrongBodyLabel,
            SettingsScreen BodyLabel {{
                color: {text_primary};
            }}
            SettingsScreen CaptionLabel {{
                color: {text_caption};
            }}
            """
        )

        # Update content widget background
        if self.content_widget:
            self.content_widget.setStyleSheet(f"#contentWidget {{ background-color: {bg_color}; }}")

        # Update scroll area styling
        if self.scroll:
            self._update_scroll_style()

        # Settings should NOT show text background bars.
        enforce_transparent_labels(self)
