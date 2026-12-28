#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RUIDENT station settings dialog — PySide6

Demo run:  python station_settings.py

Embedding:
    dlg = StationSettingsDialog(self)
    dlg.applied.connect(self.on_settings_applied)
    dlg.exec()

Notes on the port from PyQt5:
- imports come from PySide6, signals use Signal instead of pyqtSignal;
- QRegExp/QRegExpValidator are replaced by QRegularExpression/QRegularExpressionValidator
  (QRegExp no longer exists in Qt6);
- exec_() -> exec();
- enums are referenced in fully qualified form (Qt.AlignmentFlag.*,
  QDateTimeEdit.ButtonSymbols.*) so they do not depend on the compatibility mode.

UI text is English. Storage keys are left untouched (station/*, race/*, chip/*,
...): they are identifiers in QSettings, and renaming them would orphan the
settings already saved on disk. The old zup/* keys are still migrated to
chip/* on the first opening of the window (see migrate_legacy_keys()).

The device name is written RUIDENT throughout. Only the QSettings organisation
constant ORG keeps the old spelling RUIDENT: it is the storage identity of the
application, not a caption.
"""

from __future__ import annotations

import sys
from typing import Any, Dict, List

from PySide6.QtCore import QDateTime, QRegularExpression, QSettings, Qt, Signal
from PySide6.QtSerialPort import QSerialPort, QSerialPortInfo
from PySide6.QtGui import QIntValidator, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication,
    QDateTimeEdit,
    QComboBox,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# Storage identity of the application in QSettings (registry key on Windows,
# ~/.config/RUIDENT/StationConfig.conf on Linux). Kept as it was: it is not
# visible text, and renaming it would orphan the settings already saved.
ORG = "RUIDENT"
APP = "StationConfig"

# Single source of defaults: used both for loading and for resetting.
DEFAULTS: Dict[str, str] = {
    "station/no": "1",
    "station/no_suffix": "0",
    "race/hours": "12",
    "race/minutes": "0",
    "chip/time": "0",
    "chip/time_tenths": "0",
    "chip/freq": "0",
    "chip/freq_step": "0",
    "beep/duration": "0",
    "beep/pause": "0",
    "subch/rx": "0",
    "subch/rx_step": "0",
    "subch/sync": "0",
    "subch/sync_step": "0",
    "chip/no": "0",
    "chip/battery": "0.0",
    "supply/voltage": "0.0",
}

# ---------------------------------------------------------------------------
# Description of the sketch blocks. row/col is the position in the 3 x 5 grid,
# exactly as on the drawing.
# fields: ("int", width) — integer field, ("dec", width) — decimal field,
#         ("date",) / ("time",) — read-only readings from the device and the PC.
# ---------------------------------------------------------------------------
PARAMS: List[Dict[str, Any]] = [
    dict(
        row=0, col=0, title="Station\nnumber",
        keys=["station/no", "station/no_suffix"], fields=[("int", 3), ("int", 3)],
        help="Station number in the competition network. The second field is the "
             "number suffix used when one station serves several sensors.",
    ),
    dict(
        row=0, col=1, title="Date and time\nin the station",
        keys=["device/date", "device/time"], fields=[("date",), ("time",)], readonly=True,
        help="Current date and time by the station's own clock. "
             "Read-only — they change only on a synchronization command.",
    ),
    dict(
        row=0, col=2, title="Date and time\non the computer",
        keys=["pc/date", "pc/time"], fields=[("date",), ("time",)], readonly=True,
        help="Current date and time of the computer the station is compared against.",
    ),
    dict(
        row=1, col=0, title="Race duration,\nhours:minutes",
        keys=["race/hours", "race/minutes"], fields=[("int", 3), ("int", 2)], help_side=True,
        help="Expected race duration. The station uses it to watch its own run time "
             "and to warn about a low battery.",
    ),
    dict(
        row=1, col=1, title="CHIP time",
        keys=["chip/time", "chip/time_tenths"], fields=[("int", 3), ("int", 3)], help_side=True,
        help="CHIP trigger time.",
    ),
    dict(
        row=1, col=2, title="CHIP sound frequency",
        keys=["chip/freq", "chip/freq_step"], fields=[("int", 4), ("int", 3)], help_side=True,
        help="Frequency of the CHIP sound signal and the step of its change.",
    ),
    dict(
        row=2, col=0, title="Beeper\nduration",
        keys=["beep/duration", "beep/pause"], fields=[("int", 3), ("int", 3)], help_side=True,
        help="Beeper on time and the pause between signals, ms.",
    ),
    dict(
        row=2, col=1, title="Receive\nsubchannel grid",
        keys=["subch/rx", "subch/rx_step"], fields=[("int", 3), ("int", 3)],
        help_side=True, round_button=True,
        help="Receive subchannel grid. The round button on the right "
             "re-reads the grid from the station.",
    ),
    dict(
        row=2, col=2, title="Sync\nsubchannel grid",
        keys=["subch/sync", "subch/sync_step"], fields=[("int", 3), ("int", 3)],
        help_side=True, round_button=True,
        help="Synchronization subchannel grid. The round button on the right "
             "re-reads the grid from the station.",
    ),
    dict(
        row=3, col=0, title="CHIP\nnumber",
        keys=["chip/no"], fields=[("int", 4)],
        help="CHIP number assigned to the station.",
    ),
    dict(
        row=3, col=1, title="CHIP battery\nvoltage",
        keys=["chip/battery"], fields=[("dec", 6)],
        help="CHIP battery voltage, V.",
    ),
    dict(
        row=3, col=2, special="sync_button",
    ),
    dict(
        row=4, col=0, col_span=2, title="Station battery\nvoltage",
        keys=["supply/voltage"], fields=[("dec", 8)], help_side=True,
        help="Station battery voltage, V.",
    ),
]


def _as_int(value: Any, fallback: int = 0) -> int:
    """QSettings stores everything as a string in INI files — convert safely."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return fallback


def _as_float(value: Any, fallback: float = 0.0) -> float:
    try:
        return float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return fallback


class HelpButton(QToolButton):
    """Small square “?” button next to a settings block."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText("?")
        self._text = text
        self.setFixedSize(18, 18)
        self.setCursor(Qt.CursorShape.WhatsThisCursor)
        self.setToolTip(text)
        self.setObjectName("helpButton")
        self.clicked.connect(self._show)

    def _show(self) -> None:
        QMessageBox.information(self.window(), "Help", self._text)


class RoundButton(QToolButton):
    """Round indicator button from the sketch (drawn as a circle with a dot)."""

    def __init__(self, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText("◉")
        self.setFixedSize(22, 22)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("roundButton")


class ParamBlock(QWidget):
    """Title + input fields + “?” + (optionally) a round button."""

    helpRequested = Signal(str)
    roundClicked = Signal(str)

    def __init__(self, spec: Dict[str, Any], settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.settings = settings
        self.widgets: Dict[str, QWidget] = {}

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        box = QGroupBox()
        box.setTitle("")  # frame-only group box, as on the sketch
        inner = QVBoxLayout(box)
        inner.setContentsMargins(8, 6, 8, 8)
        inner.setSpacing(6)

        title = QLabel(spec["title"])
        # Titles carry their own explicit line breaks (see PARAMS), so wrapping is
        # off: with word wrap on, a label nested in a group box inside a grid can
        # be given the height of a single line, and the text then covers the
        # input row below it. A fixed height computed from the line count keeps
        # the label and the fields apart.
        title.setWordWrap(False)
        title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        lines = spec["title"].count("\n") + 1
        title.setMinimumHeight(title.fontMetrics().lineSpacing() * lines + 2)
        inner.addWidget(title)

        row = QHBoxLayout()
        row.setSpacing(4)
        for kind, *rest in spec["fields"]:
            widget = self._make_field(kind, rest[0] if rest else 0)
            key = spec["keys"][len(self.widgets)]
            self.widgets[key] = widget
            row.addWidget(widget, 1)
        row.addStretch(0)

        if not spec.get("readonly"):
            row.addWidget(HelpButton(spec["help"], self))

        if spec.get("round_button"):
            rb = RoundButton(spec["help"], self)
            rb.clicked.connect(lambda _=False, k=spec["keys"][0]: self.roundClicked.emit(k))
            row.addWidget(rb)

        inner.addLayout(row)
        outer.addWidget(box, 1)
        self.box = box

    # -- field factory -----------------------------------------------------
    def _make_field(self, kind: str, width: int) -> QWidget:
        readonly = bool(self.spec.get("readonly"))
        if kind == "date":
            w = QDateTimeEdit()
            w.setDisplayFormat("dd.MM.yyyy")
            w.setCalendarPopup(True)
            w.setReadOnly(True)
            w.setButtonSymbols(QDateTimeEdit.ButtonSymbols.NoButtons)
            w.setToolTip(self.spec.get("help", ""))
            return w
        if kind == "time":
            w = QDateTimeEdit()
            w.setDisplayFormat("HH:mm:ss")
            w.setReadOnly(True)
            w.setButtonSymbols(QDateTimeEdit.ButtonSymbols.NoButtons)
            w.setToolTip(self.spec.get("help", ""))
            return w

        w = QLineEdit()
        w.setMaxLength(max(width + 4, 8))
        if kind == "int":
            w.setValidator(QIntValidator(0, 999999, w))
            w.setAlignment(Qt.AlignmentFlag.AlignRight)
            w.setFixedWidth(28 + width * 10)
        else:  # dec
            w.setValidator(
                QRegularExpressionValidator(QRegularExpression(r"^\d{0,4}([.,]\d{0,3})?$"), w)
            )
            w.setAlignment(Qt.AlignmentFlag.AlignRight)
            w.setFixedWidth(28 + width * 9)
        if readonly:
            w.setReadOnly(True)
        w.setToolTip(self.spec.get("help", ""))
        return w

    # -- data --------------------------------------------------------------
    def load(self) -> None:
        for key, widget in self.widgets.items():
            if isinstance(widget, QDateTimeEdit):
                continue
            widget.setText(str(self.settings.value(key, DEFAULTS.get(key, ""))))

    def save(self, out: Dict[str, str]) -> None:
        for key, widget in self.widgets.items():
            if isinstance(widget, QDateTimeEdit):
                continue
            out[key] = widget.text().strip()

    def set_defaults(self) -> None:
        for key, widget in self.widgets.items():
            if isinstance(widget, QDateTimeEdit):
                continue
            widget.setText(DEFAULTS.get(key, ""))

    def set_device_datetime(self, dt: QDateTime) -> None:
        keys = self.spec["keys"]
        if keys[0] not in self.widgets:
            return
        self.widgets[keys[0]].setDateTime(dt)
        self.widgets[keys[1]].setDateTime(dt)


class StationSettingsDialog(QDialog):
    """The “RUIDENT station settings” window."""

    applied = Signal(dict)

    def __init__(self, parent: QWidget | None = None, settings: QSettings | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("RUIDENT station settings")
        self.settings = settings or QSettings(ORG, APP)
        self.blocks: List[ParamBlock] = []
        self._sync_button: QPushButton | None = None
        self.serial_port: QSerialPort | None = None

        self._build_ui()
        self.load()
        self.refresh_clock()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Station header
        brand = QLabel("RUIDENT")
        brand.setObjectName("brandLabel")
        brand.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(brand)

        # Serial number — read-only. The caption is a label inside the frame and
        # not the QGroupBox title: when a border is set through the style sheet,
        # Qt draws the group box title on the top frame line without reserving
        # height for it in the layout, and the caption lands on top of the
        # field. A caption label plus an explicit height, as in ParamBlock,
        # keeps the caption and the field apart.
        serial_box = QGroupBox()
        serial_outer = QVBoxLayout(serial_box)
        serial_outer.setContentsMargins(8, 6, 8, 8)
        serial_outer.setSpacing(6)

        serial_caption = QLabel("Serial number (read-only)")
        serial_caption.setWordWrap(False)
        serial_caption.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        serial_caption.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        serial_caption.setMinimumHeight(serial_caption.fontMetrics().lineSpacing() + 2)
        serial_outer.addWidget(serial_caption)

        serial_row = QHBoxLayout()
        serial_row.setSpacing(4)
        self.serial_edit = QLineEdit(str(self.settings.value("device/serial", "")))
        self.serial_edit.setReadOnly(True)
        self.serial_edit.setPlaceholderText("not detected")
        self.serial_edit.setMaximumWidth(320)
        serial_row.addWidget(self.serial_edit)
        serial_row.addStretch(1)
        serial_outer.addLayout(serial_row)

        root.addWidget(serial_box)

        # Serial connection controls and communication log
        connection_box = QGroupBox("Serial connection")
        connection_layout = QVBoxLayout(connection_box)
        # Reserve space below the QGroupBox title so it cannot collide with
        # the first row on platforms/styles with larger group-box captions.
        connection_layout.setContentsMargins(10, 24, 10, 10)
        connection_layout.setSpacing(8)

        port_row = QHBoxLayout()
        port_row.setContentsMargins(0, 0, 0, 0)
        port_row.setSpacing(8)
        port_label = QLabel("COM port:")
        port_label.setMinimumWidth(62)
        port_row.addWidget(port_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(180)
        port_row.addWidget(self.port_combo, 1)

        self.refresh_ports_button = QPushButton("Refresh")
        self.refresh_ports_button.clicked.connect(self.refresh_ports)
        port_row.addWidget(self.refresh_ports_button)

        self.connect_button = QPushButton("Connect")
        self.connect_button.setMinimumWidth(110)
        self.connect_button.clicked.connect(self.toggle_connection)
        port_row.addWidget(self.connect_button)
        connection_layout.addLayout(port_row)

        self.messages_edit = QTextEdit()
        self.messages_edit.setReadOnly(True)
        self.messages_edit.setPlaceholderText("Connection messages will appear here.")
        self.messages_edit.setMinimumHeight(100)
        self.messages_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        connection_layout.addWidget(self.messages_edit, 1)
        connection_box.setMinimumHeight(165)

        root.addWidget(connection_box)
        self.refresh_ports()

        # Grid of blocks
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        for col in range(3):
            grid.setColumnStretch(col, 1)

        for spec in PARAMS:
            if spec.get("special") == "sync_button":
                widget = self._make_sync_block()
                grid.addWidget(widget, spec["row"], spec["col"], 1, 1)
                continue
            block = ParamBlock(spec, self.settings, self)
            block.roundClicked.connect(self._on_round_clicked)
            self.blocks.append(block)
            grid.addWidget(block, spec["row"], spec["col"], 1, spec.get("col_span", 1))

        root.addLayout(grid)
        root.addStretch(1)

        # Bottom “Apply” button
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.apply_button = QPushButton("Apply")
        self.apply_button.setDefault(True)
        self.apply_button.setMinimumWidth(140)
        self.apply_button.clicked.connect(self.apply)
        bottom.addWidget(self.apply_button)
        bottom.addStretch(1)
        root.addLayout(bottom)

        # English labels are longer than the Russian ones, so keep a floor width.
        self.setMinimumWidth(860)

        self.setStyleSheet(
            """
            QGroupBox { border: 1px solid #b8b8b8; border-radius: 6px; }
            QLabel#brandLabel { font-size: 18px; font-weight: 600; letter-spacing: 2px; }
            QToolButton#helpButton { border: 1px solid #9a9a9a; border-radius: 3px; }
            QToolButton#roundButton { border: 1px solid #6a6a6a; border-radius: 11px; }
            """
        )

    def refresh_ports(self) -> None:
        current_port = self.port_combo.currentData() if hasattr(self, "port_combo") else None
        self.port_combo.clear()
        for port in QSerialPortInfo.availablePorts():
            description = port.description() or "Serial port"
            label = f"{port.portName()} — {description}"
            self.port_combo.addItem(label, port.portName())
        if current_port:
            index = self.port_combo.findData(current_port)
            if index >= 0:
                self.port_combo.setCurrentIndex(index)
        if self.port_combo.count() == 0:
            self.port_combo.addItem("No serial ports found", "")

    def log_message(self, message: str) -> None:
        self.messages_edit.append(message)

    def toggle_connection(self) -> None:
        if self.serial_port and self.serial_port.isOpen():
            self.serial_port.close()
            self.connect_button.setText("Connect")
            self.port_combo.setEnabled(True)
            self.refresh_ports_button.setEnabled(True)
            self.log_message("Disconnected.")
            return

        port_name = self.port_combo.currentData()
        if not port_name:
            self.log_message("No COM port selected.")
            return

        port = QSerialPort(self)
        port.setPortName(port_name)
        port.setBaudRate(QSerialPort.BaudRate.Baud9600)
        port.setDataBits(QSerialPort.DataBits.Data8)
        port.setParity(QSerialPort.Parity.NoParity)
        port.setStopBits(QSerialPort.StopBits.OneStop)
        port.setFlowControl(QSerialPort.FlowControl.NoFlowControl)

        if not port.open(QSerialPort.OpenModeFlag.ReadWrite):
            self.log_message(f"Connection failed on {port_name}: {port.errorString()}")
            port.deleteLater()
            return

        self.serial_port = port
        port.readyRead.connect(self.read_serial_data)
        port.errorOccurred.connect(self.on_serial_error)
        self.connect_button.setText("Disconnect")
        self.port_combo.setEnabled(False)
        self.refresh_ports_button.setEnabled(False)
        self.log_message(f"Connected to {port_name} at 9600 baud.")

    def read_serial_data(self) -> None:
        if not self.serial_port:
            return
        data = bytes(self.serial_port.readAll())
        if data:
            text = data.decode("utf-8", errors="replace").rstrip()
            self.log_message(text)

    def on_serial_error(self, error) -> None:
        if not self.serial_port or error == QSerialPort.SerialPortError.NoError:
            return
        self.log_message(f"Serial port error: {self.serial_port.errorString()}")
        if error == QSerialPort.SerialPortError.ResourceError:
            self.toggle_connection()

    def closeEvent(self, event) -> None:
        if self.serial_port and self.serial_port.isOpen():
            self.serial_port.close()
        super().closeEvent(event)

    def _make_sync_block(self) -> QWidget:
        box = QGroupBox()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(8, 6, 8, 8)
        self._sync_button = QPushButton("Start\nsynchronization")
        self._sync_button.setMinimumHeight(52)
        self._sync_button.setToolTip("Send the computer date and time to the station.")
        self._sync_button.clicked.connect(self.sync_time)
        row = QHBoxLayout()
        row.addWidget(self._sync_button, 1)
        row.addWidget(HelpButton(
            "Button from the sketch (labelled “Button” on the drawing). Sends the "
            "current computer date and time to the station and re-reads the readings.", self))
        lay.addLayout(row)
        return box

    # -- behaviour ---------------------------------------------------------
    def _on_round_clicked(self, key: str) -> None:
        QMessageBox.information(
            self, "Subchannel grid",
            f"Re-read the subchannel grid from the station ({key}).\n"
            "The demo version performs no exchange with the station.",
        )

    def refresh_clock(self) -> None:
        device_dt = QDateTime.currentDateTime()
        for block in self.blocks:
            if block.spec["keys"][0] == "device/date":
                block.set_device_datetime(device_dt)
            elif block.spec["keys"][0] == "pc/date":
                block.set_device_datetime(QDateTime.currentDateTime())

    def sync_time(self) -> None:
        self.refresh_clock()

    def load(self) -> None:
        for block in self.blocks:
            block.load()
        self.refresh_clock()

    def values(self) -> Dict[str, str]:
        out: Dict[str, str] = {"device/serial": self.serial_edit.text()}
        for block in self.blocks:
            block.save(out)
        return out

    def apply(self) -> None:
        data = self.values()
        for key, value in data.items():
            self.settings.setValue(key, value)
        self.settings.sync()
        self.applied.emit(data)

    def set_defaults(self) -> None:
        for block in self.blocks:
            block.set_defaults()

    def accept(self) -> None:
        # Write before closing: “OK” and “Apply” store the same way.
        self.apply()
        super().accept()


class MainWindow(QMainWindow):
    """Tiny application used to test the dialog."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("RUIDENT station — demo")
        self.resize(960, 640)
        central = QWidget()
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)
        self.info = QLabel("Settings have not been applied.")
        self.info.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.info)
        btn = QPushButton("Station settings…")
        btn.clicked.connect(self.open_settings)
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)

    def open_settings(self) -> None:
        dlg = StationSettingsDialog(self)
        dlg.applied.connect(self.on_applied)
        dlg.exec()

    def on_applied(self, data: Dict[str, str]) -> None:
        pairs = ", ".join(f"{k}={v}" for k, v in sorted(data.items()) if v != "")
        self.info.setText("Applied:\n" + pairs.replace(", ", "\n"))


def main() -> int:
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
