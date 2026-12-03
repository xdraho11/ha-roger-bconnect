"""Integration tests running inside Home Assistant with a simulated gate."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    mock_restore_cache_with_extra_data,
)

from custom_components.roger_bconnect.api import GateCommand
from custom_components.roger_bconnect.const import CONF_PIN, DOMAIN, EVENT_TYPE, EVENT_TYPE_ROUTINE

from .conftest import SERIAL, FakeGate

COVER = "cover.roger_b70_1dchp"
FT1 = "binary_sensor.roger_b70_1dchp_photocell_ft1"
PASSAGES = "sensor.roger_b70_1dchp_passages"
PASSAGE_EVENT = "event.roger_b70_1dchp_passage"


async def setup(hass: HomeAssistant, pin: str | None = None) -> FakeGate:
    gate = FakeGate(pin)
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Roger B70/1DCHP",
                            data={CONF_HOST: "gate.local", CONF_PIN: pin})
    entry.add_to_hass(hass)
    with patch("custom_components.roger_bconnect.RogerBConnectClient", return_value=gate):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return gate


def entity_ids(hass: HomeAssistant) -> set[str]:
    return set(hass.states.async_entity_ids())


def registered(hass: HomeAssistant, entity_id: str) -> bool:
    return er.async_get(hass).async_get(entity_id) is not None


async def read_log(hass: HomeAssistant) -> None:
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    coordinator._events_updated = None
    await coordinator.async_refresh()
    await hass.async_block_till_done()


async def test_without_pin_only_control_entities(hass: HomeAssistant) -> None:
    await setup(hass)
    ids = entity_ids(hass)
    assert COVER in ids
    assert "binary_sensor.roger_b70_1dchp_alarm" in ids
    assert not any("photocell" in i or "last_event" in i or "last_command" in i for i in ids)
    state = hass.states.get(COVER)
    assert state.state == "open"
    assert state.attributes["current_position"] == 100
    assert state.attributes["supported_features"] & 4  # SET_POSITION


async def test_with_pin_admin_entities(hass: HomeAssistant) -> None:
    await setup(hass, pin="1111")
    ids = entity_ids(hass)
    assert registered(hass, FT1)
    assert FT1 not in ids  # polled photocell: disabled by default
    assert not registered(hass, "binary_sensor.roger_b70_1dchp_photocell_ft2")  # disabled input
    # Limit switch state 2 = engaged: entity exists and is on.
    assert hass.states.get("binary_sensor.roger_b70_1dchp_open_limit_switch").state == "on"
    assert hass.states.get("binary_sensor.roger_b70_1dchp_closed_limit_switch").state == "off"
    assert hass.states.get(PASSAGES).state == "0"
    assert PASSAGE_EVENT in ids
    last_event = hass.states.get("sensor.roger_b70_1dchp_last_event")
    assert last_event.state == "unknown"  # only a routine FCA1 entry in the log
    assert last_event.attributes["recent"] == ["#10 Safety activation: FCA1 (Completely open)"]
    assert hass.states.get("sensor.roger_b70_1dchp_manoeuvres").state == "1304"


async def test_open_close_stop_services(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    await hass.services.async_call("cover", "close_cover", {"entity_id": COVER}, blocking=True)
    await hass.services.async_call("cover", "stop_cover", {"entity_id": COVER}, blocking=True)
    assert gate.commands == [GateCommand.CLOSE, GateCommand.STOP]


async def test_set_position_intermediate_stops_at_target(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 80}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    # 80 % open -> raw 3
    assert gate.commands == [GateCommand.CLOSE, GateCommand.STOP]
    assert gate.pos == 3
    assert hass.states.get(COVER).attributes["current_position"] == 80


async def test_set_position_full_close_runs_to_limit(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 0}, blocking=True)
    await hass.async_block_till_done()
    assert gate.commands == [GateCommand.CLOSE]  # no STOP


async def test_set_position_noop_when_already_open(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 100}, blocking=True)
    assert gate.commands == []


async def test_new_log_entry_fires_event(hass: HomeAssistant) -> None:
    gate = await setup(hass, pin="1111")
    events = async_capture_events(hass, EVENT_TYPE)
    gate.add_event(type_=1, value=7, status=2)  # radio RX1 while opening
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    coordinator._events_updated = None
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert len(events) == 1
    data = events[0].data
    assert data["text"] == "Radio command: RX1"
    assert data["source"] == "radio"
    assert data["entity_id"] == COVER
    assert data["device_id"]
    last_cmd = hass.states.get("sensor.roger_b70_1dchp_last_command")
    assert last_cmd.state == "Radio command: RX1"
    assert last_cmd.attributes["source"] == "radio"


async def test_config_flow_pin_optional(hass: HomeAssistant) -> None:
    gate = FakeGate()
    with patch("custom_components.roger_bconnect.config_flow.RogerBConnectClient", return_value=gate), \
         patch("custom_components.roger_bconnect.RogerBConnectClient", return_value=gate):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "gate.local"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: "gate.local", CONF_PIN: None}


async def test_config_flow_bad_pin(hass: HomeAssistant) -> None:
    gate = FakeGate(pin="9999")
    with patch("custom_components.roger_bconnect.config_flow.RogerBConnectClient", return_value=gate):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "gate.local", CONF_PIN: "9999"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_manual_stop_cancels_position_move(hass: HomeAssistant, monkeypatch) -> None:
    import custom_components.roger_bconnect.coordinator as coord

    monkeypatch.setattr(coord, "MOVE_POLL_SECONDS", 5)  # keep the move task waiting
    gate = await setup(hass)
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 50}, blocking=True)
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert coordinator._move_task is not None
    await hass.services.async_call("cover", "stop_cover", {"entity_id": COVER}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator._move_task is None
    assert gate.commands == [GateCommand.CLOSE, GateCommand.STOP]  # only the manual STOP


async def test_move_aborts_when_gate_reverses(hass: HomeAssistant) -> None:
    gate = await setup(hass)
    original = gate.get_gate_status

    async def reversing_status(leaf=1):
        st = await original(leaf)
        if gate.pos >= 2 and gate.action.name == "CLOSING":
            gate.action = type(gate.action).OPENING  # photocell -> reopen
        return st

    gate.get_gate_status = reversing_status
    await hass.services.async_call("cover", "set_cover_position",
                                   {"entity_id": COVER, "position": 20}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert gate.commands == [GateCommand.CLOSE]  # no STOP sent after reversal


async def test_reconfigure_changes_host_and_pin(hass: HomeAssistant) -> None:
    await setup(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    gate = FakeGate(pin="1111")
    with patch("custom_components.roger_bconnect.config_flow.RogerBConnectClient", return_value=gate), \
         patch("custom_components.roger_bconnect.RogerBConnectClient", return_value=gate):
        result = await entry.start_reconfigure_flow(hass)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "new.local", CONF_PIN: "1111"})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {CONF_HOST: "new.local", CONF_PIN: "1111"}
    assert registered(hass, FT1)
    assert PASSAGES in entity_ids(hass)


async def test_reconfigure_rejects_other_device(hass: HomeAssistant) -> None:
    await setup(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    other = FakeGate()
    other.serial = "0000000000000002"
    with patch("custom_components.roger_bconnect.config_flow.RogerBConnectClient", return_value=other):
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "other.local"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert entry.data[CONF_HOST] == "gate.local"


async def test_rejected_pin_starts_reauth(hass: HomeAssistant) -> None:
    from custom_components.roger_bconnect.api import RogerAuthError
    from custom_components.roger_bconnect.const import AUTH_FAILURES_BEFORE_REAUTH

    gate = await setup(hass, pin="1111")
    entry = hass.config_entries.async_entries(DOMAIN)[0]

    async def rejected():
        raise RogerAuthError("Login failed (error 4)")

    gate.get_io = rejected
    for _ in range(AUTH_FAILURES_BEFORE_REAUTH):
        await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert len(flows) == 1
    assert flows[0]["context"]["source"] == "reauth"
    assert hass.states.get(COVER).state == "open"  # control keeps working

    good = FakeGate(pin="1111")
    with patch("custom_components.roger_bconnect.config_flow.RogerBConnectClient", return_value=good), \
         patch("custom_components.roger_bconnect.RogerBConnectClient", return_value=good):
        result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {CONF_PIN: "1111"})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"


async def test_diagnostics_redacted(hass: HomeAssistant) -> None:
    import json

    from custom_components.roger_bconnect.diagnostics import async_get_config_entry_diagnostics

    await setup(hass, pin="1111")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    diag = await async_get_config_entry_diagnostics(hass, entry)
    dumped = json.dumps(diag)  # must be JSON serializable
    assert SERIAL not in dumped
    assert "gate.local" not in dumped and "1111" not in dumped
    assert diag["device"]["model"] == "B70/1DCHP"
    assert diag["status"]["raw_position"] == 0
    assert diag["io"]["safety"]["FT1"]["enabled"] is True


async def test_limit_switch_engaged_at_startup_still_created(hass: HomeAssistant) -> None:
    gate = FakeGate(pin="1111")
    original = gate.get_io

    async def closed_io():
        io = await original()
        fa, fc = io.safety["FA"], io.safety["FC"]
        io.safety["FA"] = replace(fa, raw_state=0)
        io.safety["FC"] = replace(fc, raw_state=2)
        return io

    gate.get_io = closed_io
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Roger B70/1DCHP",
                            data={CONF_HOST: "gate.local", CONF_PIN: "1111"})
    entry.add_to_hass(hass)
    with patch("custom_components.roger_bconnect.RogerBConnectClient", return_value=gate):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.roger_b70_1dchp_closed_limit_switch").state == "on"
    assert hass.states.get("binary_sensor.roger_b70_1dchp_open_limit_switch").state == "off"


async def test_photocell_passage_counted_once_per_log_read(hass: HomeAssistant) -> None:
    gate = await setup(hass, pin="1111")
    logged = async_capture_events(hass, EVENT_TYPE)
    routine = async_capture_events(hass, EVENT_TYPE_ROUTINE)

    # One read: FT1, FCA1, FT1 (e.g. car with trailer) -> one passage, 2 activations.
    gate.add_event(type_=6, value=5)
    gate.add_event(type_=6, value=7)
    gate.add_event(type_=6, value=5)
    await read_log(hass)
    assert hass.states.get(PASSAGES).state == "1"
    event = hass.states.get(PASSAGE_EVENT)
    assert event.attributes["event_type"] == "passage"
    assert event.attributes["activations"] == 2
    # Routine entries stay off the logbook event type.
    assert logged == []
    assert [e.data["value_text"] for e in routine] == ["FT1", "FCA1", "FT1"]

    gate.add_event(type_=6, value=5)
    await read_log(hass)
    assert hass.states.get(PASSAGES).state == "2"

    # Commands / other safety events: logbook, no passage.
    gate.add_event(type_=0, value=4)
    gate.add_event(type_=6, value=2)  # ST
    await read_log(hass)
    assert [e.data["text"] for e in logged] == ["Terminal board command: PP", "Safety activation: ST"]
    assert hass.states.get(PASSAGES).state == "2"


async def test_passages_restored_after_restart(hass: HomeAssistant) -> None:
    from homeassistant.core import State

    mock_restore_cache_with_extra_data(hass, [(
        State(PASSAGES, "41"),
        {"native_value": 41, "native_unit_of_measurement": "passages"},
    )])
    gate = await setup(hass, pin="1111")
    assert hass.states.get(PASSAGES).state == "41"
    gate.add_event(type_=6, value=5)
    await read_log(hass)
    assert hass.states.get(PASSAGES).state == "42"


async def test_last_event_skips_routine_and_keeps_rolled_out_entries(hass: HomeAssistant) -> None:
    gate = await setup(hass, pin="1111")
    gate.add_event(type_=0, value=4)  # PP
    gate.add_event(type_=6, value=5)  # FT1
    gate.add_event(type_=6, value=7)  # FCA1
    await read_log(hass)
    last_event = hass.states.get("sensor.roger_b70_1dchp_last_event")
    assert last_event.state == "Terminal board command: PP"
    assert last_event.attributes["recent"][0].startswith("#13 Safety activation: FCA1")

    # Photocell entries push the command out of the controller's ring buffer.
    gate.events = [e for e in gate.events if e.type == 6]
    gate.add_event(type_=6, value=5)
    await read_log(hass)
    assert hass.states.get("sensor.roger_b70_1dchp_last_event").state == "Terminal board command: PP"
    assert hass.states.get("sensor.roger_b70_1dchp_last_command").state == "Terminal board command: PP"
