import logging
import os
import requests
from selenium import webdriver
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.firefox.service import Service as FirefoxService
from selenium.webdriver.edge.service import Service as EdgeService
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.firefox.options import Options as FirefoxOptions
from selenium.webdriver.edge.options import Options as EdgeOptions
from webdriver_manager.chrome import ChromeDriverManager
from webdriver_manager.firefox import GeckoDriverManager
from webdriver_manager.microsoft import EdgeChromiumDriverManager

_logger = logging.getLogger(__name__)


class InternetChecker:
    @staticmethod
    def check_connection(url='https://www.google.com/generate_204'):
        try:
            requests.get(url, timeout=5)
            return True
        except requests.RequestException:
            return False


class BrowserManager:
    def __init__(self, logger=None):
        self.internet_checker = InternetChecker()
        self.logger = logger

    def _log_error(self, message: str, exc: Exception) -> None:
        if self.logger is not None and hasattr(self.logger, "error"):
            try:
                self.logger.error("BrowserManager", message, exception=exc)
                return
            except Exception:
                pass
        _logger.exception("%s: %s", message, exc)

    def setup_browser(self, browser_choice, retry_callback, cancel_callback=None):
        """Setup browser.

        This project is GUI-only. `retry_callback` must be provided and should
        return True to retry (when offline) or False to cancel.  Login workers
        can pass ``cancel_callback`` so application shutdown does not have to
        wait for another retry or browser-launch step.
        """
        if retry_callback is None:
            raise ValueError("retry_callback is required")
        cancelled = cancel_callback or (lambda: False)
        while True:
            if cancelled():
                return None
            if not self.internet_checker.check_connection():
                if cancelled():
                    return None
                if not retry_callback():
                    return None
                continue

            try:
                if cancelled():
                    return None
                browser_choice = browser_choice.lower()
                if browser_choice == "chrome":
                    driver = self._setup_chrome()
                elif browser_choice == "firefox":
                    driver = self._setup_firefox()
                elif browser_choice == "edge":
                    driver = self._setup_edge()
                else:
                    raise ValueError(f"Unsupported browser_choice: {browser_choice}")
                if cancelled():
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    return None
                return driver
            except Exception as e:
                self._log_error(f"Error setting up {browser_choice} browser", e)
                return None

    def _setup_chrome(self):
        options = ChromeOptions()
        options.add_experimental_option('excludeSwitches', ['enable-logging'])
        return webdriver.Chrome(
            service=ChromeService(ChromeDriverManager().install()),
            options=options
        )

    def _setup_firefox(self):
        options = FirefoxOptions()
        options.set_preference('browser.log.file', os.devnull)
        return webdriver.Firefox(
            service=FirefoxService(GeckoDriverManager().install()),
            options=options
        )

    def _setup_edge(self):
        options = EdgeOptions()
        options.use_chromium = True
        options.add_experimental_option('excludeSwitches', ['enable-logging'])
        return webdriver.Edge(
            service=EdgeService(EdgeChromiumDriverManager().install()),
            options=options
        )

