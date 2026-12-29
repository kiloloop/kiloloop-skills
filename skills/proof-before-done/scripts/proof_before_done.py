#!/usr/bin/env python3
"""Execute declared completion checks and print paste-ready receipts."""

from __future__ import annotations

import argparse
import codecs
import io
import json
import math
import re
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


EXIT_VERIFIED = 0
EXIT_CLAIM_NOT_VERIFIED = 1
EXIT_INPUT_ERROR = 2

# JSON leaves these unescaped, but they break a receipt line or cannot be encoded.
_UNSAFE_IN_RECEIPT = re.compile("[\x85\u2028\u2029\ud800-\udfff]")
NON_UTF8_MARKER = "<non-UTF-8 bytes shown as \\xNN>"

CLAIM_FIELDS = ("claim", "type", "command", "path", "string", "commit", "ref", "repo")
# Stands in for a value when a JSON object gives one key different values.
_CONFLICTING = object()


def _json(value: object, **options: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, **options)
    return _UNSAFE_IN_RECEIPT.sub(
        lambda match: f"\\u{ord(match.group()):04x}", encoded
    )


@dataclass(frozen=True)
class Receipt:
    status: str
    claim: str
    command: str
    exit_code: str
    observed: str
    timestamp: str

    def render(self) -> str:
        return (
            f"{self.status}"
            f" · claim={_json(self.claim)}"
            f" · command={self.command}"
            f" · exit_code={self.exit_code}"
            f" · observed={_json(self.observed)}"
            f" · timestamp={self.timestamp}"
        )


def _timestamp() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _command_text(arguments: Sequence[str]) -> str:
    return "EXEC " + _json(list(arguments), separators=(",", ":"))


def _static_text(name: str, **arguments: str) -> str:
    encoded = ",".join(
        f"{key}={_json(value)}"
        for key, value in arguments.items()
    )
    return f"STATIC {name}({encoded})"


def _flatten_output(value: bytes | None) -> str:
    if not value:
        return "<empty>"
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        return f"{NON_UTF8_MARKER} {value.decode('utf-8', 'backslashreplace')}"


def _unverified(
    claim: str,
    reason: str,
    *,
    command: str = "NOT_EXECUTED",
) -> Receipt:
    return Receipt(
        status="UNVERIFIED",
        claim=claim,
        command=command,
        exit_code="N/A",
        observed=reason,
        timestamp=_timestamp(),
    )


def _command_arguments(raw: object) -> list[str] | None:
    if not isinstance(raw, list) or not raw:
        return None
    if not all(isinstance(value, str) and value for value in raw):
        return None
    return list(raw)


def _output_so_far(
    process: subprocess.Popen[bytes], error: subprocess.TimeoutExpired
) -> tuple[bytes | None, bytes | None]:
    if sys.platform == "win32":
        # Windows supplies the captured output only once the pipes close.
        return process.communicate()
    return error.stdout, error.stderr


def _collect_output(
    process: subprocess.Popen[bytes], timeout_seconds: float
) -> tuple[bytes | None, bytes | None, bool]:
    """Return stdout, stderr and whether another process still holds them open.

    A command can exit in time and leave a background process that keeps its
    output open. Look for the exit while waiting: at the deadline it is too late
    to tell a command that exited in time from one that has only just ended.
    """
    deadline = time.monotonic() + timeout_seconds
    interval = min(0.1, timeout_seconds / 10)
    exited_in_time = False
    while True:
        remaining = max(deadline - time.monotonic(), 0)
        try:
            stdout, stderr = process.communicate(timeout=min(interval, remaining))
            if exited_in_time or time.monotonic() < deadline:
                return stdout, stderr, False
            raise subprocess.TimeoutExpired(
                process.args, timeout_seconds, output=stdout, stderr=stderr
            )
        except subprocess.TimeoutExpired as error:
            exited = process.poll() is not None
            if time.monotonic() < deadline:
                exited_in_time = exited
            elif exited_in_time:
                return *_output_so_far(process, error), True
            else:
                raise


def _run_command(
    claim: str,
    arguments: Sequence[str],
    *,
    cwd: Path,
    timeout_seconds: float,
) -> Receipt:
    command = _command_text(arguments)
    output_still_open = False
    try:
        with subprocess.Popen(
            arguments,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process:
            try:
                stdout, stderr, output_still_open = _collect_output(
                    process, timeout_seconds
                )
                returncode = process.returncode
            except subprocess.TimeoutExpired as error:
                returncode = None
                process.kill()
                stdout, stderr = _output_so_far(process, error)
            except BaseException:
                process.kill()
                raise
    except (OSError, ValueError) as error:
        return _unverified(
            claim,
            f"could_not_execute={error}",
            command=command,
        )

    observed = f"stdout={_flatten_output(stdout)}; stderr={_flatten_output(stderr)}"
    if returncode is None:
        observed = f"timed_out_after={timeout_seconds:g}s; {observed}"
        return Receipt("FAIL", claim, command, "N/A", observed, _timestamp())
    if output_still_open:
        observed = f"output_still_open_after={timeout_seconds:g}s; {observed}"
    status = "PASS" if returncode == 0 else "FAIL"
    return Receipt(
        status,
        claim,
        command,
        str(returncode),
        observed,
        _timestamp(),
    )


def _display_path(raw_path: str) -> str:
    return Path(raw_path).as_posix()


def _resolved_path(base: Path, raw_path: str) -> Path:
    path = Path(raw_path)
    return path if path.is_absolute() else base / path


def _check_file_exists(claim: str, raw_path: object, *, base: Path) -> Receipt:
    if not isinstance(raw_path, str) or not raw_path:
        return _unverified(claim, "file_exists requires a non-empty path")
    display_path = _display_path(raw_path)
    path = _resolved_path(base, raw_path)
    command = _static_text("file_exists", path=display_path)
    try:
        mode = path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        exists = False
    except (OSError, ValueError) as error:
        return _unverified(
            claim,
            f"could_not_stat={error}",
            command=command,
        )
    else:
        exists = stat.S_ISREG(mode)
    return Receipt(
        "PASS" if exists else "FAIL",
        claim,
        command,
        "N/A",
        f"regular_file={str(exists).lower()}",
        _timestamp(),
    )


def _check_string_present(
    claim: str,
    raw_path: object,
    raw_string: object,
    *,
    base: Path,
) -> Receipt:
    if not isinstance(raw_path, str) or not raw_path:
        return _unverified(claim, "string_present requires a non-empty path")
    if not isinstance(raw_string, str) or not raw_string:
        return _unverified(claim, "string_present requires a non-empty string")

    display_path = _display_path(raw_path)
    path = _resolved_path(base, raw_path)
    command = _static_text("string_present", path=display_path, string=raw_string)
    try:
        # Decode the bytes directly: text mode would rewrite the line endings.
        contents = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError, ValueError) as error:
        return _unverified(
            claim,
            f"could_not_read={error}",
            command=command,
        )

    present = raw_string in contents
    return Receipt(
        "PASS" if present else "FAIL",
        claim,
        command,
        "N/A",
        f"string_present={str(present).lower()}",
        _timestamp(),
    )


def _check_git_ref_contains(
    claim: str,
    item: Mapping[str, object],
    *,
    base: Path,
    timeout_seconds: float,
) -> Receipt:
    commit = item.get("commit")
    ref = item.get("ref")
    raw_repo = item.get("repo", ".")
    if not isinstance(commit, str) or not commit:
        return _unverified(claim, "git_ref_contains requires a non-empty commit")
    if not isinstance(ref, str) or not ref:
        return _unverified(claim, "git_ref_contains requires a non-empty ref")
    if not isinstance(raw_repo, str) or not raw_repo:
        return _unverified(claim, "git_ref_contains requires a non-empty repo path")

    repo = _resolved_path(base, raw_repo)
    arguments = [
        "git",
        "-C",
        str(repo),
        "merge-base",
        "--is-ancestor",
        commit,
        ref,
    ]
    return _run_command(
        claim,
        arguments,
        cwd=base,
        timeout_seconds=timeout_seconds,
    )


def _evaluate_claim(
    raw_item: object,
    *,
    base: Path,
    timeout_seconds: float,
) -> Receipt:
    if not isinstance(raw_item, Mapping):
        return _unverified("<missing claim>", "claim entry must be an object")

    raw_claim = raw_item.get("claim")
    claim = raw_claim if isinstance(raw_claim, str) and raw_claim else "<missing claim>"
    conflicts = [key for key in CLAIM_FIELDS if raw_item.get(key) is _CONFLICTING]
    if conflicts:
        if "claim" in conflicts:
            claim = "<conflicting claim>"
        return _unverified(
            claim,
            f"given more than once with different values: {', '.join(conflicts)}",
        )
    predicate = raw_item.get("type")
    if not isinstance(predicate, str) or not predicate:
        return _unverified(claim, "no predicate supplied")

    if predicate in {"tests_pass", "command_exit_zero"}:
        arguments = _command_arguments(raw_item.get("command"))
        if arguments is None:
            return _unverified(claim, f"{predicate} requires a non-empty command array")
        return _run_command(
            claim,
            arguments,
            cwd=base,
            timeout_seconds=timeout_seconds,
        )
    if predicate == "file_exists":
        return _check_file_exists(claim, raw_item.get("path"), base=base)
    if predicate == "string_present":
        return _check_string_present(
            claim,
            raw_item.get("path"),
            raw_item.get("string"),
            base=base,
        )
    if predicate == "git_ref_contains":
        return _check_git_ref_contains(
            claim,
            raw_item,
            base=base,
            timeout_seconds=timeout_seconds,
        )
    return _unverified(claim, f"unsupported predicate type: {predicate}")


def _object_keeping_conflicts(pairs: Sequence[tuple[str, object]]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for key, value in pairs:
        conflicts = key in fields and fields[key] != value
        fields[key] = _CONFLICTING if conflicts else value
    return fields


def _load_claims(path: Path) -> list[object]:
    if not path.is_file():
        raise ValueError(f"claims file is not a regular file: {path}")
    try:
        payload: Any = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_object_keeping_conflicts,
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"could not read claims JSON: {error}") from error
    if not isinstance(payload, Mapping):
        raise ValueError("claims JSON must be an object")
    claims = payload.get("claims")
    if claims is _CONFLICTING:
        raise ValueError("claims JSON gives claims more than once with different values")
    if not isinstance(claims, list) or not claims:
        raise ValueError("claims JSON must contain a non-empty claims array")
    return claims


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claims_file", help="JSON file containing completion claims")
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=60.0,
        help="maximum runtime for each external command (default: 60)",
    )
    return parser


def _escape_unencodable(error: UnicodeError) -> tuple[str, int]:
    if not isinstance(error, UnicodeEncodeError):
        raise error
    return json.dumps(error.object[error.start : error.end])[1:-1], error.end


def _escape_what_stdout_cannot_encode() -> None:
    # These two modes would crash. Any other one was chosen by the user.
    if isinstance(sys.stdout, io.TextIOWrapper) and sys.stdout.errors in {
        "strict",
        "surrogateescape",
    }:
        codecs.register_error("receipt_escape", _escape_unencodable)
        sys.stdout.reconfigure(errors="receipt_escape")


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if not (math.isfinite(args.timeout_seconds) and args.timeout_seconds > 0):
        print(
            "proof-before-done: --timeout-seconds must be a finite number greater than zero",
            file=sys.stderr,
        )
        return EXIT_INPUT_ERROR

    claims_file = Path(args.claims_file)
    try:
        claims = _load_claims(claims_file)
    except ValueError as error:
        print(f"proof-before-done: {error}", file=sys.stderr)
        return EXIT_INPUT_ERROR

    base = claims_file.resolve().parent
    all_verified = True
    for item in claims:
        receipt = _evaluate_claim(
            item,
            base=base,
            timeout_seconds=args.timeout_seconds,
        )
        # Print each receipt as it is produced so a later failure cannot discard it.
        print(receipt.render(), flush=True)
        all_verified = all_verified and receipt.status == "PASS"
    return EXIT_VERIFIED if all_verified else EXIT_CLAIM_NOT_VERIFIED


if __name__ == "__main__":
    _escape_what_stdout_cannot_encode()
    raise SystemExit(main())
