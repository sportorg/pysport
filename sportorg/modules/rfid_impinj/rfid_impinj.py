import configparser
import logging
import os
from queue import Empty, Queue
from threading import Event, main_thread
from time import sleep

from PySide6.QtCore import QThread, Signal

from sportorg.common.otime import OTime
from sportorg.models import memory
from sportorg.models.memory import race
from sportorg.modules.rfid_impinj.rfid_impinj_invelion import UHFReader as InvelionReader
from sportorg.modules.rfid_impinj.rfid_impinj_r2000 import R2000SerialClient


class ImpinjCommand:
    def __init__(self, command, data=None):
        self.command = command
        self.data = data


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
        self._logger.info(f"[RFID-INFO] Thread initialized. Assigned port: {self.port}")

    def _dispatch_tag(self, raw_hex: str, physical_antenna: int):
        """Единая точка фильтрации дублей по таймауту и отправки метки в очередь гонки."""
        formatted_epc = " ".join(raw_hex[i:i + 2] for i in range(0, len(raw_hex), 2))
        current_time = OTime.now()

        if (
            formatted_epc not in self.timeout_list
            or current_time - self.timeout_list[formatted_epc] >= OTime(msec=self.timeout)
        ):
            self.timeout_list[formatted_epc] = current_time
            card_data = {
                "epc": formatted_epc,
                "time": current_time,
                "antenna": int(physical_antenna),
            }
            self._queue.put(ImpinjCommand("card_data", card_data), timeout=1)

    def connect_reader(self):
        hw_type = race().get_setting("rfid_hardware_type", "impinj_r2000")

        # РЕЖИМ 1: INVELION / JRMEN
        if hw_type == "invelion":
            self._logger.info("[RFID-INFO] Выбран режим Invelion (Python Native).")
            try:
                self.native_reader = InvelionReader(port=self.port, baudrate=115200)

                def main_race_parse_packet(packet):
                    if len(packet) <= 4:
                        return
                    cmd = packet[3]
                    if cmd in (0x62, 0x74, 0x76):
                        return

                    if cmd == 0x89:
                        if len(packet) == 6:
                            err_code = packet[4]
                            if err_code == 0x22:
                                self._logger.warning(
                                    "[RFID-INVELION] Антенна не подключена (err 0x22). "
                                    "Отключите неиспользуемые антенны или защитный режим."
                                )
                            else:
                                self._logger.warning(
                                    f"[RFID-INVELION] Ошибка опроса контроллера (err 0x{err_code:02X})"
                                )
                            return

                        if len(packet) == 12:
                            return

                        if len(packet) >= 13:
                            freq_ant = packet[4]
                            epc_bytes = packet[7:-2]
                            raw_hex = "".join(f"{b:02X}" for b in epc_bytes).upper()
                            cleaned_hex = raw_hex.lstrip("0") or "0"
                            physical_antenna = (freq_ant & 0x07) + 1
                            self._dispatch_tag(cleaned_hex, physical_antenna)

                self.native_reader.external_parse_callback = main_race_parse_packet

                if self.native_reader.connect():
                    self._logger.info(f"[RFID-INFO] Контроллер Invelion запущен на {self.port}")
                    safe_mode_enabled = bool(race().get_setting("impinj_check_ant", True))
                    self.native_reader._send_command(0x62, [0x05 if safe_mode_enabled else 0x00])
                    sleep(0.1)

                    saved_power = race().get_setting("impinj_rf_power", 30)
                    self.native_reader.set_output_power(int(saved_power))
                    region_key = str(race().get_setting("impinj_region", "eu")).lower()
                    self.native_reader.set_frequency_region(region_key)
                    sleep(0.1)

                    sleep(0.1)

                    self.native_reader.set_beeper_mode(0x01)
                    sleep(0.1)

                    self.native_reader.start_inventory(0xFF)
                    return True
                return False
            except Exception as e:
                self._logger.error(f"[RFID-INFO] Ошибка запуска Invelion: {e}")
                return False

        # РЕЖИМ 2: IMPINJ R2000 / EX10 / CHAFON
        saved_baud_idx = int(race().get_setting("impinj_baud_rate_idx", 6))

        if not self.port or str(self.port).lower() == "auto":
            self._logger.info("[RFID-INFO] Запуск автопоиска порта для R2000...")
            self.r2000_client = R2000SerialClient.auto_open(baud_idx=saved_baud_idx)
            if not self.r2000_client:
                self._logger.error("[RFID-INFO] Автопоиск R2000 не нашел контроллер.")
                return False
            self.port = self.r2000_client.port
            opened = True
        else:
            self.r2000_client = R2000SerialClient(port=str(self.port), baud_idx=saved_baud_idx)
            opened = self.r2000_client.open()

        if opened:
            region_key = str(race().get_setting("impinj_region", "eu")).lower()
            freq_res = self.r2000_client.set_region(region_key)
            self._logger.info(f"[RFID-BIN-DIAG] SetRegion '{region_key.upper()}' -> res=0x{freq_res:02X}")

            saved_power = int(race().get_setting("impinj_rf_power", 30)) & 0x7F
            self.r2000_client.send_cmd(0x2F, bytes([saved_power]))

            saved_mask = int(race().get_setting("impinj_antenna_mask", 1)) or 0xFF
            self.r2000_client.send_cmd(0x3F, bytes([saved_mask & 0xFF]))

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

        if hw_type == "invelion":
            saved_mask = race().get_setting("impinj_antenna_mask", 1)
            active_antennas = [i for i in range(8) if saved_mask & (1 << i)] or [0]
            loop_idx = 0

            while main_thread().is_alive() and not self._stop_event.is_set():
                if self.native_reader:
                    current_ant = active_antennas[loop_idx % len(active_antennas)]
                    loop_idx += 1
                    self.native_reader.set_work_antenna(current_ant)
                    sleep(0.03)
                    self.native_reader.start_inventory(0xFF)
                sleep(0.15)

            if self.native_reader:
                self.native_reader.disconnect()
            return

        while main_thread().is_alive() and not self._stop_event.is_set():
            try:
                saved_mask = int(race().get_setting("impinj_antenna_mask", 1))
                active_antennas = [i for i in range(8) if saved_mask & (1 << i)] or [0]

                for ant_idx in active_antennas:
                    if self._stop_event.is_set():
                        break

                    cmd_payload = bytes([0x04, 0x00, 0x00, 0x80 | ant_idx, 0x01])
                    res, _, resp_payload = self.r2000_client.send_cmd(0x01, cmd_payload)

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

                            epc_bytes = bytes_data[idx + 1 : idx + 1 + real_len]
                            raw_hex = "".join(f"{b:02X}" for b in epc_bytes).upper()
                            idx = idx + 1 + real_len + 1 + (7 if (epc_len & 0x40) else 0)

                            self._dispatch_tag(raw_hex, ant_idx + 1)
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
            elif self.r2000_client and self.r2000_client.ser and self.r2000_client.ser.is_open:
                self.r2000_client.send_cmd(0x2F, bytes([int(power_dbm) & 0x7F]))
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
                    result_obj = self._get_result(cmd.data)
                    if result_obj:
                        self.data_sender.emit(result_obj)
            except Empty:
                pass
            except Exception as e:
                self._logger.exception(e)

    @staticmethod
    def _get_result(card_data):
        cur_race = memory.race()
        result = cur_race.new_result(memory.ResultRfidImpinj)

        epc_str = str(card_data["epc"]).replace(" ", "").upper()
        if len(epc_str) > 8 and epc_str.startswith("3000"):
            epc_str = epc_str[-6:].lstrip("0") or "0"

        if epc_str.isdecimal():
            result.card_number = int(epc_str)
        else:
            try:
                result.card_number = int(epc_str, 16)
            except ValueError:
                result.card_number = 0

        finish_source = cur_race.get_setting("system_finish_source", "station")
        finish_cp = cur_race.get_setting("system_finish_cp_number", None)

        if finish_cp is not None and int(finish_cp) > 0:
            split = memory.Split()
            split.code = str(finish_cp)
            split.time = card_data["time"]
            result.splits.append(split)

        if finish_source == "cp":
            result.finish_time = OTime()
        else:
            result.finish_time = card_data["time"]

        ant_num = card_data.get("antenna", 1)
        cp_log = str(finish_cp) if (finish_cp is not None and int(finish_cp) > 0) else "Без КП"
        logging.root.info(
            f"[RFID-INFO] ЗАРЕГИСТРИРОВАН УЧАСТНИК: № {result.card_number} | КП {split.code} | Антенна {ant_num}"
        )
        return result


class ImpinjClient:
    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super().__new__(cls, *args, **kwargs)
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
            self._initialized = True

    def set_call(self, value):
        if self._call_back is None:
            self._call_back = value
        return self

    def start(self):
        self.port = race().get_setting("impinj_port", "auto")
        self._stop_event.clear()
        self._logger.info(f"[RFID-INFO] Impinj Client - START. Port: {self.port}")

        if not self._impinj_thread or self._impinj_thread.isFinished():
            self._impinj_thread = ImpinjThread(
                self.port, self._queue, self._stop_event, self._logger, INFO=True
            )
            self._impinj_thread.start()

        if not self._result_thread or self._result_thread.isFinished():
            self._result_thread = ResultThread(self._queue, self._stop_event, self._logger)
            if self._call_back:
                self._result_thread.data_sender.connect(self._call_back)
            self._result_thread.start()

    def stop(self):
        self._logger.info("[RFID-INFO] Impinj Client - STOP.")
        self._stop_event.set()

    def toggle(self):
        if self.is_alive():
            self.stop()
        else:
            self.start()

    def is_alive(self):
        return bool(
            self._impinj_thread
            and self._result_thread
            and not self._impinj_thread.isFinished()
            and not self._result_thread.isFinished()
        )

    def set_live_power(self, power_dbm: int):
        race().set_setting("impinj_rf_power", power_dbm)
        if self.is_alive() and self._impinj_thread:
            self._impinj_thread.change_power_on_the_fly(power_dbm)

    def write_epc_sync(self, epc_hex: str, password_hex: str = "00000000") -> tuple:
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
    hw_type = race().get_setting("rfid_hardware_type", "impinj_r2000")

    if hw_type == "invelion":
        try:
            test_reader = InvelionReader(port=port_str, baudrate=115200)
            if test_reader.connect():
                sleep(0.1)
                test_reader.disconnect()
                return {
                    "port": port_str,
                    "ports_count": 8,
                    "version": "Native",
                    "type": "Invelion / JRMEN",
                    "chip": "Python-Serial",
                    "model": "Invelion Controller",
                }
            return None
        except Exception as e:
            logging.root.error(f"[RFID-DETECTOR] Сбой экспресс-теста Invelion: {e}")
            return None

    client = None
    try:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        libs_dir = os.path.abspath(os.path.join(base_dir, "..", "..", "libs", "rfid_impinj"))
        ini_path = os.path.join(libs_dir, "ReaderType.ini")

        config = configparser.ConfigParser(comment_prefixes=";")
        if os.path.exists(ini_path):
            config.read(ini_path, encoding="utf-8")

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

        if config.has_section(reader_type_hex):
            hardware_ports = config.getint(reader_type_hex, "AntennaNum", fallback=4)
            chip_type = config.get(reader_type_hex, "ChipType", fallback="EX10")
            model_name = config.get(reader_type_hex, "RDVersion", fallback="UHF-Reader")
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
            "model": model_name,
        }
    except Exception as e:
        logging.root.error(f"[RFID-ERROR] Critical detector error: {e}")
        return None
    finally:
        if client:
            client.close()
