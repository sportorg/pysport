 # Protocol implementation for Readers RRU288x Impinj / Chafon / Ex10 (User Manual V2.25)
import serial
import serial.tools.list_ports


class R2000SerialClient:
    """Кроссплатформенная реализация бинарного протокола RRU288x (User Manual V2.25)"""
    BAUD_MAP = {0: 9600, 1: 19200, 2: 38400, 5: 57600, 6: 115200}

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
    def auto_open(cls, baud_idx: int = None, baud_indices=(6, 5), timeout: float = 0.2):
        """Аналог AutoOpenComPort: перебирает доступные COM-порты и ищет ридер по команде 0x21."""
        indices = (int(baud_idx),) if baud_idx is not None else baud_indices
        ports = sorted(serial.tools.list_ports.comports(), key=lambda p: p.device)
        for port_info in ports:
            for b_idx in indices:
                client = cls(port=port_info.device, baud_idx=b_idx, timeout=timeout)
                if client.open():
                    status, _, payload = client.send_cmd(0x21)
                    if status == 0x00 and len(payload) >= 12:
                        return client
                    client.close()
        return None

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

    def write_epc(self, epc_hex: str, password_hex: str = "00000000") -> tuple:
        """Команда 0x04 (Write EPC number, раздел 8.2.4 V2.25)."""
        clean_epc = epc_hex.replace(" ", "").strip().upper()
        if not clean_epc:
            return 0xFF, -1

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

    def read_region(self) -> tuple:
        """Команда 0x9E (Read Region, раздел 8.4.45 V2.25)."""
        status, _, data = self.send_cmd(0x9E)
        if status == 0x00 and len(data) >= 3:
            fre_band, max_fre, min_fre = data[0], data[1], data[2]
            band_name = self.BAND_NAMES.get(fre_band, f"Band_{fre_band}")
            return status, fre_band, max_fre, min_fre, band_name
        return status, -1, -1, -1, "Unknown"

    REGION_PRESETS = {
        "eu": (4, 14, 0),   # EU band (865.1-867.9 MHz)
        "ru": (33, 3, 0),   # Russia band (916.2-919.8 MHz)
        "us": (2, 49, 0),   # US band (902.75-927.25 MHz)
    }

    def set_region(self, region_key: str) -> int:
        """Команда 0x22 (Set Region, Format-2, V2.25 п. 8.4.2)."""
        preset = self.REGION_PRESETS.get(str(region_key).lower())
        if not preset:
            return 0xFF
        fre_band, max_fre, min_fre = preset
        status, _, _ = self.send_cmd(0x22, bytes([0x00, fre_band, max_fre, min_fre]))
        return status
