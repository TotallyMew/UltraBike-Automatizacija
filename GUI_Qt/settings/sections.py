"""Card and section builders for SettingsScreen."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    FluentIcon,
    IconWidget,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
    SwitchButton,
    isDarkTheme,
)

from GUI_Qt.i18n import translate
from GUI_Qt.styles.screen_theme import (
    CARD_MARGINS,
    CARD_SPACING,
    FOOTER_MARGINS,
    ICON_TEXT_GAP,
)
from GUI_Qt.styles.theme_config import FONTS, RADII, SIZES, get_text_color
from Utilities.Version import get_app_version


def _make_card() -> tuple[CardWidget, QVBoxLayout]:
    card = CardWidget()
    card.setBorderRadius(RADII["md"])
    layout = QVBoxLayout(card)
    layout.setContentsMargins(*CARD_MARGINS)
    layout.setSpacing(CARD_SPACING)
    return card, layout


def _add_card_header(
    screen,
    layout: QVBoxLayout,
    icon: FluentIcon,
    title_key: str,
    ui_key: str,
    *,
    use_subtitle_font: bool = True,
) -> StrongBodyLabel:
    header = QHBoxLayout()
    icon_widget = IconWidget(icon)
    icon_widget.setFixedSize(SIZES["icon_md"], SIZES["icon_md"])
    title = StrongBodyLabel(translate(screen._preview_lang_code, title_key))
    screen._ui[ui_key] = title
    if use_subtitle_font:
        title.setStyleSheet(f"font-size: {FONTS['size_subtitle_2']};")
    header.addWidget(icon_widget)
    header.addSpacing(ICON_TEXT_GAP)
    header.addWidget(title)
    header.addStretch()
    layout.addLayout(header)
    return title


def build_appearance_card(screen) -> CardWidget:
    """Build the Appearance & Language card."""
    card, layout = _make_card()
    lang = screen._preview_lang_code

    _add_card_header(screen, layout, FluentIcon.GLOBE, "settings.language.title", "lang_title")

    lang_desc = CaptionLabel(translate(lang, "settings.language.desc"))
    screen._ui["lang_desc"] = lang_desc
    layout.addWidget(lang_desc)

    lang_selector_layout = QHBoxLayout()
    lang_label = BodyLabel(translate(lang, "settings.language.label"))
    screen._ui["lang_label"] = lang_label
    lang_label.setMinimumWidth(SIZES["label_min_width"])

    screen.language_combo = ComboBox()
    # NOTE: QFluentWidgets ComboBox placeholder behavior can mask index 0.
    # Insert a dummy first item so real languages are not at index 0.
    # We keep it as a visible (localized) placeholder option.
    screen.language_combo.addItem(
        translate(lang, "settings.language.placeholder"),
        userData=None,
    )
    screen.language_combo.addItem(
        translate(lang, "settings.language.english"),
        userData="en",
    )
    screen.language_combo.addItem(
        translate(lang, "settings.language.lithuanian"),
        userData="lt",
    )
    screen.language_combo.setPlaceholderText("")
    screen.language_combo.setMinimumWidth(SIZES["field_min_width_md"])
    screen.language_combo.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
    )
    screen.language_combo.currentTextChanged.connect(screen._on_language_change)
    screen.language_combo.setAccessibleName(translate(lang, "settings.language.label"))
    screen.language_combo.setAccessibleDescription(
        translate(lang, "settings.language.desc")
    )

    lang_selector_layout.addWidget(lang_label)
    lang_selector_layout.addWidget(screen.language_combo)
    lang_selector_layout.addStretch()
    layout.addLayout(lang_selector_layout)

    _add_card_header(screen, layout, FluentIcon.BRUSH, "settings.appearance.title", "theme_title")

    theme_desc = CaptionLabel(translate(lang, "settings.appearance.desc"))
    screen._ui["theme_desc"] = theme_desc
    layout.addWidget(theme_desc)

    theme_toggle_layout = QHBoxLayout()
    theme_info_layout = QVBoxLayout()
    theme_label = BodyLabel(translate(lang, "settings.appearance.dark.title"))
    screen._ui["theme_label"] = theme_label
    theme_label.setStyleSheet("font-weight: 500;")
    theme_sublabel = CaptionLabel(translate(lang, "settings.appearance.dark.desc"))
    screen._ui["theme_sublabel"] = theme_sublabel
    theme_info_layout.addWidget(theme_label)
    theme_info_layout.addWidget(theme_sublabel)

    screen.theme_switch = SwitchButton()
    screen.theme_switch.setChecked(isDarkTheme())
    screen.theme_switch.checkedChanged.connect(screen._on_theme_change)
    screen.theme_switch.setAccessibleName(
        translate(lang, "settings.appearance.dark.title")
    )
    screen.theme_switch.setAccessibleDescription(
        translate(lang, "settings.appearance.dark.desc")
    )

    theme_toggle_layout.addLayout(theme_info_layout)
    theme_toggle_layout.addStretch()
    theme_toggle_layout.addWidget(screen.theme_switch)
    layout.addLayout(theme_toggle_layout)

    return card


def build_browser_card(screen) -> CardWidget:
    """Build the Browser selection card."""
    card, layout = _make_card()
    lang = screen._preview_lang_code

    _add_card_header(screen, layout, FluentIcon.GLOBE, "settings.browser.title", "browser_title")

    browser_desc = CaptionLabel(translate(lang, "settings.browser.desc"))
    screen._ui["browser_desc"] = browser_desc
    layout.addWidget(browser_desc)

    browser_selector_layout = QHBoxLayout()
    browser_label = BodyLabel(translate(lang, "settings.browser.label"))
    screen._ui["browser_label"] = browser_label
    browser_label.setMinimumWidth(SIZES["label_min_width"])

    screen.browser_combo = ComboBox()
    screen.browser_combo.addItems(["Chrome", "Firefox", "Edge"])
    screen.browser_combo.setMinimumWidth(SIZES["field_min_width_md"])
    screen.browser_combo.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
    )

    browser_selector_layout.addWidget(browser_label)
    browser_selector_layout.addWidget(screen.browser_combo)
    browser_selector_layout.addStretch()
    layout.addLayout(browser_selector_layout)

    return card


def build_paths_card(screen) -> CardWidget:
    """Build the Paths configuration card."""
    card, layout = _make_card()
    lang = screen._preview_lang_code

    _add_card_header(screen, layout, FluentIcon.FOLDER, "settings.paths.title", "paths_title")

    paths_desc = CaptionLabel(translate(lang, "settings.paths.desc"))
    screen._ui["paths_desc"] = paths_desc
    layout.addWidget(paths_desc)

    # KROSS path
    kross_path_layout = QVBoxLayout()
    kross_label = BodyLabel(translate(lang, "settings.paths.kross.title"))
    screen._ui["kross_label"] = kross_label
    kross_label.setStyleSheet("font-weight: 500;")

    kross_input_layout = QHBoxLayout()
    screen.kross_path_field = LineEdit()
    screen.kross_path_field.setReadOnly(True)
    screen.kross_path_field.setPlaceholderText(
        translate(lang, "settings.paths.placeholder")
    )

    kross_browse_btn = PushButton(translate(lang, "settings.paths.browse"))
    screen._ui["kross_browse_btn"] = kross_browse_btn
    kross_browse_btn.setIcon(FluentIcon.FOLDER)
    kross_browse_btn.setFixedWidth(SIZES["browse_button_width"])
    kross_browse_btn.clicked.connect(
        lambda: screen._browse_folder("kross_download_path", screen.kross_path_field)
    )

    kross_input_layout.addWidget(screen.kross_path_field)
    kross_input_layout.addWidget(kross_browse_btn)
    kross_path_layout.addWidget(kross_label)
    kross_path_layout.addLayout(kross_input_layout)
    layout.addLayout(kross_path_layout)

    # Repository path
    repo_path_layout = QVBoxLayout()
    repo_label = BodyLabel(translate(lang, "settings.paths.repo.title"))
    screen._ui["repo_label"] = repo_label
    repo_label.setStyleSheet("font-weight: 500;")

    repo_input_layout = QHBoxLayout()
    screen.repo_path_field = LineEdit()
    screen.repo_path_field.setReadOnly(True)
    screen.repo_path_field.setPlaceholderText(
        translate(lang, "settings.paths.placeholder")
    )

    repo_browse_btn = PushButton(translate(lang, "settings.paths.browse"))
    screen._ui["repo_browse_btn"] = repo_browse_btn
    repo_browse_btn.setIcon(FluentIcon.FOLDER)
    repo_browse_btn.setFixedWidth(SIZES["browse_button_width"])
    repo_browse_btn.clicked.connect(
        lambda: screen._browse_folder("repository_path", screen.repo_path_field)
    )

    repo_input_layout.addWidget(screen.repo_path_field)
    repo_input_layout.addWidget(repo_browse_btn)
    repo_path_layout.addWidget(repo_label)
    repo_path_layout.addLayout(repo_input_layout)
    layout.addLayout(repo_path_layout)

    return card


def build_features_card(screen) -> CardWidget:
    """Build the Features / MagicAI templates card."""
    card, layout = _make_card()
    lang = screen._preview_lang_code

    _add_card_header(
        screen, layout, FluentIcon.SETTING, "settings.features.title", "features_title"
    )

    # Product-page MagicAI templates are configurable here. The desktop
    # app never opens or changes PIMBO's template administration page.
    magic_title_layout = QHBoxLayout()
    magic_title_info = QVBoxLayout()
    magic_title_label = BodyLabel(translate(lang, "settings.features.magic_title.title"))
    screen._ui["magic_title_label"] = magic_title_label
    magic_title_label.setStyleSheet("font-weight: 500;")
    magic_title_caption = CaptionLabel(
        translate(lang, "settings.features.magic_title.desc")
    )
    screen._ui["magic_title_caption"] = magic_title_caption
    magic_title_info.addWidget(magic_title_label)
    magic_title_info.addWidget(magic_title_caption)
    screen.magic_title_template_field = LineEdit()
    screen.magic_title_template_field.setMinimumWidth(SIZES["field_min_width_md"])
    magic_title_layout.addLayout(magic_title_info)
    magic_title_layout.addStretch()
    magic_title_layout.addWidget(screen.magic_title_template_field)
    layout.addLayout(magic_title_layout)

    magic_description_layout = QHBoxLayout()
    magic_description_info = QVBoxLayout()
    magic_description_label = BodyLabel(
        translate(lang, "settings.features.magic_description.title")
    )
    screen._ui["magic_description_label"] = magic_description_label
    magic_description_label.setStyleSheet("font-weight: 500;")
    magic_description_caption = CaptionLabel(
        translate(lang, "settings.features.magic_description.desc")
    )
    screen._ui["magic_description_caption"] = magic_description_caption
    magic_description_info.addWidget(magic_description_label)
    magic_description_info.addWidget(magic_description_caption)
    screen.magic_description_template_field = LineEdit()
    screen.magic_description_template_field.setMinimumWidth(SIZES["field_min_width_md"])
    magic_description_layout.addLayout(magic_description_info)
    magic_description_layout.addStretch()
    magic_description_layout.addWidget(screen.magic_description_template_field)
    layout.addLayout(magic_description_layout)

    return card


def build_updates_card(screen) -> CardWidget:
    """Build the Updates card."""
    card, layout = _make_card()
    lang = screen._preview_lang_code

    _add_card_header(
        screen,
        layout,
        FluentIcon.SYNC,
        "settings.updates.title",
        "updates_title",
        use_subtitle_font=False,
    )

    updates_desc = CaptionLabel(translate(lang, "settings.updates.desc"))
    screen._ui["updates_desc"] = updates_desc
    updates_desc.setWordWrap(True)
    layout.addWidget(updates_desc)

    update_toggle_row = QHBoxLayout()
    update_toggle_text = QVBoxLayout()
    update_auto_label = BodyLabel(translate(lang, "settings.updates.auto"))
    screen._ui["update_auto_label"] = update_auto_label
    update_version_label = CaptionLabel(
        translate(lang, "settings.updates.version", version=get_app_version("0.0.0"))
    )
    screen._ui["update_version_label"] = update_version_label
    update_toggle_text.addWidget(update_auto_label)
    update_toggle_text.addWidget(update_version_label)
    screen.update_check_switch = SwitchButton()
    update_toggle_row.addLayout(update_toggle_text)
    update_toggle_row.addStretch()
    update_toggle_row.addWidget(screen.update_check_switch)
    layout.addLayout(update_toggle_row)

    update_action_row = QHBoxLayout()
    update_action_row.addStretch()
    screen.check_updates_btn = PushButton(translate(lang, "settings.updates.check"))
    screen._ui["check_updates_btn"] = screen.check_updates_btn
    screen.check_updates_btn.setIcon(FluentIcon.SYNC)
    screen.check_updates_btn.clicked.connect(
        lambda: screen.main.check_for_updates(interactive=True)
    )
    update_action_row.addWidget(screen.check_updates_btn)
    layout.addLayout(update_action_row)

    return card


def build_data_card(screen) -> CardWidget:
    """Build the Data Safety / Backup card."""
    card, layout = _make_card()
    lang = screen._preview_lang_code

    _add_card_header(
        screen,
        layout,
        FluentIcon.SAVE_AS,
        "settings.data.title",
        "data_title",
        use_subtitle_font=False,
    )

    data_desc = CaptionLabel(translate(lang, "settings.data.desc"))
    screen._ui["data_desc"] = data_desc
    data_desc.setWordWrap(True)
    layout.addWidget(data_desc)

    data_actions = QHBoxLayout()
    data_actions.addStretch()
    screen.restore_backup_btn = PushButton(translate(lang, "settings.data.restore"))
    screen._ui["restore_backup_btn"] = screen.restore_backup_btn
    screen.restore_backup_btn.setIcon(FluentIcon.HISTORY)
    screen.restore_backup_btn.clicked.connect(screen._restore_backup)
    data_actions.addWidget(screen.restore_backup_btn)

    screen.create_backup_btn = PrimaryPushButton(translate(lang, "settings.data.backup"))
    screen._ui["create_backup_btn"] = screen.create_backup_btn
    screen.create_backup_btn.setIcon(FluentIcon.SAVE_AS)
    screen.create_backup_btn.clicked.connect(screen._create_backup)
    data_actions.addWidget(screen.create_backup_btn)
    layout.addLayout(data_actions)

    return card


def build_info_card(screen) -> CardWidget:
    """Build the About / Info card."""
    card, layout = _make_card()
    lang = screen._preview_lang_code

    info_title = StrongBodyLabel(translate(lang, "settings.about.title"))
    screen._ui["info_title"] = info_title
    info_title.setStyleSheet(f"font-size: {FONTS['size_subtitle_2']};")
    layout.addWidget(info_title)

    app_name = BodyLabel(translate(lang, "settings.about.app"))
    screen._ui["app_name"] = app_name
    app_name.setProperty("tone", "secondary")
    layout.addWidget(app_name)

    return card


def build_footer_bar(screen) -> QWidget:
    """Build the fixed bottom Save/Cancel footer bar."""
    lang = screen._preview_lang_code
    button_container = QWidget()
    button_layout = QHBoxLayout(button_container)
    button_layout.setContentsMargins(*FOOTER_MARGINS)

    screen._save_status = CaptionLabel()
    button_layout.addWidget(screen._save_status)
    button_layout.addStretch()

    cancel_btn = PushButton(translate(lang, "settings.cancel"))
    screen._ui["cancel_btn"] = cancel_btn
    cancel_btn.setIcon(FluentIcon.CANCEL)
    cancel_btn.setFixedHeight(SIZES["button_height"])
    cancel_btn.clicked.connect(screen._cancel_changes)
    cancel_btn.setEnabled(False)
    cancel_btn.setAccessibleName(translate(lang, "shortcuts.cancel"))
    cancel_btn.setAccessibleDescription(
        "Discard all unsaved changes and revert to saved settings"
    )

    save_btn = PrimaryPushButton(translate(lang, "settings.save"))
    screen._ui["save_btn"] = save_btn
    save_btn.setIcon(FluentIcon.SAVE)
    save_btn.setFixedHeight(SIZES["button_height"])
    save_btn.clicked.connect(screen._save_all_settings)
    save_btn.setEnabled(False)
    save_btn.setAccessibleName(translate(lang, "shortcuts.save"))
    save_btn.setAccessibleDescription("Save all settings changes")

    button_layout.addWidget(cancel_btn)
    button_layout.addSpacing(12)
    button_layout.addWidget(save_btn)
    return button_container
