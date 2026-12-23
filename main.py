import sys
import json
import re
import csv
from pathlib import Path
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFileDialog, QTableWidget, QTableWidgetItem,
    QMessageBox, QInputDialog, QHeaderView,
    QAbstractItemView, QTabWidget, QMenu, QToolButton
)
from PySide6.QtCore import Qt, QTimer

from ocr_engine import group_entries_by_time
from schedule_core import (
    SUBJECT_ABBREVIATIONS,
    build_text,
    clean_cell,
    detect_day,
    find_in_dict,
    format_group,
    format_teacher_name,
    norm_key,
    parse_extra,
    precompute_subjects,
    subject_for,
)
from storage import ClassSchedule, DaySchedule, Lesson
if getattr(sys, 'frozen', False):
    APP_DIR = Path(sys.executable).parent
else:
    APP_DIR = Path(__file__).parent
SCHEDULES_DIR = APP_DIR / "schedules"
SUBJECTS_FILE = APP_DIR / "subjects.json"

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Школьное расписание (Excel/CSV)")
        self.resize(1000, 700)

        self.current_matrix = None
        self.current_class = "8а"
        self.detected_day = None
        self.subjects = self._load_subjects()

        self._build_ui()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        top = QHBoxLayout()

        self.btn_load_file = QToolButton()
        self.btn_load_file.setText("📂  Загрузить файл")
        self.btn_load_file.setMinimumHeight(45)
        self.btn_load_file.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.btn_load_file)
        menu.addAction("📊  Excel (.xlsx)", self.load_excel)
        menu.addAction("📄  CSV (.csv)", self.load_csv)
        menu.addAction("📁  JSON (сохранённое)", self.load_schedule_file)
        menu.addAction("✏  Редактировать subjects.json", self.open_subjects)
        self.btn_load_file.setMenu(menu)

        self.btn_class = QPushButton(f"🎓  {self.current_class}")
        self.btn_class.setMinimumHeight(45)
        self.btn_class.clicked.connect(self.change_class)

        self.btn_copy = QPushButton("📋  Скопировать")
        self.btn_copy.setMinimumHeight(45)
        self.btn_copy.clicked.connect(self.copy_schedule)

        self.btn_save = QPushButton("💾  Сохранить")
        self.btn_save.setMinimumHeight(45)
        self.btn_save.clicked.connect(self.save_schedule)
        self.btn_save.setEnabled(False)

        for b in (self.btn_load_file, self.btn_class, self.btn_copy, self.btn_save):
            top.addWidget(b)
        root.addLayout(top)

        self.tabs = QTabWidget()

        tab1 = QWidget()
        t1 = QVBoxLayout(tab1)
        t1.addWidget(QLabel("Исходный текст (двойной клик — правка):"))
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked |
                                    QAbstractItemView.EditKeyPressed)
        self.table.itemChanged.connect(self.on_table_edited)
        t1.addWidget(self.table)
        self.tabs.addTab(tab1, "Сырой текст")

        tab2 = QWidget()
        t2 = QVBoxLayout(tab2)
        t2.addWidget(QLabel("Расписание для класса:"))
        self.schedule_table = QTableWidget()
        self.schedule_table.setColumnCount(5)
        self.schedule_table.setHorizontalHeaderLabels(
            ["№", "Время", "Учитель", "Предмет", "Кабинет"]
        )
        self.schedule_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.schedule_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t2.addWidget(self.schedule_table)
        self.tabs.addTab(tab2, f"Расписание {self.current_class}")

        root.addWidget(self.tabs)
        self.info_label = QLabel("Загрузите файл (.xlsx или .csv)")
        self.info_label.setWordWrap(True)
        root.addWidget(self.info_label)

    def _load_subjects(self):
        if not SUBJECTS_FILE.exists():
            return {"default": {}}
        try:
            return json.loads(SUBJECTS_FILE.read_text(encoding="utf-8-sig"))
        except Exception:
            return {"default": {}}

    @staticmethod
    def _norm_key(s: str) -> str:
        return norm_key(s)

    def _subject_for(self, teacher: str, day: str = "", occurrence: int = 0) -> str:
        return subject_for(self.subjects, teacher, day, occurrence)

    def _find_in_dict(self, d, key):
        return find_in_dict(d, key)

    def open_subjects(self):
        self._load_subjects()
        import subprocess
        try:
            if sys.platform.startswith("win"): subprocess.Popen(["notepad.exe", str(SUBJECTS_FILE)])
            else: subprocess.Popen(["xdg-open", str(SUBJECTS_FILE)])
        except Exception:
            pass

    def _clean_cell(self, c):
        return clean_cell(c)

    def load_excel(self):
        try:
            import openpyxl
        except ImportError:
            QMessageBox.critical(self, "Нет библиотеки", "Установите: uv pip install openpyxl")
            return
        # Открываем сразу Рабочий стол, чтобы не сканировать весь диск
        start_dir = str(Path.home() / "Desktop")
        if not Path(start_dir).exists():
            start_dir = str(Path.home() / "Downloads")
            
        path, _ = QFileDialog.getOpenFileName(self, "Excel", start_dir, "Excel (*.xlsx *.xlsm)")
        if not path: return
        try:
            wb = openpyxl.load_workbook(path, data_only=True)
            sheets = wb.sheetnames
            if len(sheets) == 1:
                sheet_name = sheets[0]
            else:
                sheet_name, ok = QInputDialog.getItem(self, "Лист", "Выберите лист:", sheets, 0, False)
                if not ok: return
            
            ws = wb[sheet_name]
            matrix = []
            for row in ws.iter_rows(values_only=True):
                matrix.append([self._clean_cell(c) for c in row])
            self._process_loaded_matrix(matrix)
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось открыть: {e}")

    def load_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, "CSV", "", "CSV (*.csv *.txt)")
        if not path: return
        try:
            with open(path, encoding="utf-8-sig") as f:
                sample = f.read(4000)
                f.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
                except Exception:
                    dialect = csv.excel
                    dialect.delimiter = ';'
                reader = csv.reader(f, dialect)
                matrix = [[str(c).strip() for c in row] for row in reader]
            self._process_loaded_matrix(matrix)
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось прочитать: {e}")

    def _process_loaded_matrix(self, matrix):
        matrix = [r for r in matrix if any(c for c in r)]
        self.current_matrix = matrix
        self._fill_table(matrix)
        
        self.detected_day = detect_day(matrix)
            
        if self.detected_day:
            self.info_label.setText(f"📅 День: {self.detected_day}.")
        else:
            self.info_label.setText("📅 День не определён.")
            
        self._refresh_schedule_view()

    def _fill_table(self, matrix):
        self.table.blockSignals(True)
        self.table.clear()
        if not matrix: return
        rows, cols = len(matrix), max(len(r) for r in matrix)
        self.table.setRowCount(rows)
        self.table.setColumnCount(cols)
        self.table.setHorizontalHeaderLabels([f"Кол.{i+1}" for i in range(cols)])
        for i, row in enumerate(matrix):
            for j in range(cols):
                self.table.setItem(i, j, QTableWidgetItem(row[j] if j < len(row) else ""))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.blockSignals(False)

    def on_table_edited(self, item):
        if self.current_matrix is None: return
        r, c = item.row(), item.column()
        if r < len(self.current_matrix) and c < len(self.current_matrix[r]):
            self.current_matrix[r][c] = item.text()
        self._refresh_schedule_view()

    def _parse_extra(self, extra):
        return parse_extra(extra)

    def _format_group(self, g):
        return format_group(g)

    def _precompute_subjects(self, groups):
        precompute_subjects(self.subjects, self.detected_day, groups)

    def _refresh_schedule_view(self):
        if self.current_matrix is None: return
        
        groups = group_entries_by_time(self.current_matrix, self.current_class)
        self._precompute_subjects(groups)
        
        self.schedule_table.setRowCount(len(groups))
        
        for row_idx, g in enumerate(groups):
            lesson_no = row_idx + 1
            teacher_str, subject_str, cab_str, _ = self._format_group(g)
            
            self.schedule_table.setItem(row_idx, 0, QTableWidgetItem(str(lesson_no)))
            self.schedule_table.setItem(row_idx, 1, QTableWidgetItem(g['time']))
            self.schedule_table.setItem(row_idx, 2, QTableWidgetItem(teacher_str))
            self.schedule_table.setItem(row_idx, 3, QTableWidgetItem(subject_str))
            self.schedule_table.setItem(row_idx, 4, QTableWidgetItem(cab_str))
                
        self.btn_save.setEnabled(True)
        self.tabs.setCurrentIndex(1)
        if len(groups) == 0:
            self.info_label.setText(f"⚠ Класс «{self.current_class}» не найден.")

    def copy_schedule(self):
        if self.current_matrix is None: return
        groups = group_entries_by_time(self.current_matrix, self.current_class)
        if not groups: return
        self._precompute_subjects(groups)
        text = build_text(groups, self.current_class, self.detected_day, include_date=False)
        QApplication.clipboard().setText(text)
        
        self.btn_copy.setText("✅ Скопировано!")
        QTimer.singleShot(1500, lambda: self.btn_copy.setText("📋  Скопировать"))

    def change_class(self):
        new_name, ok = QInputDialog.getText(self, "Класс", "Введите класс:", text=self.current_class)
        if not ok or not new_name.strip(): return
        self.current_class = new_name.strip()
        self.btn_class.setText(f"🎓  {self.current_class}")
        self.tabs.setTabText(1, f"Расписание {self.current_class}")
        self._refresh_schedule_view()

    def save_schedule(self):
        if self.current_matrix is None: return
        groups = group_entries_by_time(self.current_matrix, self.current_class)
        if not groups: return
        self._precompute_subjects(groups)
        
        default_day = self.detected_day or "СРЕДА"
        day_name, ok = QInputDialog.getText(self, "День недели", "Сохранить как:", text=default_day)
        if not ok or not day_name.strip(): return
        
        lessons = {}
        for row_idx, g in enumerate(groups):
            lesson_no = row_idx + 1
            teacher_str, subject_str, _, _ = self._format_group(g)
            
            lessons[lesson_no] = Lesson(
                number=lesson_no, 
                time=g['time'], 
                teacher=teacher_str, 
                subject=subject_str
            )
                
        day = DaySchedule(day_name=day_name.strip().upper(), lessons=lessons)
        sched = ClassSchedule(class_name=self.current_class, days={day_name.strip().upper(): day})
        
        SCHEDULES_DIR.mkdir(exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить", str(SCHEDULES_DIR / f"{self.current_class}.json"), "JSON (*.json)")
        if path:
            sched.save(Path(path))
            QMessageBox.information(self, "Готово", f"Сохранено: {path}")

    def load_schedule_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "JSON", "", "JSON (*.json)")
        if not path: return
        try:
            sched = ClassSchedule.load(Path(path))
            days = list(sched.days.keys())
            if not days: return
            t = QTableWidget()
            max_l = max((max(d.lessons.keys()) if d.lessons else 0) for d in sched.days.values())
            t.setRowCount(max_l)
            t.setColumnCount(len(days) + 1)
            t.setHorizontalHeaderLabels(["Урок / время"] + days)
            for ci, dn in enumerate(days, start=1):
                day = sched.days[dn]
                for n in range(1, max_l + 1):
                    lesson = day.lessons.get(n)
                    txt = f"{lesson.time}\n{lesson.subject}\n{lesson.teacher}" if lesson else "—"
                    t.setItem(n - 1, ci, QTableWidgetItem(txt))
            for i in range(self.tabs.count()):
                if self.tabs.tabText(i).startswith("JSON:"):
                    self.tabs.removeTab(i)
                    break
            self.tabs.addTab(t, f"JSON: {sched.class_name}")
            self.tabs.setCurrentWidget(t)
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось: {e}")

def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()