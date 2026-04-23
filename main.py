import sys
import os
import sqlite3
import shutil
# 屏蔽 Qt 警告日志
os.environ["QT_LOGGING_RULES"] = "*.debug=false;qt.qpa.window=false"

# 核心加固：确保程序始终在 .exe 所在目录运行，防止路径失效
if getattr(sys, 'frozen', False):
    os.chdir(os.path.dirname(sys.executable))
else:
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QScrollArea, QTabWidget, QFrame, QGridLayout, QPushButton, QFileDialog, QSizePolicy, QMenu, QMessageBox
)
from PyQt6.QtCore import Qt, QMimeData
from PyQt6.QtGui import QDrag, QPixmap, QAction

# 数据库管理类
class DatabaseManager:
    def __init__(self, db_name="rankings.db"):
        self.conn = sqlite3.connect(db_name)
        self.cursor = self.conn.cursor()
        self.init_db()

    def init_db(self):
        self.cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='rankings'")
        if not self.cursor.fetchone():
            self.cursor.execute('CREATE TABLE rankings (rel_path TEXT PRIMARY KEY, tier TEXT)')
        else:
            self.cursor.execute("PRAGMA table_info(rankings)")
            columns = [column[1] for column in self.cursor.fetchall()]
            if 'image_path' in columns:
                self.cursor.execute("ALTER TABLE rankings RENAME COLUMN image_path TO rel_path")
        self.conn.commit()

    def update_ranking(self, rel_path, tier):
        self.cursor.execute('INSERT OR REPLACE INTO rankings (rel_path, tier) VALUES (?, ?)', (rel_path, tier))
        self.conn.commit()

    def remove_ranking(self, rel_path):
        self.cursor.execute('DELETE FROM rankings WHERE rel_path = ?', (rel_path,))
        self.conn.commit()

    def get_all_rankings(self):
        self.cursor.execute('SELECT rel_path, tier FROM rankings')
        return dict(self.cursor.fetchall())

# 可拖动的图片
class DraggableImage(QLabel):
    def __init__(self, rel_path, parent=None):
        super().__init__(parent)
        self.rel_path = rel_path
        pixmap = QPixmap(os.path.abspath(rel_path))
        if pixmap.isNull():
            self.setText("Error")
        else:
            self.setPixmap(pixmap.scaled(70, 70, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        
        self.setFixedSize(70, 70)
        self.setStyleSheet("border-radius: 4px; border: 1px solid #333; background: #222;")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            drag = QDrag(self)
            mime_data = QMimeData()
            mime_data.setText(self.rel_path)
            drag.setMimeData(mime_data)
            drag.setPixmap(self.pixmap())
            drag.setHotSpot(event.position().toPoint())
            self.hide()
            if drag.exec(Qt.DropAction.MoveAction) == Qt.DropAction.IgnoreAction:
                self.show()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet("QMenu { background-color: #333; color: white; border: 1px solid #555; } QMenu::item:selected { background-color: #3498db; }")
        delete_action = QAction(" 彻底删除图片", self)
        delete_action.triggered.connect(self.request_delete)
        menu.addAction(delete_action)
        menu.exec(event.globalPos())

    def request_delete(self):
        parent_page = self.window().findChild(CategoryPage, "", Qt.FindChildOption.FindChildrenRecursively)
        if parent_page:
            parent_page.delete_image_physically(self.rel_path)

# 放置区域
class DropZone(QFrame):
    def __init__(self, tier_id, db_manager, parent=None):
        super().__init__(parent)
        self.tier_id = tier_id
        self.db_manager = db_manager
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.update_style("#161616", "#333")
        
        self.layout = QGridLayout(self)
        self.layout.setSpacing(6)
        self.layout.setContentsMargins(6, 6, 6, 6)
        self.layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.images = []

    def update_style(self, bg, border):
        self.setStyleSheet(f"""
            DropZone {{ background-color: {bg}; border: 1px solid {border}; border-radius: 6px; }}
            DropZone:hover {{ border: 1px solid #444; }}
        """)

    def add_image(self, rel_path):
        for img in self.images:
            if img.rel_path == rel_path: return
        img_widget = DraggableImage(rel_path, self)
        self.images.append(img_widget)
        self.update_layout()
        if self.tier_id not in ["source", "trash"]:
            self.db_manager.update_ranking(rel_path, self.tier_id)
        elif self.tier_id == "source":
            self.db_manager.remove_ranking(rel_path)

    def update_layout(self):
        cols = max(1, self.width() // 80)
        for i, img in enumerate(self.images):
            self.layout.addWidget(img, i // cols, i % cols)

    def dragEnterEvent(self, event):
        if event.mimeData().hasText(): event.acceptProposedAction()

    def dropEvent(self, event):
        rel_path = event.mimeData().text()
        if self.tier_id == "trash":
            # 找到当前所在的 CategoryPage 进行删除
            parent = self.parent()
            while parent and not isinstance(parent, CategoryPage):
                parent = parent.parent()
            if parent:
                parent.delete_image_physically(rel_path)
                event.acceptProposedAction()
                return

        source_widget = event.source()
        if source_widget and hasattr(source_widget, 'parent') and isinstance(source_widget.parent(), DropZone):
            source_widget.parent().remove_image_widget(source_widget)
        self.add_image(rel_path)
        event.acceptProposedAction()

    def remove_image_widget(self, widget):
        if widget in self.images:
            self.images.remove(widget)
            widget.setParent(None)
            widget.deleteLater()
            self.update_layout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_layout()

class CategoryPage(QWidget):
    def __init__(self, folder_name, db_manager):
        super().__init__()
        self.folder_name = folder_name
        self.db_manager = db_manager
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # 1. 排名区域
        ranking_container = QWidget()
        ranking_layout = QVBoxLayout(ranking_container)
        ranking_layout.setSpacing(6)
        ranking_layout.setContentsMargins(0, 0, 0, 0)
        
        self.tier_zones = {}
        tiers = [("T0", "#e74c3c"), ("T1", "#e67e22"), ("T2", "#f1c40f"), ("T3", "#2ecc71"), ("T4", "#3498db")]
        
        for name, color in tiers:
            row = QHBoxLayout()
            row.setSpacing(8)
            label = QLabel(name)
            label.setFixedWidth(50) # 缩小宽度
            label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet(f"background-color: {color}; color: white; font-weight: bold; font-size: 18px; border-radius: 6px;")
            
            zone = DropZone(name, self.db_manager)
            self.tier_zones[name] = zone
            row.addWidget(label)
            row.addWidget(zone)
            ranking_layout.addLayout(row, stretch=1)
            
        layout.addWidget(ranking_container, stretch=7) # 增加排名区域占比

        # 2. 底部
        bottom_area = QHBoxLayout()
        source_section = QWidget()
        source_layout = QVBoxLayout(source_section)
        source_layout.setContentsMargins(0, 0, 0, 0)
        
        ctrl_bar = QHBoxLayout()
        import_btn = QPushButton(f" 导入图片到 {self.folder_name.upper()}")
        import_btn.setMinimumHeight(30)
        import_btn.setStyleSheet("background-color: #3498db; color: white; border-radius: 4px; font-weight: bold; font-size: 12px;")
        import_btn.clicked.connect(self.import_images)
        ctrl_bar.addWidget(import_btn)
        ctrl_bar.addStretch()
        source_layout.addLayout(ctrl_bar)
        
        self.source_scroll = QScrollArea()
        self.source_scroll.setWidgetResizable(True)
        self.source_scroll.setStyleSheet("QScrollArea { border: 1px solid #333; border-radius: 6px; background: #111; }")
        self.source_zone = DropZone("source", self.db_manager)
        self.source_scroll.setWidget(self.source_zone)
        source_layout.addWidget(self.source_scroll)
        bottom_area.addWidget(source_section, stretch=6)
        
        trash_section = QWidget()
        trash_layout = QVBoxLayout(trash_section)
        trash_layout.setContentsMargins(0, 0, 0, 0)
        trash_label = QLabel(" 垃圾桶")
        trash_label.setStyleSheet("color: #e74c3c; font-weight: bold; font-size: 11px;")
        trash_layout.addWidget(trash_label)
        self.trash_zone = DropZone("trash", self.db_manager)
        self.trash_zone.setFixedWidth(100)
        self.trash_zone.update_style("#221515", "#e74c3c")
        trash_layout.addWidget(self.trash_zone)
        bottom_area.addWidget(trash_section)
        
        layout.addLayout(bottom_area, stretch=3)

    def import_images(self):
        files, _ = QFileDialog.getOpenFileNames(self, "选择图片", "", "Images (*.png *.jpg *.jpeg *.bmp *.gif)")
        if not files: return
        target_dir = os.path.join("images", self.folder_name)
        os.makedirs(target_dir, exist_ok=True)
        for src in files:
            dest = os.path.join(target_dir, os.path.basename(src))
            if os.path.exists(dest):
                name, ext = os.path.splitext(os.path.basename(src))
                dest = os.path.join(target_dir, f"{name}_{id(src)}{ext}")
            shutil.copy2(src, dest)
            self.source_zone.add_image(os.path.normpath(dest))

    def delete_image_physically(self, rel_path):
        msg = QMessageBox(self)
        msg.setWindowTitle("确认")
        msg.setText(f"删除该图片？")
        msg.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        
        msg.setStyleSheet("""
            QMessageBox { background-color: #2b2b2b; }
            QLabel { color: white; padding: 5px; }
            QPushButton { 
                background-color: #dcdcdc; 
                color: black; 
                border-radius: 3px; 
                min-width: 50px; 
                min-height: 22px; 
            }
            QPushButton:hover { background-color: #ffffff; }
        """)
        
        if msg.exec() == QMessageBox.StandardButton.Yes:
            try:
                # 遍历所有 DropZone 移除控件
                main_window = self.window()
                all_zones = main_window.findChildren(DropZone)
                for zone in all_zones:
                    for img in zone.images[:]:
                        if img.rel_path == rel_path:
                            zone.remove_image_widget(img)
                self.db_manager.remove_ranking(rel_path)
                abs_path = os.path.abspath(rel_path)
                if os.path.exists(abs_path): os.remove(abs_path)
            except Exception as e:
                QMessageBox.critical(self, "错误", f"删除失败: {str(e)}")

    def load_images(self, ranked_data):
        folder_path = os.path.join("images", self.folder_name)
        if not os.path.exists(folder_path): os.makedirs(folder_path, exist_ok=True)
        for file in os.listdir(folder_path):
            if file.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
                rel_path = os.path.normpath(os.path.join(folder_path, file))
                if rel_path in ranked_data:
                    tier = ranked_data[rel_path]
                    if tier in self.tier_zones: self.tier_zones[tier].add_image(rel_path)
                else:
                    self.source_zone.add_image(rel_path)

class RankingApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Pro Tier Ranker v3.1")
        self.resize(1000, 850) # 略微减小默认窗口大小
        self.setStyleSheet("QMainWindow { background-color: #0c0c0c; } QWidget { color: white; font-family: 'Microsoft YaHei'; }")
        self.db_manager = DatabaseManager()
        self.init_ui()

    def init_ui(self):
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane { border: none; }
            QTabBar::tab { background: #1a1a1a; color: #888; padding: 8px 30px; font-weight: bold; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
            QTabBar::tab:selected { background: #3498db; color: white; }
        """)
        self.setCentralWidget(self.tabs)
        ranked_data = self.db_manager.get_all_rankings()
        for folder in ["folder1", "folder2", "folder3"]:
            page = CategoryPage(folder, self.db_manager)
            page.load_images(ranked_data)
            self.tabs.addTab(page, folder.upper())

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = RankingApp()
    window.show()
    sys.exit(app.exec())
