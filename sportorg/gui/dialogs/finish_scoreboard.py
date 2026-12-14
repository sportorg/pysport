from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QScrollArea, QFrame, QSizePolicy
)
from sportorg.models.memory import race


class FinishRowWidget(QFrame):
    """Отдельная строка финишировавшего участника на табло с динамическим масштабом"""
    def __init__(self, bib: str, place: str, name: str, time_str: str, scale: float = 1.0):
        super().__init__()
        self.setObjectName("FinishRow")
        self.setStyleSheet("""
            #FinishRow {
                background-color: #1e222a;
                border-bottom: 2px solid #2c313c;
                border-radius: 8px;
                margin: 3px 10px;
            }
        """)

        self.main_layout = QHBoxLayout(self)

        # 1. Нагрудный номер — КРУПНЫЙ АКЦЕНТНЫЙ ШРИФТ
        self.lbl_bib = QLabel(str(bib))
        self.lbl_bib.setStyleSheet("color: #ffcc00;")
        self.lbl_bib.setAlignment(Qt.AlignCenter)

        # 2. Блок справа: Место, Результат и ФИО
        self.info_layout = QVBoxLayout()

        # Верхняя строка: Место + Чистый результат
        top_row = QHBoxLayout()
        self.lbl_place = QLabel(f"Место: {place}")
        self.lbl_place.setStyleSheet("color: #4cd964;" if place != "—" else "color: #8e96a4;")

        self.lbl_time = QLabel(time_str)
        self.lbl_time.setStyleSheet("color: #ffffff;" if place != "—" else "color: #a0a8b8;")
        self.lbl_time.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        top_row.addWidget(self.lbl_place)
        top_row.addStretch()
        top_row.addWidget(self.lbl_time)

        # Нижняя строка: ФИО участника
        self.lbl_name = ElidedLabel(name)
        self.lbl_name.setStyleSheet("color: #ffffff;")

        self.info_layout.addLayout(top_row)
        self.info_layout.addWidget(self.lbl_name)

        self.main_layout.addWidget(self.lbl_bib)
        self.main_layout.addLayout(self.info_layout, stretch=1)

        self.update_scale(scale)

    def update_scale(self, scale: float):
        """Динамически пересчитывает шрифты и отступы под текущую ширину табло"""
        margin_h = max(12, int(22 * scale))
        margin_v = max(8, int(14 * scale))
        self.main_layout.setContentsMargins(margin_h, margin_v, margin_h, margin_v)
        self.main_layout.setSpacing(max(16, int(28 * scale)))
        self.info_layout.setSpacing(max(2, int(6 * scale)))

        # Номер — значительно крупнее остального текста (базовый 68pt при ширине 1024px)
        bib_size = max(36, int(68 * scale))
        self.lbl_bib.setFont(QFont("Arial", bib_size, QFont.Bold))
        self.lbl_bib.setMinimumWidth(max(140, int(230 * scale)))

        # Место и результат (базовые 26pt и 28pt)
        place_size = max(16, int(26 * scale))
        self.lbl_place.setFont(QFont("Arial", place_size, QFont.Bold))

        time_size = max(18, int(28 * scale))
        self.lbl_time.setFont(QFont("Arial", time_size, QFont.Bold))

        # ФИО участника (базовый 32pt)
        name_size = max(18, int(32 * scale))
        self.lbl_name.setFont(QFont("Arial", name_size, QFont.DemiBold))


class FinishScoreboardWindow(QWidget):
    """Окно финишного табло для второго монитора"""
    def __init__(self, max_rows=30):
        super().__init__()
        self.max_rows = max_rows
        self._scale = 1.0
        self.setWindowTitle("Финишное табло — SportOrg")
        self.resize(1024, 768)
        self.setStyleSheet("background-color: #14171d;")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Заголовок табло
        self.header = QLabel("ФИНИШ / РЕЗУЛЬТАТЫ")
        self.header.setFont(QFont("Arial", 24, QFont.Bold))
        self.header.setStyleSheet("""
            background-color: #0d0f13; 
            color: #ffffff; 
            padding: 14px; 
            border-bottom: 2px solid #2c313c;
        """)
        self.header.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(self.header)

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

    def _calc_scale(self) -> float:
        """Расчет коэффициента масштабирования относительно базовой ширины 1024px"""
        return max(0.75, min(2.5, self.width() / 1024.0))

    def resizeEvent(self, event):
        """Автоматически обновляет размеры шрифтов всех карточек при изменении окна"""
        super().resizeEvent(event)
        new_scale = self._calc_scale()
        if abs(new_scale - self._scale) > 0.02:
            self._scale = new_scale
            header_size = max(18, int(24 * self._scale))
            self.header.setFont(QFont("Arial", header_size, QFont.Bold))
            for i in range(self.rows_layout.count()):
                widget = self.rows_layout.itemAt(i).widget()
                if isinstance(widget, FinishRowWidget):
                    widget.update_scale(self._scale)
            QTimer.singleShot(30, self._start_smooth_scroll)

    def add_result(self, result_obj):
        """Слот для приема объекта результата из протокола SportOrg"""
        person = getattr(result_obj, "person", None)
        
        if not person:
            card_num = getattr(result_obj, "card_number", 0)
            for p in race().persons:
                if p.card_number == card_num:
                    person = p
                    break
        if person:
            bib = person.bib if person.bib else str(getattr(result_obj, "card_number", "-"))
            org_name = person.organization.name.strip() if (person.organization and person.organization.name) else ""
            name = f"{person.full_name} — {org_name}" if org_name else person.full_name
        else:
            bib = str(getattr(result_obj, "card_number", "???"))
            name = "Неизвестный участник"

        # Место (если дистанция закончена и место рассчитано)
        place_val = getattr(result_obj, "place", None)
        place_str = str(place_val) if place_val and place_val > 0 else "—"

        # Чистый результат гонки (время от старта)
        time_str = ""
        if hasattr(result_obj, "is_status_ok") and result_obj.is_status_ok():
            time_str = f"Финиш: {result_obj.get_result()}"
        elif hasattr(result_obj, "get_result_otime"):
            cur_otime = result_obj.get_result_otime()
            if cur_otime and cur_otime.to_msec() > 0:
                accuracy = race().get_setting("time_accuracy", 0)
                lap_num = len(getattr(result_obj, "splits", []))
                lap_prefix = f"Круг {lap_num}: " if lap_num > 0 else ""
                time_str = f"{lap_prefix}{cur_otime.to_str(accuracy)}"
        
        # Создаем карточку с учетом текущего масштаба окна
        row = FinishRowWidget(
            bib=bib, place=place_str, name=name, time_str=time_str, scale=self._scale
        )
        self.rows_layout.addWidget(row)

        # Удаляем старые строки сверху, чтобы не перегружать память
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
    def mouseDoubleClickEvent(self, event):
        """По двойному клику мышью разворачиваем табло на весь экран"""
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        super().mouseDoubleClickEvent(event)
        
class ElidedLabel(QLabel):
    """QLabel, который автоматически обрезает длинный текст с многоточием, не растягивая макет"""
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text: str):
        self._full_text = text
        self._update_elided()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_elided()

    def setFont(self, font: QFont):
        super().setFont(font)
        self._update_elided()

    def _update_elided(self):
        metrics = QFontMetrics(self.font())
        elided = metrics.elidedText(self._full_text, Qt.ElideRight, max(10, self.width()))
        super().setText(elided)