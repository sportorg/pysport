from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QScrollArea, QFrame, QSizePolicy, QPushButton
)
from sportorg.models.memory import race
from sportorg.models.result.result_calculation import ResultCalculation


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


class FinishRowWidget(QFrame):
    """Отдельная строка финишировавшего участника на табло"""
    def __init__(self, result_obj, on_delete_callback=None, scale: float = 1.0):
        super().__init__()
        self.result_obj = result_obj
        self.on_delete_callback = on_delete_callback
        self._scale = scale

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
        layout.setContentsMargins(20, 12, 14, 12)
        layout.setSpacing(20)

        # 1. Нагрудный номер — БОЛЬШОЙ ШРИФТ
        self.lbl_bib = QLabel()
        self.lbl_bib.setStyleSheet("color: #ffcc00;")
        self.lbl_bib.setAlignment(Qt.AlignCenter)

        # 2. Блок справа: Место и ФИО — ШРИФТ МЕНЬШЕ
        info_layout = QVBoxLayout()
        info_layout.setSpacing(4)

        # Верхняя строка: Место + Время финиша
        top_row = QHBoxLayout()
        self.lbl_place = QLabel()
        self.lbl_place.setStyleSheet("color: #4cd964;")

        self.lbl_time = QLabel()
        self.lbl_time.setStyleSheet("color: #8e96a4;")
        self.lbl_time.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        top_row.addWidget(self.lbl_place)
        top_row.addStretch()
        top_row.addWidget(self.lbl_time)

        # Нижняя строка: ФИО участника + группа (с обрезкой длинного текста)
        self.lbl_name = ElidedLabel()
        self.lbl_name.setStyleSheet("color: #ffffff;")

        info_layout.addLayout(top_row)
        info_layout.addWidget(self.lbl_name)

        # 3. Панель маленьких кнопок управления (Обновить / Удалить)
        self.controls_widget = QWidget()
        controls_layout = QVBoxLayout(self.controls_widget)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(6)
        controls_layout.setAlignment(Qt.AlignCenter)

        btn_style = """
            QPushButton {
                background-color: #2c313c;
                color: #aeb6c4;
                border: 1px solid #3e4554;
                border-radius: 4px;
                font-size: 14px;
                font-weight: bold;
                min-width: 28px;
                max-width: 28px;
                min-height: 28px;
                max-height: 28px;
            }
            QPushButton:hover {
                background-color: #3e4554;
                color: #ffffff;
            }
        """

        self.btn_refresh = QPushButton("↻")
        self.btn_refresh.setToolTip("Обновить данные спортсмена и место из базы")
        self.btn_refresh.setStyleSheet(btn_style)
        self.btn_refresh.clicked.connect(self.refresh_data)

        self.btn_delete = QPushButton("✕")
        self.btn_delete.setToolTip("Убрать строку с табло")
        self.btn_delete.setStyleSheet(btn_style + """
            QPushButton:hover {
                background-color: #a83232;
                border-color: #c94040;
                color: #ffffff;
            }
        """)
        self.btn_delete.clicked.connect(self._handle_delete)

        controls_layout.addWidget(self.btn_refresh)
        controls_layout.addWidget(self.btn_delete)

        layout.addWidget(self.lbl_bib)
        layout.addLayout(info_layout, stretch=1)
        layout.addWidget(self.controls_widget)

        self.update_scale(self._scale)
        self.refresh_data(recalculate=False)

    def update_scale(self, scale: float):
        """Масштабирует шрифты и ширину номера под текущий размер окна"""
        self._scale = scale
        self.lbl_bib.setFont(QFont("Arial", max(28, int(48 * scale)), QFont.Bold))
        self.lbl_bib.setMinimumWidth(int(160 * scale))
        self.lbl_place.setFont(QFont("Arial", max(16, int(24 * scale)), QFont.Bold))
        self.lbl_time.setFont(QFont("Arial", max(14, int(22 * scale))))
        self.lbl_name.setFont(QFont("Arial", max(18, int(28 * scale)), QFont.DemiBold))

    def refresh_data(self, recalculate=True):
        """Перечитывает данные участника, группу и место из текущей базы race()"""
        if not self.result_obj:
            return

        if recalculate:
            try:
                ResultCalculation(race()).process_results()
            except Exception:
                pass

        person = getattr(self.result_obj, "person", None)
        card_num = getattr(self.result_obj, "card_number", 0)

        if not person or getattr(person, "card_number", None) != card_num:
            for p in race().persons:
                if card_num and p.card_number == card_num:
                    person = p
                    self.result_obj.person = p
                    break

        if person:
            bib = person.bib if person.bib else str(card_num or "-")
            group_name = f" ({person.group.name})" if getattr(person, "group", None) else ""
            name = f"{person.full_name}{group_name}"
        else:
            bib = str(card_num if card_num else "???")
            name = "Неизвестный участник"

        place_val = getattr(self.result_obj, "place", None)
        place_str = str(place_val) if place_val and place_val > 0 else "—"

        finish_time = getattr(self.result_obj, "finish_time", None)
        time_str = str(finish_time) if finish_time else ""

        self.lbl_bib.setText(str(bib))
        self.lbl_place.setText(f"Место: {place_str}")
        self.lbl_time.setText(time_str)
        self.lbl_name.setText(name)

    def _handle_delete(self):
        if self.on_delete_callback:
            self.on_delete_callback(self)

    def set_controls_visible(self, visible: bool):
        self.controls_widget.setVisible(visible)


class FinishScoreboardWindow(QWidget):
    """Окно финишного табло для второго монитора"""
    def __init__(self, max_rows=30):
        super().__init__()
        self.max_rows = max_rows
        self._scale = 1.0
        self._controls_visible = True

        self.setWindowTitle("Финишное табло — SportOrg")
        self.resize(1024, 768)
        self.setStyleSheet("background-color: #14171d;")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Заголовок табло + кнопка обновления всех строк
        header_container = QWidget()
        header_container.setStyleSheet("""
            background-color: #0d0f13; 
            border-bottom: 2px solid #2c313c;
        """)
        header_layout = QHBoxLayout(header_container)
        header_layout.setContentsMargins(16, 10, 16, 10)

        self.header = QLabel("ФИНИШ / РЕЗУЛЬТАТЫ")
        self.header.setFont(QFont("Arial", 24, QFont.Bold))
        self.header.setStyleSheet("color: #ffffff; border: none;")
        self.header.setAlignment(Qt.AlignCenter)

        self.btn_refresh_all = QPushButton("↻ Обновить всё")
        self.btn_refresh_all.setToolTip("Пересчитать места и обновить все строки на табло")
        self.btn_refresh_all.setStyleSheet("""
            QPushButton {
                background-color: #1e222a;
                color: #aeb6c4;
                border: 1px solid #3e4554;
                border-radius: 4px;
                padding: 6px 12px;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #2c313c;
                color: #ffffff;
            }
        """)
        self.btn_refresh_all.clicked.connect(self.refresh_all_rows)

        header_layout.addStretch()
        header_layout.addWidget(self.header)
        header_layout.addStretch()
        header_layout.addWidget(self.btn_refresh_all)

        main_layout.addWidget(header_container)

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

        # Отслеживание новых результатов (ручной финиш, RFID и др.)
        self._shown_results = {id(r) for r in race().results}
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(500)
        self._watch_timer.timeout.connect(self._check_new_results)
        self._watch_timer.start()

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

    def _check_new_results(self):
        """Автоматически подхватывает любые новые результаты (включая ручной финиш)"""
        for res in race().results:
            if id(res) not in self._shown_results:
                self.add_result(res)

    def add_result(self, result_obj):
        """Слот для приема объекта результата от RFID или из таблицы SportOrg"""
        if id(result_obj) in self._shown_results:
            return
        self._shown_results.add(id(result_obj))

        row = FinishRowWidget(
            result_obj=result_obj,
            on_delete_callback=self.remove_row,
            scale=self._scale
        )
        row.set_controls_visible(self._controls_visible)
        self.rows_layout.addWidget(row)

        if self.rows_layout.count() > self.max_rows:
            old_item = self.rows_layout.takeAt(0)
            if old_item and old_item.widget():
                old_item.widget().deleteLater()

        QTimer.singleShot(50, self._start_smooth_scroll)


    def remove_row(self, row_widget: FinishRowWidget):
        """Удаляет конкретную строку только с экрана табло"""
        self.rows_layout.removeWidget(row_widget)
        row_widget.deleteLater()

    def refresh_all_rows(self):
        """Пересчитывает места и обновляет данные всех отображаемых участников"""
        try:
            ResultCalculation(race()).process_results()
        except Exception:
            pass

        for i in range(self.rows_layout.count()):
            widget = self.rows_layout.itemAt(i).widget()
            if isinstance(widget, FinishRowWidget):
                widget.refresh_data(recalculate=False)

    def set_controls_visible(self, visible: bool):
        """Показывает или скрывает кнопки управления на всех строках и в шапке"""
        self._controls_visible = visible
        self.btn_refresh_all.setVisible(visible)
        for i in range(self.rows_layout.count()):
            widget = self.rows_layout.itemAt(i).widget()
            if isinstance(widget, FinishRowWidget):
                widget.set_controls_visible(visible)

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

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.set_controls_visible(True)
        else:
            self.showFullScreen()
            self.set_controls_visible(False)

    def keyPressEvent(self, event):
        """F11 — полный экран, H — скрыть/показать кнопки управления"""
        if event.key() == Qt.Key_F11:
            self._toggle_fullscreen()
        elif event.key() == Qt.Key_H:
            self.set_controls_visible(not self._controls_visible)
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        """По двойному клику мышью разворачиваем табло на весь экран и скрываем кнопки"""
        self._toggle_fullscreen()
        super().mouseDoubleClickEvent(event)
