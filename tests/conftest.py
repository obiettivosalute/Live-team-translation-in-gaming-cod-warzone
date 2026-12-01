import pytest

from livetrade_cod import i18n


@pytest.fixture(autouse=True)
def italian_messages():
    """I test confrontano i messaggi in italiano, la lingua in cui sono scritti nel codice."""
    i18n.set_language("it")
    yield
    i18n.set_language("it")
