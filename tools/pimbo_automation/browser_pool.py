"""Non-UI browser pool, task queue, and claim/lock primitives for parallel PIMBO runs."""

from __future__ import annotations

import inspect
import threading
from contextlib import contextmanager
from pathlib import Path

from .workflow import SupplierUploadWorkflow, normalize_sku


class PimboBrowserPool:
    """Borrow the app browser; create and close only the additional sessions."""

    def __init__(self, main, count, *, log, stopped, manager_factory=None):
        self.main, self.count = main, count
        self.log, self.stopped = log, stopped
        self.manager_factory = manager_factory
        self.manager = None
        self.drivers = ()
        self._preserved = set()

    def __enter__(self):
        if self.main.driver is None:
            raise RuntimeError("Connect to Pimbo before starting the run")
        self.drivers = (self.main.driver,)
        if self.count <= 1 or self.stopped():
            return self
        from Config.LoginConfig.LoginHandler import LoginHandler
        from Managers.BrowserSessionManager import BrowserSessionManager
        from Managers.PimboProductEditor import PIMBO_LOGIN_URL

        credentials = getattr(self.main, "credential_manager", None)
        email, password = (
            credentials.get_saved_credentials() if credentials else ("", "")
        )
        if not email or not password:
            raise RuntimeError(
                "Saved Pimbo sign-in is unavailable. Sign in again or choose 1 browser."
            )
        browser_type = str(
            self.main.settings.get("browser_choice", "Chrome") or "Chrome"
        ).capitalize()
        factory = self.manager_factory or BrowserSessionManager
        self.manager = factory(
            browser_type=browser_type,
            pool_size=self.count - 1,
            logger=getattr(self.main, "logger", None),
        )

        def initialize(driver):
            if self.stopped():
                return False
            self.log("Signing in an additional Pimbo browser…")
            driver.get(PIMBO_LOGIN_URL)
            handler = LoginHandler(
                driver, credentials, logger=getattr(self.main, "logger", None)
            )
            return handler.attempt_login(
                email, password, cancel_callback=self.stopped
            )

        self.manager.set_session_initializer(initialize)
        try:
            if not self.manager.initialize_pool():
                if self.stopped():
                    return self
                raise RuntimeError(
                    "Could not open and sign in all requested Pimbo browsers. No parallel products were started."
                )
            self.drivers += tuple(session.driver for session in self.manager.sessions)
            self.log(f"Using {len(self.drivers)} Pimbo browsers")
            return self
        except BaseException:
            self.close()
            raise

    def preserve(self, driver):
        self._preserved.add(id(driver))
        self.log(
            "An unsafe browser was left open for review; no further products will start."
        )

    def close(self):
        if self.manager is not None:
            for session in self.manager.sessions:
                if id(session.driver) in self._preserved:
                    session.driver = None  # Leave this window open for manual recovery.
            self.manager.shutdown_all()
            self.manager = None

    def __exit__(self, *_args):
        self.close()


class PublicBrowserPool(PimboBrowserPool):
    """Browser pool that supports unauthenticated public collection sessions."""

    supplier_label = "supplier"

    def __init__(self, *args, public=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.public = public

    def __enter__(self):
        if not self.public:
            return super().__enter__()
        if self.main.driver is None:
            raise RuntimeError(
                f"Connect a browser before starting {self.supplier_label} collection"
            )
        self.drivers = (self.main.driver,)
        if self.count <= 1 or self.stopped():
            return self
        from Managers.BrowserSessionManager import BrowserSessionManager

        settings = getattr(self.main, "settings", None)
        browser = settings.get("browser_choice", "Chrome") if settings else "Chrome"
        factory = self.manager_factory or BrowserSessionManager
        self.manager = factory(
            browser_type=str(browser or "Chrome").capitalize(),
            pool_size=self.count - 1,
            logger=getattr(self.main, "logger", None),
        )
        self.manager.set_session_initializer(lambda _driver: not self.stopped())
        try:
            if not self.manager.initialize_pool():
                if self.stopped():
                    return self
                raise RuntimeError(
                    f"Could not open all requested {self.supplier_label} browsers"
                )
            self.drivers += tuple(session.driver for session in self.manager.sessions)
            self.log(f"Using {len(self.drivers)} {self.supplier_label} browsers")
            return self
        except BaseException:
            self.close()
            raise


def driver_service(factory, driver):
    """Bind one service per driver, retaining zero-argument factory compatibility."""
    try:
        inspect.signature(factory).bind(driver)
    except TypeError:
        service = factory()
        if hasattr(service, "pimbo_driver"):
            service.pimbo_driver = driver
    else:
        service = factory(driver)
    return service


class BrowserTaskQueue:
    def __init__(self, tasks, stopped, *, thread_prefix: str = "Pimbo-Worker"):
        self.tasks = list(tasks)
        self.stopped = stopped
        self.thread_prefix = thread_prefix
        self.fatal = threading.Event()
        self.lock = threading.Lock()
        self.index = 0
        self.errors = []

    def is_cancelled(self):
        return self.fatal.is_set() or self.stopped()

    def run(self, drivers, execute):
        def work(number, driver):
            while True:
                with self.lock:
                    if self.is_cancelled() or self.index >= len(self.tasks):
                        return
                    task = self.tasks[self.index]
                    self.index += 1
                try:
                    execute(number, driver, task)
                except Exception as error:
                    with self.lock:
                        self.errors.append(str(error))
                        self.fatal.set()
                    return

        threads = [
            threading.Thread(
                target=work,
                args=(index + 1, driver),
                name=f"{self.thread_prefix}-{index + 1}",
            )
            for index, driver in enumerate(drivers)
        ]
        started = []
        try:
            for thread in threads:
                thread.start()
                started.append(thread)
        except Exception:
            self.fatal.set()
            raise
        finally:
            for thread in started:
                thread.join()


class ProductClaims:
    def __init__(self, initial=()):
        self.lock = threading.Lock()
        self.owners = {value: None for value in initial if value}

    def claim(self, product_id, owner):
        if not product_id:
            raise RuntimeError("A parallel product has no verified Pimbo ID")
        with self.lock:
            if product_id in self.owners:
                return self.owners[product_id] == owner
            self.owners[product_id] = owner
            return True


class PackageLocks:
    """Serialize writes when multiple inputs resolve to the same local package folder."""

    def __init__(self):
        self.lock = threading.Lock()
        self.packages = {}

    @contextmanager
    def hold(self, folder):
        key = str(Path(folder).resolve()).casefold()
        with self.lock:
            lock = self.packages.setdefault(key, threading.Lock())
        with lock:
            yield


def grouped_indexes(items, resources):
    """Group item indexes that share any non-empty resource key via union-find."""
    parents, seen = list(range(len(items))), {}

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for index, item in enumerate(items):
        for kind, value in resources(item):
            if not value:
                continue
            key = kind, value
            if key in seen:
                parents[root(index)] = root(seen[key])
            seen[key] = index
    groups = {}
    for index in range(len(items)):
        groups.setdefault(root(index), []).append(index)
    return tuple(tuple(group) for group in groups.values())


def upload_tasks(matches):
    """Keep overlapping Pimbo identities, SKU aliases and package files in one task."""
    parents = list(range(len(matches)))
    seen = {}

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for index, match in enumerate(matches):
        product_id = match.pimbo_product_id or SupplierUploadWorkflow._pimbo_product_id(
            match.pimbo_product_url
        )
        resources = [("sku", normalize_sku(match.sku))]
        if product_id:
            resources.append(("product", product_id))
        if match.local_folder:
            resources.append(
                ("package", str(Path(match.local_folder).resolve()).casefold())
            )
        for resource in resources:
            if resource in seen:
                parents[root(index)] = root(seen[resource])
            else:
                seen[resource] = index
    groups = {}
    for index, match in enumerate(matches):
        groups.setdefault(root(index), []).append(match)
    return tuple(groups.items())
