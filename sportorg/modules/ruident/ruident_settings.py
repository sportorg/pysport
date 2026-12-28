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

import hashlib
import re
import sys
from typing import Any, Dict, List

from PySide6.QtCore import QDateTime, QElapsedTimer, QRegularExpression, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QIntValidator, QRegularExpressionValidator
from PySide6.QtSerialPort import QSerialPort, QSerialPortInfo
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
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

# Serial line defaults (8N1, no flow control). Check the speed against the
# station documentation.
BAUD_RATES = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
DEFAULT_BAUD = 9600

# Serial number polling. The line ending and the reply format are assumptions:
# adjust SN_EOL and parse_serial_number() to the station protocol.
SN_REQUEST = "@G,SN"
SN_EOL = "\r\n"
SN_PERIOD_MS = 3000
SN_MAX_UNANSWERED = 3  # requests without a reply before disconnecting


# Confirmation: SN_CONFIRM followed by the start of the MD5 of the serial number.
SN_CONFIRM = "@G,EK,"  # Latin letters E and K
SN_HASH_LEN = 12  # hex characters sent; a full MD5 has 32


def confirm_command(serial: str) -> str:
    return SN_CONFIRM + hashlib.md5(serial.encode("ascii")).hexdigest()[:SN_HASH_LEN]


def parse_serial_number(line: str) -> str | None:
    """Return the serial number from a reply line, or None if there is none.

    Accepted forms: "@G,SN,12345", "SN=12345", "SN:12345" or a bare "12345".
    """
    match = re.fullmatch(r"(?:(?:@?[A-Z],)?SN[,=:]\s*)?([A-Za-z0-9-]*\d[A-Za-z0-9-]*)", line.strip())
    return match.group(1) if match else None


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


class PortDialog(QDialog):
    """Choice of the COM port and the baud rate."""

    def __init__(self, port: str, baud: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Select COM port")
        self.setMinimumWidth(420)

        self.port_box = QComboBox()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(lambda _=False: self.refresh_ports(self.port()))
        port_row = QHBoxLayout()
        port_row.addWidget(self.port_box, 1)
        port_row.addWidget(refresh)

        self.baud_box = QComboBox()
        for rate in BAUD_RATES:
            self.baud_box.addItem(str(rate), rate)
        index = self.baud_box.findData(baud)
        self.baud_box.setCurrentIndex(index if index >= 0 else BAUD_RATES.index(DEFAULT_BAUD))

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        form = QFormLayout(self)
        form.addRow("Port:", port_row)
        form.addRow("Baud rate:", self.baud_box)
        form.addRow(self.buttons)

        self.refresh_ports(port)

    def refresh_ports(self, preferred: str = "") -> None:
        self.port_box.clear()
        for info in sorted(QSerialPortInfo.availablePorts(), key=lambda i: (len(i.portName()), i.portName())):
            name = info.portName()
            text = f"{name} — {info.description()}" if info.description() else name
            self.port_box.addItem(text, name)
        index = self.port_box.findData(preferred)
        if index >= 0:
            self.port_box.setCurrentIndex(index)
        found = self.port_box.count() > 0
        if not found:
            self.port_box.setPlaceholderText("no ports found")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(found)

    def port(self) -> str:
        return self.port_box.currentData() or ""

    def baud(self) -> int:
        return self.baud_box.currentData()


class StationSettingsDialog(QDialog):
    """The “RUIDENT station settings” window."""

    applied = Signal(dict)

    def __init__(self, parent: QWidget | None = None, settings: QSettings | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("RUIDENT station settings")
        self.settings = settings or QSettings(ORG, APP)
        self.blocks: List[ParamBlock] = []
        self._sync_button: QPushButton | None = None

        self.port_name = str(self.settings.value("connection/port", ""))
        self.baud_rate = _as_int(self.settings.value("connection/baud", DEFAULT_BAUD), DEFAULT_BAUD)
        self.serial_port = QSerialPort(self)
        self.serial_port.readyRead.connect(self._on_ready_read)
        self.serial_port.errorOccurred.connect(self._on_port_error)

        self._rx_buffer = bytearray()
        self._unanswered = 0
        self.request_clock = QElapsedTimer()  # restarted by every command
        self._reply_ms = 0
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(SN_PERIOD_MS)
        self.poll_timer.timeout.connect(self.request_serial_number)
        # Takes a reply that arrives without a line ending: 200 ms of silence.
        self.rx_timer = QTimer(self)
        self.rx_timer.setSingleShot(True)
        self.rx_timer.setInterval(200)
        self.rx_timer.timeout.connect(self._flush_rx)

        self._build_ui()
        self._update_connection_ui()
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

        # Connection bar
        link = QHBoxLayout()
        self.port_button = QPushButton("Select port…")
        self.port_button.clicked.connect(lambda _=False: self.select_port())
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(lambda _=False: self.toggle_connection())
        self.link_label = QLabel()
        link.addWidget(self.port_button)
        link.addWidget(self.connect_button)
        link.addWidget(self.link_label)
        link.addStretch(1)
        root.addLayout(link)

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

        # Message area
        root.addWidget(QLabel("Messages"))
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(1000)  # old lines are dropped
        self.log_view.setMinimumHeight(110)
        root.addWidget(self.log_view, 1)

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

    # -- connection --------------------------------------------------------
    def log(self, text: str) -> None:
        stamp = QDateTime.currentDateTime().toString("HH:mm:ss.zzz")
        self.log_view.appendPlainText(f"{stamp}  {text}")

    def select_port(self) -> bool:
        dlg = PortDialog(self.port_name, self.baud_rate, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        self.port_name, self.baud_rate = dlg.port(), dlg.baud()
        self.settings.setValue("connection/port", self.port_name)
        self.settings.setValue("connection/baud", self.baud_rate)
        self.log(f"Selected {self.port_name}, {self.baud_rate} baud")
        self._update_connection_ui()
        return True

    def toggle_connection(self) -> None:
        if self.serial_port.isOpen():
            self.disconnect_port()
            return
        available = [i.portName() for i in QSerialPortInfo.availablePorts()]
        if self.port_name not in available and not self.select_port():
            return
        self.serial_port.setPortName(self.port_name)
        self.serial_port.setBaudRate(self.baud_rate)
        if self.serial_port.open(QSerialPort.OpenModeFlag.ReadWrite):
            self.log(f"Connected to {self.port_name}, {self.baud_rate} baud")
            self.serial_port.clear()
            self.serial_edit.clear()  # may belong to another station
            self._unanswered = 0
            self.log(f"Requesting {SN_REQUEST} every {SN_PERIOD_MS // 1000} s")
            self.request_serial_number()
            self.poll_timer.start()
        else:
            self.log(f"Cannot open {self.port_name}: {self.serial_port.errorString()}")
        self._update_connection_ui()

    def disconnect_port(self) -> None:
        self.poll_timer.stop()
        self.rx_timer.stop()
        self._rx_buffer.clear()
        if self.serial_port.isOpen():
            self.serial_port.close()
            self.log(f"Disconnected from {self.port_name}")
        self._update_connection_ui()

    def _update_connection_ui(self) -> None:
        connected = self.serial_port.isOpen()
        self.connect_button.setText("Disconnect" if connected else "Connect")
        self.port_button.setEnabled(not connected)
        port = f"{self.port_name}, {self.baud_rate} baud" if self.port_name else "no port selected"
        self.link_label.setText(f"{'Connected' if connected else 'Not connected'}: {port}")

    def request_serial_number(self) -> None:
        if not self.serial_port.isOpen():
            return
        if self._unanswered >= SN_MAX_UNANSWERED:
            self.log(f"No reply to {SN_MAX_UNANSWERED} requests in a row, disconnecting")
            self.disconnect_port()
            return
        self._unanswered += 1
        self.request_clock.start()
        if self.serial_port.write((SN_REQUEST + SN_EOL).encode("ascii")) < 0:
            self.log(f"Write error: {self.serial_port.errorString()}")

    def _on_ready_read(self) -> None:
        self._reply_ms = self.request_clock.elapsed()  # before any processing
        self._rx_buffer += bytes(self.serial_port.readAll().data())
        *lines, rest = re.split(rb"[\r\n]", bytes(self._rx_buffer))
        self._rx_buffer = bytearray(rest[-256:])
        for line in lines:
            self._handle_line(line)
        if self._rx_buffer:
            self.rx_timer.start()
        else:
            self.rx_timer.stop()

    def _flush_rx(self) -> None:
        line = bytes(self._rx_buffer)
        self._rx_buffer.clear()
        self._handle_line(line)

    def _handle_line(self, raw: bytes) -> None:
        line = raw.decode("ascii", "replace").strip()
        if not line or line == SN_REQUEST:  # empty line or echo of the request
            return
        self._unanswered = 0
        self.log(f"RX {line!r}, reply time {self._reply_ms} ms")
        if line.startswith(SN_CONFIRM):  # the station returns the value it got
            same = line == confirm_command(self.serial_edit.text())
            self.log("Confirmation value matches" if same else "Confirmation value DIFFERS")
            return
        serial = parse_serial_number(line)
        if serial is not None:
            self._confirm_serial_number(serial)

    def _confirm_serial_number(self, serial: str) -> None:
        # Sent after every reply with a number, logged when the number changes.
        changed = serial != self.serial_edit.text()
        command = confirm_command(serial)
        if changed:
            self.serial_edit.setText(serial)
            self.log(f"Serial number: {serial}")
        self.request_clock.start()
        if self.serial_port.write((command + SN_EOL).encode("ascii")) < 0:
            self.log(f"Write error: {self.serial_port.errorString()}")
        elif changed:
            self.log(f"TX {command!r}")

    def _on_port_error(self, error: QSerialPort.SerialPortError) -> None:
        # ResourceError: the device was unplugged while the port was open.
        if error == QSerialPort.SerialPortError.ResourceError:
            self.log(f"Port error: {self.serial_port.errorString()}")
            self.disconnect_port()

    def done(self, result: int) -> None:
        # Release the port however the window is closed.
        self.disconnect_port()
        super().done(result)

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
        self.log("Clock readings refreshed. Nothing was sent to the station (demo).")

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
