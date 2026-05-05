
import argus


def test_argus_package_is_importable() -> None:
    assert hasattr(argus, "__version__")
    assert isinstance(argus.__version__, str)
    assert argus.__version__


def test_argus_cli_app_exists() -> None:
    from argus.cli import app

    assert app is not None


def test_playwright_async_api_imports() -> None:
    from playwright.async_api import async_playwright

    assert callable(async_playwright)
