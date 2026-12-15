import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from controllers.app_controller import AppController
from core.config import AppConfig


def configure_environment() -> None:
    # Completely suppress Qt Wayland text-input protocol spam
    os.environ["QT_LOGGING_RULES"] = "qt.qpa.wayland.textinput=false;qt.qpa.wayland*=false;qt.qpa.*=false"
    QQuickStyle.setStyle("Basic")

    if sys.platform.startswith("linux"):
        if "WAYLAND_DISPLAY" in os.environ and "QT_QPA_PLATFORM" not in os.environ:
            os.environ["QT_QPA_PLATFORM"] = "wayland;xcb"


def get_resource_path(relative_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative_path


def create_dman_tray_icon() -> QIcon:
    custom_icon = get_resource_path("app_icon.png")
    fallback_icon = Path("/mnt/storage/LINUX-WIN/مستودع/download.png")

    if custom_icon.exists():
        return QIcon(str(custom_icon))
    if fallback_icon.exists():
        return QIcon(str(fallback_icon))

    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor("#2B4257"))
    painter.setPen(QColor("#5B9BD5"))
    painter.drawRoundedRect(4, 4, 56, 56, 12, 12)
    painter.setPen(QColor("#6CC644"))
    font = painter.font()
    font.setPixelSize(34)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "⬇")
    painter.end()
    return QIcon(pixmap)


def setup_system_tray(app: QApplication, controller: AppController) -> QSystemTrayIcon:
    tray = QSystemTrayIcon(create_dman_tray_icon(), app)
    tray.setToolTip("DMAN - aria2 & AllDebrid Download Manager")

    menu = QMenu()
    act_toggle = QAction("Show / Hide DMAN", menu)
    act_toggle.triggered.connect(controller.requestShowMainWindow.emit)

    act_resume_all = QAction("Resume All", menu)
    act_resume_all.triggered.connect(controller.resumeAll)

    act_pause_all = QAction("Pause All", menu)
    act_pause_all.triggered.connect(controller.pauseAll)

    act_restart = QAction("Restart App", menu)
    act_restart.triggered.connect(controller.restartApp)

    act_quit = QAction("Shutdown App", menu)
    act_quit.triggered.connect(controller.shutdownApp)

    menu.addAction(act_toggle)
    menu.addSeparator()
    menu.addAction(act_resume_all)
    menu.addAction(act_pause_all)
    menu.addSeparator()
    menu.addAction(act_restart)
    menu.addAction(act_quit)

    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: controller.requestShowMainWindow.emit()
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
        else None
    )
    tray.show()
    controller.set_tray_icon(tray)
    return tray


def main() -> int:
    raw_args = sys.argv[1:]
    cli_debug_flag = (
        "--debug" in raw_args
        or "-d" in raw_args
        or os.environ.get("DMAN_DEBUG", "").strip() in ("1", "true", "yes")
    )

    # Route to headless CLI mode if invoked with 'cli' subcommand
    if "cli" in raw_args and raw_args[0] in ("cli", "--debug", "-d"):
        cli_idx = raw_args.index("cli")
        cli_args = raw_args[cli_idx + 1 :]
        if cli_debug_flag and "--debug" not in cli_args:
            cli_args = ["--debug"] + cli_args
        from cli.cli_runner import run_cli
        return run_cli(cli_args)

    from core.settings import SettingsManager
    from cli.logger import setup_cli_logging
    saved_debug = bool(SettingsManager().get("debug_mode", False))
    logger = setup_cli_logging(debug=(cli_debug_flag or saved_debug))
    logger.info(
        "Starting %s v%s (GUI Mode | Debug=%s | Log=%s)",
        AppConfig.APP_NAME,
        AppConfig.APP_VERSION,
        "ON" if (cli_debug_flag or saved_debug) else "OFF",
        AppConfig.get_log_file(),
    )

    configure_environment()

    app = QApplication(sys.argv)
    app.setApplicationName(AppConfig.APP_NAME)
    app.setApplicationVersion(AppConfig.APP_VERSION)
    app.setQuitOnLastWindowClosed(False)

    controller = AppController()
    tray = setup_system_tray(app, controller)
    app.aboutToQuit.connect(controller.shutdown)

    app_icon = create_dman_tray_icon()
    app.setWindowIcon(app_icon)

    engine = QQmlApplicationEngine()
    base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    ui_dir = base_dir / "ui"

    engine.addImportPath(str(ui_dir))
    engine.setInitialProperties({"appController": controller})

    qml_file = ui_dir / "Main.qml"
    engine.load(QUrl.fromLocalFile(str(qml_file)))

    if not engine.rootObjects():
        tray.hide()
        controller.shutdown()
        return 1

    root_win = engine.rootObjects()[0]
    if controller.startMinimized or "--autostart" in sys.argv:
        root_win.hide()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
