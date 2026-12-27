import importlib


def test_app_can_be_imported():
    module = importlib.import_module("app.main")

    assert module.__name__ == "app.main"
