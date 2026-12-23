"""Real-Qt test for VideoGraphicsView mouse forwarding.

KVMTestBase mocks every Qt widget, which cannot exercise the actual
QGraphicsView event dispatch. This test therefore imports the real
``kvm_serial.kvm`` module, drives the view with synthetic Qt mouse events,
and removes the imported modules afterwards so mocked tests stay isolated.
"""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtWidgets import QApplication, QGraphicsScene


def _cleanup_imported_modules():
    for name in ("kvm_serial.kvm", "kvm_serial.backend.video"):
        sys.modules.pop(name, None)
        parent_name, _, child = name.rpartition(".")
        parent = sys.modules.get(parent_name)
        if parent is not None and child in vars(parent):
            delattr(parent, child)


class TestVideoGraphicsViewDoubleClick(unittest.TestCase):
    def test_double_click_emits_second_press(self):
        app = QApplication.instance() or QApplication([])
        from kvm_serial.kvm import VideoGraphicsView

        view = None
        try:
            view = VideoGraphicsView(QGraphicsScene())
            view.resize(200, 200)
            view.show()
            app.processEvents()

            signals = []
            view.mousePressed.connect(
                lambda x, y, button, down: signals.append(("pressed", button, down))
            )
            view.mouseReleased.connect(
                lambda x, y, button, down: signals.append(("released", button, down))
            )

            viewport = view.viewport()
            pos = QPointF(100, 100)
            global_pos = QPointF(viewport.mapToGlobal(QPoint(100, 100)))

            def send(event_type, button, buttons):
                event = QMouseEvent(event_type, pos, global_pos, button, buttons, Qt.NoModifier)
                app.sendEvent(viewport, event)
                app.processEvents()

            send(QEvent.MouseButtonPress, Qt.LeftButton, Qt.LeftButton)
            send(QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)
            send(QEvent.MouseButtonDblClick, Qt.LeftButton, Qt.LeftButton)
            send(QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)

            self.assertEqual(
                signals,
                [
                    ("pressed", Qt.LeftButton, True),
                    ("released", Qt.LeftButton, False),
                    ("pressed", Qt.LeftButton, True),
                    ("released", Qt.LeftButton, False),
                ],
            )
        finally:
            if view is not None:
                view.close()
                view.deleteLater()
                app.processEvents()
            _cleanup_imported_modules()


if __name__ == "__main__":
    unittest.main(verbosity=2)
