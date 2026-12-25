import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def app():
    from PySide6.QtWidgets import QApplication

    from solderscope import theme
    QApplication.setOrganizationName("solderscope-test")
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    return app


@pytest.fixture
def settings(tmp_path):
    from PySide6.QtCore import QSettings
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(tmp_path / "conf"))
    QSettings().clear()
