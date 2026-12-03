"""Add-on presence monitor: decides when the LibreCoach add-on is gone.

The monitor asks the Supervisor through Home Assistant's Supervisor client.
Cleanup may run only after every attempt confirms absence with a healthy
Supervisor; any error or implausible answer leaves the integration in place.
"""
import asyncio
from types import SimpleNamespace

import pytest

import conftest  # registers fakes
import librecoach_ble as integration
from aiohasupervisor import (
    SupervisorBadRequestError,
    SupervisorConnectionError,
    SupervisorError,
    SupervisorNotFoundError,
)

SLUG = "5a14a789_librecoach"
OTHER = SimpleNamespace(slug="core_mosquitto")
SELF = SimpleNamespace(slug=SLUG)


def _answer(value):
    """Return an async callable that returns value, or raises it if it is an exception."""

    async def _call(*args, **kwargs):
        result = value(*args) if callable(value) and not isinstance(value, type) else value
        if isinstance(result, BaseException) or (
            isinstance(result, type) and issubclass(result, BaseException)
        ):
            raise result
        return result

    return _call


def _client(*, ping=None, store=None, installed=None, listing=None):
    """Build a fake Supervisor client. Each argument is a value or an exception."""
    return SimpleNamespace(
        supervisor=SimpleNamespace(ping=_answer(ping)),
        store=SimpleNamespace(addon_info=_answer(store)),
        addons=SimpleNamespace(addon_info=_answer(installed), list=_answer(listing)),
    )


@pytest.fixture
def run_monitor(monkeypatch):
    cleanups = []

    async def _no_sleep(_seconds):
        return None

    async def _record_cleanup(hass, slug):
        cleanups.append(slug)

    monkeypatch.setattr(integration.asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(integration, "_perform_self_cleanup", _record_cleanup)

    def _run(client):
        conftest.SUPERVISOR_CLIENT["client"] = client
        try:
            asyncio.new_event_loop().run_until_complete(
                integration._monitor_addon_status(object(), SLUG)
            )
        finally:
            conftest.SUPERVISOR_CLIENT["client"] = None
        return cleanups

    return _run


def test_installed_in_store_record_is_present(run_monitor):
    client = _client(store=SimpleNamespace(installed=True), listing=[OTHER])
    assert run_monitor(client) == []


def test_listed_as_installed_is_present(run_monitor):
    client = _client(store=SimpleNamespace(installed=False), listing=[OTHER, SELF])
    assert run_monitor(client) == []


def test_detached_installed_addon_is_present(run_monitor):
    """An add-on whose repository was removed is missing from the store but still installed."""
    client = _client(store=SupervisorNotFoundError, installed=SimpleNamespace(), listing=[OTHER])
    assert run_monitor(client) == []


def test_not_installed_in_store_and_not_listed_cleans_up(run_monitor):
    client = _client(store=SimpleNamespace(installed=False), listing=[OTHER])
    assert run_monitor(client) == [SLUG]


@pytest.mark.parametrize("not_installed", [SupervisorNotFoundError, SupervisorBadRequestError])
def test_unknown_to_store_and_not_installed_cleans_up(run_monitor, not_installed):
    """The Supervisor answers an uninstalled add-on's info with 404 or 400, by version."""
    client = _client(store=SupervisorNotFoundError, installed=not_installed, listing=[OTHER])
    assert run_monitor(client) == [SLUG]


@pytest.mark.parametrize(
    "overrides",
    [
        {"ping": SupervisorConnectionError},
        {"store": SupervisorError},
        {"store": SupervisorNotFoundError, "installed": SupervisorError},
        {"listing": SupervisorError},
        {"listing": []},
    ],
    ids=["ping-fails", "store-error", "installed-info-error", "list-error", "empty-list"],
)
def test_inconclusive_answers_never_clean_up(run_monitor, overrides):
    answers = {"store": SimpleNamespace(installed=False), "listing": [OTHER]}
    answers.update(overrides)
    assert run_monitor(_client(**answers)) == []


def test_one_inconclusive_attempt_blocks_cleanup(run_monitor):
    """Two confirmed absences and one failed ping are not enough."""
    pings = iter([None, SupervisorConnectionError, None])
    client = _client(
        ping=lambda: next(pings),
        store=SimpleNamespace(installed=False),
        listing=[OTHER],
    )
    assert run_monitor(client) == []
