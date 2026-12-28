#protokol implementation Readres  RRU288x Impinj / Chafon / Invelon
import os
import logging
import serial
import serial.tools.list_ports
from queue import Empty, Queue
from threading import Event, main_thread
from time import sleep

from PySide6.QtCore import QThread, Signal
from sportorg.common.otime import OTime
from sportorg.models import memory
from sportorg.models.memory import race


# Транспортный контейнер для обмена сообщениями между потоками
class ImpinjCommand:
    def __init__(self, command, data=None):
        self.command = command
        self.data = data


class R2000SerialClient:
    """Кроссплатформенная реализация бинарного протокола RRU288x (User Manual V2.25)"""
    BAUD_MAP = {0: 9600, 1: 19200, 2: 38400, 5: 57600, 6: 115200}

    def __init__(self, port: str, baud_idx: int = 6, timeout: float = 0.25):
        self.port = port
        self.baudrate = self.BAUD_MAP.get(int(baud_idx), 115200)
        self.timeout = timeout
        self.ser = None
        self.com_adr = 0xFF

    @staticmethod
    def crc16(data: bytes) -> int:
        crc = 0xFFFF
        for byte in data:
            crc ^= byte
            for _ in range(8):
                if crc & 0x0001:
                    crc = (crc >> 1) ^ 0x8408
                else:
                    crc >>= 1
        return crc & 0xFFFF

    def open(self) -> bool:
        try:
            self.ser = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=self.timeout,
                write_timeout=0.5,
            )
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
            return self.ser.is_open
        except Exception:
            return False

    def close(self):
        if self.ser and self.ser.is_open:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None

    @classmethod
    def auto_open(cls, baud_indices=(6, 5), timeout: float = 0.2):
        """Аналог AutoOpenComPort: перебирает доступные COM-порты и ищет ридер по команде 0x21."""
        ports = sorted(serial.tools.list_ports.comports(), key=lambda p: p.device)
        for port_info in ports:
            for b_idx in baud_indices:
                client = cls(port=port_info.device, baud_idx=b_idx, timeout=timeout)
                if client.open():
                    status, _, payload = client.send_cmd(0x21)
                    if status == 0x00 and len(payload) >= 12:
                        return client
                    client.close()
        return None

    def write_epc(self, epc_hex: str, password_hex: str = "00000000") -> tuple:
        """
        Команда 0x04 (Write EPC number, раздел 8.2.4 V2.25):
        Data[] = ENum (1 byte, в словах) + Pwd (4 bytes) + WEPC (ENum * 2 bytes).
        """
        clean_epc = epc_hex.replace(" ", "").strip().upper()
        if not clean_epc:
            return 0xFF, -1

        # Дополняем до целого числа слов (1 слово = 2 байта = 4 hex-символа)
        if len(clean_epc) % 4 != 0:
            clean_epc = clean_epc.zfill(((len(clean_epc) // 4) + 1) * 4)

        wepc_bytes = bytes.fromhex(clean_epc)
        word_len = len(wepc_bytes) // 2
        if word_len == 0 or word_len >= 15:
            return 0xFF, -1

        clean_pwd = password_hex.replace(" ", "").strip().zfill(8)[:8]
        pwd_bytes = bytes.fromhex(clean_pwd)

        payload = bytes([word_len]) + pwd_bytes + wepc_bytes
        status, _, resp_data = self.send_cmd(0x04, payload)
        tag_err = resp_data[0] if (status == 0xFC and len(resp_data) >= 1) else 0
        return status, tag_err


    def send_cmd(self, cmd: int, data: bytes = b"") -> tuple:
        """Отправляет фрейм [Len, Adr, Cmd, Data..., LSB_CRC, MSB_CRC] и читает ответ."""
        if not self.ser or not self.ser.is_open:
            return 0x30, 0xFF, b""

        length = len(data) + 4
        header = bytes([length, self.com_adr, cmd]) + data
        crc = self.crc16(header)
        frame = header + bytes([crc & 0xFF, (crc >> 8) & 0xFF])

        try:
            self.ser.reset_input_buffer()
            self.ser.write(frame)
            self.ser.flush()

            len_byte = self.ser.read(1)
            if not len_byte:
                return 0x30, self.com_adr, b""

            resp_len = len_byte[0]
            if resp_len < 5:
                return 0xFD, self.com_adr, b""

            rest = self.ser.read(resp_len)
            if len(rest) < resp_len:
                return 0x30, self.com_adr, b""

            full_frame = len_byte + rest
            if self.crc16(full_frame) != 0x0000:
                return 0xFE, self.com_adr, b""

            resp_adr = full_frame[1]
            status = full_frame[3]
            payload = full_frame[4:-2]
            if self.com_adr == 0xFF and resp_adr != 0xFF:
                self.com_adr = resp_adr
            return status, resp_adr, payload
        except Exception:
            return 0x30, self.com_adr, b""

    BAND_NAMES = {
        0: "Full band (840-960 MHz)",
        1: "Chinese band2",
        2: "US band (902.75-927.25 MHz)",
        3: "Korean band",
        4: "EU band (865.1-867.9 MHz)",
        6: "Ukraine band",
        8: "Chinese band1",
        9: "EU3 band",
        12: "US band3",
        18: "ETSI UPPER band",
        33: "Russia band (916.2-919.8 MHz)",
    }

    def read_region(self) -> tuple:
        """
        Команда 0x9E (Read Region, раздел 8.4.45 V2.25).
        Возвращает (status, fre_band, max_fre, min_fre, band_name).
        """
        status, _, data = self.send_cmd(0x9E)
        if status == 0x00 and len(data) >= 3:
            fre_band, max_fre, min_fre = data[0], data[1], data[2]
            band_name = self.BAND_NAMES.get(fre_band, f"Band_{fre_band}")
            return status, fre_band, max_fre, min_fre, band_name
        return status, -1, -1, -1, "Unknown"

        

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
        
        self.r2000_client = None
        self.native_reader = None
        self._logger.info(f"[RFID-INFO] Thread initialized. Assigned port from configurations: {self.port}")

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
        # РЕЖИМ 2: СТАНДАРТНЫЙ IMPINJ R2000 / EX10 (БИНАРНЫЙ SERIAL ПРОТОКОЛ)
        # ==================================================================
        else:
            saved_baud_idx = int(race().get_setting("impinj_baud_rate_idx", 6))

            if not self.port or str(self.port).lower() == "auto":
                self._logger.info("[RFID-INFO] Запуск автопоиска порта для R2000...")
                self.r2000_client = R2000SerialClient.auto_open(baud_idx=saved_baud_idx)
                if not self.r2000_client:
                    self._logger.error("[RFID-INFO] Автопоиск R2000 не нашел активный контроллер.")
                    return False
                self.port = self.r2000_client.port
                self._logger.info(f"[RFID-INFO] Контроллер R2000 автоматически найден на {self.port}")
                opened = True
            else:
                self.r2000_client = R2000SerialClient(port=str(self.port), baud_idx=saved_baud_idx)
                self._logger.info(f"[RFID-INFO] Открытие порта: {self.port} via Serial (BaudIdx: {saved_baud_idx})")
                opened = self.r2000_client.open()

            if opened:
                info_res, resp_adr, info_data = self.r2000_client.send_cmd(0x21)
                if info_res == 0x00 and len(info_data) >= 12:
                    r_type = info_data[2]
                    pwr = info_data[6]
                    ant_cfg0 = info_data[8]
                    ant_cfg1 = info_data[10]
                    chk_ant = info_data[11]
                    self._logger.info(
                        f"[RFID-BIN-DIAG] GetReaderInfo res=0x{info_res:02X} | Adr=0x{resp_adr:02X} | "
                        f"Type=0x{r_type:02X} | AntCfg0=0x{ant_cfg0:02X} (bin:{ant_cfg0:08b}) | "
                        f"AntCfg1=0x{ant_cfg1:02X} | CheckAnt={chk_ant}"
                    )
                else:
                    self._logger.warning(f"[RFID-BIN-DIAG] Нет ответа на 0x21 (status=0x{info_res:02X})")
                # Чтение текущего региона ДО настройки (0x9E)
                reg_before_res, b_band, b_max, b_min, b_name = self.r2000_client.read_region()
                if reg_before_res == 0x00:
                    self._logger.info(
                        f"[RFID-BIN-DIAG] Текущий регион (до): {b_name} "
                        f"(Band={b_band}, MaxFre={b_max}, MinFre={b_min})"
                    )
                else:
                    self._logger.warning(f"[RFID-BIN-DIAG] ReadRegion (0x9E) не поддержан или ошибка: res=0x{reg_before_res:02X}")

                # Установка частотного региона (0x22, Format-2, V2.25 п. 8.4.2)
                region_key = str(race().get_setting("impinj_region", "eu")).lower()
                region_presets = {
                    "eu": (4, 14, 0),
                    "ru": (33, 3, 0),
                    "us": (2, 49, 0),
                }
                if region_key in region_presets:
                    fre_band, max_fre, min_fre = region_presets[region_key]
                    freq_res, _, _ = self.r2000_client.send_cmd(0x22, bytes([0x00, fre_band, max_fre, min_fre]))
                    self._logger.info(
                        f"[RFID-BIN-DIAG] SetRegion (0x22) '{region_key.upper()}' "
                        f"(Band={fre_band}, Max={max_fre}, Min={min_fre}) -> res=0x{freq_res:02X}"
                    )

                    # Контрольное чтение региона ПОСЛЕ настройки (0x9E)
                    reg_after_res, a_band, a_max, a_min, a_name = self.r2000_client.read_region()
                    if reg_after_res == 0x00:
                        self._logger.info(
                            f"[RFID-BIN-DIAG] Реальный регион (после): {a_name} "
                            f"(Band={a_band}, MaxFre={a_max}, MinFre={a_min})"
                        )

                saved_power = int(race().get_setting("impinj_rf_power", 30)) & 0x7F
                pwr_res, _, _ = self.r2000_client.send_cmd(0x2F, bytes([saved_power]))
                self._logger.info(f"[RFID-BIN-DIAG] Запрос установки мощности: {saved_power} dBm -> код ответа: 0x{pwr_res:02X}")

                info_res2, _, info_data2 = self.r2000_client.send_cmd(0x21)
                if info_res2 == 0x00 and len(info_data2) >= 7:
                    self._logger.info(f"[RFID-BIN-DIAG] Реальная мощность в контроллере: {info_data2[6]} dBm")

                saved_mask = int(race().get_setting("impinj_antenna_mask", 1))
                if saved_mask == 0:
                    saved_mask = 0xFF
                mux_res, _, _ = self.r2000_client.send_cmd(0x3F, bytes([saved_mask & 0xFF]))
                self._logger.info(f"[RFID-BIN-DIAG] SetAntennaMultiplexing (0x3F) mask=0x{saved_mask & 0xFF:02X} -> res=0x{mux_res:02X}")

                check_ant_val = 1 if bool(race().get_setting("impinj_check_ant", True)) else 0
                self.r2000_client.send_cmd(0x66, bytes([check_ant_val]))
                return True

            self._logger.error(f"[RFID-INFO] Не удалось открыть порт {self.port} через Serial.")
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


        # --- Ветка стандартного Impinj R2000 / EX10 (бинарный протокол 0x01) ---
        self._logger.info("[RFID-INFO] Цикл Inventory_G2 (0x01) через Serial запущен.")
        loop_counter = 0
        saved_mask = int(race().get_setting("impinj_antenna_mask", 0))
        self._logger.info(f"[RFID-BIN-DIAG] Start loop with saved_mask={saved_mask} (bin:{saved_mask:08b})")

        while main_thread().is_alive() and not self._stop_event.is_set():
            loop_counter += 1
            try:
                saved_mask = int(race().get_setting("impinj_antenna_mask", 1))
                active_antennas = [ant_idx for ant_idx in range(8) if saved_mask & (1 << ant_idx)]
                if not active_antennas:
                    active_antennas = [0]

                for ant_idx in active_antennas:
                    if self._stop_event.is_set():
                        break

                    in_ant_byte = 0x80 | ant_idx
                    # Формат 8.2.1: QValue=0x04, Session=0x00, Target=0x00, Ant=0x80|ant_idx, Scantime=0x01
                    cmd_payload = bytes([0x04, 0x00, 0x00, in_ant_byte, 0x01])
                    res, _, resp_payload = self.r2000_client.send_cmd(0x01, cmd_payload)

                    # resp_payload для 0x01 (Status != 0x26): Ant(1) + Num(1) + EPC_LIST...
                    if res in (0x01, 0x02, 0x03, 0x04) and len(resp_payload) >= 2:
                        card_num = resp_payload[1]
                        bytes_data = resp_payload[2:]
                        idx = 0
                        for _ in range(card_num):
                            if idx >= len(bytes_data):
                                break

                            epc_len = bytes_data[idx]
                            real_len = epc_len & 0x3F
                            if idx + 1 + real_len + 1 > len(bytes_data):
                                break

                            epc_start = idx + 1
                            epc_end = epc_start + real_len
                            epc_bytes = bytes_data[epc_start:epc_end]
                            raw_hex = "".join(f"{b:02X}" for b in epc_bytes).upper()

                            rssi_val = bytes_data[epc_end]
                            idx = epc_end + 1

                            if epc_len & 0x40:
                                idx += 7

                            physical_antenna = ant_idx + 1
                            self._logger.info(f'[RFID-BIN-READ] TAG READ: {raw_hex} | Antenna: {physical_antenna} | RSSI: {rssi_val}')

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

        if self.r2000_client:
            self.r2000_client.close()
            self.r2000_client = None

 
    def change_power_on_the_fly(self, power_dbm: int):
        try:
            if self.native_reader and self.native_reader.ser and self.native_reader.ser.is_open:
                self.native_reader.set_output_power(power_dbm)
                self._logger.info(f"[RFID-LIVE-POWER] Мощность Invelion изменена на {power_dbm} dBm")
            elif self.r2000_client and self.r2000_client.ser and self.r2000_client.ser.is_open:
                pwr_val = int(power_dbm) & 0x7F
                res, _, _ = self.r2000_client.send_cmd(0x2F, bytes([pwr_val]))
                self._logger.info(f"[RFID-LIVE-POWER] Мощность R2000 изменена на {pwr_val} dBm (res=0x{res:02X})")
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

    def write_epc_sync(self, epc_hex: str, password_hex: str = "00000000") -> tuple:
        """Безопасная запись нового EPC в метку (приостанавливает цикл чтения на время записи)."""
        was_alive = self.is_alive()
        target_port = self.port or race().get_setting("impinj_port", "auto")
        baud_idx = int(race().get_setting("impinj_baud_rate_idx", 6))

        if was_alive:
            self.stop()
            if self._impinj_thread:
                self._impinj_thread.wait(1000)

        client = None
        try:
            if not target_port or str(target_port).lower() == "auto":
                client = R2000SerialClient.auto_open(baud_idx=baud_idx)
            else:
                client = R2000SerialClient(port=str(target_port), baud_idx=baud_idx)
                if not client.open():
                    client = None

            if not client:
                return False, "Не удалось открыть порт контроллера для записи"

            status, tag_err = client.write_epc(epc_hex=epc_hex, password_hex=password_hex)
            if status == 0x00:
                return True, "EPC успешно записан"
            return False, f"Ошибка записи: status=0x{status:02X}, tag_err=0x{tag_err:02X}"
        except Exception as e:
            return False, f"Исключение при записи EPC: {e}"
        finally:
            if client:
                client.close()
            if was_alive:
                self.start()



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
    # ПРОВЕРКА ДЛЯ РЕЖИМА STANDARD IMPINJ (Бинарный Serial протокол 0x21)
    # ==================================================================
    client = None
    try:
        import configparser
        base_dir = os.path.dirname(os.path.abspath(__file__))
        libs_dir = os.path.abspath(os.path.join(base_dir, "..", "..", "libs", "rfid_impinj"))
        ini_path = os.path.join(libs_dir, "ReaderType.ini")

        config = configparser.ConfigParser(comment_prefixes=';')
        if os.path.exists(ini_path):
            config.read(ini_path, encoding='utf-8')

        if not port_str or str(port_str).lower() == "auto":
            client = R2000SerialClient.auto_open(baud_idx=int(baud_idx))
            if not client:            
                return None
            port_str = client.port
        else:
            client = R2000SerialClient(port=str(port_str), baud_idx=int(baud_idx))
            if not client.open():
                return None

        info_res, _, info_data = client.send_cmd(0x21)
        if info_res != 0x00 or len(info_data) < 12:
            return None

        firmware_version = f"{info_data[0]}.{info_data[1]}"
        type_code = info_data[2]
        ant_cfg0 = info_data[8]
        ant_cfg1 = info_data[10]
        reader_type_hex = f"0x{type_code:02X}"

        section_name = reader_type_hex
        if config.has_section(section_name):
            hardware_ports = config.getint(section_name, "AntennaNum", fallback=4)
            chip_type = config.get(section_name, "ChipType", fallback="EX10")
            model_name = config.get(section_name, "RDVersion", fallback="UHF-Reader")
        else:
            hardware_ports = 16 if ant_cfg1 > 0 else (8 if ant_cfg0 > 0x0F else 4)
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
    except Exception as e:
        logging.root.error(f"[RFID-ERROR] Critical detector error: {e}")
        return None
    finally:
        if client:
            client.close()
