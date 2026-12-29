import logging
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
    QSizePolicy,
)

from sportorg.language import translate
from sportorg.models.memory import race
from sportorg.modules.rfid_impinj.rfid_impinj import detect_impinj_hardware
from sportorg.modules.rfid_impinj.rfid_impinj_r2000 import R2000SerialClient

try:
    from sportorg.modules.rfid_impinj.rfid_impinj_invelion import UHFReader as InvelionReader
except ImportError:
    InvelionReader = None

try:
    from serial.tools import list_ports
except ImportError:
    list_ports = None

class ImpinjSettingsWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.assign_timer = QTimer(self)
        self.assign_timer.timeout.connect(self.poll_and_write_chip)

        # Кроссплатформенный клиент для Impinj R2000 / EX10 (Serial)
        self.r2000_client = None
        self._current_assign_ant_idx = 0

        # Клиент для Invelion (Python Native)
        self.invelion_reader = None
        self.invelion_detected_epc = None
        self.active_test_reader = None

        self.last_written_epc = None
        self.runners_queue = []

        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        group_box = QGroupBox(translate("Impinj RFID controller settings"))
        layout.addWidget(group_box)
        self.form = QFormLayout(group_box)

        # --- Выбор типа RFID контроллера ---
        self.type_combo = QComboBox()
        self.type_combo.addItem("Impinj R2000 / EX10 (Serial)", "impinj_r2000")
        self.type_combo.addItem("Invelion / Jrmen (Python Native)", "invelion")

        saved_type = race().get_setting("rfid_hardware_type", "impinj_r2000")
        self.type_combo.setCurrentIndex(self.type_combo.findData(saved_type))
        self.type_combo.currentIndexChanged.connect(self.on_hardware_type_changed)
        self.form.addRow(translate("Тип контроллера"), self.type_combo)

        # 1. COM port selection (живые порты + ручной ввод + кнопка обновления справа)
        port_container = QWidget()
        port_row_layout = QHBoxLayout(port_container)
        port_row_layout.setContentsMargins(0, 0, 0, 0)
        port_row_layout.setSpacing(4)

        self.port_combo = QComboBox()
        self.port_combo.setEditable(True)
        self.port_combo.setInsertPolicy(QComboBox.NoInsert)
        self.port_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

        self.btn_refresh_ports = QPushButton("↻")
        self.btn_refresh_ports.setToolTip(translate("Обновить список COM-портов"))
        self.btn_refresh_ports.setFixedWidth(28)
        self.btn_refresh_ports.clicked.connect(self.refresh_ports)

        port_row_layout.addWidget(self.port_combo, stretch=1)
        port_row_layout.addWidget(self.btn_refresh_ports)

        self.refresh_ports(initial=True)
        self.form.addRow(translate("COM port"), port_container)

        # 2. Connection speed selection (Baud Rate)
        self.baud_combo = QComboBox()
        self.baud_combo.addItem("9600 bps", 0)
        self.baud_combo.addItem("19200 bps", 1)
        self.baud_combo.addItem("38400 bps", 2)
        self.baud_combo.addItem("57600 bps", 5)
        self.baud_combo.addItem(f"115200 bps ({translate('System')})", 6)

        self.baud_combo.setCurrentIndex(
            self.baud_combo.findData(race().get_setting("impinj_baud_rate_idx", 6))
        )
        self.form.addRow(translate("Baud Rate"), self.baud_combo)

        # Кнопка проверки и статус подключения
        self.btn_check_connection = QPushButton(translate("Проверить подключение"))
        self.btn_check_connection.setStyleSheet(
            "padding: 5px; font-weight: bold; background-color: #f0f0f0; border: 1px solid #ccc;"
        )
        self.btn_check_connection.clicked.connect(self.check_impinj_connection)
        self.form.addRow("", self.btn_check_connection)

        self.lbl_connect_status = QLabel(translate("Контроллер не опрашивался"))
        self.lbl_connect_status.setStyleSheet("color: gray; font-weight: bold;")
        self.form.addRow(translate("Статус подключения:"), self.lbl_connect_status)

        # 3. Dynamic container for active antenna checkboxes
        self.antenna_group_box = QGroupBox(translate("Available RFID Antennas"))
        self.antenna_layout = QGridLayout(self.antenna_group_box)
        self.antenna_checkboxes = []

        saved_ports_count = race().get_setting("impinj_hardware_ports", 0)
        if saved_ports_count > 0:
            self.rebuild_antenna_checkboxes(saved_ports_count)
        self.form.addRow(self.antenna_group_box)

        # 4. Reader RF power output (0-33 dBm)
        self.power_spin = QSpinBox()
        self.power_spin.setRange(0, 33)
        self.power_spin.setSuffix(" dBm")
        self.power_spin.setValue(int(race().get_setting("impinj_rf_power", 30)))
        self.form.addRow(translate("RF Power (max.=33):"), self.power_spin)
        # 4.1. Frequency region selection
        self.region_combo = QComboBox()
        self.region_combo.addItem("EU (865.1–867.9 MHz)", "eu")
        self.region_combo.addItem("RU (916.2–919.8 MHz)", "ru")
        self.region_combo.addItem("US (902.75–927.25 MHz)", "us")

        saved_region = str(race().get_setting("impinj_region", "ru")).lower()
        region_idx = self.region_combo.findData(saved_region)
        self.region_combo.setCurrentIndex(region_idx if region_idx >= 0 else 1)
        self.form.addRow(translate("Частотный регион:"), self.region_combo)

        # 5. Safe mode checkbox
        self.check_ant_box = QCheckBox(translate("Safe antenna mode"))
        self.check_ant_box.setChecked(bool(race().get_setting("impinj_check_ant", True)))
        self.form.addRow(self.check_ant_box)

        # ----------------------------------------------------------------------
        # РЕЖИМ ФИЗИЧЕСКОЙ ПРОШИВКИ БАЗОВЫХ ЧИПОВ
        # ----------------------------------------------------------------------
        self.form.addRow(QLabel("<hr>"))

        self.assign_mode_cb = QCheckBox(translate("Режим прошивки чипов из базы"))
        self.assign_mode_cb.setChecked(
            bool(race().get_setting("impinj_assign_mode_enabled", False))
        )
        self.assign_mode_cb.toggled.connect(self.toggle_assign_section)
        self.form.addRow(self.assign_mode_cb)

        self.assign_widget = QWidget()
        assign_layout = QFormLayout(self.assign_widget)
        assign_layout.setContentsMargins(0, 0, 0, 0)

        self.filter_group_cb = QCheckBox(translate("Только выбранная группа"))
        self.filter_group_cb.setChecked(
            bool(race().get_setting("impinj_filter_by_group", True))
        )
        self.filter_group_cb.toggled.connect(self.on_filter_group_toggled)
        assign_layout.addRow(self.filter_group_cb)

        self.group_combo = QComboBox()
        self.populate_groups()
        self.group_combo.currentIndexChanged.connect(self.on_group_selected)
        assign_layout.addRow(translate("Группа участников"), self.group_combo)

        self.numbers_range_lbl = QLabel(translate("Чипы: нет данных"))
        assign_layout.addRow(translate("Осталось прописать"), self.numbers_range_lbl)

        self.current_num_sub_layout = QHBoxLayout()
        self.current_num_scoreboard = QLabel("---")
        self.current_num_scoreboard.setStyleSheet(
            "font-size: 28px; font-weight: bold; color: #0055ff; "
            "background-color: #f0f0f0; border: 1px solid #ccc; padding: 5px 15px; border-radius: 5px;"
        )
        self.current_num_scoreboard.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.chip_id_lbl = QLabel(translate("Чип ID: ———"))
        self.chip_id_lbl.setStyleSheet(
            "font-size: 16px; font-weight: bold; color: #333; margin-left: 15px;"
        )

        self.current_num_sub_layout.addWidget(self.current_num_scoreboard)
        self.current_num_sub_layout.addWidget(self.chip_id_lbl)
        self.current_num_sub_layout.addStretch()
        assign_layout.addRow(translate("Следующий номер"), self.current_num_sub_layout)

        self.assign_status_lbl = QLabel("")
        self.assign_status_lbl.setWordWrap(True)
        self.assign_status_lbl.setStyleSheet("font-weight: bold; line-height: 140%;")
        assign_layout.addRow(translate("Статус устройства"), self.assign_status_lbl)

        self.btn_start_assign = QPushButton(translate("Прописать чип"))
        self.btn_start_assign.setStyleSheet(
            "padding: 10px; font-weight: bold; background-color: #4CAF50; color: white;"
        )
        self.btn_start_assign.clicked.connect(self.start_assignment_process)
        assign_layout.addRow(self.btn_start_assign)

        layout.addWidget(self.assign_widget)

        self.toggle_assign_section(self.assign_mode_cb.isChecked())
        self.on_hardware_type_changed()
    def on_hardware_type_changed(self):
        hw_type = self.type_combo.currentData()
        if hw_type == "invelion":
            self.check_ant_box.setEnabled(False)
            if len(self.antenna_checkboxes) == 0:
                self.rebuild_antenna_checkboxes(8)
        else:
            self.check_ant_box.setEnabled(True)

    def refresh_ports(self, initial: bool = False):
        """Перечитывает список доступных COM-портов системы, сохраняя текущий выбор."""
        if initial:
            target_port = str(race().get_setting("impinj_port", "auto")).strip()
        else:
            target_port = self._get_selected_port()

        self.port_combo.blockSignals(True)
        self.port_combo.clear()
        self.port_combo.addItem(translate("Autodetect"), "auto")

        found_ports = []
        if list_ports is not None:
            for p in sorted(list_ports.comports(), key=lambda x: x.device):
                desc = f" ({p.description})" if p.description and p.description != "n/a" else ""
                self.port_combo.addItem(f"{p.device}{desc}", p.device)
                found_ports.append(p.device)

        if target_port and target_port != "auto" and target_port not in found_ports:
            self.port_combo.addItem(target_port, target_port)

        idx = self.port_combo.findData(target_port)
        if idx >= 0:
            self.port_combo.setCurrentIndex(idx)
        else:
            self.port_combo.setEditText(target_port)

        self.port_combo.blockSignals(False)

    def _get_selected_port(self) -> str:
        idx = self.port_combo.currentIndex()
        text = self.port_combo.currentText().strip()
        # Если текст совпадает с элементом из списка — берём его data (например, "auto" или "COM4")
        if idx >= 0 and text == self.port_combo.itemText(idx):
            return str(self.port_combo.itemData(idx))
        # Если пользователь вписал порт вручную (например, "COM12" или просто "12")
        if text.isdigit():
            return f"COM{text}"
        return text or "auto"


    def rebuild_antenna_checkboxes(self, count):
        while self.antenna_layout.count():
            item = self.antenna_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        self.antenna_checkboxes.clear()
        saved_mask = race().get_setting("impinj_antenna_mask", 0)
        for i in range(1, count + 1):
            cb = QCheckBox(translate("Ant. {}").format(i))
            cb.setChecked(bool(saved_mask & (1 << (i - 1))))
            self.antenna_layout.addWidget(cb, (i - 1) // 4, (i - 1) % 4)
            self.antenna_checkboxes.append(cb)

    def toggle_assign_section(self, enabled):
        self.assign_widget.setVisible(enabled)
        if enabled:
            self.on_filter_group_toggled(self.filter_group_cb.isChecked())
        else:
            self.stop_assignment_process(translate("Режим прошивки отключен."))

    def on_filter_group_toggled(self, checked):
        self.group_combo.setEnabled(checked)
        self.on_group_selected()

    def populate_groups(self):
        self.group_combo.clear()
        current_race = race()
        if not current_race:
            self.group_combo.addItem(translate("Нет активных групп"), None)
            return
        try:
            all_groups = current_race.groups
            if not all_groups:
                self.group_combo.addItem(translate("Нет активных групп"), None)
                return
            for grp in all_groups:
                grp_id = str(grp.id) if grp.id else None
                self.group_combo.addItem(grp.name, grp_id)
        except Exception as e:
            logging.info(f"Ошибка при заполнении списка групп: {e}", exc_info=True)
            self.group_combo.addItem(translate("Ошибка загрузки данных"), None)

    def on_group_selected(self):
        if self.assign_timer.isActive():
            self.stop_assignment_process(
                translate("Параметры очереди изменились. Повторите запуск.")
            )

        self.runners_queue = []
        current_race = race()
        if not current_race:
            return

        all_runners = current_race.persons
        by_group_mode = self.filter_group_cb.isChecked()
        group_id_str = (
            str(self.group_combo.currentData()) if self.group_combo.currentData() else None
        )

        if by_group_mode and not group_id_str:
            self.numbers_range_lbl.setText(translate("Группа не выбрана"))
            self.current_num_scoreboard.setText("---")
            self.chip_id_lbl.setText(translate("Чип ID: ———"))
            return

        for r in all_runners:
            if not by_group_mode or (r.group and str(r.group.id) == group_id_str):
                if r.bib:
                    chip_val = getattr(r, "card_number", None)
                    if not chip_val or str(chip_val).strip() in ("", "0"):
                        self.runners_queue.append(r)

        self.runners_queue.sort(
            key=lambda x: int(x.bib) if str(x.bib).isdigit() else x.bib
        )

        if self.runners_queue:
            next_runner = self.runners_queue[0]
            queue_text = (
                translate("В очереди группы")
                if by_group_mode
                else translate("В общей очереди базы")
            )
            self.numbers_range_lbl.setText(
                f"{queue_text}: {len(self.runners_queue)} {translate('чел.')}"
            )
            self.current_num_scoreboard.setText(f"№ {next_runner.bib}")
            self.chip_id_lbl.setText(f"Будет записан чип: {next_runner.bib}")
            self.btn_start_assign.setEnabled(True)
        else:
            status_text = (
                translate("Все чипы группы соответствуют базе!")
                if by_group_mode
                else translate("Все чипы соревнований прописаны!")
            )
            self.numbers_range_lbl.setText(status_text)
            self.current_num_scoreboard.setText("---")
            self.chip_id_lbl.setText(translate("Чип ID: ———"))
            self.btn_start_assign.setEnabled(False)
    def check_impinj_connection(self):
        hw_type = self.type_combo.currentData()
        current_port = self._get_selected_port()
        current_baud_idx = self.baud_combo.currentData()
        status_label = self.lbl_connect_status

        real_baudrate = R2000SerialClient.BAUD_MAP.get(int(current_baud_idx), 115200)

        if hw_type == "invelion":
            if current_port == "auto":
                status_label.setText(
                    "Автоопределение для этого типа не поддерживается. Выберите COM порт."
                )
                status_label.setStyleSheet("color: red;")
                return

            if InvelionReader is None:
                status_label.setText("Ошибка: модуль rfid_impinj_invelion.py не найден!")
                status_label.setStyleSheet("color: red;")
                return

            status_label.setText(
                f"Тестирование связи с {current_port} (Python Native)..."
            )
            status_label.setStyleSheet("color: orange;")
            QApplication.processEvents()

            try:
                self.active_test_reader = InvelionReader(
                    port=current_port, baudrate=real_baudrate
                )
                self.active_test_reader.external_parse_callback = lambda pkt: None

                if self.active_test_reader.connect():
                    time.sleep(0.15)
                    self.active_test_reader.disconnect()
                    self.active_test_reader = None
                    status_label.setText(
                        f"STATUS: OK ({current_port} | Связь установлена, порт успешно освобожден)"
                    )
                    status_label.setStyleSheet("color: green;")
                else:
                    self.active_test_reader = None
                    status_label.setText(
                        f"STATUS: Не удалось открыть {current_port} (Проверьте кабель/номер порта)"
                    )
                    status_label.setStyleSheet("color: red;")
            except Exception as e:
                if self.active_test_reader:
                    try:
                        self.active_test_reader.disconnect()
                    except Exception:
                        pass
                self.active_test_reader = None
                status_label.setText(f"Ошибка теста связи: {e}")
                status_label.setStyleSheet("color: red;")
            return

        # СТАНДАРТНАЯ ЛОГИКА ДЛЯ IMPINJ R2000 / EX10 (Serial)
        ports_to_check = (
            [f"COM{i}" for i in range(1, 21)]
            if current_port == "auto"
            else [current_port]
        )

        if current_port == "auto":
            status_label.setText(translate("Scanning COM ports..."))
            status_label.setStyleSheet("color: orange;")
        else:
            status_label.setText(f"{translate('Checking')} {current_port}...")
            status_label.setStyleSheet("color: gray;")

        QApplication.processEvents()

        device_info = None
        for port_str in ports_to_check:
            res = detect_impinj_hardware(port_str, current_baud_idx)
            if res is not None:
                device_info = res
                break

        if device_info:
            idx = self.port_combo.findData(device_info["port"])
            if idx >= 0:
                self.port_combo.setCurrentIndex(idx)
            self.rebuild_antenna_checkboxes(device_info["ports_count"])
            status_text = (
                f"{translate('STATUS: OK')} ("
                f"{device_info['port']} | "
                f"{translate('Type')}: {device_info['type']} | "
                f"FW: v{device_info['version']} | "
                f"{translate('Ports')}: {device_info['ports_count']})"
            )
            status_label.setText(status_text)
            status_label.setStyleSheet("color: green;")
        else:
            if current_port == "auto":
                status_label.setText(
                    translate("STATUS: RFID Reader not found on COM ports")
                )
            else:
                status_label.setText(
                    f"{translate('STATUS: Connection error to')} {current_port}"
                )
            status_label.setStyleSheet("color: red;")
    def start_assignment_process(self):
        if not self.runners_queue:
            self.assign_status_lbl.setText(translate("Очередь пуста."))
            return

        if self.assign_timer.isActive():
            self.stop_assignment_process("Ожидание прошивки отменено пользователем.")
            return

        hw_type = self.type_combo.currentData()
        current_port = self._get_selected_port()
        current_baud_idx = int(self.baud_combo.currentData())

        if current_port == "auto":
            self.assign_status_lbl.setText(
                translate("Ошибка: выберите конкретный COM-порт для прошивки.")
            )
            self.assign_status_lbl.setStyleSheet("color: red;")
            return

        real_baudrate = R2000SerialClient.BAUD_MAP.get(current_baud_idx, 115200)

        # ВЕТКА: INVELION / JRMEN (PYTHON NATIVE)
        if hw_type == "invelion":
            if InvelionReader is None:
                self.assign_status_lbl.setText(
                    "Ошибка: модуль rfid_impinj_invelion.py не подключен."
                )
                self.assign_status_lbl.setStyleSheet("color: red;")
                return

            try:
                if self.active_test_reader is not None:
                    try:
                        self.active_test_reader.disconnect()
                    except Exception:
                        pass
                    self.active_test_reader = None
                    self.btn_check_connection.setText(
                        translate("Проверить подключение")
                    )

                self.invelion_reader = InvelionReader(
                    port=current_port, baudrate=real_baudrate
                )
                self.invelion_detected_epc = None

                def custom_parse_packet(packet):
                    if len(packet) >= 13 and packet[3] == 0x89:
                        epc_bytes = packet[7:-2]
                        raw_hex = "".join(f"{b:02X}" for b in epc_bytes).upper()
                        self.invelion_detected_epc = (raw_hex.lstrip("0") or "0")[:24]

                self.invelion_reader.external_parse_callback = custom_parse_packet

                if not self.invelion_reader.connect():
                    self.assign_status_lbl.setText(
                        "Ошибка: Не удалось открыть порт контроллера Invelion."
                    )
                    self.assign_status_lbl.setStyleSheet("color: red;")
                    self.invelion_reader = None
                    return

                active_ant = 0
                for idx, cb in enumerate(self.antenna_checkboxes):
                    if cb.isChecked():
                        active_ant = idx
                        break

                self.invelion_reader.set_work_antenna(active_ant)
                time.sleep(0.1)
                self.invelion_reader.set_output_power(self.power_spin.value())
                time.sleep(0.1)
                self.invelion_reader.start_inventory()

            except Exception as e:
                self.assign_status_lbl.setText(f"Ошибка запуска Invelion: {e}")
                self.assign_status_lbl.setStyleSheet("color: red;")
                if self.invelion_reader:
                    self.invelion_reader.disconnect()
                self.invelion_reader = None
                return

        # ВЕТКА: IMPINJ R2000 / EX10 (SERIAL)
        else:
            if (
                self.r2000_client
                and self.r2000_client.ser
                and self.r2000_client.ser.is_open
            ):
                self.assign_status_lbl.setText(
                    translate("Ожидание чипа... Положите ОДИН чип на антенну.")
                )
                self.assign_status_lbl.setStyleSheet("color: orange;")
                self.assign_timer.start(1000)
                return

            try:
                self.r2000_client = R2000SerialClient(
                    port=str(current_port), baud_idx=current_baud_idx
                )
                if not self.r2000_client.open():
                    self.assign_status_lbl.setText(
                        translate("Ошибка: Порт занят или ридер не ответил.")
                    )
                    self.assign_status_lbl.setStyleSheet("color: red;")
                    self.r2000_client = None
                    return

                saved_power = int(self.power_spin.value()) & 0x7F
                self.r2000_client.send_cmd(0x2F, bytes([saved_power]))
            except Exception as e:
                self.assign_status_lbl.setText(
                    f"Ошибка инициализации Serial порта: {e}"
                )
                self.assign_status_lbl.setStyleSheet("color: red;")
                if self.r2000_client:
                    self.r2000_client.close()
                self.r2000_client = None
                return

        self.btn_start_assign.setText(translate("Отмена"))
        self.btn_start_assign.setStyleSheet(
            "padding: 10px; font-weight: bold; background-color: #f44336; color: white;"
        )

        self.last_written_epc = None
        self.assign_status_lbl.setText(
            translate("Ожидание чипа... Положите ОДИН чип на антенну.")
        )
        self.assign_status_lbl.setStyleSheet("color: orange;")

        self.assign_timer.start(1000)
    def poll_and_write_chip(self):
        """Интервальный опрос поля. Срабатывает раз в 1 секунду."""
        hw_type = self.type_combo.currentData()
        if not self.runners_queue:
            self.stop_assignment_process("Сбой очереди участников.")
            return

        current_tag_hex = None

        # ОБРАБОТКА ДЛЯ INVELION PYTHON СИСТЕМЫ
        if hw_type == "invelion":
            if not self.invelion_reader:
                self.stop_assignment_process("Ошибка ридера.")
                return
            if self.invelion_detected_epc is not None:
                current_tag_hex = self.invelion_detected_epc
                self.invelion_detected_epc = None

        # ОБРАБОТКА ДЛЯ IMPINJ R2000 / EX10 (SERIAL 0x01)
        else:
            if (
                not self.r2000_client
                or not self.r2000_client.ser
                or not self.r2000_client.ser.is_open
            ):
                self.stop_assignment_process("Сбой подключения Serial.")
                return

            active_antennas = [
                idx for idx, cb in enumerate(self.antenna_checkboxes) if cb.isChecked()
            ] or [0]
            ant_to_switch = active_antennas[
                self._current_assign_ant_idx % len(active_antennas)
            ]
            self._current_assign_ant_idx += 1

            cmd_payload = bytes([0x04, 0x00, 0x00, 0x80 | ant_to_switch, 0x01])
            res, _, resp_payload = self.r2000_client.send_cmd(0x01, cmd_payload)

            card_num = (
                resp_payload[1]
                if (res in (0x01, 0x02, 0x03, 0x04) and len(resp_payload) >= 2)
                else 0
            )

            if card_num == 0:
                if self.last_written_epc is not None:
                    self.last_written_epc = None
                self.assign_status_lbl.setText(
                    translate("Ожидание чипа... Положите чип на антенну.")
                )
                self.assign_status_lbl.setStyleSheet("color: orange;")
                return
            elif card_num > 1:
                self.assign_status_lbl.setText(
                    f"В зоне обнаружено {card_num} меток! Оставьте только ОДНУ."
                )
                self.assign_status_lbl.setStyleSheet("color: red;")
                return

            bytes_data = resp_payload[2:]
            if len(bytes_data) < 2:
                return
            real_len = bytes_data[0] & 0x3F
            if 1 + real_len > len(bytes_data):
                return
            epc_bytes = bytes_data[1 : 1 + real_len]
            raw_hex = "".join(f"{b:02X}" for b in epc_bytes).upper()
            current_tag_hex = (raw_hex.lstrip("0") or "0")[:24]

        # ОБЩАЯ ЛОГИКА ВАЛИДАЦИИ ЧИПА
        if current_tag_hex is None:
            if hw_type == "invelion":
                if self.last_written_epc is not None:
                    self.last_written_epc = None
                self.assign_status_lbl.setText(
                    translate("Ожидание чипа... Положите чип на антенну.")
                )
                self.assign_status_lbl.setStyleSheet("color: orange;")
            return

        if self.last_written_epc and current_tag_hex == self.last_written_epc:
            return

        current_race = race()
        if current_race:
            try:
                detected_card_id = int(current_tag_hex)
            except ValueError:
                detected_card_id = None

            if detected_card_id is not None:
                for person in current_race.persons:
                    db_card = getattr(person, "card_number", None)
                    if db_card and int(db_card) == detected_card_id:
                        person_name = getattr(person, "name", translate("Неизвестный"))
                        person_bib = getattr(person, "bib", "---")
                        duplicate_msg = (
                            f"⚠️ ВНИМАНИЕ: ЭТОТ ЧИП УЖЕ ЗАРЕГИСТРИРОВАН!\n"
                            f"Привязан к: № {person_bib} — {person_name}\n"
                            f"Записанный чип ID: {detected_card_id}\n"
                            f"❌ ПЕРЕЗАПИСЬ ЗАБЛОКИРОВАНА. Уберите чип!"
                        )
                        self.assign_status_lbl.setText(duplicate_msg)
                        self.assign_status_lbl.setStyleSheet(
                            "color: #cc0000; font-size: 13px; font-weight: bold;"
                        )
                        return

        self.assign_timer.stop()
        self.assign_status_lbl.setText(
            translate("Чип проверен и обнаружен! Прошивка...")
        )
        self.assign_status_lbl.setStyleSheet("color: #0055ff;")
        next_runner = self.runners_queue[0]
        target_chip_id = str(getattr(next_runner, "bib", None))

        try:
            num_int = int(target_chip_id)
            hex_str = f"{num_int:024d}"
        except ValueError:
            hex_str = str(target_chip_id)[:24].zfill(24)

        logging.root.info(f"[RFID-ASSIGN] Подготовленный номер: {hex_str}")

        if hw_type == "invelion":
            ok = self.invelion_reader.write_epc(hex_str)
            time.sleep(0.4)
            if not ok:
                self.on_write_completed(
                    False, "Ошибка отправки команды записи Invelion", None
                )
                return
            self.on_write_completed(
                True, target_chip_id, (hex_str.lstrip("0") or "0").upper()
            )
        else:
            status, tag_err = self.r2000_client.write_epc(hex_str)
            if status != 0x00:
                self.on_write_completed(
                    False,
                    f"Ошибка записи EPC Serial (status=0x{status:02X}, tag_err=0x{tag_err:02X})",
                    None,
                )
                return
            self.on_write_completed(
                True, target_chip_id, (hex_str.lstrip("0") or "0").upper()
            )
    def stop_assignment_process(self, msg=None):
        self.assign_timer.stop()

        if self.invelion_reader:
            try:
                self.invelion_reader.disconnect()
            except Exception as e:
                logging.root.error(f"[RFID-ASSIGN] Ошибка закрытия Invelion: {e}")
            self.invelion_reader = None

        if self.r2000_client:
            try:
                self.r2000_client.close()
            except Exception as e:
                logging.root.error(f"[RFID-ASSIGN] Ошибка закрытия Serial R2000: {e}")
            self.r2000_client = None

        self.btn_start_assign.setText(translate("Прописать чип"))
        self.btn_start_assign.setStyleSheet(
            "padding: 10px; font-weight: bold; background-color: #4CAF50; color: white;"
        )
        if msg:
            self.assign_status_lbl.setText(msg)
            self.assign_status_lbl.setStyleSheet("color: black;")

    def on_write_completed(self, success, message, written_hex):
        if success:
            if self.runners_queue:
                try:
                    numeric_card_id = int(message)
                    self.runners_queue[0].set_card_number(numeric_card_id)
                    self.last_written_epc = written_hex
                except ValueError:
                    self.stop_assignment_process()
                    self.assign_status_lbl.setText(
                        f"Ошибка: номер '{message}' должен состоять только из цифр!"
                    )
                    self.assign_status_lbl.setStyleSheet("color: red;")
                    return

            self.on_group_selected()
            remaining = len(self.runners_queue)

            info_msg = (
                f"🎉 УСПЕШНО ЗАПИСАН ЧИП № {message}\n"
                f"📦 Оставшаяся очередь: {remaining} чел.\n"
                f"🛑 👉 УБЕРИТЕ ПРОШИТЫЙ ЧИП С АНТЕННЫ ДЛЯ ПРОДОЛЖЕНИЯ!"
            )

            if self.runners_queue:
                self.assign_status_lbl.setText(info_msg)
                self.assign_status_lbl.setStyleSheet(
                    "color: #2e7d32; font-size: 13px; font-weight: bold;"
                )

                if self.type_combo.currentData() == "invelion" and self.invelion_reader:
                    self.invelion_reader.start_inventory()

                self.assign_timer.start(1000)
            else:
                status_done = translate("Все участники группы успешно прописаны!")
                self.stop_assignment_process(
                    f"🎉 УСПЕШНО ЗАПИСАН ПОСЛЕДНИЙ ЧИП № {message}!\n\n{status_done}"
                )
        else:
            self.stop_assignment_process()
            self.assign_status_lbl.setText(f"{translate('Ошибка')}: {message}")
            self.assign_status_lbl.setStyleSheet("color: red;")

    def save_settings(self):
        self.stop_assignment_process()
        obj = race()
        antenna_mask = 0
        for idx, cb in enumerate(self.antenna_checkboxes):
            if cb.isChecked():
                antenna_mask |= 1 << idx

        obj.set_setting("rfid_hardware_type", self.type_combo.currentData())
        obj.set_setting("impinj_port", self._get_selected_port())
        obj.set_setting("impinj_baud_rate_idx", self.baud_combo.currentData())
        obj.set_setting("impinj_antenna_mask", antenna_mask)

        if len(self.antenna_checkboxes) > 0:
            obj.set_setting("impinj_hardware_ports", len(self.antenna_checkboxes))

        obj.set_setting("impinj_rf_power", self.power_spin.value())
        obj.set_setting("impinj_region", self.region_combo.currentData())
        obj.set_setting("impinj_check_ant", self.check_ant_box.isChecked())
        obj.set_setting("impinj_assign_mode_enabled", self.assign_mode_cb.isChecked())
        obj.set_setting("impinj_filter_by_group", self.filter_group_cb.isChecked())

    def hideEvent(self, event):
        self.stop_assignment_process()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.stop_assignment_process()
        super().closeEvent(event)

    def __del__(self):
        try:
            if getattr(self, "invelion_reader", None):
                self.invelion_reader.disconnect()
            if getattr(self, "r2000_client", None):
                self.r2000_client.close()
        except Exception:
            pass
#Проверьте запуск диалога и запись EPC — 
# если потребуется добавить в UHFReader.write_epc 
# ожидание подтверждения 0x82 от контроллера Invelion, сообщите.