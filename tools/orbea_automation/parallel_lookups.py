"""Model-code lookup queues with one owner per public browser and build."""
from __future__ import annotations

from copy import deepcopy
import re
import threading

from .checkpoint import RunCheckpoint, utc_now
from .configurations import configuration_search_key, model_search_query
from .models import OrbeaDownloadSessionError, RunCancelled
from .parallel_downloads import _QueueToken
from .report import write_report
from .website import WEBSITE_LOOKUP_VERSION, template_code


def query_key(row):
    return template_code(row.get("sku", "")) or "row:" + str(row["row_key"])


def lookup_done(row):
    return row.get("website_lookup_status") == "done" and row.get("website_lookup_version") == WEBSITE_LOOKUP_VERSION


def lookup_groups(rows, *, pending_only=False):
    """Share a TTCC and its complete build/year, never just a bike family."""
    parents = list(range(len(rows)))
    owners = {}

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for index, row in enumerate(rows):
        resources = [("code", query_key(row))]
        name = model_search_query(row.get("title", ""))
        if name:
            year = re.search(r"\b(?:19|20)\d{2}\b", row.get("title", ""))
            resources.append(("build", configuration_search_key(name), year.group() if year else ""))
        for resource in resources:
            if resource in owners:
                parents[root(index)] = root(owners[resource])
            owners[resource] = index
    groups = {}
    for index, row in enumerate(rows):
        groups.setdefault(root(index), []).append(row)
    return tuple(tuple(group) for group in groups.values()
                 if not pending_only or any(not lookup_done(row) for row in group))


class _LookupView(RunCheckpoint):
    def __init__(self, owner, rows):
        with owner.lock:
            super().__init__(owner.checkpoint.path, deepcopy(owner.checkpoint.data), resumed=owner.checkpoint.resumed)
        self.owner = owner
        self.keys = {row["row_key"] for row in rows}

    def save(self):
        with self.owner.lock:
            target = {row["row_key"]: row for row in self.owner.checkpoint.results}
            for row in self.results:
                if row.get("row_key") in self.keys:
                    original = target[row["row_key"]]
                    original.clear()
                    original.update(deepcopy(row))
            if self.owner.regions:
                self.owner.checkpoint.data["orbea_regions"] = list(self.owner.regions)
            self.owner.checkpoint.save()


class _LookupProgress:
    def __init__(self, owner, number, view, rows):
        self.owner, self.number, self.view = owner, number, view
        by_key = {row["row_key"]: row for row in view.results}
        self.rows = [by_key[row["row_key"]] for row in rows]

    def emit(self, _stage, current, _total, message=""):
        with self.owner.lock:
            before = len(self.owner.checked)
            for row in self.rows[:current]:
                if lookup_done(row) or row.get("website_lookup_status") == "error":
                    self.owner.checked.add(query_key(row))
            if len(self.owner.checked) != before:
                write_report(self.owner.checkpoint)
            self.owner.progress(self.number, message)


class _ReviewProgress:
    def __init__(self, owner):
        self.owner = owner

    def emit(self, _stage, _current, _total, message=""):
        self.owner.progress(0, message)


_MAPPING_CACHES = ("_matches", "_configuration_matches", "_candidate_products", "_model_searches")
_ERROR_CACHES = ("_configuration_page_errors", "_model_search_errors")


class _LookupQueue:
    def __init__(self, service, website, config, checkpoint, reporter, token, log, rows, tasks, log_file, only_missing):
        self.service, self.website, self.config = service, website, config
        self.checkpoint, self.reporter, self.log, self.log_file = checkpoint, reporter, log, log_file
        self.rows, self.tasks, self.only_missing = rows, tasks, only_missing
        self.lock = threading.RLock()
        self.condition = threading.Condition(self.lock)
        self.fatal = threading.Event()
        self.token = _QueueToken(token, self.fatal)
        self.index = 0
        self.errors = []
        self.resources = [website]
        self.regions = tuple(getattr(website, "regions", ()) or ()) or None
        self.discovering = False
        self.region_error = None
        self.waiting = set()
        self.checked = {query_key(row) for row in rows if lookup_done(row)}
        self.total = len({query_key(row) for row in rows})

    def progress(self, number, message):
        with self.lock:
            prefix = f"[Orbea browser {number}] " if number else ""
            self.reporter.emit("website_access" if self.waiting else "website_lookup", len(self.checked),
                               self.total, prefix + message)

    def record_log(self, number, message):
        with self.lock:
            prefix = f"[Orbea browser {number}] " if number else ""
            line = prefix + message
            try:
                self.log_file.write(f"[{utc_now()}] {line}\n")
                self.log_file.flush()
            finally:
                self.service._log(self.log, line)

    def access_progress(self, number, waiting, message):
        with self.condition:
            if waiting:
                self.waiting.add(number)
            else:
                self.waiting.discard(number)
            self.checkpoint.set_phase("website_access" if self.waiting else "website_lookup")
            self.record_log(number, message)
            self.progress(number, message)
            self.condition.notify_all()

    def claim_resource(self, resource):
        with self.lock:
            if resource is self.service.pimbo_driver or any(resource is old for old in self.resources):
                raise OrbeaDownloadSessionError("Parallel Orbea lookups must have separate owned browser sessions")
            self.resources.append(resource)

    def seed_client(self, website):
        with self.lock:
            for name in _MAPPING_CACHES:
                if hasattr(website, name):
                    getattr(website, name).update(getattr(self.website, name, {}))
            for name in _ERROR_CACHES:
                if hasattr(website, name):
                    getattr(website, name).update({key: RuntimeError(str(value)) for key, value
                        in getattr(self.website, name, {}).items()})
            if hasattr(website, "_configuration_pages"):
                website._configuration_pages.update(getattr(self.website, "_configuration_pages", set()))
            if hasattr(website, "_configuration_attempts"):
                website._configuration_attempts.update({key: set(value) for key, value
                    in getattr(self.website, "_configuration_attempts", {}).items()})

    def publish_client(self, website):
        """Share only parsed lookup data; drivers and page HTML stay with owners."""
        with self.lock:
            for name in _MAPPING_CACHES:
                destination = getattr(self.website, name, None)
                if destination is not None:
                    for key, value in getattr(website, name, {}).items():
                        if name in {"_matches", "_configuration_matches"} and getattr(value, "entry", None):
                            destination[key] = value
                        else:
                            destination.setdefault(key, value)
            for name in _ERROR_CACHES:
                destination = getattr(self.website, name, None)
                if destination is not None:
                    for key, value in getattr(website, name, {}).items():
                        destination.setdefault(key, RuntimeError(str(value)))
            if hasattr(self.website, "_configuration_pages"):
                self.website._configuration_pages.update(getattr(website, "_configuration_pages", set()))
            if hasattr(self.website, "_configuration_attempts"):
                for key, value in getattr(website, "_configuration_attempts", {}).items():
                    self.website._configuration_attempts.setdefault(key, set()).update(value)
            if self.regions and hasattr(self.website, "regions"):
                self.website.regions = self.regions

    def install_region_discovery(self, website):
        original = getattr(website, "discover_regions", None)
        if not callable(original):
            return

        def discover():
            with self.condition:
                while self.discovering and self.regions is None and self.region_error is None:
                    self.service._check_cancelled(self.token)
                    self.condition.wait(0.1)
                self.service._check_cancelled(self.token)
                if self.region_error is not None:
                    raise self.region_error
                if self.regions is not None:
                    website.regions = self.regions
                    return self.regions
                self.discovering = True
            try:
                regions = tuple(original())
                if not regions:
                    raise RuntimeError("Orbea country/language discovery returned no sites")
            except BaseException as error:
                with self.condition:
                    self.region_error = error
                    self.discovering = False
                    self.condition.notify_all()
                raise
            with self.condition:
                self.regions = regions
                self.discovering = False
                self.condition.notify_all()
            return regions

        website.discover_regions = discover

    def next_task(self):
        with self.condition:
            while self.waiting and not self.token.is_cancelled():
                self.condition.wait(0.1)
            if self.token.is_cancelled() or self.index >= len(self.tasks):
                return None
            rows = self.tasks[self.index]
            self.index += 1
            return rows

    def work(self, number):
        from .service import OrbeaAutomationService
        from .website import OrbeaWebsiteClient
        child = OrbeaAutomationService(None, image_driver_factory=self.service.image_driver_factory,
            website_client_factory=self.service.website_client_factory)
        child._public_profile_slot = number
        child._public_driver_claim = self.claim_resource
        website, owns_website = None, False
        try:
            child._check_cancelled(self.token)
            factory = self.service.website_client_factory or OrbeaWebsiteClient
            website = factory(lambda: child._new_image_driver(self.config), self.token, self.config.navigation_timeout)
            self.claim_resource(website)
            owns_website = True
            child._website_client = website
            website.access_progress = lambda waiting, message: self.access_progress(number, waiting, message)
            self.install_region_discovery(website)
            while True:
                rows = self.next_task()
                if rows is None:
                    break
                self.seed_client(website)
                view = _LookupView(self, rows)
                try:
                    child._lookup_products_impl(website, view, _LookupProgress(self, number, view, rows), self.token,
                        lambda message: self.record_log(number, message), row_keys=view.keys, only_missing=self.only_missing)
                finally:
                    view.save()
                    self.publish_client(website)
                with self.lock:
                    write_report(self.checkpoint)
        except RunCancelled:
            if not self.token.is_cancelled():
                with self.lock:
                    self.errors.append(RunCancelled("An Orbea lookup browser stopped before completing its models"))
                    self.fatal.set()
        except BaseException as error:
            with self.lock:
                self.errors.append(error)
                self.fatal.set()
        finally:
            if owns_website:
                try:
                    website.close()
                except BaseException as error:
                    with self.lock:
                        self.errors.append(error)
                        self.fatal.set()
            with self.condition:
                self.waiting.discard(number)
                self.condition.notify_all()

    def run(self):
        count = min(self.config.download_browser_count, len(self.tasks))
        self.record_log(0, f"Checking {self.total} Orbea model codes with {count} browsers across {len(self.tasks)} independent build groups")
        threads = []
        try:
            for number in range(1, count + 1):
                thread = threading.Thread(target=self.work, args=(number,), name=f"Orbea-Lookup-{number}")
                thread.start()
                threads.append(thread)
        except BaseException as error:
            self.errors.append(error)
            self.fatal.set()
        finally:
            for thread in threads:
                thread.join()
        if self.errors:
            raise self.errors[0]
        self.service._check_cancelled(self.token)


def lookup_parallel(service, website, config, checkpoint, reporter, token, log, rows, tasks, *, only_missing=False):
    previous_progress = getattr(website, "lookup_progress", None)
    previous_driver = getattr(website, "_driver", None)
    # The coordinator normally has no driver yet. Release an earlier public
    # session before opening the selected number of owned worker browsers.
    if previous_driver is not None:
        website.close()
    checkpoint.data["website_lookup_completed"] = False
    checkpoint.set_phase("website_lookup")
    service._parallel_looking_up = True
    try:
        with (checkpoint.run_dir / "website-lookup.log").open("a", encoding="utf-8") as log_file:
            queue = _LookupQueue(service, website, config, checkpoint, reporter, token, log, rows, tasks, log_file, only_missing)
            if previous_driver is not None:
                queue.resources.append(previous_driver)
            queue.run()
            service._recover_lookup_products(website, checkpoint, _ReviewProgress(queue), token,
                lambda message: queue.record_log(0, message), rows)
            checkpoint.data["website_lookup_completed"] = not any(row.get("website_lookup_status") == "error" for row in rows)
            checkpoint.save()
            write_report(checkpoint)
            queue.progress(0, "Orbea model-code checks finished")
    finally:
        service._parallel_looking_up = False
        if hasattr(website, "lookup_progress"):
            website.lookup_progress = previous_progress
