# implimentation protokol Rodinbell for invelion
import serial
import threading
import time
import logging

class UHFReader:
    def __init__(self, port, baudrate=115200, reader_id=0xFF):
        self.port = port
        self.baudrate = baudrate
        self.reader_id = reader_id
        self.ser = None
        self.is_running = False
        self.read_thread = None
        
        # Ссылка на внешний callback-метод для передачи пакетов в GUI
        self.external_parse_callback = None 

    def _calculate_checksum(self, packet_bytes: bytearray) -> int:
        """Вычисление контрольной суммы (инверсия суммы байт + 1)"""
        bt_sum = 0
        for byte in packet_bytes:
            bt_sum += byte
        return ((~bt_sum) + 1) & 0xFF

    def _send_command(self, cmd_byte: int, data_bytes: list = None) -> bool:
        """Формирование и отправка бинарного пакета в порт с отладочным логом"""
        if data_bytes is None:
            data_bytes = []
            
        n_len = len(data_bytes)
        data_len_byte = (n_len + 3) & 0xFF
        
        packet = bytearray()
        packet.append(0xA0)           # Маркер начала пакета
        packet.append(data_len_byte)  # Длина данных пакета
        packet.append(self.reader_id) # ID ридера (0xFF - публичный адрес)
        packet.append(cmd_byte)       # Байт команды
        for b in data_bytes:
            packet.append(b & 0xFF)
            
        checksum = self._calculate_checksum(packet)
        packet.append(checksum)       # Чексумма
        
        if self.ser and self.ser.is_open:
            try:
                self.ser.write(packet)
                return True
            except Exception as e:
                logging.error(f"[Invelion-Native] Ошибка записи в порт: {e}")
        return False


    def connect(self):
        """Безопасное открытие COM-порта без дерганья линий сброса CH340"""
        try:
            self.ser = serial.Serial()
            self.ser.port = self.port
            self.ser.baudrate = self.baudrate
            self.ser.timeout = 0.2
            self.ser.rtscts = False
            self.ser.dsrdtr = False
            
            self.ser.open()
            
            # Явно гасим сигнальные линии
            try:
                self.ser.dtr = False
                self.ser.rts = False
            except Exception:
                pass

            self.is_running = True
            self.read_thread = threading.Thread(target=self._listen_port, daemon=True)
            self.read_thread.start()
            logging.info(f"[Invelion-Native] Порт {self.port} успешно открыт.")
            return True
        except Exception as e:
            logging.error(f"[Invelion-Native] Ошибка открытия порта: {e}")
            return False

    def disconnect(self):
        """Остановка инвентаризации, сброс контроллера и закрытие порта"""
        self.is_running = False
        if self.ser and self.ser.is_open:
            try:
                # Отправляем команду Reset (0x70), чтобы мгновенно прервать бесконечный цикл 0x89 в чипе
                self._send_command(0x70)
                time.sleep(0.05)
                self.ser.close()
            except Exception:
                pass
        logging.info("[Invelion-Native] Контроллер остановлен, порт закрыт.")


    def set_work_antenna(self, antenna_num: int):
        """Задать рабочую антенну (Команда 0x74)"""
        self.current_antenna_index = antenna_num  # 📌 Сохраняем индекс (0, 1, 2, 3)
        self._send_command(0x74, [antenna_num])


    def set_output_power(self, power_dbm: int):
        """Задать мощность опроса (Команда 0x76)"""
        self._send_command(0x76, [power_dbm])

    def start_inventory(self, rounds: int = 0x01):
        """Запуск опроса меток в реальном времени (Команда 0x89)"""
        self._send_command(0x89, [rounds])

    def _listen_port(self):
        """Асинхронный разбор входящего потока байт с полным логированием"""
        buffer = bytearray()
        logging.info(f"[Invelion-Native] Поток чтения порта {self.port} запущен.")
        
        while self.is_running:
            try:
                if self.ser and self.ser.is_open and self.ser.in_waiting > 0:
                    raw_data = self.ser.read(self.ser.in_waiting)
                    buffer.extend(raw_data)
                    
                    n_loop = 0
                    while n_loop < len(buffer):
                        if buffer[n_loop] == 0xA0:
                            if n_loop + 1 < len(buffer):
                                data_len = buffer[n_loop + 1]
                                total_len = data_len + 2
                                
                                if n_loop + total_len <= len(buffer):
                                    packet = buffer[n_loop : n_loop + total_len]
                                    calculated_ck = self._calculate_checksum(packet[:-1])
                                    received_ck = packet[-1]
                                    
                                    if calculated_ck == received_ck:

                                        self._parse_packet(packet)
                                                                        
                                    n_loop += total_len
                                    continue
                                else:
                                    break
                            else:
                                break
                        n_loop += 1
                    
                    if n_loop > 0:
                        del buffer[:n_loop]
                else:
                    time.sleep(0.01)
            except Exception as e:
                logging.error(f"[Invelion-Native] Исключение в потоке чтения: {e}", exc_info=True)
                break
        logging.info("[Invelion-Native] Поток чтения порта остановлен.")

    def _parse_packet(self, packet):
        """Передача валидного бинарного пакета во внешний обработчик GUI"""
        if self.external_parse_callback:
            try:
                self.external_parse_callback(packet)
            except Exception as e:
                logging.error(f"[Invelion-Native] Ошибка выполнения external callback: {e}")
    def set_beeper_mode(self, mode: int = 0x01):
        """Управление встроенным зуммером (Команда 0x7A: 0x00=выкл, 0x01=после раунда, 0x02=на каждую метку)"""
        self._send_command(0x7A, [mode])

    def write_epc(self, epc_hex: str, password_hex: str = "00000000") -> bool:
        """Запись EPC в память метки (Команда 0x82: MemBank=0x01 EPC, WordAdd=0x02)."""
        clean_epc = epc_hex.replace(" ", "").strip().upper()
        if not clean_epc:
            return False

        if len(clean_epc) % 4 != 0:
            clean_epc = clean_epc.zfill(((len(clean_epc) // 4) + 1) * 4)

        write_bytes = [int(clean_epc[i:i + 2], 16) for i in range(0, len(clean_epc), 2)]
        clean_pwd = password_hex.replace(" ", "").strip().zfill(8)[:8]
        password = [int(clean_pwd[i:i + 2], 16) for i in range(0, 8, 2)]

        membank = 0x01
        word_add = 0x02
        word_cnt = len(write_bytes) // 2
        payload = password + [membank, word_add, word_cnt] + write_bytes
        return self._send_command(0x82, payload)
    
    def set_frequency_region(self, region_key: str) -> bool:
        """
        Установка частотного диапазона для Invelion / Rodinbell (Команда 0x78):
        0x01 = FCC (US 902-928 MHz), 0x02 = ETSI (EU 865-868 MHz), 0x03 = CHN (920-925 MHz).
        """
        region_map = {
            "us": [0x01, 0x07, 0x3B],  # FCC 902.75 - 927.25 MHz
            "eu": [0x02, 0x00, 0x06],  # ETSI 865.00 - 868.00 MHz
            "ru": [0x01, 0x23, 0x2A],  # 916.25 - 919.75 MHz (в сетке FCC)
        }
        params = region_map.get(str(region_key).lower())
        if not params:
            return False
        return self._send_command(0x78, params)

    def get_frequency_region(self) -> bool:
        """Запрос текущего частотного диапазона (Команда 0x79)."""
        return self._send_command(0x79)
