"""A local SNMPv3 authPriv agent for development without lab hardware.

It serves a small IF-MIB view whose 64-bit counters advance in real time, so
consecutive polls produce genuine rates. It is a development aid only: nothing
in the application imports it, and it must never be exposed beyond loopback.

Run it with::

    uv run python scripts/snmp_simulator.py --port 1161

Then enroll the address it prints and poll it from the UI.
"""

import argparse
import asyncio
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from pysnmp.carrier.asyncio.dgram import udp
from pysnmp.entity import config, engine
from pysnmp.entity.rfc3413 import cmdrsp, context
from pysnmp.proto.api import v2c
from pysnmp.smi import error as mib_error

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

OID_SYS_DESCR = (1, 3, 6, 1, 2, 1, 1, 1, 0)
OID_SYS_UPTIME = (1, 3, 6, 1, 2, 1, 1, 3, 0)
OID_SYS_NAME = (1, 3, 6, 1, 2, 1, 1, 5, 0)
OID_IF_DESCR = (1, 3, 6, 1, 2, 1, 2, 2, 1, 2)
OID_IF_ADMIN = (1, 3, 6, 1, 2, 1, 2, 2, 1, 7)
OID_IF_OPER = (1, 3, 6, 1, 2, 1, 2, 2, 1, 8)
OID_IF_NAME = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 1)
OID_IF_HC_IN = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 6)
OID_IF_HC_OUT = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 10)
OID_IF_HIGH_SPEED = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 15)
OID_IF_ALIAS = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 18)

DEFAULT_USERNAME = "adnms-probe"
DEFAULT_AUTH_KEY = "simulator-auth-key"
DEFAULT_PRIV_KEY = "simulator-priv-key"

ACCESS_ALIASES = {
    "readonly": "read-only",
    "readwrite": "read-write",
    "readcreate": "read-create",
    "notaccessible": "not-accessible",
    "accessiblefornotify": "accessible-for-notify",
}


@dataclass(frozen=True)
class SimulatedInterface:
    if_index: int
    name: str
    description: str
    speed_mbps: int
    in_mbps: float
    out_mbps: float


DEFAULT_INTERFACES = (
    SimulatedInterface(1, "Gi1/0/1", "Desk port 101", 1000, 14.5, 5.8),
    SimulatedInterface(2, "Gi1/0/2", "Desk port 102", 1000, 3.2, 1.1),
    SimulatedInterface(48, "Gi1/0/48", "Uplink to distribution", 10000, 180.0, 72.0),
)


class SimulatedSwitch:
    """Serves one switch image over SNMPv3 with live counters."""

    def __init__(
        self,
        port: int = 1161,
        username: str = DEFAULT_USERNAME,
        auth_key: str = DEFAULT_AUTH_KEY,
        priv_key: str = DEFAULT_PRIV_KEY,
        interfaces: tuple[SimulatedInterface, ...] = DEFAULT_INTERFACES,
        host: str = "127.0.0.1",
        read_subtree: tuple[int, ...] = (1, 3, 6),
    ) -> None:
        self.port = port
        self.host = host
        self.username = username
        self.auth_key = auth_key
        self.priv_key = priv_key
        self.interfaces = interfaces
        self.read_subtree = read_subtree
        self._engine = engine.SnmpEngine()
        self._instrum = None
        self._builder = None
        self._context = None
        self._instance_class = None
        self._started = 0.0
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        snmp_engine = self._engine
        transport = udp.UdpAsyncioTransport().open_server_mode((self.host, self.port))
        config.add_transport(snmp_engine, udp.DOMAIN_NAME, transport)
        config.add_v3_user(
            snmp_engine,
            self.username,
            authProtocol=config.USM_AUTH_HMAC96_SHA,
            authKey=self.auth_key,
            privProtocol=config.USM_PRIV_CFB128_AES,
            privKey=self.priv_key,
        )
        config.add_vacm_user(
            snmp_engine,
            3,
            self.username,
            "authPriv",
            self.read_subtree,
            self.read_subtree,
            self.read_subtree,
        )

        builder = snmp_engine.get_mib_builder()
        try:
            builder.load_modules("SNMPv2-MIB", "IF-MIB")
        except mib_error.MibNotFoundError as error:  # pragma: no cover - setup guidance
            raise SystemExit(
                "Compiled MIBs are missing. Install the development extras with "
                "`uv sync --project backend --group dev`."
            ) from error

        self._instance_class = builder.import_symbols("SNMPv2-SMI", "MibScalarInstance")[0]
        self._builder = builder
        self._register("SNMPv2-MIB", "sysDescr", 0, "AD-NMS simulated switch")
        self._register("SNMPv2-MIB", "sysName", 0, "LAB-SIM-01")
        self._register("SNMPv2-MIB", "sysUpTime", 0, 0)
        for item in self.interfaces:
            self._register("IF-MIB", "ifDescr", item.if_index, item.description)
            self._register("IF-MIB", "ifName", item.if_index, item.name)
            self._register("IF-MIB", "ifAlias", item.if_index, item.description)
            self._register("IF-MIB", "ifAdminStatus", item.if_index, 1)
            self._register("IF-MIB", "ifOperStatus", item.if_index, 1)
            self._register("IF-MIB", "ifHighSpeed", item.if_index, item.speed_mbps)
            self._register("IF-MIB", "ifHCInOctets", item.if_index, 0)
            self._register("IF-MIB", "ifHCOutOctets", item.if_index, 0)

        # Build the instrumentation tree after the instances exist, otherwise
        # the responder view is created without them.
        snmp_context = context.SnmpContext(snmp_engine)
        self._context = snmp_context
        self._instrum = snmp_context.get_mib_instrum()

        self._get_responder = cmdrsp.GetCommandResponder(snmp_engine, snmp_context)
        cmdrsp.NextCommandResponder(snmp_engine, snmp_context)
        cmdrsp.BulkCommandResponder(snmp_engine, snmp_context)
        snmp_engine.transport_dispatcher.job_started(1)

        self._started = time.monotonic()
        self._write_counters()
        self._task = asyncio.create_task(self._tick())

    def _register(self, module: str, symbol: str, index: int, value) -> None:
        """Attach one MIB instance so the responder can read and update it."""
        if self._builder is None or self._instance_class is None:
            raise RuntimeError("simulator is not initialised")
        node = self._builder.import_symbols(module, symbol)[0]
        # Compiled MIBs use compact access keywords ("readonly", "readwrite")
        # while the responder compares against the hyphenated forms. Without
        # this, the agent denies its own columns.
        node.maxAccess = ACCESS_ALIASES.get(node.maxAccess, node.maxAccess)
        instance = self._instance_class(node.name, (index,), node.syntax.clone(value))
        instance.maxAccess = "read-only"
        self._builder.export_symbols(f"__SIM_{symbol}_{index}", **{f"{symbol}_{index}": instance})

    def _write_counters(self) -> None:
        elapsed = time.monotonic() - self._started
        if self._instrum is None:
            return
        updates: list[tuple[tuple[int, ...], object]] = [
            (OID_SYS_UPTIME, v2c.TimeTicks(int(elapsed * 100)))
        ]
        for item in self.interfaces:
            base_in = 5_000_000_000_000 + item.if_index * 1_000_000
            base_out = 900_000_000_000 + item.if_index * 100_000
            updates.append(
                (
                    OID_IF_HC_IN + (item.if_index,),
                    v2c.Counter64(base_in + int(item.in_mbps * 1_000_000 / 8 * elapsed)),
                )
            )
            updates.append(
                (
                    OID_IF_HC_OUT + (item.if_index,),
                    v2c.Counter64(base_out + int(item.out_mbps * 1_000_000 / 8 * elapsed)),
                )
            )
        self._instrum.write_variables(*updates)

    async def _tick(self) -> None:
        while True:
            await asyncio.sleep(1)
            self._write_counters()

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
        self._engine.close_dispatcher()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1161)
    parser.add_argument("--username", default=DEFAULT_USERNAME)
    parser.add_argument("--auth-key", default=DEFAULT_AUTH_KEY)
    parser.add_argument("--priv-key", default=DEFAULT_PRIV_KEY)
    args = parser.parse_args()

    async def serve() -> None:
        switch = SimulatedSwitch(
            port=args.port,
            host=args.host,
            username=args.username,
            auth_key=args.auth_key,
            priv_key=args.priv_key,
        )
        await switch.start()
        print(f"SNMPv3 agent listening on {args.host}:{args.port}/udp (authPriv, SHA/AES128)")
        print(f"  ADNMS_SNMP_USERNAME={args.username}")
        print(f"  ADNMS_SNMP_AUTH_KEY={args.auth_key}")
        print(f"  ADNMS_SNMP_PRIV_KEY={args.priv_key}")
        print(f"  device address: {args.host}, port: {args.port}")
        try:
            await asyncio.Event().wait()
        finally:
            switch.stop()

    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        print("stopped")


if __name__ == "__main__":
    main()
