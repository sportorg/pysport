import os
import ctypes
import logging
from queue import Empty, Queue
from threading import Event, main_thread
from time import sleep

from PySide6.QtCore import QThread, Signal
from sportorg.common.otime import OTime
from sportorg.models import memory
from sportorg.models.memory import race

BYTE = ctypes.c_ubyte

# Транспортный контейнер для обмена сообщениями между потоками
class ImpinjCommand:
    def __init__(self, command, data=None):
        self.command = command
        self.data = data
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QScrollArea, QFrame, QApplication
)
from sportorg.models.memory import race


class FinishRowWidget(QFrame):
    """Отдельная строка финишировавшего участника на табло"""
    def __init__(self, bib: str, place: str, name: str, time_str: str):
        super().__init__()
        self.setObjectName("FinishRow")
        self.setStyleSheet("""
            #FinishRow {
                background-color: #1e222a;
                border-bottom: 2px solid #2c313c;
                border-radius: 6px;
                margin: 2px 8px;
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 12)
        layout.setSpacing(24)

        # 1. Нагрудный номер — БОЛЬШОЙ ШРИФТ
        lbl_bib = QLabel(str(bib))
        lbl_bib.setFont(QFont("Arial", 48, QFont.Bold))
        lbl_bib.setStyleSheet("color: #ffcc00; min-width: 160px;")
        lbl_bib.setAlignment(Qt.AlignCenter)

        # 2. Блок справа: Место и ФИО — ШРИФТ МЕНЬШЕ
        info_layout = QVBoxLayout()
        info_layout.setSpacing(4)

        # Верхняя строка: Место + Время финиша
        top_row = QHBoxLayout()
        lbl_place = QLabel(f"Место: {place}")
        lbl_place.setFont(QFont("Arial", 24, QFont.Bold))
        lbl_place.setStyleSheet("color: #4cd964;")

        lbl_time = QLabel(time_str)
        lbl_time.setFont(QFont("Arial", 22))
        lbl_time.setStyleSheet("color: #8e96a4;")
        lbl_time.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        top_row.addWidget(lbl_place)
        top_row.addStretch()
        top_row.addWidget(lbl_time)

        # Нижняя строка: ФИО участника
        lbl_name = QLabel(name)
        lbl_name.setFont(QFont("Arial", 28, QFont.DemiBold))
        lbl_name.setStyleSheet("color: #ffffff;")

        info_layout.addLayout(top_row)
        info_layout.addWidget(lbl_name)

        layout.addWidget(lbl_bib)
        layout.addLayout(info_layout, stretch=1)


class FinishScoreboardWindow(QWidget):
    """Окно финишного табло для второго монитора"""
    def __init__(self, max_rows=30):
        super().__init__()
        self.max_rows = max_rows
        self.setWindowTitle("Финишное табло — SportOrg")
        self.resize(1024, 768)
        self.setStyleSheet("background-color: #14171d;")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Заголовок табло
        header = QLabel("ФИНИШ / РЕЗУЛЬТАТЫ")
        header.setFont(QFont("Arial", 22, QFont.Bold))
        header.setStyleSheet("""
            background-color: #0d0f13; 
            color: #ffffff; 
            padding: 14px; 
            border-bottom: 2px solid #2c313c;
        """)
        header.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(header)

        # Прокручиваемая область
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet("border: none; background-color: #14171d;")

        self.container = QWidget()
        self.rows_layout = QVBoxLayout(self.container)
        self.rows_layout.setAlignment(Qt.AlignTop)
        self.rows_layout.setSpacing(6)
        self.scroll_area.setWidget(self.container)

        main_layout.addWidget(self.scroll_area)

        # Таймер для плавной прокрутки вниз к последним финишировавшим
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(20)
        self._scroll_timer.timeout.connect(self._smooth_scroll_step)
        self._target_scroll = 0

    def add_result(self, result_obj):
        """Слот для приема объекта результата от RFID или из таблицы SportOrg"""
        person = getattr(result_obj, "person", None)
        
        # Если участник еще не привязан к результату в момент считывания чипа, ищем по номеру чипа
        if not person:
            card_num = getattr(result_obj, "card_number", 0)
            for p in race().persons:
                if p.card_number == card_num:
                    person = p
                    break

        if person:
            bib = person.bib if person.bib else str(getattr(result_obj, "card_number", "-"))
            name = person.full_name
        else:
            bib = str(getattr(result_obj, "card_number", "???"))
            name = "Неизвестный участник"

        # Место (если уже рассчитано в протоколе)
        place_val = getattr(result_obj, "place", None)
        place_str = str(place_val) if place_val and place_val > 0 else "—"

        # Время финиша
        finish_time = getattr(result_obj, "finish_time", None)
        time_str = str(finish_time) if finish_time else ""

        # Создаем и добавляем карточку в список
        row = FinishRowWidget(bib=bib, place=place_str, name=name, time_str=time_str)
        self.rows_layout.addWidget(row)

        # Удаляем старые строки сверху, чтобы не перегружать память при массовом финише
        if self.rows_layout.count() > self.max_rows:
            old_item = self.rows_layout.takeAt(0)
            if old_item and old_item.widget():
                old_item.widget().deleteLater()

        # Запускаем плавную прокрутку после отрисовки виджета
        QTimer.singleShot(50, self._start_smooth_scroll)

    def _start_smooth_scroll(self):
        scrollbar = self.scroll_area.verticalScrollBar()
        self._target_scroll = scrollbar.maximum()
        if not self._scroll_timer.isActive():
            self._scroll_timer.start()

    def _smooth_scroll_step(self):
        scrollbar = self.scroll_area.verticalScrollBar()
        current = scrollbar.value()
        diff = self._target_scroll - current
        if abs(diff) <= 2:
            scrollbar.setValue(self._target_scroll)
            self._scroll_timer.stop()
        else:
            # Плавное замедление (easing)
            step = max(1, int(diff * 0.2))
            scrollbar.setValue(current + step)

    def keyPressEvent(self, event):
        """По нажатию F11 разворачиваем табло на весь экран на текущем мониторе"""
        if event.key() == Qt.Key_F11:
            if self.isFullScreen():
                self.showNormal()
            else:
                self.showFullScreen()
        super().keyPressEvent(event)


class ImpinjThread(QThread):
    def __init__(self, port, queue, stop_event, logger, INFO=False):
        self.port = port
        super().__init__()
        self.setObjectName(self.__class__.__name__)
        self._queue = queue
        self._stop_event = stop_event
        self._logger = logger
        self._INFO = INFO
        self.timeout_list = {}
        self.timeout = race().get_setting("readout_duplicate_timeout", 15000)
        
        self.dll = None
        self.native_reader = None
        self.frm_handle = ctypes.c_int(-1)
        self.com_adr = BYTE(0xFF)
        self._logger.info(f"[RFID-INFO] Thread initialized. Assigned port from configurations: {self.port}")

    def _init_dll(self):
        try:
            base_dir = os.path.dirname(os.path.abspath(__file__))
            dll_path = os.path.abspath(os.path.join(base_dir, "..", "..", "libs", "rfid_impinj", "UHFReader288.dll"))
            self._logger.info(f"[RFID-INFO] Attempting to load DLL at path: {dll_path}")
            
            if hasattr(os, 'add_dll_directory'):
                try: os.add_dll_directory(os.path.dirname(dll_path))
                except Exception: pass
            
            self.dll = ctypes.WinDLL(dll_path, winmode=0)
            self._logger.info("[RFID-INFO] Library UHFReader288.dll successfully loaded into memory.")
            return True
        except Exception as e:
            self._logger.error(f"[RFID-INFO] CRITICAL ERROR loading UHFReader288.dll: {e}")
            return False
    def connect_reader(self):
        """Конфигурация и запуск выбранного типа оборудования перед стартом соревнований"""
        hw_type = race().get_setting("rfid_hardware_type", "impinj_r2000")
        
        # ==================================================================
        # РЕЖИМ 1: INVELION / JRMEN (PYTHON NATIVE / БИНАРНЫЙ ОБМЕН)
        # ==================================================================
        if hw_type == "invelion":
            self._logger.info("[RFID-INFO] Выбран режим Invelion (Python Native). Подключаем бинарный протокол...")
            try:
                from sportorg.modules.rfid_impinj.rfid_impinj_invelion import UHFReader as InvelionReader
                self.native_reader = InvelionReader(port=self.port, baudrate=115200)
                
                def main_race_parse_packet(packet):
                    if len(packet) > 4:
                        cmd = packet[3]
                        
                        # Логируем ответы на команды настройки (0x62 детектор антенн, 0x74 выбор антенны, 0x76 мощность)
                        if cmd in (0x62, 0x74, 0x76):
                            err_code = packet[4] if len(packet) > 5 else -1
                            return

                        if cmd == 0x89:
                            # Пакет ошибки (Len=0x04 -> 6 байт, например 0x22 = нет антенны)

                            if len(packet) == 6:
                                err_code = packet
                                if err_code == 0x22:
                                    self._logger.warning(
                                        "[RFID-INVELION] Антенна не подключена. Отключите неиспользуемые антенны в настройках (err 0x22), "
                                        "или отключите защитный режим антенн, если вы уверены, что она подключена."
                                    )
                                else:
                                    self._logger.warning(f"[RFID-INVELION] Ошибка опроса контроллера (err 0x{err_code:02X})")
                                return

                            # Завершающий пакет раунда (Len=0x0A -> 12 байт: AntID, ReadRate, TotalRead)
                            if len(packet) == 12:
                                total_read = int.from_bytes(packet[7:11], byteorder='big')
                                self._logger.debug(f"[RFID-INVELION-END] Раунд 0x89 завершен. Ant={packet[4]}, TotalRead={total_read}")
                                return

                            # Пакет с обнаруженной меткой (>= 13 байт: FreqAnt(1) + PC(2) + EPC(N) + RSSI(1))
                            if len(packet) >= 13:
                                freq_ant = packet[4]
                                pc_bytes = packet[5:7]
                                epc_bytes = packet[7:-2]
                                rssi_val = packet[-2]
                                
                                raw_hex = "".join(f"{b:02X}" for b in epc_bytes).upper()
                                cleaned_hex = raw_hex.lstrip("0")
                                detected_epc = cleaned_hex if cleaned_hex else "0"
                                physical_antenna = (freq_ant & 0x07) + 1
                                
                              #  self._logger.info(
                              #      f"[RFID-INVELION-TAG] МЕТКА! RAW_EPC={raw_hex} | Clean={detected_epc} | "
                              #     f"PC={pc_bytes.hex().upper()} | Ant={physical_antenna} | RSSI=0x{rssi_val:02X}"
                              #  )
                                
                                card_data = {
                                    "epc": " ".join(detected_epc[i:i+2] for i in range(0, len(detected_epc), 2)),
                                    "time": OTime.now(),
                                    "antenna": int(physical_antenna)
                                }
                                
                                epc_key = card_data["epc"]
                                current_time = card_data["time"]
                                
                                if epc_key not in self.timeout_list or current_time - self.timeout_list[epc_key] >= OTime(msec=self.timeout):
                                    self.timeout_list[epc_key] = current_time
                                    self._queue.put(ImpinjCommand("card_data", card_data), timeout=1)
                                   # self._logger.info(f"[RFID-INVELION-QUEUE] Метка {epc_key} отправлена в очередь результатов.")
                            else:
                                self._logger.warning(f"[RFID-INVELION-UNK] Неизвестная длина пакета 0x89: {len(packet)} байт | {packet.hex(' ').upper()}")


                self.native_reader.external_parse_callback = main_race_parse_packet
                
                if self.native_reader.connect():
                    self._logger.info(f"[RFID-INFO] Контроллер Invelion успешно запущен на {self.port}")
                    safe_mode_enabled = bool(race().get_setting("impinj_check_ant", True))
                    detector_status = 0x05 if safe_mode_enabled else 0x00
                    self.native_reader._send_command(0x62, [detector_status])
                    sleep(0.1)
                    
                    saved_power = race().get_setting("impinj_rf_power", 30)
                    self.native_reader.set_output_power(int(saved_power))
                    sleep(0.1)
                    # Включаем встроенный зуммер контроллера (0x01 = сигнал при обнаружении метки в раунде, 0x00 = без звука)
                    self.native_reader.set_beeper_mode(0x01)
                    sleep(0.1)

                    self.native_reader.start_inventory(0xFF)
                    return True
                return False
            except Exception as e:
                self._logger.error(f"[RFID-INFO] Ошибка запуска нативной Python сессии: {e}")
                return False

        # ==================================================================
        # РЕЖИМ 2: СТАНДАРТНЫЙ IMPINJ R2000 (C++ DLL)
        # ==================================================================
        else:
            if not self._init_dll(): return False
            port_num = int("".join(filter(str.isdigit, str(self.port)))) if self.port and "".join(filter(str.isdigit, str(self.port))) else 0
            if port_num == 0: return False

            saved_baud_idx = race().get_setting("impinj_baud_rate_idx", 6)
            baud_rate = BYTE(int(saved_baud_idx))

            self._logger.info(f"[RFID-INFO] Открытие COM-порта: COM{port_num} via DLL (BaudIdx: {baud_rate.value})")
            res = self.dll.OpenComPort(ctypes.c_int(port_num), ctypes.byref(self.com_adr), baud_rate, ctypes.byref(self.frm_handle))
            
            if res == 0 and self.frm_handle.value >= 0:
                self._logger.info(f"[RFID-INFO] COM-порт успешно открыт. FrmHandle: {self.frm_handle.value}")


                # --- ДИАГНОСТИКА КОНФИГУРАЦИИ ПОРТОВ ---
                v_info = (BYTE * 2)()
                r_type, tr_t, dmax, dmin, pwr, stime, ant_cfg0, beep, ant_cfg1, chk_ant = [BYTE(0) for _ in range(10)]
                info_res = self.dll.GetReaderInformation(
                    ctypes.byref(self.com_adr), v_info, ctypes.byref(r_type),
                    ctypes.byref(tr_t), ctypes.byref(dmax), ctypes.byref(dmin),
                    ctypes.byref(pwr), ctypes.byref(stime), ctypes.byref(ant_cfg0),
                    ctypes.byref(beep), ctypes.byref(ant_cfg1), ctypes.byref(chk_ant),
                    self.frm_handle
                )
                self._logger.info(
                    f"[RFID-DLL-DIAG] GetReaderInfo res={info_res} | Type=0x{r_type.value:02X} | "
                    f"AntCfg0=0x{ant_cfg0.value:02X} (bin:{ant_cfg0.value:08b}) | "
                    f"AntCfg1=0x{ant_cfg1.value:02X} | CheckAnt={chk_ant.value}"
                )
                # ---------------------------------------
                
                saved_power = race().get_setting("impinj_rf_power", 30)
                pwr_res = self.dll.SetRfPower(ctypes.byref(self.com_adr), BYTE(saved_power), self.frm_handle)
         #      self.dll.SetRfPower(ctypes.byref(self.com_adr), BYTE(int(saved_power)), self.frm_handle)
                self._logger.info(f"[RFID-DLL-DIAG] Запрос установки мощности: {saved_power} dBm -> код ответа: {pwr_res}")

                self.dll.GetReaderInformation(
                    ctypes.byref(self.com_adr), v_info, ctypes.byref(r_type),
                    ctypes.byref(tr_t), ctypes.byref(dmax), ctypes.byref(dmin),
                    ctypes.byref(pwr), ctypes.byref(stime), ctypes.byref(ant_cfg0),
                    ctypes.byref(beep), ctypes.byref(ant_cfg1), ctypes.byref(chk_ant),
                    self.frm_handle
                )
                self._logger.info(f"[RFID-DLL-DIAG] Реальная мощность в контроллере: {pwr.value} dBm")
                saved_mask = int(race().get_setting("impinj_antenna_mask", 1))
                if saved_mask == 0:
                    saved_mask = 0xFF  # Если маска пустая, разрешаем все 8 портов
                try:
                    mux_res = self.dll.SetAntennaMultiplexing(
                        ctypes.byref(self.com_adr),
                        BYTE(saved_mask & 0xFF),
                        self.frm_handle
                     )
                    self._logger.info(f"[RFID-DLL-DIAG] SetAntennaMultiplexing mask=0x{saved_mask & 0xFF:02X} -> res={mux_res}")
                except Exception as e:
                    self._logger.warning(f"[RFID-DLL-DIAG] SetAntennaMultiplexing error: {e}")

                check_ant_val = BYTE(1 if bool(race().get_setting("impinj_check_ant", True)) else 0)
                try: self.dll.SetCheckAnt(ctypes.byref(self.com_adr), check_ant_val, self.frm_handle)
                except Exception: pass
                return True
            
            self._logger.error(f"[RFID-INFO] Не удалось открыть COM-порт через DLL. Код ответа: {res}")
            return False
    def run(self):
        if not self.connect_reader():
            self._logger.error("[RFID-INFO] Not starting, controller not connected")
            return

        hw_type = race().get_setting("rfid_hardware_type", "impinj_r2000")
        
        # --- Ветка Invelion ---
        if hw_type == "invelion":
            self._logger.info("[RFID-INFO] Нативный поток финиша Invelion активен.")
            saved_mask = race().get_setting("impinj_antenna_mask", 1)
            active_antennas = [ant_idx for ant_idx in range(8) if saved_mask & (1 << ant_idx)]
            if not active_antennas: active_antennas = [0]
            
            loop_idx = 0
            self._logger.info(f"[RFID-INFO] Активные антенны Invelion (индексы 0..3): {active_antennas}")
            while main_thread().is_alive() and not self._stop_event.is_set():
                if self.native_reader:
                    current_ant = active_antennas[loop_idx % len(active_antennas)]
                    loop_idx += 1
                    self.native_reader.set_work_antenna(current_ant)
                    sleep(0.03)
                    self.native_reader.start_inventory(0xFF)
                sleep(0.15)
               
            if self.native_reader: self.native_reader.disconnect()
            return

        # --- Ветка стандартной Impinj C++ DLL ---
        self._logger.info("[RFID-INFO] Цикл Inventory_G2 через C++ DLL запущен.")
        loop_counter = 0
        saved_mask = int(race().get_setting("impinj_antenna_mask", 0))
        self._logger.info(f"[RFID-DLL-DIAG] Start loop with saved_mask={saved_mask} (bin:{saved_mask:08b})")

        while main_thread().is_alive() and not self._stop_event.is_set():
            loop_counter += 1
            try:
                saved_mask = race().get_setting("impinj_antenna_mask", 1)
                active_antennas = [ant_idx for ant_idx in range(8) if saved_mask & (1 << ant_idx)]
                if not active_antennas: active_antennas = [0]

                for ant_idx in active_antennas:
                    if self._stop_event.is_set(): break
                    
                    epc_buffer = (BYTE * 50000)()
                    ant_respond_byte = BYTE(0)
                    totallen = ctypes.c_int(0)
                    card_num = ctypes.c_int(0)
                    
                    in_ant_byte = ctypes.c_ubyte(0x80 | ant_idx)

                    res = self.dll.Inventory_G2(
                        ctypes.byref(self.com_adr), 
                        BYTE(4), BYTE(0), BYTE(0), (BYTE * 2)(0, 0), BYTE(0), (BYTE * 100)(), BYTE(0),
                        BYTE(0), BYTE(0), BYTE(0), BYTE(0), 
                        in_ant_byte, 
                        BYTE(1), BYTE(1),
                        epc_buffer, 
                        ctypes.byref(ant_respond_byte), 
                        ctypes.byref(totallen), 
                        ctypes.byref(card_num), 
                        self.frm_handle
                    )

                    #if loop_counter <= 3 or res not in (0x01, 0x02) or card_num.value > 0:
                    #    self._logger.info(
                    #        f"[RFID-DLL-STEP] Ant={ant_idx + 1} (InAnt=0x{in_ant_byte.value:02X}) -> "
                    #        f"res=0x{res:02X} | RespAnt=0x{ant_respond_byte.value:02X} | "
                    #        f"Cards={card_num.value} | TotalLen={totallen.value}"
                    #    )
                    
                    if card_num.value > 0 and totallen.value > 0:
                        bytes_data = [epc_buffer[i] for i in range(totallen.value)]
                        idx = 0
                        for _ in range(card_num.value):
                            if idx >= len(bytes_data): break
                                
                            epc_len = bytes_data[idx]
                            if idx + 1 + epc_len + 1 > len(bytes_data): break
                                
                            epc_start = idx + 1
                            epc_end = epc_start + epc_len
                            epc_bytes = bytes_data[epc_start:epc_end]
                            raw_hex = "".join(f"{b:02X}" for b in epc_bytes).upper()
                            
                            rssi_val = bytes_data[epc_end]
                            idx = epc_end + 1
                            
                            if epc_len & 0x40: idx += 7
                                
                            physical_antenna = ant_idx + 1
                            self._logger.info(f'[RFID-DLL-READ] TAG READ: {raw_hex} | Antenna: {physical_antenna} | RSSI: {rssi_val}')
                            
                            card_data = {
                                "epc": " ".join(raw_hex[i:i+2] for i in range(0, len(raw_hex), 2)),
                                "time": OTime.now(),
                                "antenna": int(physical_antenna)
                            }
                            
                            epc_key = card_data["epc"]
                            current_time = card_data["time"]
                            if epc_key not in self.timeout_list or current_time - self.timeout_list[epc_key] >= OTime(msec=self.timeout):
                                self.timeout_list[epc_key] = current_time
                                self._queue.put(ImpinjCommand("card_data", card_data), timeout=1)
                                self._logger.info(f"[RFID-INFO] Tag {raw_hex} dispatched to routing queue.")

                if loop_counter % 50 == 0:
                    self._logger.info(f"[RFID-INFO] Multi-antenna pooling loop is running smoothly.")
            except Exception as e:
                self._logger.error(f"[RFID-INFO] Error inside loop: {e}", exc_info=True)
            sleep(0.02)

        if self.frm_handle.value >= 0:
            self.dll.CloseSpecComPort(self.frm_handle)
            self.frm_handle.value = -1

    def change_power_on_the_fly(self, power_dbm: int):
        try:
            if self.native_reader and self.native_reader.ser and self.native_reader.ser.is_open:
                self.native_reader.set_output_power(power_dbm)
                self._logger.info(f"[RFID-LIVE-POWER] Мощность изменена на {power_dbm} dBm")
        except Exception as e:
            self._logger.error(f"[RFID-LIVE-POWER] Сбой смены мощности: {e}")
class ResultThread(QThread):
    data_sender = Signal(object)
    
    def __init__(self, queue, stop_event, logger):
        super().__init__()
        self.setObjectName(self.__class__.__name__)
        self._queue = queue
        self._stop_event = stop_event
        self._logger = logger

    def run(self):
        sleep(1)
        while main_thread().is_alive() and not self._stop_event.is_set():
            try:
                cmd = self._queue.get(timeout=5)
                if cmd.command == "card_data":
                   # self._logger.info(f"[RFID-RESULT-FLOW] Поступила метка из очереди: {cmd.data['epc']}")
                    result_obj = self._get_result(cmd.data)
                    if result_obj:
                        self.data_sender.emit(result_obj)
            except Empty:
                pass
            except Exception as e:
                self._logger.exception(e)
  
    @staticmethod
    def _get_result(card_data):
        result = memory.race().new_result(memory.ResultRfidImpinj)
        result.finish_time = OTime()  # Сбрасываем OTime.now(), чтобы финиш брался из КП 90

        epc_str = str(card_data["epc"]).replace(" ", "").upper()

        if len(epc_str) > 8 and epc_str.startswith("3000"):
            short_epc = epc_str[-6:].lstrip("0")
            epc_str = short_epc if short_epc else "0"

        if epc_str.isdecimal():
            result.card_number = int(epc_str)
        else:
            try: result.card_number = int(epc_str, 16)
            except ValueError: result.card_number = 0
        # Создаем отметку (сплит) с номером КП 90
        split = memory.Split()
        split.code = str(memory.race().get_setting("system_finish_cp_number", 90))
        split.time = card_data["time"]
        result.splits.append(split)

        ant_num = card_data.get("antenna", 1)
        logging.root.info(f"[RFID-INFO]ЗАРЕГИСТРИРОВАН УЧАСТНИК: № {result.card_number} | Антенна {ant_num} ")
        #result.finish_time = card_data["time"]
        return result


class ImpinjClient:
    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(ImpinjClient, cls).__new__(cls, *args, **kwargs)
        return cls._instance

    def __init__(self):
        if not hasattr(self, "_initialized"):
            self._queue = Queue()
            self._stop_event = Event()
            self._impinj_thread = None
            self._result_thread = None
            self.port = None
            self._logger = logging.root
            self._call_back = None
            self._scoreboard = None
            self._initialized = True

    def open_scoreboard(self):
        """Открывает окно финишного табло (вызывать из меню или по кнопке в GUI)"""
        from sportorg.gui.dialogs.finish_scoreboard import FinishScoreboardWindow
        if self._scoreboard is None:
            self._scoreboard = FinishScoreboardWindow()
        self._scoreboard.show()
        self._scoreboard.raise_()
        
        # Если поток уже запущен, подключаем сигнал напрямую к табло
     #   if self._result_thread and not self._result_thread.isFinished():
     #       try:
      #          self._result_thread.data_sender.disconnect(self._scoreboard.add_result)
      #      except Exception:
      #          pass
      #      self._result_thread.data_sender.connect(self._scoreboard.add_result)

    def set_call(self, value):
        if self._call_back is None:
            self._call_back = value
        return self

    def start(self):
        self.port = race().get_setting("impinj_port", "auto")
        self._stop_event.clear()
        self._logger.info(f"[RFID-INFO] Impinj Client - START button pressed. Current port: {self.port}")
        
        if not self._impinj_thread or self._impinj_thread.isFinished():
            self._impinj_thread = ImpinjThread(self.port, self._queue, self._stop_event, self._logger, INFO=True)
            self._impinj_thread.start()
            
        if not self._result_thread or self._result_thread.isFinished():
            self._result_thread = ResultThread(self._queue, self._stop_event, self._logger)
            if self._call_back:
                self._result_thread.data_sender.connect(self._call_back)
            # Подключаем табло, если оно уже открыто
    #        if self._scoreboard:
     #           self._result_thread.data_sender.connect(self._scoreboard.add_result)
            self._result_thread.start()

    def stop(self):
        self._logger.info("[RFID-INFO] Impinj Client - STOP button pressed..")
        self._stop_event.set()

    def toggle(self):
        self.stop() if (self._impinj_thread and self._result_thread and not self._impinj_thread.isFinished() and not self._result_thread.isFinished()) else self.start()

    def is_alive(self):
        return bool(self._impinj_thread and self._result_thread and not self._impinj_thread.isFinished() and not self._result_thread.isFinished())

    # ВЕРНУЛИ МЕТОД ДЛЯ ЖИВОГО ИЗМЕНЕНИЯ МОЩНОСТИ ИЗ GUI ТУЛБАРА
    def set_live_power(self, power_dbm: int):
        """Интерфейсный мост: сохраняет значение в сессию гонки и пушит его в активный поток железа"""
        from sportorg.models.memory import race
        race().set_setting("impinj_rf_power", power_dbm)
        if self.is_alive() and self._impinj_thread:
            self._impinj_thread.change_power_on_the_fly(power_dbm)
def detect_impinj_hardware(port_str, baud_idx):
    """
    Универсальная функция опроса параметров ридера для UI менеджера подключения.
    Гарантированно освобождает COM-порт как для Impinj DLL, так и для Invelion.
    """
    hw_type = race().get_setting("rfid_hardware_type", "impinj_r2000")
    
    # ==================================================================
    # ПРОВЕРКА ДЛЯ РЕЖИМА INVELION (Нативный Python протокол)
    # ==================================================================
    if hw_type == "invelion":
        try:
            from sportorg.modules.rfid_impinj.rfid_impinj_invelion import UHFReader as InvelionReader
            logging.root.info(f"[RFID-DETECTOR] Запущена экспресс-проверка порта {port_str} для Invelion...")
            
            # Создаем временный объект ридера
            test_reader = InvelionReader(port=port_str, baudrate=115200)
            
            # Пытаемся подключиться
            if test_reader.connect():
                # Короткая пауза для стабилизации потока
                sleep(0.1) 
                
                # МГНОВЕННО ЗАКРЫВАЕМ ПОРТ, чтобы не блокировать его в Windows!
                test_reader.disconnect()
                
                logging.root.info(f"[RFID-DETECTOR] Проверка Invelion на {port_str} успешна. Порт освобожден.")
                return {
                    "port": port_str,
                    "ports_count": 8,
                    "version": "Native",
                    "type": "Invelion / JRMEN",
                    "chip": "Python-Serial",
                    "model": "Invelion Controller"
                }
            else:
                logging.root.error(f"[RFID-DETECTOR] Не удалось открыть порт {port_str} для Invelion.")
                return None
        except Exception as e:
            logging.root.error(f"[RFID-DETECTOR] Сбой экспресс-теста Invelion: {e}")
            return None

    # ==================================================================
    # ПРОВЕРКА ДЛЯ РЕЖИМА STANDARD IMPINJ (C++ DLL)
    # ==================================================================
    try:
        import configparser
        base_dir = os.path.dirname(os.path.abspath(__file__))
        libs_dir = os.path.abspath(os.path.join(base_dir, "..", "..", "libs", "rfid_impinj"))

        ini_path = os.path.join(libs_dir, "ReaderType.ini")
        dll_path = os.path.join(libs_dir, "UHFReader288.dll")
        
        config = configparser.ConfigParser(comment_prefixes=';')
        if os.path.exists(ini_path):
            config.read(ini_path, encoding='utf-8')

        if not os.path.exists(dll_path):
            logging.root.error(f"[RFID-ERROR] DLL library not found at path: {dll_path}")
            return None
            
        if hasattr(os, 'add_dll_directory'):
            try: os.add_dll_directory(os.path.dirname(dll_path))
            except Exception: pass
                
        dll = ctypes.WinDLL(dll_path, winmode=0)
        port_num = int("".join(filter(str.isdigit, str(port_str)))) if port_str else 0
        if port_num == 0:
            return None
            
        com_adr = ctypes.c_ubyte(0xFF)
        baud_rate = ctypes.c_ubyte(baud_idx)
        frm_handle = ctypes.c_int(0)
        
        result = dll.OpenComPort(ctypes.c_int(port_num), ctypes.byref(com_adr), baud_rate, ctypes.byref(frm_handle))
        if result != 0:
            return None
            
        try:
            version_info = (ctypes.c_ubyte * 2)()
            reader_type, tr_type, dmaxfre, dminfre, power_dbm, scan_time, ant_cfg0, beep_en, ant_cfg1, check_ant = [ctypes.c_ubyte(0) for _ in range(10)]
            
            info_res = dll.GetReaderInformation(
                ctypes.byref(com_adr), version_info, ctypes.byref(reader_type),
                ctypes.byref(tr_type), ctypes.byref(dmaxfre), ctypes.byref(dminfre),
                ctypes.byref(power_dbm), ctypes.byref(scan_time), ctypes.byref(ant_cfg0),
                ctypes.byref(beep_en), ctypes.byref(ant_cfg1), ctypes.byref(check_ant),
                frm_handle
            )
            
            hardware_ports = 4
            firmware_version = "0.0"
            reader_type_hex = "00"
            chip_type = "Unknown"
            model_name = "Unknown"
            
            if info_res == 0:
                type_code = reader_type.value
                reader_type_hex = f"0x{type_code:02X}"
                firmware_version = f"{version_info[0]}.{version_info[1]}"
                
                section_name = reader_type_hex
                if config.has_section(section_name):
                    hardware_ports = config.getint(section_name, "AntennaNum", fallback=4)
                    chip_type = config.get(section_name, "ChipType", fallback="EX10")
                    model_name = config.get(section_name, "RDVersion", fallback="UHF-Reader")
                else:
                    hardware_ports = 16 if ant_cfg1.value > 0 else (8 if ant_cfg0.value > 0x0F else 4)
                    model_name = f"Generic (Type {reader_type_hex})"
                    chip_type = "EX10/R2000"
                    
            return {
                "port": port_str,
                "ports_count": hardware_ports,
                "version": firmware_version,
                "type": reader_type_hex,
                "chip": chip_type,
                "model": model_name
            }
        finally:
            if frm_handle.value >= 0:
                dll.CloseSpecComPort(frm_handle.value)


        
        return {
            "port": port_str,
            "ports_count": hardware_ports,
            "version": firmware_version,
            "type": reader_type_hex,
            "chip": chip_type,
            "model": model_name
        }
    except Exception as e:
        logging.root.error(f"[RFID-ERROR] Critical detector error: {e}")
        return None
