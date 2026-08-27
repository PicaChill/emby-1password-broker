"""PyInstaller entry point for the portable Windows package."""

from multiprocessing import freeze_support

from emby_broker.app import main


if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
