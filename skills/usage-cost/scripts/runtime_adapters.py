"""Runtime adapters that turn a coding agent's local records into usage rows.

Each runtime a subscription can be used through stores its own records in its own
place and its own format. An adapter hides that: it reports whether the runtime
can be read on this machine, and if so yields a normalized `UsageRecord` per
billable model request. Everything downstream — deduplication, pricing,
reporting — is runtime-agnostic.

Adding a runtime means adding one adapter and one registry entry. A runtime with
no readable local source is still registered, as an `UnavailableAdapter`, so the
command can say why rather than implying the runtime does not exist.
"""

from __future__ import annotations

import fnmatch
import io
import json
import math
import os
import re
import shutil
import stat
import subprocess
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    from compression import zstd as _zstd  # standard library from Python 3.14
except ImportError:
    _zstd = None

CLAUDE_CODE = "claude-code"
CODEX = "codex"


class UnknownTimezone(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(
            f"unknown timezone {name!r}. Use an IANA name such as "
            "'America/Los_Angeles', or 'UTC', or 'local'."
        )
        self.name = name


class SystemLocal:
    """Marker for bucketing by the platform's own local rules.

    Used only when no IANA zone name can be discovered. Deliberately *not* a
    tzinfo: a correct tzinfo must keep `utcoffset`, `tzname`, `dst`, and
    `fromutc` mutually consistent for wall times on both sides of every
    transition, and a subtly wrong one silently shifts instants. Day bucketing
    needs none of that machinery — `time.localtime(stamp)` already applies the
    platform's historical rules per instant — so `day_of` calls it directly and
    no aware-datetime arithmetic ever happens in this zone.
    """

    def __repr__(self) -> str:
        return "SystemLocal()"


SYSTEM_LOCAL = SystemLocal()


def _local_zone_name() -> str | None:
    """The system's IANA zone name, or None when it cannot be determined.

    `datetime.now().astimezone().tzinfo` is deliberately not used: it freezes
    the offset in force *right now* into a fixed-offset zone with no transition
    table, so a summer machine buckets January records an hour off and can shift
    them across midnight. An IANA zone applies the correct historical offset per
    timestamp.
    """
    configured = os.environ.get("TZ")
    if configured:
        return configured
    localtime = Path("/etc/localtime")
    try:
        if localtime.is_symlink():
            target = localtime.resolve().as_posix()
            marker = "/zoneinfo/"
            if marker in target:
                return target.split(marker, 1)[1]
    except OSError:
        pass
    return None


def resolve_timezone(name: str | None) -> tzinfo | SystemLocal:
    """Resolve the zone whose calendar days the report buckets usage into.

    Records are stamped in UTC, but a day is a human unit: 'today' means the
    reader's today. Bucketing in UTC would file an evening's work in the US
    under tomorrow, so the local zone is the default and any other zone is
    explicit.
    """
    if name is None or name.lower() == "local":
        discovered = _local_zone_name()
        if discovered:
            try:
                return ZoneInfo(discovered)
            except (ZoneInfoNotFoundError, ValueError):
                pass
        # No IANA name to be found. Fall back to bucketing through the
        # platform's own per-instant rules, so a winter record keeps winter's
        # offset rather than today's.
        return SYSTEM_LOCAL
    if name.upper() == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise UnknownTimezone(name) from None


def timezone_label(zone: tzinfo | SystemLocal) -> str:
    if isinstance(zone, ZoneInfo):
        return str(zone)
    if zone is timezone.utc:
        return "UTC"
    if isinstance(zone, SystemLocal):
        # No IANA name was discoverable. Near a transition even the current
        # abbreviation would be ambiguous, so the label claims exactly what is
        # known: days follow the platform's local rules.
        return "system local"
    name = datetime.now(zone).tzname() or "local"
    return f"{name} (fixed offset)"


def current_day(zone: tzinfo | SystemLocal) -> date:
    """Today's date in the report's bucketing zone."""
    if isinstance(zone, SystemLocal):
        parts = time.localtime()
        return date(parts.tm_year, parts.tm_mon, parts.tm_mday)
    return datetime.now(zone).date()


def _parse_instant(timestamp: object) -> datetime | None:
    """A record timestamp as an aware instant, or None when it is not one."""
    if not isinstance(timestamp, str) or len(timestamp) < 10:
        return None
    text = timestamp.strip()
    if text.endswith(("Z", "z")):
        text = f"{text[:-1]}+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def day_of(timestamp: object, zone: tzinfo | SystemLocal) -> str | None:
    """The calendar day a record belongs to, in the requested zone."""
    if not isinstance(timestamp, str) or len(timestamp) < 10:
        return None
    moment = _parse_instant(timestamp)
    if moment is None:
        # Not a full ISO instant, so it cannot be shifted between zones. The
        # leading calendar date is used as written rather than dropped.
        return timestamp[:10]
    if isinstance(zone, SystemLocal):
        parts = time.localtime(moment.timestamp())
        return f"{parts.tm_year:04d}-{parts.tm_mon:02d}-{parts.tm_mday:02d}"
    return moment.astimezone(zone).date().isoformat()


@dataclass(frozen=True)
class UsageRecord:
    """One billable model request, normalized across runtimes."""

    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_5m_tokens: int
    cache_write_1h_tokens: int
    web_search_requests: int
    day: str | None
    dedup_key: tuple[str, ...]
    # Whether the cache-write lifetime allocation came from a split that
    # reconciled exactly, rather than being padded from a flat total. At equal
    # magnitudes an exact allocation outranks an approximated one.
    cache_split_exact: bool = True
    # The raw source timestamp, kept because it is the only evidence that can
    # order two copies whose token counts are identical but whose pricing
    # identity (model or speed) differs.
    timestamp: str | None = None
    service_tier: str | None = None
    # Usage the runtime's own plan does not meter, such as Codex auto-review
    # under ChatGPT sign-in. Counted and shown, never costed.
    plan_exempt: bool = False

    @property
    def prompt_tokens(self) -> int:
        return (
            self.input_tokens + self.cache_read_tokens
            + self.cache_write_5m_tokens + self.cache_write_1h_tokens
        )


@dataclass
class CollectionResult:
    records: list[UsageRecord] = field(default_factory=list)
    files_scanned: int = 0
    files_skipped: int = 0
    unreadable_files: int = 0
    malformed_lines: int = 0
    duplicate_records: int = 0
    filtered_out: int = 0
    reconciled_records: int = 0
    invalid_records: int = 0
    unidentified_records: int = 0
    partial_cache_splits: int = 0
    cache_split_conflicts: int = 0
    conflicting_records: int = 0
    counter_resets: int = 0
    invalid_rate_limits: int = 0
    unstamped_rate_limits: int = 0
    rate_limits: RateLimitSnapshot | None = None
    meter_candidates: list[RateLimitSnapshot] = field(default_factory=list)
    cwd_filtered_out: int = 0
    # Compressed logs that may hold usage in the window and could not be read.
    # Their usage is missing from every total, so the report is incomplete.
    compressed_unread: int = 0
    # The latest mtime among them: a period that opens after it lost nothing.
    compressed_unread_mtime: float = 0.0
    compressed_unread_why: str = ""

    def add(self, part: CollectionResult) -> None:
        """Take over the records and counters of one separately collected file."""
        for item in fields(part):
            value = getattr(part, item.name)
            if isinstance(value, (int, list)):
                setattr(self, item.name, getattr(self, item.name) + value)


@dataclass(frozen=True)
class RateLimitSnapshot:
    """A server-reported account meter, independent of local usage totals."""

    timestamp: str
    used_percent: int | float
    window_minutes: int
    resets_at: int
    resets_at_local: str
    limit_id: str | None = None
    source_slot: str = "primary"


@dataclass(frozen=True)
class Availability:
    supported: bool
    reason: str = ""


@dataclass(frozen=True)
class Bound:
    """One resolved edge of the reporting window.

    An edge is given either as a calendar day or as an instant, and the two
    are filtered by different means: a day is compared against the record's
    bucketed day, so it keeps following the report zone's calendar, while an
    instant is compared against the record's own timestamp. Both forms are
    carried rather than collapsing the day form into an instant, so a
    date-only window keeps behaving exactly as it always has -- the day
    comparison is the same string comparison it was before instants existed.

    `text` is what the caller typed, kept verbatim for the header line.
    Exactly one of `day` and `instant` is set.
    """

    text: str
    day: str | None = None
    instant: datetime | None = None


class RuntimeAdapter(Protocol):
    name: str

    def availability(self, data_root: Path | None) -> Availability: ...

    def resolve_data_root(self, data_root: Path | None) -> Path | None: ...

    def collect(
        self,
        data_root: Path | None,
        since: Bound | None,
        until: Bound | None,
        zone: tzinfo | SystemLocal,
    ) -> CollectionResult: ...


class UnavailableAdapter:
    """A runtime with no established local usage source.

    Returning an explicit unavailable state is the point: guessing a cost for a
    runtime whose records cannot be read would be worse than reporting nothing.
    """

    def __init__(self, name: str, reason: str) -> None:
        self.name = name
        self._reason = reason

    def availability(self, data_root: Path | None) -> Availability:
        return Availability(supported=False, reason=self._reason)

    def resolve_data_root(self, data_root: Path | None) -> Path | None:
        return data_root

    def collect(
        self,
        data_root: Path | None,
        since: Bound | None,
        until: Bound | None,
        zone: tzinfo | SystemLocal,
    ) -> CollectionResult:
        raise RuntimeUnavailable(self.name, self._reason)


class RuntimeUnavailable(Exception):
    def __init__(self, runtime: str, reason: str) -> None:
        super().__init__(reason)
        self.runtime = runtime
        self.reason = reason


def _identity(path: Path) -> tuple[object, ...]:
    """What a path leads to, so one file or folder under two names is one."""
    status = path.stat()
    if status.st_ino:
        return (status.st_dev, status.st_ino)
    return (os.path.realpath(path),)  # a filesystem that reports no inode


def _is_log(path: Path) -> bool:
    """Whether a path is a file, or one whose folder refuses to say."""
    try:
        return stat.S_ISREG(path.stat().st_mode)
    except PermissionError:
        return True  # the read reports it as unreadable
    except OSError:
        return False


def _iter_logs(
    root: Path, follow_link: Callable[[Path], bool], *patterns: str
) -> Iterator[Path]:
    """Every log file under `root` whose name matches one of `patterns`.

    `Path.rglob` never enters a linked folder, so a project folder that is a
    link was left out. `follow_link` says which linked folders belong to the
    runtime's own layout. Any other link can lead anywhere, such as from a
    project's memory folder to a whole repository, and stays closed. No folder
    is entered twice, so a link back to a parent ends there.
    """
    try:
        seen = {_identity(root)}
    except OSError:
        return
    for folder, subfolders, names in os.walk(root, followlinks=True):
        here = Path(folder)
        kept = []
        for name in sorted(subfolders):
            path = here / name
            try:
                if path.is_symlink() and not follow_link(path):
                    continue
                identity = _identity(path)
            except OSError:
                continue
            if identity not in seen:
                seen.add(identity)
                kept.append(name)
        subfolders[:] = kept
        for name in names:
            path = here / name
            if any(fnmatch.fnmatch(name, pattern) for pattern in patterns) and _is_log(path):
                yield path


def _unique_logs(
    root: Path, follow_link: Callable[[Path], bool], *patterns: str
) -> list[tuple[Path, set[str]]]:
    """`_iter_logs` in a stable order, each file once, with every name it has."""
    files: dict[tuple[object, ...], tuple[Path, set[str]]] = {}
    for path in sorted(_iter_logs(root, follow_link, *patterns)):
        try:
            identity = _identity(path)
        except OSError:
            identity = (str(path),)  # the read reports it as unreadable
        files.setdefault(identity, (path, set()))[1].add(path.name)
    return list(files.values())


class CompressedLogUnreadable(Exception):
    """A `.zst` log that could not be read to its end; the message says why."""


@contextmanager
def _open_zstd(path: Path) -> Iterator[Iterable[str]]:
    """The text lines of a `.zst` log, read as a stream.

    Uses the standard library where it has a decoder (Python 3.14), else the
    `zstd` command. The command reads the file from standard input, because it
    refuses to open a path that is a link.
    """
    if _zstd is not None:
        try:
            with _zstd.open(path, "rt", encoding="utf-8", errors="replace") as lines:
                yield lines
        except (OSError, EOFError, _zstd.ZstdError) as error:
            raise CompressedLogUnreadable(f"The last error was: {error}.") from None
        return
    command = shutil.which("zstd")
    if command is None:
        raise CompressedLogUnreadable(
            "Reading them needs Python 3.14 or later, or the zstd command."
        )
    try:
        with path.open("rb") as source, subprocess.Popen(
            [command, "-dcq"], stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        ) as process:
            with io.TextIOWrapper(process.stdout, encoding="utf-8", errors="replace") as lines:
                yield lines
        failed = process.returncode != 0
    except OSError as error:
        raise CompressedLogUnreadable(f"The last error was: {error}.") from None
    if failed:
        raise CompressedLogUnreadable("The zstd command could not decode the last one.")


# Sentinel distinguishing a counter that is present but unusable from one that
# is simply absent. Only absence may contribute zero.
_MALFORMED = object()


def _count_of(container: object, key: str) -> int | object:
    """One raw counter: its value, 0 when absent, `_MALFORMED` when unusable.

    A counter that is present must be a non-negative integer. Mapping a present
    negative float, numeric string, boolean, or null to zero would make
    corruption indistinguishable from absence — the total quietly loses what
    the field claimed to hold. (Measured across 127,859 real usage blocks:
    every present counter is a non-negative integer, so strictness here cannot
    reject legitimate usage.)
    """
    if not isinstance(container, dict) or key not in container:
        return 0
    value = container[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return _MALFORMED
    return value


def _container_of(usage: dict, key: str) -> dict | None | object:
    """A nested counter container: its dict, None when absent, else `_MALFORMED`.

    Containers are held to the same present-versus-absent standard as the
    counters inside them: only an absent parent may make its counters absent.
    Reading a present scalar, list, or null parent as empty would silently
    erase whatever the container was supposed to hold — for `cache_creation`,
    the record's only cache-write evidence.
    """
    if key not in usage:
        return None
    value = usage[key]
    return value if isinstance(value, dict) else _MALFORMED


def _totals_of(record: UsageRecord) -> tuple[int, ...]:
    return (
        record.input_tokens,
        record.output_tokens,
        record.cache_read_tokens,
        record.cache_write_5m_tokens,
        record.cache_write_1h_tokens,
        record.web_search_requests,
    )


def _composition_of(totals: tuple[int, ...]) -> tuple[int, ...]:
    """Per-class counts with the two cache-write lifetimes combined."""
    input_tokens, output_tokens, cache_read, write_5m, write_1h, web_search = totals
    return (input_tokens, output_tokens, cache_read, write_5m + write_1h, web_search)


def _earlier_day(left: str | None, right: str | None) -> str | None:
    if left is None:
        return right
    if right is None:
        return left
    return min(left, right)


@dataclass
class _RequestState:
    """Everything known about one logical request while its copies stream in.

    Copies of a streaming response grow toward the final counts, so the
    largest aggregate magnitude wins outright. Among copies tied at that
    magnitude, only one disagreement is decidable from content: an exact
    cache-lifetime split supersedes one padded from a flat total when model
    and every other class agree, because the padding is this adapter's own
    approximation artifact rather than a source claim. Every other
    disagreement between tied copies — token-class composition, model, or a
    speed variant — is a factual conflict about what to price, and a
    token-class ordering convention must not decide which price becomes fact.
    Those resolve only from source evidence: the uniquely latest usable
    timestamp among the contenders. `claims` therefore holds the copies tied
    at the maximal magnitude, keyed by what each claims the request to be,
    with the latest usable event time seen for that claim.
    """

    total: int
    first_totals: tuple[int, ...]
    claims: dict[tuple, tuple[datetime | None, UsageRecord]]

    def add(self, record: UsageRecord) -> None:
        totals = _totals_of(record)
        magnitude = sum(totals)
        if magnitude < self.total:
            return
        claim = (record.model, totals, record.cache_split_exact)
        instant = _parse_instant(record.timestamp)
        if magnitude > self.total:
            self.total = magnitude
            self.claims = {claim: (instant, record)}
            return
        known = self.claims.get(claim)
        if known is None or (
            instant is not None and (known[0] is None or instant > known[0])
        ):
            self.claims[claim] = (instant, record)

    def resolve(self) -> UsageRecord | None:
        """The canonical record, or None when no canonical choice exists.

        A single surviving claim is the ordinary case. With several, the
        uniquely latest-stamped claim is taken as the request's final state;
        when any contender lacks a usable timestamp or two claims share the
        latest one, there is no evidence to order them, and pricing the
        request by whichever copy was read first would be arbitrary — so no
        record is returned and the caller reports the drop. Resolution runs
        over the full retained set at the end, so the outcome is a function
        of the copies themselves, never of the order files were read in.
        """
        claims = self.claims
        if len(claims) > 1:
            dominated = [
                claim
                for claim in claims
                if not claim[2]
                and any(
                    other[2]
                    and other[0] == claim[0]
                    and _composition_of(other[1]) == _composition_of(claim[1])
                    for other in claims
                )
            ]
            if dominated:
                claims = {
                    claim: value
                    for claim, value in claims.items()
                    if claim not in dominated
                }
        if len(claims) == 1:
            return next(iter(claims.values()))[1]
        instants = [instant for instant, _ in claims.values()]
        if any(instant is None for instant in instants):
            return None
        latest = max(instants)
        winners = [record for instant, record in claims.values() if instant == latest]
        if len(winners) != 1:
            return None
        return winners[0]


class ClaudeCodeAdapter:
    """Read usage from Claude Code's per-session transcript files.

    Claude Code appends one JSON object per line to a transcript file per
    session. Assistant lines carry `message.model` and a `message.usage` block
    holding the same token counts the API returned for that request, which is
    what makes a local cost reconstruction possible at all.

    Two properties of the format drive the implementation:

    * The same request is written more than once, and **the copies are not
      identical**. A response is appended repeatedly as it streams, so earlier
      copies hold partial counts and later ones grow toward the final total.
      Summing every line overstates usage badly, while keeping the first copy
      understates it just as badly — on real transcripts the early snapshot of a
      diverging request can hold a small fraction of its final output tokens.
      Copies are therefore reconciled per request rather than deduplicated by
      first-seen: magnitude decides growth, and remaining disagreements resolve
      only from timestamp evidence or are dropped visibly (see `_RequestState`).
    * Cache creation is reported both as a flat total and, separately, split by
      cache lifetime. The split matters because the two lifetimes bill at
      different multiples of the input rate, so the split is preferred and the
      flat total is the fallback. When the two disagree in either direction the
      disagreement is counted rather than absorbed: a short split has its
      remainder carried at the cheaper tier, and a split exceeding the flat
      total — the aggregated multi-iteration record shape, where the legacy
      flat field lags — is used as stated.
    """

    name = CLAUDE_CODE

    def resolve_data_root(self, data_root: Path | None) -> Path | None:
        if data_root is not None:
            return data_root
        configured = os.environ.get("CLAUDE_CONFIG_DIR")
        base = Path(configured).expanduser() if configured else Path.home() / ".claude"
        return base / "projects"

    @staticmethod
    def _link_rule(root: Path) -> Callable[[Path], bool]:
        """Which linked folders to read: the project folders of a store.

        When the root is a single project, or the folder above the store, its
        subfolders are not projects, so no link in it is followed.
        """
        is_store = not (root / "projects").is_dir() and not any(
            _is_log(path) for path in root.glob("*.jsonl")
        )
        return lambda path: is_store and path.parent == root and path.name != "memory"

    def availability(self, data_root: Path | None) -> Availability:
        root = self.resolve_data_root(data_root)
        if root is None or not root.is_dir():
            return Availability(
                supported=False,
                reason=(
                    f"no Claude Code transcript directory at {root}. Point --data-root "
                    "at the directory holding the .jsonl session transcripts, or set "
                    "CLAUDE_CONFIG_DIR."
                ),
            )
        # A directory existing is not a usage source. Without this check an
        # empty or wrong directory reports a confident zero, which reads as
        # "you used nothing" rather than "nothing was read".
        if not any(_iter_logs(root, self._link_rule(root), "*.jsonl")):
            return Availability(
                supported=False,
                reason=(
                    f"no .jsonl session transcripts under {root}. The directory exists "
                    "but holds no readable usage source, so no usage can be measured "
                    "from it — this is not the same as zero usage."
                ),
            )
        return Availability(supported=True)

    def collect(
        self,
        data_root: Path | None,
        since: Bound | None,
        until: Bound | None,
        zone: tzinfo | SystemLocal,
    ) -> CollectionResult:
        available = self.availability(data_root)
        if not available.supported:
            raise RuntimeUnavailable(self.name, available.reason)

        root = self.resolve_data_root(data_root)
        assert root is not None  # guaranteed by the availability check above
        result = CollectionResult()
        # Insertion-ordered so the output does not depend on filesystem order.
        by_request: dict[tuple[str, ...], _RequestState] = {}
        # The canonical day of a request is the earliest day any of its copies
        # carries — when the work was started. Taking it from the winning
        # snapshot instead would let a response that finished after midnight
        # move the whole request into the next day.
        earliest_day: dict[tuple[str, ...], str | None] = {}
        divergent: set[tuple[str, ...]] = set()
        cutoff = _mtime_cutoff(since)

        for path, _ in _unique_logs(root, self._link_rule(root), "*.jsonl"):
            if cutoff is not None:
                try:
                    stale = path.stat().st_mtime < cutoff
                except OSError:
                    stale = False  # the read below counts it as unreadable
                if stale:
                    result.files_skipped += 1
                    continue
            result.files_scanned += 1
            try:
                # Not splitlines(): it also cuts at characters such as U+2028,
                # which JSON leaves unescaped inside a string.
                lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
            except OSError:
                result.unreadable_files += 1
                continue
            # Reconciliation happens before any window filter. Filtering first
            # would let the copies of one request fall on either side of
            # midnight and be counted as a request in *both* adjacent days,
            # with the earlier day priced from the partial snapshot.
            for record in self._parse_lines(lines, result, zone, path):
                key = record.dedup_key
                state = by_request.get(key)
                if state is None:
                    totals = _totals_of(record)
                    by_request[key] = _RequestState(
                        total=sum(totals),
                        first_totals=totals,
                        claims={
                            (record.model, totals, record.cache_split_exact): (
                                _parse_instant(record.timestamp),
                                record,
                            )
                        },
                    )
                    earliest_day[key] = record.day
                    continue
                result.duplicate_records += 1
                if _totals_of(record) != state.first_totals:
                    # Any copy differing from the first copy means the copies
                    # differ. Counted per request, not per copy: three
                    # differing snapshots of one request are one reconciled
                    # request.
                    divergent.add(key)
                state.add(record)
                earliest_day[key] = _earlier_day(earliest_day.get(key), record.day)

        if result.files_scanned and result.unreadable_files == result.files_scanned:
            raise RuntimeUnavailable(
                self.name,
                f"all {result.files_scanned} transcript file(s) under {root} were "
                "unreadable, so no usage could be measured — this is not the same as "
                "zero usage.",
            )

        result.reconciled_records = len(divergent)
        for key, state in by_request.items():
            record = state.resolve()
            if record is None:
                # Copies disagree about what to price this request as, and
                # nothing orders them. Dropping it visibly beats picking a
                # price by read order.
                result.conflicting_records += 1
                continue
            canonical = replace(record, day=earliest_day.get(key, record.day))
            if not _within(canonical.day, canonical.timestamp, since, until):
                result.filtered_out += 1
                continue
            result.records.append(canonical)
        return result

    def _parse_lines(
        self,
        lines: Sequence[str],
        result: CollectionResult,
        zone: tzinfo | SystemLocal,
        path: Path,
    ) -> Iterator[UsageRecord]:
        for line_number, line in enumerate(lines, 1):
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                result.malformed_lines += 1
                continue
            if not isinstance(entry, dict):
                result.malformed_lines += 1
                continue
            record = self._to_record(entry, zone, result, path, line_number)
            if record is not None:
                yield record

    def _to_record(
        self,
        entry: dict,
        zone: tzinfo | SystemLocal,
        result: CollectionResult,
        path: Path,
        line_number: int,
    ) -> UsageRecord | None:
        message = entry.get("message")
        if not isinstance(message, dict):
            return None
        usage = message.get("usage")
        if not isinstance(usage, dict):
            return None
        model = message.get("model")
        if not isinstance(model, str) or not model:
            return None

        cache_creation = _container_of(usage, "cache_creation")
        server_tool_use = _container_of(usage, "server_tool_use")
        if cache_creation is _MALFORMED or server_tool_use is _MALFORMED:
            result.invalid_records += 1
            return None

        # Every raw counter is validated before any fallback or reconciliation
        # runs. Checking afterwards would let normalization mask corruption: a
        # negative flat total reads as zero cache usage, a negative split tier
        # gets padded back up to the flat total as though it were partial, and
        # a present non-integer collapses to zero exactly as if it were absent.
        counts = {
            "input": _count_of(usage, "input_tokens"),
            "output": _count_of(usage, "output_tokens"),
            "cache_read": _count_of(usage, "cache_read_input_tokens"),
            "flat_cache": _count_of(usage, "cache_creation_input_tokens"),
            "write_5m": _count_of(cache_creation, "ephemeral_5m_input_tokens"),
            "write_1h": _count_of(cache_creation, "ephemeral_1h_input_tokens"),
            "web_search": _count_of(server_tool_use, "web_search_requests"),
        }
        if any(value is _MALFORMED for value in counts.values()):
            # A malformed counter cannot be real usage, and mapping it to zero
            # would let a corrupt record shrink the total while exiting 0 as
            # though nothing were wrong.
            result.invalid_records += 1
            return None

        # Prefer the lifetime split, but reconcile it against the flat total.
        # An empty or partial `cache_creation` is still a dict, so trusting the
        # split whenever one is present discards whatever the flat total holds
        # beyond it — silently, and in the direction that lowers the bill.
        flat_present = "cache_creation_input_tokens" in usage
        flat_total = counts["flat_cache"]
        write_5m = counts["write_5m"]
        write_1h = counts["write_1h"]
        cache_split_exact = True
        if flat_present:
            residual = flat_total - (write_5m + write_1h)
            if residual > 0:
                # The split accounts for less than the flat total. Carry the
                # remainder at the 5-minute tier — the cheaper of the two, so
                # the record understates rather than inflates — and count it,
                # because a split that does not reconcile is a fact about the
                # source worth surfacing rather than absorbing.
                if write_5m or write_1h:
                    result.partial_cache_splits += 1
                write_5m += residual
                cache_split_exact = False
            elif residual < 0:
                # The split claims more than the flat total. On real
                # transcripts this is the aggregated multi-iteration record
                # shape, where the legacy flat field lags the lifetime split —
                # including reading 0 while the split is populated — so the
                # split is the more complete figure, not a corruption. It is
                # used as stated, and the disagreement is counted so it is
                # visible rather than absorbed.
                result.cache_split_conflicts += 1

        speed = usage.get("speed")
        identity = str(message.get("id") or entry.get("uuid") or "")
        request_id = str(entry.get("requestId") or "")
        if identity or request_id:
            dedup_key: tuple[str, ...] = (identity, request_id)
        else:
            # Nothing identifies this request, so it cannot be reconciled
            # against any other. A shared empty key would collapse unrelated
            # requests into one; a file/line key keeps each of them distinct.
            result.unidentified_records += 1
            dedup_key = ("", "", str(path), str(line_number))

        timestamp = entry.get("timestamp")
        return UsageRecord(
            model=f"{model}#{speed}" if isinstance(speed, str) and speed != "standard" else model,
            input_tokens=counts["input"],
            output_tokens=counts["output"],
            cache_read_tokens=counts["cache_read"],
            cache_write_5m_tokens=write_5m,
            cache_write_1h_tokens=write_1h,
            web_search_requests=counts["web_search"],
            day=day_of(timestamp, zone),
            dedup_key=dedup_key,
            cache_split_exact=cache_split_exact,
            timestamp=timestamp if isinstance(timestamp, str) else None,
        )


# Codex auto-review is free and does not count toward plan usage limits for
# ChatGPT sign-in from this date; API-key sign-in is not covered.
AUTO_REVIEW_FREE_SINCE = datetime(2026, 10, 6, tzinfo=timezone.utc)


def _is_auto_review_thread(meta: dict) -> bool:
    """Whether a rollout's session_meta marks the auto-review (guardian) thread."""
    if meta.get("thread_source") == "guardian_review":
        return True
    source = meta.get("source")
    subagent = source.get("subagent") if isinstance(source, dict) else None
    return isinstance(subagent, dict) and subagent.get("other") == "guardian"


class CodexAdapter:
    """Read cumulative usage in file order, then select deltas by timestamp.

    A repeated cumulative snapshot contributes nothing. A decrease in the
    total counter starts a new segment whose first snapshot counts in full.
    `last_token_usage` is never summed: it can be re-emitted without new work.

    An increment from an auto-review thread is plan-exempt when its session
    shows a ChatGPT plan (`rate_limits.plan_type`) and it is stamped on or
    after `AUTO_REVIEW_FREE_SINCE`. Without plan evidence the increment is
    treated like any other, because API-key use of auto-review is not free.
    """

    name = CODEX
    _COUNTERS = (
        "input_tokens", "cached_input_tokens", "cache_write_input_tokens",
        "output_tokens", "reasoning_output_tokens", "total_tokens",
    )

    def resolve_data_root(self, data_root: Path | None) -> Path:
        if data_root is not None:
            return data_root
        configured = os.environ.get("CODEX_HOME")
        base = Path(configured).expanduser() if configured else Path.home() / ".codex"
        return base / "sessions"

    @staticmethod
    def _link_rule(root: Path) -> Callable[[Path], bool]:
        """Which linked folders to read: the YYYY/MM/DD folders of the store.

        The store is the root, or `sessions` in it. The root can also be a year
        or month of the store.
        """
        top = Path(os.path.abspath(root))

        def is_date_folder(path: Path) -> bool:
            path = Path(os.path.abspath(path))
            for levels in (1, 2, 3):
                if re.fullmatch(r"[0-9]{4}(/[0-9]{2}){0,2}", "/".join(path.parts[-levels:])):
                    store = path.parents[levels - 1]
                    return top.is_relative_to(store) or store == top / "sessions"
            return False

        return is_date_folder

    def availability(self, data_root: Path | None) -> Availability:
        root = self.resolve_data_root(data_root)
        if not root.is_dir():
            return Availability(False, f"no Codex rollout directory at {root}. "
                                "Point --data-root at a sessions directory, or set CODEX_HOME.")
        if not any(_iter_logs(root, self._link_rule(root), "rollout-*.jsonl", "rollout-*.jsonl.zst")):
            return Availability(False, f"no rollout-*.jsonl session records under {root}. "
                                "Point --data-root at a Codex sessions directory; "
                                "a missing source is not zero usage.")
        return Availability(True)

    def collect(
        self, data_root: Path | None, since: Bound | None, until: Bound | None,
        zone: tzinfo | SystemLocal, *, cwd: str | None = None,
    ) -> CollectionResult:
        available = self.availability(data_root)
        if not available.supported:
            raise RuntimeUnavailable(self.name, available.reason)
        root = self.resolve_data_root(data_root)
        result = CollectionResult()
        read: set[str] = set()
        for path, names in _unique_logs(root, self._link_rule(root), "rollout-*.jsonl"):
            result.files_scanned += 1
            try:
                # Stream only this file; real rollouts can contain long prompts.
                with path.open(encoding="utf-8", errors="replace") as lines:
                    self._collect_lines(lines, path, result, since, until, zone, cwd)
                    size = os.fstat(lines.fileno()).st_size
                # An empty file must not stand in for its compressed copy.
                if size:
                    read |= names
            except OSError:
                result.unreadable_files += 1
        self._collect_compressed(root, read, result, since, until, zone, cwd)
        if result.compressed_unread and result.unreadable_files == result.files_scanned:
            raise RuntimeUnavailable(
                self.name,
                f"no rollout file under {root} could be read, which is not zero usage. "
                f"Compressed (.jsonl.zst): {result.compressed_unread}. "
                f"{result.compressed_unread_why}",
            )
        if result.files_scanned and result.unreadable_files == result.files_scanned:
            raise RuntimeUnavailable(self.name, f"all {result.files_scanned} rollout file(s) "
                                     f"under {root} were unreadable; no usage could be measured.")
        if result.meter_candidates:
            # Anchor to the latest reset, not pairwise neighbours: a jitter
            # chain cannot bridge windows, and file order cannot change it.
            newest_reset = max(m.resets_at for m in result.meter_candidates)
            cluster = [m for m in result.meter_candidates
                       if newest_reset - m.resets_at <= 10]
            result.rate_limits = max(cluster, key=lambda m: (
                m.used_percent, _parse_instant(m.timestamp), m.resets_at,
                m.limit_id or "", m.source_slot,
            ))
        result.meter_candidates.clear()
        return result

    def _collect_compressed(
        self, root: Path, read: set[str], result: CollectionResult, since: Bound | None,
        until: Bound | None, zone: tzinfo | SystemLocal, cwd: str | None,
    ) -> None:
        """Read the rollouts Codex has compressed, and count those it cannot.

        A rollout is written in time order, so one last written before the
        window opens holds nothing inside it and is skipped: it needs no
        decoder and leaves no gap in the report. `read` names the uncompressed
        rollouts already counted. A name holds the session's id, so files that
        share one are the same session, wherever they are.
        """
        cutoff = _mtime_cutoff(since)
        failures = []
        for path, names in _unique_logs(root, self._link_rule(root), "rollout-*.jsonl.zst"):
            sessions = {name.removesuffix(".zst") for name in names}
            if sessions & read:
                read |= sessions
                continue
            try:
                last_written = path.stat().st_mtime
            except OSError:
                last_written = time.time()
            if cutoff is not None and last_written < cutoff:
                result.files_skipped += 1
                continue
            # Collected apart, so that a damaged copy adds nothing when another
            # copy of the same session can be read.
            part = CollectionResult()
            try:
                with _open_zstd(path) as lines:
                    self._collect_lines(lines, path, part, since, until, zone, cwd)
            except CompressedLogUnreadable as error:
                failures.append((sessions, part, last_written, str(error)))
                continue
            result.files_scanned += 1
            result.add(part)
            read |= sessions
        for sessions, part, last_written, why in failures:
            if sessions & read:
                continue
            read |= sessions
            result.add(part)
            result.compressed_unread += 1
            result.compressed_unread_mtime = max(result.compressed_unread_mtime, last_written)
            result.compressed_unread_why = why

    def _collect_lines(
        self, lines: Iterable[str], path: Path, result: CollectionResult,
        since: Bound | None, until: Bound | None, zone: tzinfo | SystemLocal,
        cwd: str | None = None,
    ) -> None:
        previous = None
        model = "unknown-codex-model"
        service_tier = "unknown"
        session_cwd = None
        auto_review = False
        plan_type = None
        for line_number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                result.malformed_lines += 1
                continue
            if not isinstance(entry, dict):
                result.malformed_lines += 1
                continue
            payload = entry.get("payload")
            if not isinstance(payload, dict):
                continue
            if session_cwd is None and entry.get("type") in ("session_meta", "turn_context"):
                value = payload.get("cwd")
                if isinstance(value, str) and os.path.isabs(value):
                    session_cwd = os.path.normpath(value)
            if entry.get("type") == "session_meta" and _is_auto_review_thread(payload):
                auto_review = True
            if entry.get("type") == "event_msg" and payload.get("type") == "thread_settings_applied":
                settings = payload.get("thread_settings")
                value = settings.get("service_tier") if isinstance(settings, dict) else None
                service_tier = {
                    "priority": "fast",
                    "fast": "fast",
                    "ultrafast": "ultrafast",
                    "default": "standard",
                }.get(value if isinstance(value, str) else "", "unknown")
                continue
            if entry.get("type") == "turn_context":
                value = payload.get("model")
                model = value if isinstance(value, str) and value.strip() else "unknown-codex-model"
                continue
            if entry.get("type") != "event_msg" or payload.get("type") != "token_count":
                continue
            timestamp = entry.get("timestamp")
            day = day_of(timestamp, zone)
            # Meter-only and duplicate events can still carry a newer meter.
            self._collect_meter(payload.get("rate_limits"), timestamp, day,
                                result, since, until, zone)
            limits = payload.get("rate_limits")
            value = limits.get("plan_type") if isinstance(limits, dict) else None
            if isinstance(value, str) and value.strip():
                plan_type = value
            info = payload.get("info")
            if info is None:
                continue
            usage = info.get("total_token_usage") if isinstance(info, dict) else None
            if not isinstance(usage, dict) or any(
                key not in usage for key in ("input_tokens", "output_tokens", "total_tokens")
            ):
                result.invalid_records += 1
                continue
            counts = tuple(_count_of(usage, key) for key in self._COUNTERS)
            if any(value is _MALFORMED for value in counts):
                result.invalid_records += 1
                continue
            if (counts[1] + counts[2] > counts[0] or counts[4] > counts[3]
                    or counts[-1] != counts[0] + counts[3]):
                result.invalid_records += 1
                continue
            reset = previous is not None and counts[-1] < previous[-1]
            delta = counts if previous is None or reset else tuple(
                current - prior for current, prior in zip(counts, previous)
            )
            if any(value < 0 for value in delta) or delta[1] + delta[2] > delta[0] or delta[4] > delta[3]:
                result.invalid_records += 1
                continue
            previous = counts
            if reset:
                result.counter_resets += 1
            if not any(delta):
                result.duplicate_records += 1
                continue
            if not _within(day, timestamp, since, until):
                result.filtered_out += 1
                continue
            if cwd is not None and session_cwd != cwd:
                result.cwd_filtered_out += 1
                continue
            instant = _parse_instant(timestamp)
            plan_exempt = (
                auto_review and plan_type is not None
                and instant is not None and instant >= AUTO_REVIEW_FREE_SINCE
            )
            result.records.append(UsageRecord(
                model=model,
                service_tier=service_tier,
                input_tokens=delta[0] - delta[1] - delta[2],
                output_tokens=delta[3],  # already includes reasoning_output_tokens
                cache_read_tokens=delta[1],
                # The rollout reports no cache lifetime. Preserve the count in
                # the existing unsplit tier; pricing supplies the model rate.
                cache_write_5m_tokens=delta[2],
                cache_write_1h_tokens=0,
                web_search_requests=0,
                day=day,
                dedup_key=(str(path), str(line_number)),
                cache_split_exact=not bool(delta[2]),
                timestamp=timestamp if isinstance(timestamp, str) else None,
                plan_exempt=plan_exempt,
            ))

    @staticmethod
    def _collect_meter(
        limits: object, timestamp: object, day: str | None, result: CollectionResult,
        since: Bound | None, until: Bound | None, zone: tzinfo | SystemLocal,
    ) -> None:
        if limits is None:
            return
        # day_of preserves raw prefixes for usage; a meter window needs a real
        # calendar day, including when only one end of the window is supplied.
        try:
            meter_day = date.fromisoformat(day).isoformat() if day is not None else None
        except ValueError:
            meter_day = None
        if not _within(meter_day, timestamp, since, until):
            return
        if not isinstance(limits, dict):
            result.invalid_rate_limits += 1
            return
        # Missing and null IDs are legacy formats, accepted only with an
        # explicit weekly duration. Named unrelated limits remain excluded.
        if limits.get("limit_id") not in (None, "codex"):
            return
        for slot in ("primary", "secondary"):
            primary = limits.get(slot)
            if primary is None:
                continue
            if not isinstance(primary, dict):
                result.invalid_rate_limits += 1
                continue
            used = primary.get("used_percent")
            window = primary.get("window_minutes")
            reset = primary.get("resets_at")
            if (isinstance(used, bool) or not isinstance(used, (int, float))
                    or (isinstance(used, float) and not math.isfinite(used)) or used < 0
                    or isinstance(window, bool) or not isinstance(window, int) or window <= 0
                    or isinstance(reset, bool) or not isinstance(reset, int)):
                result.invalid_rate_limits += 1
                continue
            # Server durations can differ from a week by one minute.
            if abs(window - 10080) > 1:
                continue
            try:
                reset_instant = datetime.fromtimestamp(reset, timezone.utc)
                local_reset = reset_instant.astimezone(None if isinstance(zone, SystemLocal) else zone)
            except (ValueError, OverflowError, OSError):
                result.invalid_rate_limits += 1
                continue
            instant = _parse_instant(timestamp)
            if instant is None:
                result.unstamped_rate_limits += 1
                continue
            result.meter_candidates.append(RateLimitSnapshot(
                timestamp, used, window, reset, local_reset.isoformat(),
                limits.get("limit_id"), slot,
            ))



# A transcript is only ever appended to, so its mtime is no earlier than the
# stamp of its last record, and a file last written before the window opens
# holds no record inside it. A forked or resumed session copies earlier
# requests into its new transcript with their original stamps, so skipping the
# original cannot move a copy into the window. The slack absorbs clock and
# filesystem-timestamp disagreement without giving up the gain.
_MTIME_SLACK = timedelta(days=1)
# The widest UTC offset in use: a calendar day starts no earlier than this long
# before midnight UTC on the same date, whatever the report zone.
_WIDEST_UTC_OFFSET = timedelta(hours=14)


def _mtime_cutoff(since: Bound | None) -> float | None:
    """The mtime before which a transcript cannot hold an in-window record.

    Only the lower edge can rule a file out: the upper edge says nothing about
    when a file was last written. A day edge is widened to the earliest moment
    that day starts in any zone, so the cutoff never depends on the report
    zone, including the platform-local fallback.
    """
    if since is None:
        return None
    slack = _MTIME_SLACK
    if since.instant is not None:
        edge = since.instant
    elif since.day is not None:
        try:
            day = date.fromisoformat(since.day)
        except ValueError:
            return None
        edge = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        slack += _WIDEST_UTC_OFFSET
    else:
        return None
    try:
        return (edge - slack).timestamp()
    except OverflowError:
        return None  # the window opens at the first representable day


def _within(
    day: str | None,
    timestamp: object,
    since: Bound | None,
    until: Bound | None,
) -> bool:
    """Whether a record belongs to the requested window.

    Each edge applies its own rule, so a mixed window is simply the two rules
    together. A day edge covers the whole calendar day in the report zone, as
    it always has. An instant edge is half-open -- `--since` includes a record
    stamped exactly at it, `--until` excludes one -- so two adjacent windows
    that meet at an instant partition the records between them rather than
    counting the boundary record twice.
    """
    if since is None and until is None:
        return True

    instant = None
    if (since is not None and since.instant is not None) or (
        until is not None and until.instant is not None
    ):
        instant = _parse_instant(timestamp)
        if instant is None:
            # An instant edge can only be applied to a record that carries a
            # full instant. A record without one cannot be placed against it,
            # and a windowed total must never silently absorb usage it cannot
            # place -- the same rule the day edge below applies to `day is
            # None`.
            return False

    if since is not None:
        if since.instant is not None:
            if instant < since.instant:
                return False
        elif day is None or day < since.day:
            return False
    if until is not None:
        if until.instant is not None:
            if instant >= until.instant:
                return False
        elif day is None or day > until.day:
            return False
    return True


_ADAPTERS: dict[str, RuntimeAdapter] = {
    CLAUDE_CODE: ClaudeCodeAdapter(),
    CODEX: CodexAdapter(),
}


def available_runtimes() -> list[str]:
    return sorted(_ADAPTERS)


def get_adapter(name: str) -> RuntimeAdapter:
    try:
        return _ADAPTERS[name]
    except KeyError:
        raise KeyError(
            f"unknown runtime {name!r}; known runtimes: {', '.join(available_runtimes())}"
        ) from None
