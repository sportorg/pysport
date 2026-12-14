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
