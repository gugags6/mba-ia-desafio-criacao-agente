"""Smoke test da estrutura: imports e versão fixada do ADK."""

from importlib.metadata import version


def test_adk_versao_fixada():
    assert version("google-adk") == "2.16.0"


def test_app_importa():
    from app.main import app

    assert app.title
