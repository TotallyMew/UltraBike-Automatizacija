"""Geometry and size-table image attachments, replacement, and verification."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

from Managers.pimbo_editor.models import PimAutomationError


class PimboTablesMixin:
    """Manage PIMBO Geometry and Size Table image groups and verify persistence."""

    def _geometry_image_cards(self) -> list[dict[str, Any]]:
        return self._table_image_cards("geometry")

    def _size_table_image_cards(self) -> list[dict[str, Any]]:
        return self._table_image_cards("size_tables")

    def _table_image_cards(self, group: str) -> list[dict[str, Any]]:
        self._assert_bound_product()
        label, remove_label, marker = (
            ("Geometry", "Remove geometry image", "GEOMETRY")
            if group == "geometry"
            else ("Size table", "Remove size table", "SIZE_TABLE")
        )
        cards = self.driver.execute_script(
            f"// PIMBO_{marker}_CARDS\n" +
            """
            const root = arguments[0].closest('[data-slot="card"]');
            const label = arguments[1], removeSelector = arguments[2];
            if (!root) throw new Error(label + ' image area was not found');
            const cards = [], paired = new Set();
            for (const img of root.querySelectorAll('img')) {
              let button = null;
              for (let node = img.parentElement; node; node = node.parentElement) {
                const buttons = node.querySelectorAll(removeSelector);
                if (buttons.length === 1 && node.querySelectorAll('img').length === 1) {
                  button = buttons[0]; break;
                }
                if (node === root) break;
              }
              if (button) paired.add(button);
              cards.push({src: img.getAttribute('src') || img.currentSrc || '', button});
            }
            for (const button of root.querySelectorAll(removeSelector)) {
              if (!paired.has(button)) cards.push({src: '', button});
            }
            return cards;
            """,
            self._image_group_input(group),
            label,
            f'button[aria-label="{remove_label}"]',
        )
        if not isinstance(cards, list):
            raise PimAutomationError(f"PIMBO {label.lower()} images could not be inspected")
        return cards

    @classmethod
    def _geometry_replacement_files(cls, paths: Iterable[str]) -> list[str]:
        return cls._table_replacement_files(paths, label="Geometry")

    @staticmethod
    def _table_replacement_files(paths: Iterable[str], *, label: str) -> list[str]:
        """Validate the complete set before removal; omit identical PNG aliases."""
        from PIL import Image

        files, seen = [], set()
        for value in paths:
            path = Path(value).resolve()
            try:
                with Image.open(path) as image:
                    image.verify()
                signature = hashlib.sha256(path.read_bytes()).digest()
            except (OSError, ValueError) as error:
                raise PimAutomationError(f"{label} replacement image is missing or invalid: {path}") from error
            if signature not in seen:
                seen.add(signature)
                files.append(str(path))
        return files

    def _remove_geometry_image(self, card: dict[str, Any], before_count: int) -> None:
        self._remove_table_image(card, before_count, "geometry")

    def _remove_table_image(self, card: dict[str, Any], before_count: int, group: str) -> None:
        label = "geometry" if group == "geometry" else "size table"
        cards_now = self._geometry_image_cards if group == "geometry" else self._size_table_image_cards
        allowed = {
            "Remove this image from the product? The file will remain in the media library.",
            f"Remove this {label} image from the product? The file will remain in the media library.",
            f"Remove this {label} from the product? The file will remain in the media library.",
            f"Remove this {label} image from the product?",
            f"Remove this {label} from the product?",
        }
        self._remove_gallery_image(
            card,
            before_count,
            cards_now=cards_now,
            label=f"{label} image",
            confirmation_label=f"{label} image",
            confirmations=allowed,
        )
        setattr(self, "_geometry_upload_changed" if group == "geometry" else "_size_table_upload_changed", True)

    def _geometry_transfer_state(self) -> dict[str, Any]:
        return self._table_transfer_state("geometry")

    def _table_transfer_state(self, group: str) -> dict[str, Any]:
        label, marker = ("Geometry", "GEOMETRY") if group == "geometry" else ("Size table", "SIZE_TABLE")
        self._assert_bound_product()
        state = self.driver.execute_script(
            f"// PIMBO_{marker}_TRANSFER_STATE\n" +
            """
            const root = arguments[0].closest('[data-slot="card"]');
            if (!root) throw new Error('Table image area was not found');
            const errors = [...root.querySelectorAll('p.text-destructive, [role="alert"]')]
              .map(node => (node.innerText || node.textContent || '').trim()).filter(Boolean);
            return {
              busy: !!root.querySelector('.animate-spin, [aria-busy="true"]')
                || [...root.querySelectorAll('button:disabled')].some(button =>
                  /upload/i.test(button.innerText || button.textContent || ''))
                || /uploading/i.test(root.innerText || root.textContent || ''),
              error: errors.join('; ')
            };
            """,
            self._image_group_input(group),
        )
        if not isinstance(state, dict):
            raise PimAutomationError(f"PIMBO {label.lower()} upload progress could not be inspected")
        return state

    def _replace_geometry_images(self, paths: Iterable[str]) -> int:
        return self._replace_table_images(paths, "geometry")

    def geometry_image_sources(self) -> tuple[str, ...]:
        """Read the exact attached Geometry URLs without touching product photos."""
        self._assert_bound_product()
        self.open_section("general")
        return tuple(card.get("src", "") for card in self._geometry_image_cards())

    def _replace_table_images(self, paths: Iterable[str], group: str) -> int:
        label = "geometry" if group == "geometry" else "size table"
        prefix = "_geometry" if group == "geometry" else "_size_table"
        cards_now = self._geometry_image_cards if group == "geometry" else self._size_table_image_cards
        self._assert_bound_product()
        self.open_section("general")
        setattr(self, prefix + "_expected_sources", None)
        setattr(self, prefix + "_upload_error", "")
        try:
            files = self._table_replacement_files(paths, label=label.capitalize())
            if not files:
                return 0
            if not self.product_id:
                raise PimAutomationError(f"No PIMBO product is open for {label} upload")
            self._bound_product_id = self.product_id
            remove_label = "Remove geometry image" if group == "geometry" else "Remove size table"
            self._clear_image_gallery(
                cards_now,
                lambda card, count: self._remove_table_image(card, count, group),
                missing_control_message=f"A {label} image has no {remove_label} control",
            )
            sources_before = ()
            # Twelve-file configurations already upload successfully in Pimbo;
            # sending all 48 Rallon variants together returns Too many files.
            # Keep every variant, waiting for each smaller request to attach.
            for offset in range(0, len(files), 12):
                batch = files[offset:offset + 12]
                expected_count = offset + len(batch)
                image_input = self._image_group_input(group)
                self._assert_bound_product()
                # WebDriver appends to a multiple file input. Clearing avoids
                # sending the previous request's files again if React reused it.
                # Firefox's Element Clear tries to scroll a hidden file input
                # into view. Clearing its native value is supported for file
                # inputs and resets FileList without interacting with layout.
                cleared = self.driver.execute_script(
                    "// PIMBO_TABLE_FILE_INPUT_RESET\narguments[0].value = ''; return arguments[0].files.length;",
                    image_input,
                )
                if cleared != 0:
                    raise PimAutomationError(f"PIMBO {label} file selection could not be reset before uploading")
                image_input = self._image_group_input(group)
                self._assert_bound_product()
                image_input.send_keys("\n".join(batch))
                setattr(self, prefix + "_upload_changed", True)

                def uploaded():
                    state = self._table_transfer_state(group)
                    if state.get("error"):
                        return {"error": state["error"]}
                    cards = cards_now()
                    sources = tuple(card.get("src", "") for card in cards)
                    if (
                        not state.get("busy")
                        and len(sources) == expected_count
                        and len(set(sources)) == expected_count
                        and set(sources_before) <= set(sources)
                        and all(source and urlsplit(source).scheme not in {"blob", "data"} for source in sources)
                    ):
                        return {"sources": sources}
                    return None

                outcome = self._wait_until(
                    uploaded,
                    f"PIMBO did not finish uploading {expected_count}/{len(files)} {label} image(s)",
                    self.PHOTO_UPLOAD_TIMEOUT,
                )
                if outcome.get("error"):
                    raise PimAutomationError(f"PIMBO {label} upload failed: {outcome['error']}")
                sources_before = outcome["sources"]
            setattr(self, prefix + "_expected_sources", sources_before)
            return len(files)
        except Exception as error:
            setattr(self, prefix + "_upload_error", str(error))
            raise

    def _verify_saved_tables(self, *, reload: bool = True) -> None:
        expected = (
            ("geometry", self._geometry_expected_sources, self._geometry_image_cards),
            ("size table", self._size_table_expected_sources, self._size_table_image_cards),
        )
        if not any(sources is not None for _, sources, _ in expected):
            return
        self._assert_bound_product()
        if reload:
            self.driver.refresh()
            self.wait_ready()
        self._assert_bound_product()
        self.open_section("general")
        for label, sources, cards_now in expected:
            if sources is not None:
                self._wait_until(
                    lambda: tuple(card.get("src", "") for card in cards_now()) == sources,
                    f"The saved {label} images did not match the uploaded replacements",
                )

    def upload_geometry_images(
        self,
        paths: Iterable[str],
        *,
        skip_if_present: bool = True,
        replace_existing: bool = False,
    ) -> int:
        if replace_existing:
            return self._replace_geometry_images(paths)
        return self._upload_images_to_group(
            paths,
            "geometry",
            skip_if_present=skip_if_present,
        )

    def upload_size_table_images(
        self,
        paths: Iterable[str],
        *,
        skip_if_present: bool = True,
        replace_existing: bool = False,
    ) -> int:
        if replace_existing:
            return self._replace_table_images(paths, "size_tables")
        return self._upload_images_to_group(
            paths,
            "size_tables",
            skip_if_present=skip_if_present,
        )
