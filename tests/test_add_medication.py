"""Tests for add_medication: the person's list grows without a reload.

People and medications are made up.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .conftest import NOW
from .test_log import ATTACK, act, frozen, place_with_alex  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_open_meteo")


def alex(entry):
    return next(s for s in entry.subentries.values() if s.title == "Alex")


async def test_adds_once_ignoring_case(hass: HomeAssistant, frozen) -> None:
    entry = await place_with_alex(hass)
    added = await act(hass, "add_medication", name="  Examplitriptan ")
    assert added == {"medications": ["Fakeprofen", "Examplitriptan"], "added": True}
    assert alex(entry).data["medications"] == "Fakeprofen, Examplitriptan"

    again = await act(hass, "add_medication", name="examplitriptan")
    assert again == {"medications": ["Fakeprofen", "Examplitriptan"], "added": False}
    assert alex(entry).data["medications"] == "Fakeprofen, Examplitriptan"


async def test_bad_names_are_refused(hass: HomeAssistant, frozen) -> None:
    await place_with_alex(hass)
    with pytest.raises(vol.Invalid):
        await act(hass, "add_medication", name="   ")
    with pytest.raises(vol.Invalid):
        await act(hass, "add_medication", name="x" * 101)
    with pytest.raises(ServiceValidationError) as caught:
        await act(hass, "add_medication", name="Fakeprofen, more")
    assert caught.value.translation_key == "medication_name_comma"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "migraine_barometer", "add_medication",
            {"entity_id": "sensor.not_ours", "name": "Fakeprofen"},
            blocking=True, return_response=True,
        )


async def test_no_reload_and_an_open_attack_is_untouched(
    hass: HomeAssistant, frozen, hass_ws_client
) -> None:
    entry = await place_with_alex(hass)
    started = await act(hass, "start", onset=(NOW - timedelta(minutes=15)).isoformat())
    await act(hass, "update", headache_severity=7)
    before = [dict(e) for e in entry.runtime_data.log.entries]
    runtime = entry.runtime_data
    seen: list[str] = []
    hass.bus.async_listen("state_changed", lambda e: seen.append(
        e.data["new_state"].state if e.data["new_state"] else "removed"
    ))

    with patch.object(
        hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload
    ) as reload:
        await act(hass, "add_medication", name="Examplitriptan")
        await hass.async_block_till_done()
    reload.assert_not_called()
    assert entry.runtime_data is runtime  # same place, not set up again
    assert "unavailable" not in seen and "removed" not in seen

    # The open attack is exactly as it was, and still open.
    assert entry.runtime_data.log.entries == before
    assert hass.states.get(ATTACK).state == "on"
    assert hass.states.get(ATTACK).attributes["entry_id"] == started["entry_id"]

    # The card API sees the new list.
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "migraine_barometer/people"})
    people = (await client.receive_json())["result"]["people"]
    assert people[0]["medications"] == ["Fakeprofen", "Examplitriptan"]

    # Logging the new one and saving works as usual.
    await act(hass, "medication", name="Examplitriptan")
    saved = await act(hass, "save")
    assert saved == {"entry_id": started["entry_id"], "status": "saved"}


async def test_other_person_changes_still_reload(hass: HomeAssistant, frozen) -> None:
    entry = await place_with_alex(hass)
    with patch.object(
        hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload
    ) as reload:
        hass.config_entries.async_update_subentry(
            entry, alex(entry), data={**alex(entry).data, "common_triggers": True}
        )
        await hass.async_block_till_done()
    reload.assert_called_once_with(entry.entry_id)
