"""
Gets sensor data from Resol KM1/KM2, DL2/DL2Plus/DL3, VBus/LAN, VBus/USB using api.
Author: dm82m
https://github.com/dm82m/hass-Deltasol-KM2
"""

import datetime
import logging
import re
from collections import namedtuple
from contextlib import nullcontext
from threading import RLock
from time import monotonic

import requests
from homeassistant.exceptions import IntegrationError
from requests.exceptions import RequestException

from .grant_protocol import GrantAuthority, GrantPermit
from .parameters import (
    RelayDiscovery,
    RelayParameters,
    telemetry_parameter_candidates,
    temperature_binding,
)
from .vbus import VBusError, VBusGatewayError, VBusTransientError

_LOGGER = logging.getLogger(__name__)
HTTP_TIMEOUT = (5, 15)

DeltasolEndpoint = namedtuple(
    "DeltasolEndpoint",
    "name, value, unit, description, bus_dest, bus_src, product_details, "
    "packet_at, snapshot_at, parameter_mapping, http_packet_at",
    defaults=(None, None, None, None),
)


class DeltasolApi:
    """Wrapper class for Resol KM1/KM2, DL2/DL2Plus/DL3, VBus/LAN, VBus/USB."""

    def __init__(
        self,
        host,
        port,
        username=None,
        password=None,
        api_key=None,
        vbus_password=None,
        keep_connected=False,
        maximum_load=0,
    ) -> None:
        """Initialise api."""
        self.data = None
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.api_key = api_key
        self.product = None
        self.product_details = None
        self._gateway_discovery = None
        self._http_lock = RLock()
        self._http_session = None
        self._http_closed = False
        self._parameters = (
            RelayParameters(
                host,
                vbus_password,
                keep_connected=keep_connected,
                maximum_load=maximum_load,
            )
            if vbus_password
            else None
        )

    def __parse_data(self, response) -> dict[str, DeltasolEndpoint]:
        data = {}

        def indexed(rows, count, key):
            """Resolve explicit DLx indices; legacy positional rows must be complete."""
            if not isinstance(rows, list):
                raise TypeError("Invalid RESOL telemetry rows")
            if any(key in row for row in rows):
                result = {}
                for row in rows:
                    index = row.get(key)
                    if (
                        type(index) is not int
                        or not 0 <= index < count
                        or index in result
                    ):
                        raise ValueError("Ambiguous RESOL telemetry index")
                    result[index] = row
                return result
            if len(rows) != count:
                raise ValueError("Incomplete positional RESOL telemetry")
            return dict(enumerate(rows))

        def gateway_time(timestamp):
            if type(timestamp) in (int, float) and timestamp > 0:
                try:
                    return datetime.datetime.fromtimestamp(timestamp, tz=datetime.UTC)
                except (OverflowError, OSError, ValueError):
                    pass
            return None

        headers = response["headers"]
        headerset = response["headersets"][0]
        snapshot_at = gateway_time(headerset.get("timestamp"))
        packets = indexed(headerset["packets"], len(headers), "header_index")
        seen_headers = set()
        for iHeader, header in enumerate(headers):
            if header["id"] in seen_headers:
                raise ValueError("Duplicate RESOL telemetry header")
            seen_headers.add(header["id"])
            if iHeader not in packets:
                continue
            packet = packets[iHeader]
            fields = header["fields"]
            values = indexed(packet["field_values"], len(fields), "field_index")
            # DLx packet timestamps are gateway packet times (Unix seconds),
            # not evidence of when the controller sampled a physical input.
            packet_at = gateway_time(packet.get("timestamp"))
            seen_fields = set()
            for iField, field in enumerate(fields):
                if field["id"] in seen_fields:
                    raise ValueError("Duplicate RESOL telemetry field")
                seen_fields.add(field["id"])
                if iField not in values:
                    continue
                value = values[iField]["raw_value"]
                if isinstance(value, float):
                    value = round(value, 2)
                if "date" in field["name"]:
                    epochStart = datetime.datetime(
                        2001, 1, 1, 0, 0, 0, 0, tzinfo=datetime.UTC
                    )
                    value = epochStart + datetime.timedelta(0, value)
                unique_id = header["id"] + "__" + field["id"]
                data[unique_id] = DeltasolEndpoint(
                    name=field["name"].replace(" ", "_").lower(),
                    value=value,
                    unit=field["unit"].strip(),
                    description=header["description"],
                    bus_dest=header["destination_name"],
                    bus_src=header["source_name"],
                    product_details=self.product_details,
                    packet_at=packet_at,
                    snapshot_at=snapshot_at,
                )

        return data

    def gateway_checkpoint(self):
        """Persist only a previously verified gateway, not credentials."""
        if self.product is None or self.product_details is None:
            return None
        return {
            "host": self.host,
            "port": self.port,
            "product": self.product,
            "details": {
                key: value
                for key, value in self.product_details.items()
                if key != "product"
            },
        }

    def restore_gateway(self, stored):
        """Restore display identity only; the next HTTP read must detect it."""
        if (
            not isinstance(stored, dict)
            or stored.get("host") != self.host
            or stored.get("port") != self.port
            or stored.get("product") not in ("km2", "dl2plus", "dl2", "dl3")
        ):
            return False
        details = stored.get("details")
        fields = ("vendor", "serial", "version", "build", "name", "features")
        if (
            not isinstance(details, dict)
            or any(not isinstance(details.get(key), str) for key in fields)
            or not details["serial"]
            or not details["name"]
        ):
            return False
        product = stored["product"]
        if self.product_details is not None and (
            self.product_details["serial"] != details["serial"]
            or self.product_details.get("product") != product
        ):
            return False
        self.product_details = {
            **{key: details[key] for key in fields},
            "product": product,
        }
        self.product = None
        return True

    def _http_request(self, method, url, **kwargs):
        """Reuse the existing HTTP transport for this gateway only."""
        with self._http_lock:
            if self._http_closed:
                raise IntegrationError("RESOL HTTP client is closed")
            if self._http_session is None:
                self._http_session = requests.Session()
            return self._http_session.request(method, url, **kwargs)

    def _reset_http_connection(self):
        if self._http_session is not None:
            self._http_session.close()
            self._http_session = None

    def close_http_connection(self):
        """Drain the active HTTP operation and prevent late reconnect on unload."""
        with self._http_lock:
            self._http_closed = True
            self._reset_http_connection()
        self.close_passive_connection()

    def detect_product(self):
        with self._http_lock:
            try:
                return self._detect_product()
            except IntegrationError:
                self._reset_http_connection()
                raise

    def _detect_product(self):
        if self._http_closed:
            raise IntegrationError("RESOL HTTP client is closed")
        if self.product is not None:
            return self.product

        try:
            url = f"http://{self.host}:{self.port}/cgi-bin/get_resol_device_information"
            _LOGGER.info(f"Auto detecting Resol product from {url}")
            response = self._http_request("GET", url, timeout=HTTP_TIMEOUT)
            if response.status_code == 200:
                _LOGGER.debug(f"response: {response.text}")
                matches = re.search(r'product\s=\s["](.*?)["]', response.text)
                if matches:
                    product = matches.group(1).lower()
                    _LOGGER.info(f"Detected Resol product: {product}")
                    product_details = {
                        "vendor": re.search(
                            r'vendor\s=\s["](.*?)["]', response.text
                        ).group(1),
                        "serial": re.search(
                            r'serial\s=\s["](.*?)["]', response.text
                        ).group(1),
                        "version": re.search(
                            r'version\s=\s["](.*?)["]', response.text
                        ).group(1),
                        "build": re.search(
                            r'build\s=\s["](.*?)["]', response.text
                        ).group(1),
                        "name": re.search(r'name\s=\s["](.*?)["]', response.text).group(
                            1
                        ),
                        "features": re.search(
                            r'features\s=\s["](.*?)["]', response.text
                        ).group(1),
                    }
                    if self.product_details is not None and (
                        self.product_details["serial"] != product_details["serial"]
                        or self.product_details.get("product") != product
                    ):
                        if self._parameters:
                            self._parameters.fresh_grants = False
                        raise IntegrationError("RESOL gateway identity changed")
                    self.product = product
                    self.product_details = {**product_details, "product": product}
                    if self._parameters:
                        # Only the firmware with positive dual-stream field
                        # evidence gets the new topology. Legacy stays intact.
                        self._parameters.fresh_grants = (
                            product == "km2" and product_details["version"] == "2.0.8"
                        )
                    _LOGGER.debug(f"Product Details: {product_details}")
                else:
                    error = "Your device was reachable but we could not correctly detect it, please file an issue at: https://github.com/dm82m/hass-Deltasol-KM2/issues/new/choose"
                    _LOGGER.error(error)
                    raise IntegrationError(error)
            else:
                error = "Are you sure you entered the correct address of the Resol KM2/DL2/DL2Plus/DL3 device? Please re-check and if the issue still persists, please file an issue here: https://github.com/dm82m/hass-Deltasol-KM2/issues/new/choose"
                _LOGGER.error(error)
                raise IntegrationError(error)

        except RequestException:
            raise IntegrationError("RESOL HTTP product detection failed") from None

        return self.product

    def fetch_data(self) -> dict[str, DeltasolEndpoint] | None:
        """Serialize the original bulk read including per-poll login."""
        with self._http_lock:
            try:
                return self._fetch_data()
            except IntegrationError:
                self._reset_http_connection()
                raise

    def _fetch_data(self):
        try:
            product = self.detect_product()
            if product in ("km2", "dl2plus"):
                response = self.fetch_data_km2()
            elif product in ("dl2", "dl3"):
                response = self.fetch_data_dlx()
            else:
                raise IntegrationError("Unsupported RESOL gateway product")
            return self.__parse_data(response)
        except IntegrationError:
            self.product = None
            self._gateway_discovery = None
            raise
        except (
            RequestException,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            AttributeError,
        ):
            # Preserve the verified identity, but re-detect after communication
            # or malformed-response failure before accepting another snapshot.
            self.product = None
            self._gateway_discovery = None
            raise IntegrationError("RESOL HTTP telemetry request failed") from None

    @property
    def supports_parameter_access(self):
        """Parameter access is separate from the existing HTTP credentials."""
        product = self.product or (self.product_details or {}).get("product")
        return self._parameters is not None and product in ("km2", "dl2plus")

    @property
    def dedicated_passive_stream(self):
        """The verified gateway transport policy, not measurement authority."""
        return self._parameters is not None and self._parameters.fresh_grants

    def refresh_passive_connection(self, on_activity=None):
        if self._parameters:
            self._parameters.refresh_passive_connection(on_activity)

    def close_passive_connection(self):
        if self._parameters:
            self._parameters.close_passive()

    def passive_broadcast_snapshot(self):
        """Observe the selected reader; never complete an active request."""
        if self.supports_parameter_access:
            return self._parameters.broadcast_snapshot(include_routes=True)
        return None

    def begin_protocol_test(self):
        """Reserve the existing two-socket diagnostic topology."""
        if self._parameters:
            self._parameters.suspend_passive()
            return self._parameters.close()
        return None

    def end_protocol_test(self):
        """Drain diagnostic sockets before restoring passive observation."""
        if self._parameters:
            try:
                return self._parameters.close()
            finally:
                self._parameters.resume_passive()
        return None

    def parameter_transport_health(self):
        """Cached, sanitized transport metrics, independent of HTTP state."""
        return self._parameters.transport_health() if self._parameters else None

    def parameter_cooldown_remaining(self, minimum_gap=0, *, probe_gap=None):
        return (
            self._parameters.cooldown_remaining(minimum_gap, probe_gap=probe_gap)
            if self._parameters
            else 0
        )

    def bind_parameter_grant_owner(self, coordinator):
        if self._parameters:
            self._parameters.bind_grant_owner(coordinator)

    def wake_parameter_offer(self):
        if self._parameters:
            self._parameters.wake_offer_wait()

    def parameter_permit(self, **authority):
        """Bind the existing coordinator's exact intent to this transport."""
        if not self.supports_parameter_access:
            raise VBusError("VBus parameter access is not configured")
        return GrantPermit(GrantAuthority(transport=self._parameters, **authority))

    def execute_parameter_grant(self, permit, operation, *args):
        return self._parameters.execute_permitted(permit, operation, *args)

    def parameter_candidate_cost(self, identity):
        return self._parameters.candidate_cost(identity) if self._parameters else 0

    def parameter_qualified_cost(self, identity):
        return self._parameters.qualified_cost(identity) if self._parameters else None

    def parameter_load_history(self):
        return self._parameters.load_history() if self._parameters else None

    def parameter_load_wait(self, *, candidate_cost=None):
        return (
            self._parameters.load_wait(candidate_cost=candidate_cost)
            if self._parameters
            else 0
        )

    def parameter_timing(self):
        return self._parameters.timing() if self._parameters else {}

    def configure_parameter_timing(self, profile):
        if self._parameters:
            self._parameters.configure_timing(profile)

    def close_parameter_connection(self):
        if self._parameters:
            return self._parameters.close()
        return None

    def fetch_relay_modes(
        self, telemetry, configuration_hints=None, catalog=None, previous=None
    ):
        """Discover available relay parameters without altering any setting."""
        if not self.supports_parameter_access:
            return RelayDiscovery(None, {}, {})
        return self._parameters.discover(
            telemetry, configuration_hints, catalog, previous
        )

    def relay_discovery_batches(
        self,
        telemetry,
        configuration_hints,
        catalog,
        previous,
        scope=None,
        *,
        progressive=False,
        interrupt_on_failure=False,
        bootstrap=False,
    ):
        """Expose the existing owner's read-only grant sequence to HA."""
        if not self.supports_parameter_access:
            return RelayDiscovery(None, {}, {})
        result = yield from self._parameters.discovery_batches(
            telemetry,
            configuration_hints,
            catalog,
            previous,
            scope,
            progressive=progressive,
            interrupt_on_failure=interrupt_on_failure,
            bootstrap=bootstrap,
        )
        return result

    def planned_relay_discovery_grants(
        self, telemetry, *, configuration_hints=None, catalog=None, previous, scope
    ):
        """Expose the existing non-I/O planner without guessing missing plans."""
        if not self.supports_parameter_access:
            return None
        return self._parameters.planned_discovery_grants(
            telemetry,
            configuration_hints=configuration_hints,
            catalog=catalog,
            previous=previous,
            scope=scope,
        )

    def read_configuration_batch(
        self,
        telemetry,
        controller,
        names,
        changeset,
        packed=None,
        stable=None,
        probe_gap=None,
        *,
        catalog=None,
        semantic_names=(),
        completion=None,
    ):
        """Share the same parameter transport and lock as relay operations."""
        if not self.supports_parameter_access:
            raise VBusError("VBus parameter access is not configured")
        return self._parameters.read_configuration_batch(
            telemetry,
            controller,
            names,
            changeset,
            packed,
            **({"stable": stable} if stable else {}),
            **({"probe_gap": probe_gap} if probe_gap is not None else {}),
            **({"catalog": catalog} if catalog is not None else {}),
            **({"semantic_names": semantic_names} if semantic_names else {}),
            **({"completion": completion} if completion is not None else {}),
        )

    def read_temperatures_during_http_failure(
        self,
        historical,
        controller,
        names,
        changeset,
        catalog,
        stable=None,
        *,
        completion=None,
    ):
        """Re-identify the gateway independently of its bulk data service.

        Historical routes are expected identities only. This read-only method
        must positively identify the same gateway and live parameter layout.
        Never pass the historical map to a write operation.
        """
        with self._http_lock:
            self.product = None
            try:
                self.detect_product()
            except (IntegrationError, AttributeError, KeyError, ValueError) as error:
                self.product = None
                self._reset_http_connection()
                raise VBusError("Gateway identity is unavailable") from error
            if (
                not self.supports_parameter_access
                or self.product_details["serial"] != controller.serial
            ):
                raise VBusError("Gateway identity changed")
        expected = {}
        guards = {}
        for key, endpoint in historical.items():
            binding = temperature_binding(key, endpoint, controller, changeset, catalog)
            if binding is None:
                continue
            if names.get(binding[0]) == binding[1]:
                expected.update((binding,))
            for kind, components in telemetry_parameter_candidates(
                key, endpoint, controller, changeset, catalog, {controller: []}
            ):
                if kind != "temperature_proxy" or not all(
                    names.get(name) == index for name, index in components
                ):
                    continue
                expected.update(components)
                guards.setdefault(components[0][0], set()).add(components[-1][0])
        requested_guards = {
            name: set(dependents) for name, dependents in (stable or {}).items()
        }
        if not expected or names != expected or requested_guards != guards:
            raise VBusError("Unverified temperature binding")
        return self._parameters.read_configuration_batch(
            historical,
            controller,
            names,
            changeset,
            **({"stable": stable} if stable else {}),
            **({"completion": completion} if completion is not None else {}),
        )

    def set_configuration(
        self,
        telemetry,
        capability,
        value,
        catalog=None,
        prepare=None,
        *,
        grant_steps=False,
    ):
        """Route typed configuration through the existing parameter owner."""
        if not self.supports_parameter_access:
            raise VBusError("VBus parameter access is not configured")
        operation = (
            self._parameters.configuration_action_steps
            if grant_steps
            else self._parameters.set_configuration
        )
        return operation(telemetry, capability, value, catalog, prepare)

    def set_relay_mode(self, telemetry, capability, option, *, grant_steps=False):
        """Use the same capability-checked writer for all HA consumers."""
        if not self.supports_parameter_access:
            raise VBusError("VBus parameter access is not configured")
        operation = (
            self._parameters.relay_action_steps
            if grant_steps
            else self._parameters.set_mode
        )
        return operation(telemetry, capability, option)

    def raw_protocol_step(
        self,
        address,
        kind,
        commands,
        reuse,
        isolate_http,
        passive,
        stop,
        result,
        timeout,
    ):
        if not self.supports_parameter_access:
            raise VBusError("VBus parameter access is not configured")
        if (
            passive
            and (self.product or (self.product_details or {}).get("product")) != "km2"
        ):
            raise VBusError("Independent passive test requires KM2")
        with self._http_lock if isolate_http else nullcontext():
            return self._parameters.raw_protocol_step(
                address, kind, commands, reuse, passive, stop, result, timeout
            )

    def protocol_test_step(
        self,
        telemetry,
        capability,
        kind,
        commands,
        reuse,
        isolate_http,
        passive,
        stop,
        result,
    ):
        """Use the same parameter owner; optionally exclude HTTP wire traffic."""
        if not self.supports_parameter_access:
            raise VBusError("VBus parameter access is not configured")
        if (
            passive
            and (self.product or (self.product_details or {}).get("product")) != "km2"
        ):
            raise VBusError("Independent passive test requires KM2")
        with self._http_lock if isolate_http else nullcontext():
            return self._parameters.protocol_test_step(
                telemetry, capability, kind, commands, reuse, passive, stop, result
            )

    def _km2_rpc(self, method, params, *, timeout=HTTP_TIMEOUT):
        """Reuse the existing authenticated RPC envelope validation."""
        url = f"http://{self.host}:{self.port}/cgi-bin/resol-webservice"
        payload = [{"id": "1", "jsonrpc": "2.0", "method": method, "params": params}]
        try:
            response = self._http_request("POST", url, json=payload, timeout=timeout)
        except RequestException:
            raise IntegrationError("RESOL HTTP request failed") from None
        if response.status_code in (401, 403):
            raise IntegrationError("RESOL HTTP authentication failed")
        try:
            response.raise_for_status()
        except RequestException:
            raise IntegrationError("RESOL HTTP request failed") from None
        try:
            rows = response.json()
        except ValueError:
            raise IntegrationError("RESOL HTTP response invalid") from None
        if (
            not isinstance(rows, list)
            or len(rows) != 1
            or not isinstance(rows[0], dict)
        ):
            raise IntegrationError("RESOL HTTP response invalid")
        row = rows[0]
        # Older KM2 firmware may omit optional envelope fields.
        if ("id" in row and str(row["id"]) != "1") or (
            "jsonrpc" in row and row["jsonrpc"] != "2.0"
        ):
            raise IntegrationError("RESOL HTTP response invalid")
        if row.get("error") is not None:
            raise IntegrationError(
                "RESOL HTTP authentication failed"
                if method == "login"
                else "RESOL HTTP RPC request rejected"
            )
        if not isinstance(row.get("result"), dict):
            raise IntegrationError("RESOL HTTP response invalid")
        return row["result"]

    def _km2_login(self, *, timeout=HTTP_TIMEOUT):
        if not self.username or not self.password:
            raise IntegrationError("RESOL HTTP authentication failed")
        auth_id = self._km2_rpc(
            "login",
            {"username": self.username, "password": self.password},
            timeout=timeout,
        ).get("authId")
        if not isinstance(auth_id, str) or not auth_id:
            raise IntegrationError("RESOL HTTP authentication failed")
        return auth_id

    @property
    def supports_gateway_discovery(self):
        """Probe only documented gateway-specific discovery contracts."""
        return (
            self.product == "km2"
            and (self.product_details or {}).get("version") == "2.0.8"
        ) or (self.product == "dl3" and self._parameters is not None)

    def _gateway_revision(self):
        details = self.product_details or {}
        return (
            self.product,
            details.get("serial"),
            details.get("version"),
            details.get("build"),
        )

    @staticmethod
    def _pending_dl3_channels(result):
        observed = result.get("channel_observations", {})
        return [
            channel
            for channel in result.get("channels", ())
            if str(channel) not in observed
            or (
                observed[str(channel)]["status"]
                in ("unavailable", "selected_no_traffic")
                and observed[str(channel)]["attempts"] < 3
            )
        ]

    @property
    def gateway_discovery_pending(self):
        if not self.supports_gateway_discovery:
            return False
        observation = self._gateway_discovery
        if observation is None or observation[0] != self._gateway_revision():
            return True
        _, result, attempts, retry_at = observation
        if self.product == "dl3" and result["status"] == "observed":
            return monotonic() >= retry_at and bool(self._pending_dl3_channels(result))
        retryable = ("partial", "unavailable")
        if self.product == "km2":
            # Preserve the existing bounded optional RPC recovery policy.
            retryable += (
                "authentication_denied",
                "command_rejected",
                "invalid_response",
            )
        return (
            result["status"] in retryable and attempts < 3 and monotonic() >= retry_at
        )

    @property
    def gateway_discovery(self):
        """Sanitized evidence from this verified gateway revision, never authority."""
        observation = self._gateway_discovery
        if self.product is None:
            return {"status": "identity_unavailable"}
        if not self.supports_gateway_discovery:
            return {"status": "unsupported_or_unverified"}
        if observation is None or observation[0] != self._gateway_revision():
            return {"status": "not_probed"}
        result = observation[1]
        if self.product == "dl3":
            firmware = (self.product_details or {}).get("version")
            return {
                "status": result["status"],
                "product": self.product,
                "firmware": firmware
                if isinstance(firmware, str)
                and re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,5}){0,4}", firmware)
                else None,
                "channels": result.get("channels"),
                "channel_evidence": (
                    "dl3_command_list" if "channels" in result else None
                ),
                "observed_at": result.get("observed_at"),
                "channel_observations": {
                    channel: {
                        **record,
                        "routes": [dict(route) for route in record.get("routes", ())],
                    }
                    for channel, record in result.get(
                        "channel_observations", {}
                    ).items()
                },
            }
        return {
            "status": result["status"],
            "product": self.product,
            "firmware": "2.0.8",
            "specification_revision_known": result.get("vsf_cache_id") is not None,
            "licensed_features": dict(result.get("licensed_features", {})),
        }

    def discover_gateway_capabilities(self):
        """One optional bootstrap read on the existing HTTP owner, no polling."""
        # Optional discovery must never queue behind a live poll or command.
        if not self._http_lock.acquire(blocking=False):
            return
        try:
            if self._http_closed or not self.gateway_discovery_pending:
                return
            revision = self._gateway_revision()
            observation = self._gateway_discovery
            attempts = (
                observation[2] + 1
                if observation is not None and observation[0] == revision
                else 1
            )
            result = {"status": "unavailable"}
            if self.product == "dl3":
                if (
                    observation is not None
                    and observation[0] == revision
                    and observation[1]["status"] == "observed"
                ):
                    result = dict(observation[1])
                    records = dict(result.get("channel_observations", {}))
                    # Finish each first turn before retrying quiet or failed ones.
                    channel = min(
                        self._pending_dl3_channels(result),
                        key=lambda candidate: (
                            records.get(str(candidate), {}).get("attempts", 0),
                            candidate,
                        ),
                    )
                    record = {"status": "unavailable"}
                    try:
                        record = self._parameters.gateway_channel(channel)
                    except (OSError, VBusTransientError):
                        pass
                    except VBusGatewayError as error:
                        record["status"] = error.status
                    except VBusError:
                        record["status"] = "invalid_response"
                    records[str(channel)] = {
                        **record,
                        "attempts": records.get(str(channel), {}).get("attempts", 0)
                        + 1,
                        "observed_at": datetime.datetime.now(datetime.UTC).isoformat(),
                    }
                    result["channel_observations"] = records
                    self._gateway_discovery = (
                        revision,
                        result,
                        observation[2],
                        monotonic() + 60,
                    )
                    return
                try:
                    channels = self._parameters.gateway_channels()
                except (OSError, VBusTransientError):
                    pass
                except VBusGatewayError as error:
                    result["status"] = error.status
                except VBusError:
                    result["status"] = "invalid_response"
                else:
                    result = {
                        "status": "observed",
                        "channels": list(channels),
                        "observed_at": datetime.datetime.now(datetime.UTC).isoformat(),
                    }
                self._gateway_discovery = (
                    revision,
                    result,
                    attempts,
                    monotonic() + 60 * attempts,
                )
                return
            try:
                # The optional RPCs must not inherit the ordinary poll timeout.
                timeout = (1, 2)
                auth = {"authId": self._km2_login(timeout=timeout)}
                state = self._km2_rpc("deviceGetState", auth, timeout=timeout)
                serial = state.get("serial")
                if type(serial) not in (str, int) or str(serial) != revision[1]:
                    result["status"] = "identity_unconfirmed"
                else:
                    cache_id = state.get("vsf1CacheId")
                    if type(cache_id) in (str, int) and re.fullmatch(
                        r"[A-Za-z0-9._-]{1,64}", str(cache_id)
                    ):
                        result["vsf_cache_id"] = str(cache_id)
                    result["status"] = "partial"
                    features = self._km2_rpc(
                        "licensesGetFeatures", auth, timeout=timeout
                    )
                    result["licensed_features"] = {
                        name: features.get(f"de.resol.{name}")
                        if type(features.get(f"de.resol.{name}")) is bool
                        else None
                        for name in ("modbus", "bacnet", "logging", "vpn", "vbus2")
                    }
                    if result.get("vsf_cache_id") is not None and all(
                        value is not None
                        for value in result["licensed_features"].values()
                    ):
                        result["status"] = "observed"
            except IntegrationError as error:
                # Only integration-defined outcomes leave the RPC boundary.
                # Preserve positive partial evidence and the existing retry budget.
                result["status"] = {
                    "RESOL HTTP authentication failed": "authentication_denied",
                    "RESOL HTTP RPC request rejected": "command_rejected",
                    "RESOL HTTP response invalid": "invalid_response",
                }.get(str(error), result["status"])
            self._gateway_discovery = (
                revision,
                result,
                attempts,
                monotonic() + 60 * attempts,
            )
        finally:
            self._http_lock.release()

    def fetch_data_km2(self):
        """Use the existing KM2 batch RPC endpoints and per-poll login."""
        auth_id = self._km2_login()
        return self._km2_rpc("dataGetCurrentData", {"authId": auth_id})

    def fetch_data_dlx(self):
        _LOGGER.debug("Retrieving data from dlx")

        url = f"http://{self.host}:{self.port}/dlx/download/live"
        params = {}
        if self.username is not None and self.password is not None:
            params["sessionAuthUsername"] = self.username
            params["sessionAuthPassword"] = self.password
        if self.api_key:
            params["filter"] = self.api_key

        response = self._http_request("GET", url, params=params, timeout=HTTP_TIMEOUT)

        if response.status_code == 200:
            response = response.json()
        else:
            error = "Please re-check your username and password in your configuration!"
            _LOGGER.error(error)
            raise IntegrationError(error)

        return response
