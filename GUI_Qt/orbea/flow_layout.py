"""Keep Fluent flow layouts safe while Qt tears down their widget items."""
from qfluentwidgets import FlowLayout as _FluentFlowLayout
from shiboken6 import isValid


class FlowLayout(_FluentFlowLayout):
    def _prune_deleted_items(self):
        # Qt can destroy a QWidgetItem before the layout's parent receives its
        # final style/ParentChange events. Fluent retains Python wrappers in
        # _items and otherwise dereferences those deleted C++ objects here.
        if not hasattr(self, '_items'):
            return
        self._items[:] = [item for item in self._items if isValid(item)
                          and (item.widget() is None or isValid(item.widget()))]

    def eventFilter(self, obj, event):
        self._prune_deleted_items()
        return super().eventFilter(obj, event)

    def _doLayout(self, rect, move):
        self._prune_deleted_items()
        return super()._doLayout(rect, move)

    def minimumSize(self):
        self._prune_deleted_items()
        return super().minimumSize()

    def count(self):
        self._prune_deleted_items()
        return super().count()

    def itemAt(self, index):
        self._prune_deleted_items()
        return super().itemAt(index)
