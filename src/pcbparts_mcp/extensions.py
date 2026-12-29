"""Optional deployment-specific extensions; none ship with this repository.

An importable ``pcbparts_extensions`` module may define ``digikey_ext(context)`` and
``mouser_ext(context)``. Each synchronous factory returns a DigiKeyExt or MouserExt, or None.
The server awaits start() before accepting calls; DigiKeyClient and MouserClient own close().
A broken extension never takes the server down: an error importing the module, calling a
factory or starting its provider is logged as one ERROR naming only its exception type, and
the server runs without it (that distributor's API only). A module that isn't installed at all is skipped silently.
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from .cache import AddressDailyQuota
from .distributor_store import DistributorStore

logger = logging.getLogger(__name__)

LifecycleStatus = tuple[str, str, str | None, str | None]


class AddressCapReached(Exception):
    """charge() refused a number before its first request; nothing was sent for it."""


class ExtFailed(Exception):
    """A lookup failed; DigiKeyClient supplies the existing distributor error reply."""


class ExtUnavailable(Exception):
    """A lookup is paused or busy. Timing and send state survive a stopped batch."""

    def __init__(self, retry_after: int, paused: bool, sent: bool = False, refused: bool = False):
        super().__init__("paused" if paused else "busy")
        self.retry_after = retry_after
        self.paused = paused
        self.sent = sent
        self.refused = refused


class Charge(Protocol):
    def __call__(self, number: str, check: bool = False) -> bool:
        """Check eligibility only with check=True; otherwise charge once before the first send."""
        ...


class ExtAnswer(Protocol):
    @property
    def results(self) -> list[dict[str, Any]]:
        """DigiKey result dictionaries; an empty list means not listed."""
        ...

    @property
    def statuses(self) -> list[LifecycleStatus]:
        """MPN, manufacturer, status text and last-buy date for each exact match."""
        ...


class DigiKeyExt(Protocol):
    """Optional DigiKey provider, sharing the client's answers and per-address allowance.

    lookup/statuses call charge(number) immediately before each number's first send,
    with no intervening await, then add it to sent. A false charge sends nothing and
    raises/returns AddressCapReached. Further requests for that number do not charge
    again. Keep sent populated on exceptions/cancellation. A batch's held callback
    reports an unsent number's ExtUnavailable immediately, once per number.
    Requests and refusals use the public client/stats counting helpers, its HTTP
    requests and their outcomes under the digikey_ext upstream source (from 0.10.11;
    the API's stay under digikey). charge already counts a sent lookup (sent and
    distributors.digikey.ext_sent) and its address allowance; held counts an unsent
    lookup as rate_limited and held back. From 0.10.12, holds and refusals counted with
    stats.count_distributor_limit() while lookup/statuses run (in their task or tasks they
    start) also land in distributor_limits.digikey.ext_held_back/ext_refusals
    (stats.distributor_path); counting them anywhere else needs path="ext".
    """

    async def start(self) -> None: ...
    async def close(self) -> None: ...

    @property
    def unmetered(self) -> bool: ...
    def can_answer_now(self) -> bool: ...
    def status(self) -> dict[str, Any]:
        """Existing stats fields: paused_until (UTC text or None)."""
        ...
    def paused_for(self) -> int: ...
    def retry_after(self) -> int: ...

    async def lookup(self, number: str, sent: set[str] | None = None,
                     charge: Charge | None = None) -> ExtAnswer:
        """Return an answer or raise AddressCapReached/ExtUnavailable/ExtFailed."""
        ...

    async def statuses(self, numbers: list[str], sent: set[str] | None = None,
                       charge: Charge | None = None,
                       held: Callable[[str, ExtUnavailable], None] | None = None
                       ) -> dict[str, list[LifecycleStatus] | Exception]:
        """Per-number readings/errors; a shared failure may raise as lookup() does."""
        ...


class MouserExtAnswer(Protocol):
    @property
    def results(self) -> list[dict[str, Any]]:
        """Mouser result dictionaries (mouser._normalize_part's fields). MouserClient leaves out
        those that aren't a match for the number asked."""
        ...

    @property
    def complete(self) -> bool:
        """False when more parts matched than results holds: then no miss is kept."""
        ...


class MouserExt(Protocol):
    """Optional Mouser provider, used only while every API budget's day is spent.

    lookup() asks for one number and follows DigiKeyExt.lookup's rules for sent, charge and its
    exceptions. MouserClient's charge spends one of the address's allowance a call, however many
    numbers it has, as a Mouser API request does. HTTP requests and their outcomes are counted
    under the mouser_ext upstream source. prepare() is a cheap, repeatable notice that lookups may
    move here soon (the API's day is nearly spent) or already have.
    """

    async def start(self) -> None: ...
    async def close(self) -> None: ...
    def prepare(self) -> None: ...
    def can_answer_now(self) -> bool: ...
    def status(self) -> dict[str, Any]:
        """paused_until (UTC text or None), as DigiKeyExt.status."""
        ...
    def retry_after(self) -> int: ...

    async def lookup(self, number: str, sent: set[str] | None = None,
                     charge: Charge | None = None) -> MouserExtAnswer:
        """Return an answer or raise AddressCapReached/ExtUnavailable/ExtFailed."""
        ...


class StatusReader:
    """A provider's pause for /mcp/stats, `{"paused_until": UTC text or None}`, or None when its
    status() raises or gives anything else: a broken extension mustn't fail the stats reply. Logged
    at most once a minute, with the exception type only, as extension_failed does."""

    def __init__(self, distributor: str, log: logging.Logger):
        self._distributor = distributor
        self._log = log
        self._logged = float("-inf")

    def read(self, ext: Any, now: float) -> dict[str, Any] | None:
        try:
            status = ext.status()
            paused_until = status.get("paused_until") if isinstance(status, dict) else ...
            if paused_until is None or isinstance(paused_until, str):
                return {"paused_until": paused_until}
            raise TypeError("status() didn't give a dict with a text or null paused_until")
        except Exception as exc:
            if now - self._logged >= 60:
                self._logged = now
                self._log.error("Couldn't read the %s extension's status (%s)", self._distributor, type(exc).__name__)
            return None


@dataclass(frozen=True)
class ExtensionContext:
    address_daily: AddressDailyQuota
    store: DistributorStore
    store_path: str


def extension_failed(exc: BaseException) -> None:
    """The one ERROR for a broken extension: its exception type only, since the message could
    carry paths or other deployment details."""
    logger.error("Optional deployment extension failed to load (%s); continuing without it", type(exc).__name__)


def _load(factory_name: str, distributor: str, context: ExtensionContext, *, report: bool) -> Any:
    """One provider from the optional module. None when there's no module or no provider, or when
    importing the module or calling the factory fails (logged by extension_failed). report: whether
    this call logs a failed import, so loading two providers logs it once."""
    try:
        module = importlib.import_module("pcbparts_extensions")
    except Exception as exc:
        missing = isinstance(exc, ModuleNotFoundError) and exc.name == "pcbparts_extensions"
        if report and not missing:
            extension_failed(exc)
        return None
    factory = getattr(module, factory_name, None)
    if factory is None:
        logger.info("Optional deployment extension has no %s provider", distributor)
        return None
    try:
        ext = factory(context)
    except Exception as exc:
        extension_failed(exc)
        return None
    if ext is not None:
        logger.info("Optional deployment extension loaded" + ("" if distributor == "DigiKey" else f" ({distributor})"))
    return ext


def load_digikey_ext(context: ExtensionContext) -> DigiKeyExt | None:
    return _load("digikey_ext", "DigiKey", context, report=True)


def load_mouser_ext(context: ExtensionContext) -> MouserExt | None:
    """Called after load_digikey_ext, which reports a module that can't be imported."""
    return _load("mouser_ext", "Mouser", context, report=False)
