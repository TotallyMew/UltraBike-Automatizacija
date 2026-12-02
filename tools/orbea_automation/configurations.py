"""Published model alternatives inside an Orbea product configurator.

Only the page's product and its explicitly selectable related products count.
Frame compatibility lists, stock text and recommendations are not SKU evidence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup

from .catalogue import model_key, normalize_code
from .parsing import _json_assignment

MODEL_CODE = re.compile(r"[A-Z][A-Z0-9]{3}TTCC")


@dataclass(frozen=True)
class ConfigurationModel:
    code: str
    name: str
    label: str
    product: dict[str, Any]
    default_code: str = ""


def published_configurations(page_html):
    soup = page_html if isinstance(page_html, BeautifulSoup) else BeautifulSoup(page_html, "html.parser")
    root = soup.select_one('#product-bike-detail[x-init]')
    if root is None:
        return ()
    product = _json_assignment(str(root.get("x-init") or ""), "product")
    if not isinstance(product, dict):
        return ()
    default = normalize_code(product.get("code"))
    if not MODEL_CODE.fullmatch(default):
        return ()
    selectors = {normalize_code(node.get("value")): str(node.get("data-label") or "").strip()
                 for node in root.select('input[name="model"][value]')
                 if str(node.get("id")) == "model_" + str(node.get("value"))}
    products = [product, *(item.get("product") for item in (product.get("related") or []) if isinstance(item, dict))]
    found = {}
    for item in products:
        if not isinstance(item, dict):
            continue
        code = normalize_code(item.get("code"))
        if not MODEL_CODE.fullmatch(code) or (code != default and code not in selectors):
            continue
        name = str(item.get("name") or product.get("name") or "").strip()
        model = ConfigurationModel(code, name, selectors.get(code, ""), item, default)
        if code in found and found[code].product != item:
            raise ValueError(f"Orbea publishes conflicting configurator data for {code}")
        found[code] = model
    return tuple(found.values())


def configuration_model(page_html, code):
    code = normalize_code(code)
    model = next((model for model in published_configurations(page_html) if model.code == code), None)
    if model is None:
        raise ValueError(f"The Orbea configurator does not publish selectable model {code}")
    return model


def configuration_specifications(model):
    groups = model.product.get("componentsGrouped")
    if not isinstance(groups, dict):
        return ""
    rows = []
    for components in groups.values():
        if not isinstance(components, dict):
            continue
        for label, value in components.items():
            if isinstance(value, str) and value.strip():
                text = BeautifulSoup(value, "html.parser").get_text(" ", strip=True)
                if text:
                    rows.append(f"{label}: {text}")
    return "\n".join(dict.fromkeys(rows))


def select_configuration(driver, code, *, timeout=25, check=lambda: None):
    """Select a published model before rendering geometry or Custom photos."""
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.common.exceptions import ElementClickInterceptedException
    code = normalize_code(code)
    if not MODEL_CODE.fullmatch(code):
        raise ValueError("Invalid Orbea model selection")
    def ready(_driver):
        check()
        return driver.find_elements(By.CSS_SELECTOR, '#product-bike-detail[x-init]') or False
    WebDriverWait(driver, timeout).until(ready)
    model = configuration_model(driver.page_source, code)
    controls = driver.find_elements(By.CSS_SELECTOR, f'#product-bike-detail input[name="model"][value="{code}"]')
    if not controls and model.code == model.default_code:
        return
    if not controls:
        raise ValueError(f"The model selector for {code} is unavailable")
    if not controls[0].is_selected():
        label = driver.find_element(By.CSS_SELECTOR, f'#product-bike-detail label[for="model_{code}"]')
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", label)
        try:
            label.click()
        except ElementClickInterceptedException:
            driver.execute_script("arguments[0].click();", label)
    def selected(_driver):
        check()
        controls = driver.find_elements(By.CSS_SELECTOR, f'#product-bike-detail input[name="model"][value="{code}"]')
        sizes = driver.find_elements(By.CSS_SELECTOR, f'#product-bike-detail input[id^="size_{code}_"]')
        return bool(controls and controls[0].is_selected() and (not sizes or any(item.is_displayed() for item in sizes)))
    WebDriverWait(driver, timeout).until(selected, message=f"Orbea did not retain model {code}")


def model_search_query(title):
    """Use the model name as a candidate locator; codes still prove a match."""
    title = re.sub(r"\s+", " ", str(title or "")).strip()
    if not re.match(r"^Orbea\s+", title, re.I):
        return ""
    title = re.sub(r"^Orbea\s+", "", title, flags=re.I)
    title = re.split(r"\s+[/|;]\s+|\b(?:19|20)\d{2}\b", title, maxsplit=1)[0].strip()
    # These values are model selectors, rather than part of the public name.
    title = re.sub(r"^(Rallon)\s+(?:442|450)(?:\s*mm)?\s+", r"\1 ", title, flags=re.I)
    title = re.sub(r'^(Onna)\s+(?:29|27[.,]5)(?:\s*["″])?\s+', r"\1 ", title, flags=re.I)
    # Pimbo titles can omit the year entirely. For these known builds the
    # build ends before the colour; never reduce Rallon to a family-only key.
    build = re.match(r'^(Rallon\s+(?:E10|E-TEAM|E-LTD|D-LTD|ENDURO|DH)|Onna\s+(?:20|40|50))(?=\s|$)', title, re.I)
    if build and (len(build.group()) == len(title) or re.match(
            r'^\s+(?:White Chic|Nickel|Aloha Green|Custom|Ivory White|Burning Red|Tanzanite)(?=\s|$)',
            title[build.end():], re.I)):
        title = build.group(1)
    return title[:100]


def configuration_search_key(name):
    """Compare the complete build name, including its trim, across page titles."""
    name = str(name or "").strip()
    if not name:
        return ""
    if not re.match(r"^Orbea\s+", name, re.I):
        name = "Orbea " + name
    return model_key(model_search_query(name))
