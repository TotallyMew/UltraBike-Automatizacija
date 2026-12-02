"""Product photos, gallery uploads, removal, and ordering."""

from __future__ import annotations

from typing import Any, Iterable
from urllib.parse import urlsplit

from selenium.common.exceptions import NoAlertPresentException
from selenium.webdriver.common.by import By

from Managers.pimbo_editor.models import PimAutomationError, _clean


class PimboMediaMixin:
    """Manage PIMBO product photo uploads, gallery cleanup, and ordering."""

    ORBEA_PHOTO_PLACEHOLDER = "https://www.orbea.com/uploads/products/images/picture-coming-soon.webp"
    PHOTO_UPLOAD_TIMEOUT = 120.0

    def _image_input_context(self, element: Any) -> str:
        """Return text identifying the smallest upload area around a file input."""

        try:
            context = self.driver.execute_script(
                """
                const input = arguments[0];
                const selector = "input[type='file'][accept*='image']";
                const parts = [
                  input.name, input.id, input.getAttribute('aria-label'),
                  input.getAttribute('data-testid'), input.getAttribute('data-slot')
                ].filter(Boolean);
                const card = input.closest('[data-slot="card"]');
                const title = card && card.querySelector('[data-slot="card-title"]');
                if (title) parts.push(title.innerText || title.textContent || '');
                if (input.id) {
                  const label = document.querySelector(`label[for="${CSS.escape(input.id)}"]`);
                  if (label) parts.push(label.innerText || label.textContent || '');
                }
                let node = input.parentElement;
                for (let depth = 0; node && depth < 8; depth++, node = node.parentElement) {
                  if (node.querySelectorAll(selector).length !== 1) break;
                  parts.push(node.innerText || node.textContent || '');
                }
                return parts.join(' ');
                """,
                element,
            )
        except Exception:
            context = ""
        attributes: list[str] = []
        for name in ("name", "id", "aria-label", "data-testid", "data-slot"):
            try:
                attributes.append(str(element.get_attribute(name) or ""))
            except Exception:
                continue
        return _clean(" ".join((str(context or ""), *attributes))).casefold()

    def _image_file_inputs(self) -> list[Any]:
        selector = "main input[type='file'][accept*='image']"
        # Upload controls are commonly visually hidden, but Selenium can still
        # assign local paths directly without opening the native file dialog.
        # Keep every input so visible and hidden upload groups can be classified
        # together instead of accidentally dropping Geometry or Size tables.
        return list(self.driver.find_elements(By.CSS_SELECTOR, selector))

    def _single_image_upload_area(self, inputs: list[Any]) -> Any | None:
        if len(inputs) == 1:
            return inputs[0]
        if not inputs:
            return None
        try:
            same_card = self.driver.execute_script(
                """
                const cards = Array.from(arguments).map(input => input.closest('[data-slot="card"]'));
                return cards.every(card => card && card === cards[0]);
                """,
                *inputs,
            )
        except Exception:
            return None
        # PIMBO has both a header Upload input and a drop-area input in one
        # gallery. Only collapse controls whose shared upload card is proven.
        return inputs[0] if same_card is True else None

    def _image_group_input(self, group: str) -> Any:
        inputs = self._image_file_inputs()
        if not inputs:
            raise PimAutomationError("PIMBO image file inputs were not found")
        contexts = [(element, self._image_input_context(element)) for element in inputs]
        reserved_aliases = tuple(
            alias.casefold()
            for aliases in self.IMAGE_GROUP_ALIASES.values()
            for alias in aliases
        )
        if group == "product":
            candidates = [
                element
                for element, context in contexts
                if not any(alias in context for alias in reserved_aliases)
            ]
            image_input = self._single_image_upload_area(candidates)
            if image_input is not None:
                return image_input
            if len(candidates) > 1:
                raise PimAutomationError("PIMBO product-photo upload area is ambiguous")
            raise PimAutomationError(
                "PIMBO product-photo upload area could not be distinguished from table images"
            )

        aliases = self.IMAGE_GROUP_ALIASES.get(group)
        if not aliases:
            raise ValueError(f"Unknown PIMBO image group: {group}")
        matches = [
            element
            for element, context in contexts
            if any(alias.casefold() in context for alias in aliases)
        ]
        image_input = self._single_image_upload_area(matches)
        if image_input is not None:
            return image_input
        label = "Geometry" if group == "geometry" else "Size tables"
        if not matches:
            raise PimAutomationError(f"PIMBO {label!r} image upload area was not found")
        raise PimAutomationError(f"PIMBO {label!r} image upload area is ambiguous")

    @classmethod
    def _is_photo_placeholder(cls, source: str) -> bool:
        # Query strings do not change this asset; host and path must match exactly.
        actual, expected = urlsplit(source), urlsplit(cls.ORBEA_PHOTO_PLACEHOLDER)
        return (actual.scheme, actual.netloc, actual.path) == (expected.scheme, expected.netloc, expected.path)

    def _product_photo_cards(self) -> list[dict[str, Any]]:
        self._assert_bound_product()
        image_input = self._image_group_input("product")
        cards = self.driver.execute_script(
            """
            const input = arguments[0];
            const selector = "input[type='file'][accept*='image']";
            let root = input.closest('[data-slot="card"]');
            const uploadCard = root;
            if (!root) root = input.parentElement;
            if (!root) throw new Error('Product photo area was not found');
            for (let depth = 0; !uploadCard && root.parentElement && depth < 8; depth++) {
              const parent = root.parentElement;
              if (parent.tagName === 'MAIN' || parent.querySelectorAll(selector).length !== 1) break;
              root = parent;
            }
            const cards = [];
            const paired = new Set();
            for (const img of root.querySelectorAll('img')) {
              let button = null;
              for (let node = img.parentElement; node; node = node.parentElement) {
                const buttons = node.querySelectorAll('button[aria-label="Remove image"]');
                if (buttons.length === 1 && node.querySelectorAll('img').length === 1) {
                  button = buttons[0]; break;
                }
                if (node === root) break;
              }
              if (button || img.matches('img.size-full.object-cover')) {
                if (button) paired.add(button);
                cards.push({src: img.getAttribute('src') || img.currentSrc || '', button});
              }
            }
            // An unreadable image still counts as an existing photo, never an empty gallery.
            for (const button of root.querySelectorAll('button[aria-label="Remove image"]')) {
              if (!paired.has(button)) cards.push({src: '', button});
            }
            return cards;
            """,
            image_input,
        )
        if not isinstance(cards, list):
            raise PimAutomationError("PIMBO product photos could not be inspected")
        return cards

    def inspect_product_photos(self, *, expected_product_id: str = "") -> dict[str, int]:
        """Read uploaded product photos, excluding Geometry and Size Tables."""
        self._assert_bound_product()
        if not self.product_id or (expected_product_id and self.product_id != expected_product_id):
            raise PimAutomationError("The verified PIMBO product is not open for photo inspection")
        self._bound_product_id = expected_product_id or self.product_id
        self.open_section("general")
        cards = self._product_photo_cards()
        placeholders = sum(self._is_photo_placeholder(card.get("src", "")) for card in cards)
        # Unreadable attached images still count as photos. An inspection error
        # must never become an empty-gallery result.
        return {"photos": len(cards), "placeholders": placeholders}

    def _remove_gallery_image(
        self,
        card,
        before_count,
        *,
        cards_now,
        label,
        confirmations,
        confirmation_label,
        require_confirmation=False,
    ):
        """Shared photo/table removal: click, handle confirm, verify disappearance."""
        self._assert_bound_product()
        button = card.get("button")
        if button is None:
            raise PimAutomationError(f"A {label} has no removal control")
        # The trash icon is intentionally transparent until hover, so do not use is_displayed.
        self.driver.execute_script("arguments[0].click();", button)

        def removed_or_confirmation():
            try:
                # Read the native prompt before URL/DOM commands. Firefox can
                # otherwise dismiss it with its default prompt handler.
                return {"alert": self.driver.switch_to.alert}
            except NoAlertPresentException:
                self._assert_bound_product()
                if not require_confirmation and len(cards_now()) < before_count:
                    return {"removed": True}
                return None

        message = (
            "PIMBO image removal confirmation did not appear"
            if require_confirmation
            else f"The {label} remained after removal"
        )
        result = self._wait_until(removed_or_confirmation, message)
        alert = result.get("alert")
        if alert is not None:
            prompt = _clean(alert.text)
            if prompt not in confirmations:
                alert.dismiss()
                raise PimAutomationError(f"Unexpected {confirmation_label} removal confirmation: {prompt}")
            alert.accept()
            self._assert_bound_product()
            self._wait_until(
                lambda: len(cards_now()) < before_count,
                f"The {label} remained after confirming its removal",
            )

    def _clear_image_gallery(self, cards_now, remove, *, missing_control_message):
        """Remove the current set, rereading React controls after each removal."""
        cards = cards_now()
        if any(card.get("button") is None for card in cards):
            raise PimAutomationError(missing_control_message)
        while cards:
            remove(cards[0], len(cards))
            cards = cards_now()

    def _remove_product_photo(self, card: dict[str, Any], before_count: int) -> None:
        if card.get("button") is None:
            raise PimAutomationError("A product photo has no Remove image control")
        self._remove_gallery_image(
            card,
            before_count,
            cards_now=self._product_photo_cards,
            label="product photo",
            confirmation_label="image",
            require_confirmation=True,
            confirmations={"Remove this image from the product? The file will remain in the media library."},
        )
        self.photo_upload["photos_removed"] += 1
        if self._is_photo_placeholder(card.get("src", "")):
            self.photo_upload["placeholders_removed"] += 1
        self.photo_upload["persisted"] = True

    def prepare_product_photo_upload(self, *, has_replacements: bool = True) -> bool:
        """Clear the product gallery before uploading its downloaded replacements."""
        self._assert_bound_product()
        self.open_section("general")
        if not self.product_id:
            raise PimAutomationError("No PIMBO product is open for photo upload")
        self._photo_upload_product_id = self.product_id
        self.photo_upload = {
            "action": "checking",
            "existing_photos": 0,
            "photos_removed": 0,
            "placeholders_removed": 0,
            "uploaded_photos": 0,
        }
        try:
            cards = self._product_photo_cards()
            self.photo_upload["existing_photos"] = sum(
                not self._is_photo_placeholder(card.get("src", "")) for card in cards
            )
            if not has_replacements:
                self.photo_upload["action"] = "missing_photos"
                return False
            self._clear_image_gallery(
                self._product_photo_cards,
                self._remove_product_photo,
                missing_control_message="A product photo has no Remove image control",
            )
            self.photo_upload["action"] = "ready"
            return True
        except Exception as error:
            self.photo_upload.update(action="failed", error=str(error))
            raise

    def _product_photo_transfer_state(self) -> dict[str, Any]:
        self._assert_bound_product()
        state = self.driver.execute_script(
            """
            // PIMBO_PHOTO_TRANSFER_STATE: media upload and product attachment are separate requests.
            const input = arguments[0];
            const root = input.closest('[data-slot="card"]') || input.parentElement;
            if (!root) throw new Error('Product photo area was not found');
            const errors = Array.from(root.querySelectorAll('p.text-destructive, [role="alert"]'))
              .map(node => (node.innerText || node.textContent || '').trim()).filter(Boolean);
            return {
              busy: !!root.querySelector('.animate-spin, button:disabled, [aria-busy="true"]')
                || /uploading/i.test(root.innerText || root.textContent || ''),
              error: errors.join('; ')
            };
            """,
            self._image_group_input("product"),
        )
        if not isinstance(state, dict):
            raise PimAutomationError("PIMBO photo upload progress could not be inspected")
        return state

    def _wait_for_product_photos(self, before_count: int, submitted: int) -> None:
        confirmed_before = int(self.photo_upload.get("uploaded_photos", 0))
        observed_added = 0

        def completed():
            nonlocal observed_added
            self._assert_bound_product()
            state = self._product_photo_transfer_state()
            if state.get("error"):
                return {"error": state["error"]}
            cards = self._product_photo_cards()
            stored = [
                card
                for card in cards
                if card.get("src")
                and urlsplit(card["src"]).scheme not in {"blob", "data"}
                and not self._is_photo_placeholder(card["src"])
            ]
            observed_added = min(submitted, max(0, len(stored) - before_count))
            if not state.get("busy") and len(stored) == before_count + submitted:
                return {"confirmed": True}
            return None

        try:
            state = self._wait_until(
                completed,
                f"PIMBO did not finish uploading and attaching all {submitted} product photo(s)",
                self.PHOTO_UPLOAD_TIMEOUT,
            )
            if state.get("error"):
                raise PimAutomationError(f"PIMBO photo upload failed: {state['error']}")
        except Exception as error:
            self.photo_upload.update(
                action="failed",
                error=str(error),
                persisted=False,
                uploaded_photos=confirmed_before + observed_added,
            )
            raise
        self.photo_upload.update(
            action="uploaded",
            persisted=True,
            uploaded_photos=confirmed_before + submitted,
        )

    def reorder_product_photos(self, ordered_sources: Iterable[str]) -> bool:
        """Persist a complete existing gallery order using Pimbo's reorder operation."""
        self._assert_bound_product()
        self.open_section("general")
        expected = list(ordered_sources)
        current = [card.get("src", "") for card in self._product_photo_cards()]
        if not expected or len(set(expected)) != len(expected) or sorted(current) != sorted(expected):
            raise PimAutomationError("Photo ordering must retain every current product photo exactly once")
        if urlsplit(self.driver.current_url).hostname != "pim.bo.ultrabike.lt" or not self.product_id:
            raise PimAutomationError("No verified Pimbo product is open for photo ordering")
        if self.is_dirty():
            raise PimAutomationError("Save or discard existing form changes before arranging product photos")
        response = self.driver.execute_async_script(
            """
            // PIMBO_PHOTO_REORDER: same operation used by the gallery's drag handle.
            const productId = arguments[0], expected = arguments[1], done = arguments[2];
            const endpoint = '/api/products/' + encodeURIComponent(productId);
            async function request(path, options = {}) {
              const controller = new AbortController();
              const timer = setTimeout(() => controller.abort(), 8000);
              try {
                const response = await fetch(path, {...options, cache: 'no-store', signal: controller.signal});
                if (!response.ok) throw new Error('Pimbo photo ordering request failed: HTTP ' + response.status);
                return await response.json();
              } finally { clearTimeout(timer); }
            }
            (async () => {
              const product = await request(endpoint);
              if (product.id !== productId || product.status !== 'draft')
                throw new Error('Only the verified Draft product can be reordered');
              const images = product.images || [];
              const urls = images.map(image => image.media?.url || '');
              if (images.length !== expected.length || new Set(urls).size !== images.length ||
                  expected.some(url => !urls.includes(url)))
                throw new Error('The product gallery changed before ordering; reload and retry');
              const ids = expected.map(url => images.find(image => image.media?.url === url).id);
              const changed = JSON.stringify(urls) !== JSON.stringify(expected);
              if (changed) await request(endpoint + '/images/reorder', {
                method: 'PATCH', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({orderedIds: ids})
              });
              const saved = await request(endpoint);
              if (saved.id !== productId || (saved.images || []).map(image => image.id).join('|') !== ids.join('|'))
                throw new Error('Pimbo did not confirm the requested photo order');
              done({changed, verified: true});
            })().catch(error => done({error: error.message || String(error)}));
            """,
            self.product_id,
            expected,
        )
        error = response.get("error") if isinstance(response, dict) else ""
        if not isinstance(response, dict) or not response.get("verified") or error:
            raise PimAutomationError(error or "Pimbo photo order could not be verified")
        # Reload the clean form so the on-screen query cache reflects the saved order.
        self.driver.refresh()
        self.wait_ready()
        self._assert_bound_product()
        self.open_section("general")
        self._wait_until(
            lambda: [card.get("src", "") for card in self._product_photo_cards()] == expected,
            "The saved Pimbo photo order did not appear in the gallery",
        )
        changed = response.get("changed") is True
        self.photo_upload.setdefault("action", "reordered" if changed else "already_ordered")
        self.photo_upload.update(
            order_action="arranged" if changed else "already_ordered",
            order_persisted=True,
            persisted=True,
        )
        return changed

    def _upload_images_to_group(
        self,
        paths: Iterable[str],
        group: str,
        *,
        skip_if_present: bool,
    ) -> int:
        self.open_section("general")
        files = [str(path) for path in paths if str(path)]
        if not files:
            return 0
        if group == "product":
            if (
                not self._photo_upload_product_id
                or self._photo_upload_product_id != self.product_id
                or self.photo_upload.get("action") == "missing_photos"
            ):
                if not self.prepare_product_photo_upload(has_replacements=True):
                    return 0
            if self.photo_upload.get("action") == "failed":
                raise PimAutomationError(self.photo_upload.get("error") or "Product photo inspection failed")
        image_input = self._image_group_input(group)
        self._assert_bound_product()
        before_count = len(self._product_photo_cards()) if group == "product" else 0
        image_input.send_keys("\n".join(files))
        if group == "product":
            self.photo_upload["submitted_photos"] = self.photo_upload.get("submitted_photos", 0) + len(files)
            self._wait_for_product_photos(before_count, len(files))
        return len(files)

    def upload_product_images(self, paths: Iterable[str], *, skip_if_present: bool = True) -> int:
        return self._upload_images_to_group(
            paths,
            "product",
            skip_if_present=skip_if_present,
        )
