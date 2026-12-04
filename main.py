import atexit
import os
import sys
from PySide6.QtWidgets import QApplication
from database import LocalDatabase
from network import DISCOVERY_PORT, NetworkManager
from system_config import SystemNetworkConfigurator, request_admin_elevation
from ui import MessengerWindow


def main():
    if getattr(sys, "frozen", False):
        app_dir = os.path.dirname(os.path.abspath(sys.executable))
    else:
        app_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(app_dir)

    if request_admin_elevation():
        sys.exit(0)

    configurator = SystemNetworkConfigurator(discovery_port=DISCOVERY_PORT)
    configurator.apply()
    atexit.register(configurator.restore)

    app = QApplication(sys.argv)
    app.aboutToQuit.connect(configurator.restore)

    profile_suffix = f"_{sys.argv[1]}" if len(sys.argv) > 1 else ""
    db_path = f"messenger_cache{profile_suffix}.db"
    downloads_dir = f"received_files{profile_suffix}"
    avatars_dir = f"avatars{profile_suffix}"

    db = LocalDatabase(db_path=db_path)
    node_id, username, _ = db.get_or_create_profile()

    net = NetworkManager(
        db=db,
        node_id=node_id,
        username=username,
        download_dir=downloads_dir,
        avatars_dir=avatars_dir,
    )
    net.start()

    window = MessengerWindow(db=db, net=net, configurator=configurator)
    window.show()

    try:
        exit_code = app.exec()
    finally:
        net.stop()
        configurator.restore()

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
