"""Localization / retranslation helper for OrbeaScreen."""

from __future__ import annotations

from GUI_Qt.orbea.panels import translate_choices


def retranslate_orbea_screen(screen) -> None:
    """Update all translatable UI text on an OrbeaScreen instance."""
    screen._tr = screen.main.i18n.tr
    t = screen._t

    screen._title.setText(t("orbea.title", "Orbea Automation"))
    screen._subtitle.setText(
        t(
            "orbea.subtitle",
            "Read products from Pimbo, collect Orbea data, then upload the selected updates.",
        )
    )
    screen._section_tabs.setTabText(0, t("orbea.tab.automation", "Automation"))
    screen._section_tabs.setTabText(1, t("orbea.tab.tools", "Extra tools"))
    screen._section_tabs.setTabText(2, t("orbea.model_copy.title", "Model copying"))
    screen._model_copy_panel.retranslate_ui()
    screen._collection_details.set_title(t("orbea.collection_log.totals", "Run totals"))
    screen._log.retranslate_ui()
    screen._report_details.set_title(t("orbea.collection.report", "Collection report"))
    screen._image_tool.set_title(t("orbea.tool.images", "Download images from a link"))
    screen._description_tool.set_title(
        t("orbea.tool.descriptions", "Extract descriptions from a link")
    )
    screen._excel_tool.set_title(t("orbea.tool.excel", "Sort an existing Excel report"))
    screen._tools_hint.setText(
        t(
            "orbea.tools.hint",
            "Optional shortcuts for individual links and existing reports. The main automation already collects images, descriptions and specs.",
        )
    )
    screen._upload_panel.retranslate_ui()
    screen._download_browsers.retranslate_ui()
    screen._paths_title.setText(t("orbea.paths", "1. Get products from Pimbo"))
    screen._catalogue_label.setText(t("orbea.catalogue", "Excel catalogue (optional)"))
    screen._catalogue_edit.setPlaceholderText(
        t("orbea.catalogue.optional", "Optional — search the website if omitted")
    )
    screen._output_label.setText(t("orbea.output", "Output folder"))
    screen._downloads_label.setText(t("orbea.downloads", "Orbea data to download"))
    screen._table_images_check.setText(
        t("orbea.downloads.tables", "Geometry + CM size tables")
    )
    screen._product_photos_check.setText(
        t("orbea.downloads.photos", "Product photos (all colours)")
    )
    screen._description_check.setText(
        t("orbea.downloads.description", "Source description")
    )
    screen._specifications_check.setText(
        t("orbea.downloads.specifications", "Source specifications")
    )
    screen._downloads_hint.setText(
        t(
            "orbea.downloads.hint",
            "Scan Pimbo to find supplier links and collect the chosen data. Use Download selected for products already loaded below.",
        )
    )
    screen._search_label.setText(t("orbea.search", "Fixed Pimbo search"))
    screen._catalogue_btn.setText(t("orbea.browse", "Browse"))
    screen._output_btn.setText(t("orbea.browse", "Browse"))
    screen._filters_title.setText(t("orbea.filters", "Choose Pimbo products"))
    screen._refresh_btn.setText(t("orbea.filters.refresh", "Refresh filters"))
    screen._status_label.setText(t("orbea.filters.status", "Status (select any)"))
    screen._family_label.setText(t("orbea.filters.family", "Family"))
    screen._category_label.setText(t("orbea.filters.category", "Category"))
    screen._source_label.setText(t("orbea.filters.source", "Source"))
    screen._locale_label.setText(t("orbea.filters.locale", "Completeness locale"))
    screen._sort_label.setText(t("orbea.filters.sort", "Sort"))
    prefix_label = t("orbea.filters.code_prefix", "Product code starts with")
    prefix_hint = t(
        "orbea.filters.code_prefix.hint",
        "Uses the product code shown in the Pimbo list, ignoring letter case. Leave empty for all codes.",
    )
    screen._code_prefix_label.setText(prefix_label)
    screen._code_prefix_edit.setAccessibleName(prefix_label)
    screen._code_prefix_edit.setAccessibleDescription(prefix_hint)
    screen._code_prefix_edit.setToolTip(prefix_hint)
    screen._code_prefix_edit.setPlaceholderText(
        t("orbea.filters.code_prefix.placeholder", "e.g. U or U107")
    )
    screen._stock_label.setText(t("orbea.filters.stock", "Stock"))
    screen._bucket_label.setText(t("orbea.filters.completeness", "Completeness"))
    screen._actions_title.setText(
        t("orbea.actions", "Automatic product collection")
    )
    screen._start_btn.setText(t("orbea.start", "Scan Pimbo"))
    screen._progress_stop_btn.setText(t("orbea.stop", "Stop"))
    screen._resume_btn.setText(t("orbea.resume", "Resume interrupted run"))
    screen._download_btn.setText(t("orbea.download_selected", "Download selected"))
    translate_choices(
        screen._download_mode,
        (
            ("missing", "orbea.download.mode.missing", "Missing or failed data"),
            ("refresh", "orbea.download.mode.refresh", "Refresh selected data"),
            ("pimbo_photos", "orbea.download.mode.pimbo_photos", "Photos missing in Pimbo"),
        ),
        t,
    )
    screen._filters_disclosure.set_title(t("orbea.filters", "Choose Pimbo products"))
    screen._excel_sort_btn.setText(t("orbea.excel_sort", "Sort existing Excel"))
    screen._excel_sort_btn.setToolTip(
        t(
            "orbea.excel_sort.tooltip",
            "Create a clean five-column copy sorted by Catalogue Model.",
        )
    )
    screen._open_excel_btn.setText(t("orbea.open_excel", "Open Excel"))
    screen._open_folder_btn.setText(t("orbea.open_folder", "Open folder"))
    screen._table_image_title.setText(t("orbea.tables.title", "Orbea image downloader"))
    screen._table_image_subtitle.setText(
        t(
            "orbea.tables.subtitle",
            "Choose geometry tables, the CM size guide, product photos, or any combination. Pimbo is not scanned.",
        )
    )
    screen._table_image_url_label.setText(t("orbea.tables.url", "Orbea product URLs"))
    screen._table_image_url_edit.setPlaceholderText(
        t(
            "orbea.tables.url.placeholder",
            "One product URL per line\nhttps://www.orbea.com/en-be/onna-20",
        )
    )
    screen._table_image_types_label.setText(
        t("orbea.tables.types", "What to download")
    )
    screen._table_geometry_check.setText(
        t("orbea.tables.type.geometry", "Geometry — every frame size")
    )
    screen._table_size_guide_check.setText(
        t("orbea.tables.type.size_guide", "CM size guide")
    )
    screen._table_product_photos_check.setText(
        t("orbea.tables.type.product_photos", "Product photos — every colour and view")
    )
    screen._table_image_output_label.setText(
        t("orbea.tables.output", "Image output folder")
    )
    screen._table_image_output_btn.setText(t("orbea.browse", "Browse"))
    table_running = bool(
        screen._table_image_worker is not None or screen._photo_worker is not None
    )
    screen._table_image_start_btn.setText(
        t("orbea.tables.stop", "Stop")
        if table_running
        else t("orbea.tables.download", "Download selected")
    )
    screen._table_image_open_btn.setText(
        t("orbea.tables.open_folder", "Open download folder")
    )
    if not screen._table_image_status_label.text():
        screen._table_image_status_label.setText(
            t("orbea.tables.ready", "Orbea downloader ready")
        )
    if not screen._table_image_progress_label.text():
        screen._table_image_progress_label.setText(
            t(
                "orbea.tables.ready.detail",
                "Paste Orbea product pages, choose image types, then download.",
            )
        )
    screen._on_table_image_urls_changed()
    screen._description_title.setText(
        t("orbea.description.title", "Description extractor")
    )
    screen._description_subtitle.setText(
        t(
            "orbea.description.subtitle",
            "Open the product's Features dialog and save its introduction and all feature cards. Older Orbea model pages are also supported.",
        )
    )
    screen._description_urls_label.setText(
        t("orbea.description.urls", "Orbea product or model URLs")
    )
    screen._description_urls_edit.setPlaceholderText(
        t(
            "orbea.description.urls.placeholder",
            "One URL per line, for example:\nhttps://www.orbea.com/es-es/orca-m11eltd-pwr",
        )
    )
    screen._description_output_label.setText(
        t("orbea.description.output", "Description output folder")
    )
    screen._description_output_btn.setText(t("orbea.browse", "Browse"))
    description_running = bool(
        screen._description_worker and screen._description_worker.isRunning()
    )
    screen._description_start_btn.setText(
        t("orbea.description.stop", "Stop")
        if description_running
        else t("orbea.description.extract", "Extract descriptions")
    )
    screen._description_open_btn.setText(
        t("orbea.description.open_folder", "Open descriptions folder")
    )
    if not screen._description_status_label.text():
        screen._description_status_label.setText(
            t("orbea.description.ready", "Description extractor ready")
        )
    if not screen._description_progress_label.text():
        screen._description_progress_label.setText(
            t(
                "orbea.description.ready.detail",
                "Paste one or more /m/ URLs, then extract.",
            )
        )
    if not screen._stage_label.text():
        screen._stage_label.setText(t("orbea.ready", "Ready"))
    if not screen._eta_label.text():
        screen._eta_label.setText("ETA —")
    if not screen._progress_label.text():
        screen._progress_label.setText(
            t(
                "orbea.ready.detail",
                "Choose filters, then start the complete workflow.",
            )
        )
    stat_text = {
        "scanned": t("orbea.stat.scanned", "Scanned"),
        "matched": t("orbea.stat.matched", "Matched"),
        "review": t("orbea.stat.review", "Review"),
        "images": t("orbea.stat.images", "Table images"),
        "unavailable": t("orbea.stat.unavailable", "Not available"),
        "errors": t("orbea.stat.errors", "Errors"),
    }
    for key, text in stat_text.items():
        screen._stat_labels[key].setText(text)
    screen._table.setHorizontalHeaderLabels(
        [
            t("orbea.col.sku", "Variant SKU"),
            t("orbea.col.product", "Pimbo product"),
            t("orbea.col.match", "Match"),
            t("orbea.col.url", "Orbea URL"),
            t("orbea.col.geometry", "Geometry"),
            t("orbea.col.size", "Size guide"),
        ]
    )
    if not screen._results_label.text():
        screen._results_label.setText(
            t(
                "orbea.results.empty",
                "Results will appear here; Excel always contains the complete run.",
            )
        )
    screen._update_table_theme()
