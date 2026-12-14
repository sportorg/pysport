from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, 
                               QGroupBox, QFormLayout, QComboBox, QCheckBox, 
                               QSpinBox, QLabel, QPushButton)
from PySide6.QtCore import Qt
from sportorg.models.memory import race
from sportorg.language import translate
import logging
import ctypes
import os

# Импортируем вашу Python-реализацию для альтернативного контроллера
try:
    from sportorg.modules.rfid_impinj.rfid_impinj_invelion import UHFReader as InvelionReader
except ImportError:
    InvelionReader = None

class ImpinjSettingsWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        
        # СНАЧАЛА создаем таймер и системные переменные
        from PySide6.QtCore import QTimer
        self.assign_timer = QTimer(self)
        self.assign_timer.timeout.connect(self.poll_and_write_chip)
        
        # Переменные для Impinj R2000 (DLL)
        self.local_frm_handle = ctypes.c_int(-1)
        self.local_com_adr = ctypes.c_ubyte(0xFF)
        self.local_dll = None
        
        # Переменные для Invelion (Python)
        self.invelion_reader = None
        self.invelion_detected_epc = None  # Сюда пишем EPC, полученный из потока Invelion
        
        # Хранилище для EPC последнего успешно записанного чипа
        self.last_written_epc = None
        
        # И ТОЛЬКО ПОТОМ инициализируем интерфейс, который будет их использовать
        self.init_ui()
    def init_ui(self):
        layout = QVBoxLayout(self)
        group_box = QGroupBox(translate("Impinj RFID controller settings"))
        layout.addWidget(group_box)
        self.form = QFormLayout(group_box)
        
        # --- Выбор типа RFID контроллера ---
        self.type_combo = QComboBox()
        self.type_combo.addItem("Impinj R2000 (UHFReader288.dll)", "impinj_r2000")
        self.type_combo.addItem("Invelion / Jrmen (Python Native)", "invelion")
        
        # Восстанавливаем сохраненный тип контроллера (по умолчанию impinj_r2000)
        saved_type = race().get_setting("rfid_hardware_type", "impinj_r2000")
        self.type_combo.setCurrentIndex(self.type_combo.findData(saved_type))
        self.type_combo.currentIndexChanged.connect(self.on_hardware_type_changed)
        self.form.addRow(translate("Тип контроллера"), self.type_combo)
        
        # 1. COM port selection
        self.port_combo = QComboBox()
        self.port_combo.addItem(translate("Autodetect"), "auto")
        for i in range(1, 30):
            self.port_combo.addItem(translate("Port") + f" COM{i}", f"COM{i}")
       
        self.port_combo.setCurrentIndex(self.port_combo.findData(race().get_setting("impinj_port", "auto")))
        self.form.addRow(translate("COM port"), self.port_combo)
        
        # 2. Connection speed selection (Baud Rate)
        self.baud_combo = QComboBox()
        self.baud_combo.addItem("9600 bps", 0)        
        self.baud_combo.addItem("19200 bps", 1)
        self.baud_combo.addItem("38400 bps", 2)
        self.baud_combo.addItem("56200 bps", 5)
        self.baud_combo.addItem(f"115200 bps ({translate('System')})", 6)
         
        self.baud_combo.setCurrentIndex(self.baud_combo.findData(race().get_setting("impinj_baud_rate_idx", 6)))
        self.form.addRow(translate("Baud Rate"), self.baud_combo)

        # Кнопка проверки и статус подключения
        self.btn_check_connection = QPushButton(translate("Проверить подключение"))
        self.btn_check_connection.setStyleSheet("padding: 5px; font-weight: bold; background-color: #f0f0f0; border: 1px solid #ccc;")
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
        
        # 5. Safe mode checkbox
        self.check_ant_box = QCheckBox(translate("Safe antenna mode"))
        self.check_ant_box.setChecked(bool(race().get_setting("impinj_check_ant", True)))
        self.form.addRow(self.check_ant_box)
        
        # ----------------------------------------------------------------------
        # РЕЖИМ ФИЗИЧЕСКОЙ ПРОШИВКИ БАЗОВЫХ ЧИПОВ
        # ----------------------------------------------------------------------
        self.form.addRow(QLabel("<hr>")) 
        
        self.assign_mode_cb = QCheckBox(translate("Режим прошивки чипов из базы"))
        self.assign_mode_cb.setChecked(bool(race().get_setting("impinj_assign_mode_enabled", False)))
        self.assign_mode_cb.toggled.connect(self.toggle_assign_section)
        self.form.addRow(self.assign_mode_cb)
        
        # Контейнер раздела прошивки
        self.assign_widget = QWidget()
        assign_layout = QFormLayout(self.assign_widget)
        assign_layout.setContentsMargins(0, 0, 0, 0)
        
        self.filter_group_cb = QCheckBox(translate("Только выбранная группа"))
        self.filter_group_cb.setChecked(bool(race().get_setting("impinj_filter_by_group", True)))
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
        self.chip_id_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #333; margin-left: 15px;")
        
        self.current_num_sub_layout.addWidget(self.current_num_scoreboard)
        self.current_num_sub_layout.addWidget(self.chip_id_lbl)
        self.current_num_sub_layout.addStretch()
        assign_layout.addRow(translate("Следующий номер"), self.current_num_sub_layout)
        
        self.assign_status_lbl = QLabel("")
        self.assign_status_lbl.setWordWrap(True)
        self.assign_status_lbl.setStyleSheet("font-weight: bold; line-height: 140%;")
        assign_layout.addRow(translate("Статус устройства"), self.assign_status_lbl)

        self.btn_start_assign = QPushButton(translate("Прописать чип"))
        self.btn_start_assign.setStyleSheet("padding: 10px; font-weight: bold; background-color: #4CAF50; color: white;")
        self.btn_start_assign.clicked.connect(self.start_assignment_process)
        assign_layout.addRow(self.btn_start_assign)
        
        layout.addWidget(self.assign_widget)
        
        self.toggle_assign_section(self.assign_mode_cb.isChecked())
        self.on_hardware_type_changed()
    def on_hardware_type_changed(self):
        """Смена типа оборудования блокирует или адаптирует некоторые опции интерфейса"""
        hw_type = self.type_combo.currentData()
        if hw_type == "invelion":
            self.check_ant_box.setEnabled(False)
            if len(self.antenna_checkboxes) == 0:
                self.rebuild_antenna_checkboxes(8)  # По умолчанию 4 для Invelion
        else:
            self.check_ant_box.setEnabled(True)

    def rebuild_antenna_checkboxes(self, count):
        while self.antenna_layout.count():
            item = self.antenna_layout.takeAt(0)
            widget = item.widget()
            if widget: widget.deleteLater()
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
            self.stop_assignment_process(translate("Параметры очереди изменились. Повторите запуск."))

        self.runners_queue = []
        current_race = race()
        if not current_race:
            return

        all_runners = current_race.persons
        by_group_mode = self.filter_group_cb.isChecked()
        group_id_str = str(self.group_combo.currentData()) if self.group_combo.currentData() else None

        if by_group_mode and not group_id_str:
            self.numbers_range_lbl.setText(translate("Группа не выбрана"))
            self.current_num_scoreboard.setText("---")
            self.chip_id_lbl.setText(translate("Чип ID: ———"))
            return

        for r in all_runners:
            if not by_group_mode or (r.group and str(r.group.id) == group_id_str):
                if r.bib:
                    chip_val = getattr(r, 'card_number', None)
                    if not chip_val or str(chip_val).strip() in ("", "0"):
                        self.runners_queue.append(r)
                        
        self.runners_queue.sort(key=lambda x: int(x.bib) if str(x.bib).isdigit() else x.bib)
        
        if self.runners_queue:
            next_runner = self.runners_queue[0]
            queue_text = translate("В очереди группы") if by_group_mode else translate("В общей очереди базы")
            self.numbers_range_lbl.setText(f"{queue_text}: {len(self.runners_queue)} {translate('чел.')}")
            self.current_num_scoreboard.setText(f"№ {next_runner.bib}")
            self.chip_id_lbl.setText(f"Будет записан чип: {next_runner.bib}") 
            self.btn_start_assign.setEnabled(True)
        else:
            status_text = translate("Все чипы группы соответствуют базе!") if by_group_mode else translate("Все чипы соревнований прописаны!")
            self.numbers_range_lbl.setText(status_text)
            self.current_num_scoreboard.setText("---")
            self.chip_id_lbl.setText(translate("Чип ID: ———"))
            self.btn_start_assign.setEnabled(False)
    def check_impinj_connection(self):
        hw_type = self.type_combo.currentData()
        current_port = self.port_combo.currentData()
        current_baud_idx = self.baud_combo.currentData()
        status_label = self.lbl_connect_status
        
        baud_map = {0: 9600, 1: 19200, 2: 38400, 5: 56200, 6: 115200}
        real_baudrate = baud_map.get(current_baud_idx, 115200)

        if hw_type == "invelion":
            if current_port == "auto":
                status_label.setText("Автоопределение для этого типа не поддерживается. Выберите COM порт.")
                status_label.setStyleSheet("color: red;")
                return
            
            if InvelionReader is None:
                status_label.setText("Ошибка: модуль rfid_impinj_invelion.py не найден!")
                status_label.setStyleSheet("color: red;")
                return

            status_label.setText(f"Тестирование связи с {current_port} (Python Native)...")
            status_label.setStyleSheet("color: orange;")
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()

            try:
                # Инициализируем нативный Python ридер на мгновение
                self.active_test_reader = InvelionReader(port=current_port, baudrate=real_baudrate)
                self.active_test_reader.external_parse_callback = lambda pkt: None 
                
                if self.active_test_reader.connect():
                    # Пауза 150мс для стабилизации, чтобы железка успела ответить на системный open()
                    import time
                    time.sleep(0.15)
                    
                    # МГНОВЕННО ОТКЛЮЧАЕМСЯ, освобождая дескриптор для операционной системы
                    self.active_test_reader.disconnect()
                    self.active_test_reader = None
                    
                    status_text = f"STATUS: OK ({current_port} | Связь установлена, порт успешно освобожден)"
                    status_label.setText(status_text)
                    status_label.setStyleSheet("color: green;")
                else:
                    self.active_test_reader = None
                    status_label.setText(f"STATUS: Не удалось открыть {current_port} (Проверьте кабель/номер порта)")
                    status_label.setStyleSheet("color: red;")
                    
            except Exception as e:
                if hasattr(self, "active_test_reader") and self.active_test_reader:
                    try: self.active_test_reader.disconnect()
                    except Exception: pass
                self.active_test_reader = None
                status_label.setText(f"Ошибка теста связи: {e}")
                status_label.setStyleSheet("color: red;")
            return


        
        # ---- СТАНДАРТНАЯ ЛОГИКА ДЛЯ IMPINJ R2000 (DLL) ----
        from sportorg.modules.rfid_impinj.rfid_impinj import detect_impinj_hardware
        ports_to_check = [f"COM{i}" for i in range(1, 21)] if current_port == "auto" else [current_port]
        
        if current_port == "auto":
            status_label.setText(translate("Scanning COM ports..."))
            status_label.setStyleSheet("color: orange;")
        else:
            status_label.setText(f"{translate('Checking')} {current_port}...")
            status_label.setStyleSheet("color: gray;")
            
        from PySide6.QtWidgets import QApplication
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
                f"{translate('Type')}: 0x{device_info['type']} | "
                f"FW: v{device_info['version']} | "
                f"{translate('Ports')}: {device_info['ports_count']})"
            )
            status_label.setText(status_text)
            status_label.setStyleSheet("color: green;")
        else:
            if current_port == "auto":
                status_label.setText(translate("STATUS: Impinj Reader not found on COM1-COM20"))
            else:
                status_label.setText(f"{translate('STATUS: Connection error to')} {current_port}")
            status_label.setStyleSheet("color: red;")

    def start_assignment_process(self):
        if not self.runners_queue:
            self.assign_status_lbl.setText(translate("Очередь пуста."))
            return
            
        if self.assign_timer.isActive():
            self.stop_assignment_process("Ожидание прошивки отменено пользователем.")
            return

        hw_type = self.type_combo.currentData()
        current_port = self.port_combo.currentData()
        current_baud_idx = self.baud_combo.currentData()

        if current_port == "auto":
            self.assign_status_lbl.setText(translate("Ошибка: выберите конкретный COM-порт для прошивки."))
            self.assign_status_lbl.setStyleSheet("color: red;")
            return

        baud_map = {0: 9600, 1: 19200, 2: 38400, 5: 56200, 6: 115200}
        real_baudrate = baud_map.get(current_baud_idx, 115200)

        # ВЕТКА: INVELION / JRMEN (PYTHON NATIVE)
        if hw_type == "invelion":
            if InvelionReader is None:
                self.assign_status_lbl.setText("Ошибка: модуль rfid_impinj_invelion.py не подключен.")
                self.assign_status_lbl.setStyleSheet("color: red;")
                return

            try:
                if hasattr(self, "active_test_reader") and self.active_test_reader is not None:
                    try: self.active_test_reader.disconnect()
                    except Exception: pass
                    self.active_test_reader = None
                    self.btn_check_connection.setText(translate("Проверить подключение"))

                self.invelion_reader = InvelionReader(port=current_port, baudrate=real_baudrate)
                self.invelion_detected_epc = None
                
                def custom_parse_packet(packet):
                    cmd = packet[3]
                    data = packet[4:-1]
                    if cmd == 0x89 and len(data) > 0:
                        self.invelion_detected_epc = "".join(f"{b:02X}" for b in data).upper()[:24]

                self.invelion_reader.external_parse_callback = custom_parse_packet
                
                if not self.invelion_reader.connect():
                    self.assign_status_lbl.setText("Ошибка: Не удалось открыть порт контроллера Invelion.")
                    self.assign_status_lbl.setStyleSheet("color: red;")
                    self.invelion_reader = None
                    return
                
                active_ant = 0
                for idx, cb in enumerate(self.antenna_checkboxes):
                    if cb.isChecked():
                        active_ant = idx
                        break
                
                import time
                self.invelion_reader.set_work_antenna(active_ant)
                time.sleep(0.1)
                self.invelion_reader.set_output_power(self.power_spin.value())
                time.sleep(0.1)
                self.invelion_reader.start_inventory()
                
            except Exception as e:
                self.assign_status_lbl.setText(f"Ошибка запуска Invelion: {e}")
                self.assign_status_lbl.setStyleSheet("color: red;")
                if self.invelion_reader: self.invelion_reader.disconnect()
                self.invelion_reader = None
                return



        # ВЕТКА: IMPINJ R2000 (DLL)
        else:
            if self.local_frm_handle.value >= 0 and self.local_dll is not None:
                self.assign_status_lbl.setText(translate("Ожидание чипа... Положите ОДИН чип на антенну."))
                self.assign_status_lbl.setStyleSheet("color: orange;")
                self.assign_timer.start(1000)
                return

            try:
                base_dir = os.path.dirname(os.path.abspath(__file__))
                libs_dir = os.path.abspath(os.path.join(base_dir, "..", "..", "libs", "rfid_impinj"))
                dll_path = os.path.join(libs_dir, "UHFReader288.dll")
                
                if hasattr(os, 'add_dll_directory'):
                    try: os.add_dll_directory(os.path.dirname(dll_path))
                    except Exception: pass
                    
                self.local_dll = ctypes.WinDLL(dll_path, winmode=0)
                port_num = int("".join(filter(str.isdigit, str(current_port))))
                self.local_com_adr = ctypes.c_ubyte(0xFF)
                self.local_frm_handle = ctypes.c_int(-1)
                
                res = self.local_dll.OpenComPort(ctypes.c_int(port_num), ctypes.byref(self.local_com_adr), ctypes.c_ubyte(current_baud_idx), ctypes.byref(self.local_frm_handle))
                if res != 0 or self.local_frm_handle.value < 0:
                    self.assign_status_lbl.setText(translate("Ошибка: Порт занят или ридер не ответил."))
                    self.assign_status_lbl.setStyleSheet("color: red;")
                    self.local_frm_handle = ctypes.c_int(-1)
                    self.local_dll = None
                    return
                    
                saved_power = self.power_spin.value()
                self.local_dll.SetRfPower(ctypes.byref(self.local_com_adr), ctypes.c_ubyte(saved_power), self.local_frm_handle)
                
            except Exception as e:
                self.assign_status_lbl.setText(f"Ошибка инициализации порта DLL: {e}")
                self.assign_status_lbl.setStyleSheet("color: red;")
                self.local_frm_handle = ctypes.c_int(-1)
                self.local_dll = None
                return

        self.btn_start_assign.setText(translate("Отмена"))
        self.btn_start_assign.setStyleSheet("padding: 10px; font-weight: bold; background-color: #f44336; color: white;")
        
        self.last_written_epc = None
        self.assign_status_lbl.setText(translate("Ожидание чипа... Положите ОДИН чип на антенну."))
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

        # ОБРАБОТКА ДЛЯ СТАНДАРТНОЙ DLL (IMPINJ R2000)
        else:
            if self.local_frm_handle.value < 0:
                self.stop_assignment_process("Сбой дескриптора.")
                return
                
            active_antennas = [idx for idx, cb in enumerate(self.antenna_checkboxes) if cb.isChecked()]
            if not active_antennas: active_antennas = [0]
                
            if not hasattr(self, "_current_assign_ant_idx"): self._current_assign_ant_idx = 0
            ant_to_switch = active_antennas[self._current_assign_ant_idx % len(active_antennas)]
            self._current_assign_ant_idx += 1
            
            ant_mask = ctypes.c_ubyte(1 << ant_to_switch)
            self.local_dll.SetAntennaMultiplexing(ctypes.byref(self.local_com_adr), ant_mask, self.local_frm_handle)
            
            from time import sleep
            sleep(0.04)

            BYTE = ctypes.c_ubyte
            epc_buffer = (BYTE * 2000)()
            epc_length = ctypes.c_int(0)
            card_num = ctypes.c_int(0)
            
            self.local_dll.SingleTagInventory_G2(
                ctypes.byref(self.local_com_adr), epc_buffer, ctypes.byref(epc_length), 
                ctypes.byref(card_num), self.local_frm_handle
            )

            if card_num.value == 0:
                if self.last_written_epc is not None: self.last_written_epc = None
                self.assign_status_lbl.setText(translate("Ожидание чипа... Положите чип на антенну."))
                self.assign_status_lbl.setStyleSheet("color: orange;")
                return
            elif card_num.value > 1:
                self.assign_status_lbl.setText(f"В зоне обнаружено {card_num.value} меток! Оставьте только ОДНУ.")
                self.assign_status_lbl.setStyleSheet("color: red;")
                return
                
            read_epc_bytes = [epc_buffer[i] for i in range(1, epc_length.value + 1)]
            current_tag_hex = "".join(f"{b:02X}" for b in read_epc_bytes).upper()[:24]

        # ОБЩАЯ КОРНЕВАЯ ЛОГИКА ВАЛИДАЦИИ ЧИПА
        if current_tag_hex is None:
            if hw_type == "invelion":
                if self.last_written_epc is not None: self.last_written_epc = None
                self.assign_status_lbl.setText(translate("Ожидание чипа... Положите чип на антенну."))
                self.assign_status_lbl.setStyleSheet("color: orange;")
            return

        if self.last_written_epc and current_tag_hex == self.last_written_epc:
            return

        current_race = race()
        if current_race:
            try: detected_card_id = int(current_tag_hex)
            except ValueError: detected_card_id = None

            if detected_card_id is not None:
                for person in current_race.persons:
                    db_card = getattr(person, 'card_number', None)
                    if db_card and int(db_card) == detected_card_id:
                        person_name = getattr(person, 'name', translate("Неизвестный"))
                        person_bib = getattr(person, 'bib', "---")
                        duplicate_msg = (
                            f"⚠️ ВНИМАНИЕ: ЭТОТ ЧИП УЖЕ ЗАРЕГИСТРИРОВАН!\n"
                            f"Привязан к: № {person_bib} — {person_name}\n"
                            f"Записанный чип ID: {detected_card_id}\n"
                            f"❌ ПЕРЕЗАПИСЬ ЗАБЛОКИРОВАНА. Уберите чип!"
                        )
                        self.assign_status_lbl.setText(duplicate_msg)
                        self.assign_status_lbl.setStyleSheet("color: #cc0000; font-size: 13px; font-weight: bold;")
                        return

        self.assign_timer.stop()
        self.assign_status_lbl.setText(translate("Чип проверен и обнаружен! Прошивка..."))
        self.assign_status_lbl.setStyleSheet("color: #0055ff;")
        next_runner = self.runners_queue[0]
        target_chip_id = str(getattr(next_runner, 'bib', None))
        
        try:
            num_int = int(target_chip_id)
            hex_str = f"{num_int:024d}"
        except ValueError:
            hex_str = str(target_chip_id)[:24].zfill(24)

        logging.root.info(f"[RFID-ASSIGN] Подготовленный номер: {hex_str}")

        if hw_type == "invelion":
            write_bytes = [int(hex_str[i:i+2], 16) for i in range(0, len(hex_str), 2)]
            password = [0x00, 0x00, 0x00, 0x00]
            membank = 0x01
            word_add = 0x02
            word_cnt = len(write_bytes) // 2
            
            payload = password + [membank, word_add, word_cnt] + write_bytes
            self.invelion_reader._send_command(0x82, payload)
            
            from time import sleep
            sleep(0.4)
            self.on_write_completed(True, target_chip_id, hex_str.upper())
            
        else:
            BYTE = ctypes.c_ubyte
            write_epc_bytes = [int(hex_str[i:i+2], 16) for i in range(0, len(hex_str), 2)]
            c_epc_array = (BYTE * len(write_epc_bytes))(*write_epc_bytes)
            c_enum = BYTE(len(hex_str) // 4)
            c_password = (BYTE * 4)(0, 0, 0, 0)
            c_error_code = ctypes.c_int(0)

            write_res = self.local_dll.WriteEPC_G2(
                ctypes.byref(self.local_com_adr), c_password, c_epc_array, c_enum, 
                ctypes.byref(c_error_code), self.local_frm_handle
            )
            
            if write_res != 0:
                self.on_write_completed(False, f"Ошибка записи EPC DLL (Код: {write_res})", None)
                return

            self.on_write_completed(True, target_chip_id, hex_str.upper())

    def stop_assignment_process(self, msg=None):
        self.assign_timer.stop()
     #   from PySide6.QtWidgets import QApplication
     #   QApplication.processEvents()
        
        if self.invelion_reader:
            try: self.invelion_reader.disconnect()
            except Exception as e: logging.root.error(f"[RFID-ASSIGN] Ошибка закрытия Invelion: {e}")
            self.invelion_reader = None

        if self.local_frm_handle.value >= 0 and self.local_dll is not None:
            try: self.local_dll.CloseSpecComPort(self.local_frm_handle.value)
            except Exception as e: logging.root.error(f"[RFID-ASSIGN] Ошибка закрытия COM DLL: {e}")
        
        self.local_frm_handle = ctypes.c_int(-1)
        self.local_dll = None
            
        self.btn_start_assign.setText(translate("Прописать чип"))
        self.btn_start_assign.setStyleSheet("padding: 10px; font-weight: bold; background-color: #4CAF50; color: white;")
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
                    self.assign_status_lbl.setText(f"Ошибка: номер '{message}' должен состоять только из цифр!")
                    self.assign_status_lbl.setStyleSheet("color: red;")
                    return
                
            self.on_group_selected()
            remaining = len(self.runners_queue)
            from datetime import datetime
            current_time = datetime.now().strftime("%H:%M:%S")
            
            info_msg = (
                f"🎉 УСПЕШНО ЗАПИСАН ЧИП № {message}\n"
                f"📦 Оставшаяся очередь: {remaining} чел.\n"
                f"🛑 👉 УБЕРИТЕ ПРОШИТЫЙ ЧИП С АНТЕННЫ ДЛЯ ПРОДОЛЖЕНИЯ!"
            )
            
            if self.runners_queue:
                self.assign_status_lbl.setText(info_msg)
                self.assign_status_lbl.setStyleSheet("color: #2e7d32; font-size: 13px; font-weight: bold;")
                
                if self.type_combo.currentData() == "invelion" and self.invelion_reader:
                    self.invelion_reader.start_inventory()
                    
                self.assign_timer.start(1000)
            else:
                status_done = translate("Все участники группы успешно прописаны!")
                self.stop_assignment_process(f"🎉 УСПЕШНО ЗАПИСАН ПОСЛЕДНИЙ ЧИП № {message}!\n\n{status_done}")
        else:
            self.stop_assignment_process()
            self.assign_status_lbl.setText(f"{translate('Ошибка')}: {message}")
            self.assign_status_lbl.setStyleSheet("color: red;")

    def save_settings(self):
        self.stop_assignment_process()
        obj = race()
        antenna_mask = 0
        for idx, cb in enumerate(self.antenna_checkboxes):
            if cb.isChecked(): antenna_mask |= (1 << idx)
            
        obj.set_setting("rfid_hardware_type", self.type_combo.currentData())
        obj.set_setting("impinj_port", self.port_combo.currentData())
        obj.set_setting("impinj_baud_rate_idx", self.baud_combo.currentData())
        obj.set_setting("impinj_antenna_mask", antenna_mask)
        
        if len(self.antenna_checkboxes) > 0:
            obj.set_setting("impinj_hardware_ports", len(self.antenna_checkboxes))
      
        obj.set_setting("impinj_rf_power", self.power_spin.value())
        obj.set_setting("impinj_check_ant", self.check_ant_box.isChecked())
        obj.set_setting("impinj_assign_mode_enabled", self.assign_mode_cb.isChecked())
        obj.set_setting("impinj_filter_by_group", self.filter_group_cb.isChecked())


    def hideEvent(self, event):
        """Срабатывает при скрытии виджета (в т.ч. при закрытии родительского QDialog по Отмена / X)"""
        self.stop_assignment_process()
        super().hideEvent(event)

    def closeEvent(self, event):
        """Срабатывает при прямом закрытии виджета"""
        self.stop_assignment_process()
        super().closeEvent(event)

    def __del__(self):
        """Страховочное освобождение порта при сборке мусора"""
        try:
            if getattr(self, "invelion_reader", None):
                self.invelion_reader.disconnect()
            if getattr(self, "local_frm_handle", None) and self.local_frm_handle.value >= 0 and getattr(self, "local_dll", None):
                self.local_dll.CloseSpecComPort(self.local_frm_handle.value)
        except Exception:
            pass
