#!/usr/bin/env python3
"""Generate an OpenClaw transcript/context footer without exposing secrets.

This helper intentionally treats transcript size and context-token pressure as
separate signals:

- session identity comes from the official read-only Gateway metadata API;
- transcript size uses the public read-only SDK, or explicit legacy JSONL stat;
- observed context tokens must come from a runtime/session-status source,
  status text, or an explicit CLI override;
- exact native context uses versioned fresh current-context metadata, not billing;
- current context is displayed separately from the observed high-water, whose
  segment follows session identity, reset markers and completed compactions.

Do not infer context pressure from per-call API usage fields such as
``totalTokens`` in message usage records. Those values can represent a single
model call, not the current conversation context.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_HISTORY_JSON = "~/.openclaw/session-token-monitor/history.json"

# Either side of a runtime card can be unknown independently (e.g. 76k/?).
# Only match complete quantities on one line, never a prefix of a malformed unit.
_STATUS_QUANTITY = r"(?:([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)[ \t]*([km])?|\?|unknown)"
CONTEXT_RE = re.compile(
    rf"📚[ \t]*Context:[ \t]*{_STATUS_QUANTITY}[ \t]*/[ \t]*{_STATUS_QUANTITY}(?=$|[\s(·•])",
    re.IGNORECASE,
)
MODEL_RE = re.compile(r"🧠\s*Model:\s*([^·\n]+)")
COMPACTIONS_RE = re.compile(r"🧹\s*Compactions:\s*([0-9][0-9,]*)")
SESSION_RE = re.compile(r"🧵\s*Session:\s*([^\s•·]+)")
RUNTIME_RE = re.compile(r"Runtime:\s*([^·\n]+)")


def load_sessions(path: str) -> Dict[str, Any]:
    p = Path(os.path.expanduser(path))
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("sessions JSON root is not an object")
    return data


def gateway_metadata(session_key: str) -> Dict[str, Any]:
    """Fetch exactly one row; no transcript reads, DB access, or state writes."""
    if not session_key or session_key != session_key.strip():
        raise ValueError("an exact non-blank --session-key is required")
    command = ["openclaw", "gateway", "call", "sessions.describe", "--params",
               json.dumps({"key": session_key, "includeDerivedTitles": False,
                           "includeLastMessage": False}), "--json", "--timeout", "10000"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("official session metadata timed out") from exc
    except OSError as exc:
        raise RuntimeError("official session metadata CLI unavailable") from exc
    if result.returncode:
        # Do not echo provider logs, private paths, or stderr into a chat footer.
        raise RuntimeError("official session metadata failed (exit %d)" % result.returncode)
    try:
        payload = json.loads(result.stdout)
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid official session metadata JSON") from exc
    row = payload.get("session") if isinstance(payload, dict) else None
    if not isinstance(row, dict) or row.get("key") != session_key or not row.get("sessionId"):
        raise ValueError("official metadata identity mismatch or missing session")
    entry = {k: row[k] for k in ("sessionId", "agentId", "updatedAt", "contextTokens", "compactionCount", "model") if k in row}
    entry["_metadataSource"] = "gateway-sessions.describe"
    return {session_key: entry}


def local_sdk_runtime() -> Tuple[str, str]:
    """Resolve the installed CLI's runtime, including its managed-node shim."""
    executable = shutil.which("openclaw")
    if not executable:
        raise ValueError("SDK_RUNTIME_UNAVAILABLE")
    launcher = Path(executable).resolve(strict=True)
    node = shutil.which("node")
    entrypoint = launcher
    if launcher.suffix not in {".js", ".mjs", ".cjs"}:
        if launcher.stat().st_size > 8192:
            raise ValueError("SDK_LAUNCHER_UNSUPPORTED")
        commands = [shlex.split(line) for line in launcher.read_text(encoding="utf-8").splitlines()
                    if line.startswith("exec ")]
        # Accept only: exec <abs node> [--max-old-space-size=<digits>] <abs entry> "$@".
        # No other interpreter flags are tolerated, so the shim stays a closed form.
        if len(commands) != 1 or len(commands[0]) not in (4, 5) or commands[0][0] != "exec" or commands[0][-1] != "$@":
            raise ValueError("SDK_LAUNCHER_UNSUPPORTED")
        node, entry = commands[0][1], commands[0][-2]
        if len(commands[0]) == 5 and not re.fullmatch(r"--max-old-space-size=[0-9]{3,6}", commands[0][2]):
            raise ValueError("SDK_LAUNCHER_UNSUPPORTED")
        if not Path(node).is_absolute() or not Path(entry).is_absolute():
            raise ValueError("SDK_LAUNCHER_UNSUPPORTED")
        entrypoint = Path(entry).resolve(strict=True)
    if not node or not Path(node).is_file():
        raise ValueError("SDK_NODE_UNAVAILABLE")
    # No install, shell evaluation, private bundle import, or guessed state path.
    for parent in list(entrypoint.parents)[:3]:
        package = parent / "package.json"
        if package.is_file() and json.loads(package.read_text(encoding="utf-8")).get("name") == "openclaw":
            return str(Path(node).resolve(strict=True)), str(parent)
    raise ValueError("SDK_PACKAGE_UNAVAILABLE")


def native_transcript_stats(session_key: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch statistics only; preserve all native owner/schema/integrity checks."""
    scope = {"sessionKey": session_key, "sessionId": entry.get("sessionId"),
             "agentId": entry.get("agentId"), "updatedAt": entry.get("updatedAt")}
    agent = scope["agentId"]
    if not isinstance(agent, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", agent):
        raise ValueError("INVALID_METADATA_SCOPE")
    if not session_key.startswith("agent:" + agent + ":") or type(scope["updatedAt"]) is not int:
        raise ValueError("INVALID_METADATA_SCOPE")
    node, package = local_sdk_runtime()
    adapter = Path(__file__).resolve().with_name("session_transcript_stats.mjs")
    try:
        result = subprocess.run([node, str(adapter), package], input=json.dumps(scope),
                                capture_output=True, text=True, timeout=5)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("STATS_TIMEOUT") from exc
    except OSError as exc:
        raise RuntimeError("STATS_UNAVAILABLE") from exc
    try:
        stats = json.loads(result.stdout)
    except (ValueError, TypeError) as exc:
        raise ValueError("INVALID_STATS_RESPONSE") from exc
    if not isinstance(stats, dict):
        raise ValueError("INVALID_STATS_RESPONSE")
    if result.returncode or stats.get("ok") is not True:
        code = stats.get("errorCode")
        raise ValueError(code if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code) else "STATS_UNAVAILABLE")
    if any(stats.get(k) != scope[k] for k in ("sessionKey", "sessionId", "agentId")):
        raise ValueError("STATS_IDENTITY_MISMATCH")
    if stats.get("source") != "openclaw-public-sdk-readonly" or stats.get("semantics") != "reset-window-jsonl-bytes":
        raise ValueError("INVALID_STATS_SOURCE")
    if stats.get("storage") not in {"hot", "cold"}:
        raise ValueError("INVALID_STATS_SOURCE")
    if any(type(stats.get(k)) is not int or not 0 <= stats[k] <= 9007199254740991
           for k in ("sizeBytes", "eventCount", "maxSeq")):
        raise ValueError("INVALID_SIZE_METADATA")
    for k in ("resetSeq", "lastCompactionSeq"):
        if type(stats.get(k)) is not int or not -1 <= stats[k] <= 9007199254740991:
            raise ValueError("INVALID_BOUNDARY_METADATA")
    if type(stats.get("compactionCount")) is not int or stats["compactionCount"] < 0:
        raise ValueError("INVALID_COMPACTION_COUNT")
    if stats.get("compactionSource") not in {"native-session-entry", "verified-transcript-events"}:
        raise ValueError("INVALID_COMPACTION_SOURCE")
    if type(stats.get("contextFresh")) is not bool:
        raise ValueError("INVALID_CONTEXT_METADATA")
    if stats.get("contextLimit") is not None and (type(stats["contextLimit"]) is not int or not 0 < stats["contextLimit"] <= 9007199254740991):
        raise ValueError("INVALID_CONTEXT_METADATA")
    if stats.get("contextFresh") is True and (type(stats.get("currentContextTokens")) is not int or not 0 <= stats["currentContextTokens"] <= 9007199254740991):
        raise ValueError("INVALID_CONTEXT_METADATA")
    return {k: stats.get(k) for k in ("sizeBytes", "eventCount", "maxSeq", "storage", "source", "semantics", "resetSeq", "lastCompactionSeq", "compactionCount", "compactionSource", "compactionEventCount", "currentContextTokens", "contextFresh", "contextKnownEmpty", "contextLimit", "contextLimitSource", "contextModel", "contextProvider", "contextHarness", "metadataUpdatedAt")}


def load_footer_sessions(args: argparse.Namespace) -> Dict[str, Any]:
    if args.sessions_json:
        return load_sessions(args.sessions_json)
    if not args.session_key:
        raise ValueError("official metadata requires --session-key; legacy selectors need explicit --sessions-json")
    return gateway_metadata(args.session_key)


def find_session_entry(
    data: Dict[str, Any],
    session_key: Optional[str],
    to_value: Optional[str],
    channel_id: Optional[str],
    allow_latest: bool,
) -> Tuple[str, Dict[str, Any]]:
    if session_key:
        entry = data.get(session_key)
        if not isinstance(entry, dict):
            raise KeyError(f"session_key not found: {session_key}")
        return session_key, entry

    if to_value:
        matches = [(k, v) for k, v in data.items() if isinstance(v, dict) and v.get("lastTo") == to_value]
        if not matches:
            raise KeyError(f"no session with lastTo={to_value}")
        matches.sort(key=lambda kv: kv[1].get("updatedAt", 0), reverse=True)
        return matches[0]

    if channel_id:
        wanted = f"channel:{channel_id}"
        matches = [(k, v) for k, v in data.items() if isinstance(v, dict) and v.get("lastTo") == wanted]
        if not matches:
            marker = f":channel:{channel_id}"
            matches = [(k, v) for k, v in data.items() if isinstance(v, dict) and marker in k and v.get("sessionFile")]
        if not matches:
            raise KeyError(f"no session with channel_id={channel_id}")
        matches.sort(key=lambda kv: kv[1].get("updatedAt", 0), reverse=True)
        return matches[0]

    if not allow_latest:
        raise ValueError("refusing to guess the current session; pass --session-key, --channel-id, or --to, or opt in with --allow-latest")

    candidates = [(k, v) for k, v in data.items() if isinstance(v, dict) and v.get("sessionFile")]
    if not candidates:
        raise KeyError("no session entries with sessionFile found")
    candidates.sort(key=lambda kv: kv[1].get("updatedAt", 0), reverse=True)
    return candidates[0]


def classify_transcript(size_mb: float) -> str:
    if size_mb < 2:
        return "輕微"
    if size_mb < 6:
        return "中度"
    if size_mb < 12:
        return "擁擠"
    return "極限"


def parse_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        parsed = int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def parse_token_number(number: Optional[str], suffix: Optional[str]) -> Optional[int]:
    if number is None:
        return None
    multiplier = {"k": 1_000, "m": 1_000_000}.get((suffix or "").lower(), 1)
    try:
        parsed = round(float(number.replace(",", "")) * multiplier)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if 0 <= parsed <= 9_007_199_254_740_991 else None


def read_optional_text(value: Optional[str], file_value: Optional[str]) -> Optional[str]:
    if value:
        return value
    if file_value:
        return Path(os.path.expanduser(file_value)).read_text(encoding="utf-8")
    return None


def parse_status_text(text: Optional[str]) -> Dict[str, Any]:
    if not text:
        return {}
    # status tools return JSON envelopes as well as plain text. Decode first:
    # regex over JSON captures escaped newlines and unrelated fields as labels.
    envelope_session = None
    if text.lstrip().startswith(("{", "[")):
        try:
            envelope = json.loads(text)
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid runtime status JSON") from exc
        if (not isinstance(envelope, dict) or envelope.get("ok") is not True
                or not isinstance(envelope.get("statusText"), str)
                or not isinstance(envelope.get("sessionKey"), str)
                or not envelope["sessionKey"].strip()):
            raise ValueError("invalid runtime status envelope")
        envelope_session = envelope["sessionKey"]
        text = envelope["statusText"]
    result: Dict[str, Any] = {}
    session_match = SESSION_RE.search(text)
    if session_match:
        result["sessionKey"] = session_match.group(1)
    if envelope_session is not None:
        if result.get("sessionKey") not in (None, envelope_session):
            raise ValueError("runtime status envelope identity mismatch")
        result["sessionKey"] = envelope_session
    m = CONTEXT_RE.search(text)
    if m:
        result["contextTokens"] = parse_token_number(m.group(1), m.group(2))
        result["contextLimit"] = parse_token_number(m.group(3), m.group(4)) or None
    m = MODEL_RE.search(text)
    if m:
        result["model"] = m.group(1).strip()
    m = COMPACTIONS_RE.search(text)
    if m:
        result["compactions"] = parse_int(m.group(1))
    m = RUNTIME_RE.search(text)
    if m:
        result["runtime"] = m.group(1).strip()
    return result


def format_k_tokens(value: Optional[int]) -> str:
    if value is None:
        return "unknown"
    if value < 1000:
        return str(value)
    k = value / 1000.0
    if k >= 100:
        return f"{round(k):.0f}K"
    if k >= 10:
        return f"{k:.1f}K".replace(".0K", "K")
    return f"{k:.1f}K"


def load_history(path: str) -> Dict[str, Any]:
    p = Path(os.path.expanduser(path))
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def ensure_private_parent(path: Path) -> None:
    parent_existed = path.parent.exists()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not parent_existed:
        os.chmod(path.parent, 0o700)


def save_history(path: str, data: Dict[str, Any]) -> None:
    """Atomically replace history so interruption cannot leave partial JSON."""
    p = Path(os.path.expanduser(path))
    ensure_private_parent(p)
    payload = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fd, temporary = tempfile.mkstemp(prefix=f".{p.name}.", dir=p.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, p)
        os.chmod(p, 0o600)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def append_audit(path: Optional[str], record: Dict[str, Any]) -> None:
    if not path:
        return
    p = Path(os.path.expanduser(path))
    ensure_private_parent(p)
    fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def is_trusted_token_source(source: str) -> bool:
    return source in {"runtime-status", "cli", "native-current-context"}


def resolve_context_tokens(args: argparse.Namespace, entry: Dict[str, Any]) -> Tuple[Optional[int], Optional[int], str, Dict[str, Any]]:
    """Return (current_context_tokens, context_limit, source, status_meta).

    `sessions.json.totalTokens` is intentionally not used here: in some
    OpenClaw/provider paths it reflects a single model-call usage value. Prefer
    values parsed from runtime status text or explicit values supplied by the
    caller. A raw Gateway entry capacity needs separate native provenance;
    only an explicitly supplied legacy index retains its old limit fallback.
    """
    status_text = read_optional_text(args.status_text, args.status_file)
    status_meta = parse_status_text(status_text)

    context_tokens = status_meta.get("contextTokens")
    context_limit = status_meta.get("contextLimit")
    source = "runtime-status" if "contextTokens" in status_meta else "unknown"

    cli_tokens = parse_int(args.context_tokens)
    cli_limit = parse_int(args.context_limit)
    if "contextTokens" not in status_meta and cli_tokens is not None:
        context_tokens = cli_tokens
        source = args.token_source or "cli"
    elif context_tokens is not None and cli_tokens is not None and context_tokens != cli_tokens:
        status_meta["cliContextConflict"] = cli_tokens
    if context_limit is None and cli_limit is not None:
        context_limit = cli_limit
        if context_tokens is None and source == "unknown":
            source = "cli-limit-only"
    elif context_limit is not None and cli_limit is not None and context_limit != cli_limit:
        status_meta["cliLimitConflict"] = cli_limit

    # An explicit '?' must not pick up a previous model's legacy window.
    if context_limit is None and "contextLimit" not in status_meta and entry.get("_metadataSource") != "gateway-sessions.describe":
        context_limit = parse_int(entry.get("contextTokens"))
        if context_limit is not None and source == "unknown":
            source = "session-index-limit-only"

    return context_tokens, context_limit, source, status_meta


def resolve_compactions(status_meta: Dict[str, Any], entry: Dict[str, Any]) -> Tuple[Optional[int], str]:
    """Return the selected session's compaction count and source.

    Prefer freshly parsed runtime status, then an explicit value in legacy
    metadata. A missing field in the public API means unknown, never zero.
    """
    runtime_value = parse_int(status_meta.get("compactions"))
    if runtime_value is not None:
        return runtime_value, "runtime-status"

    session_value = parse_int(entry.get("compactionCount"))
    if session_value is not None:
        return session_value, "session-index"

    return None, "unavailable"


def anomaly_warnings(
    session_key: str,
    context_tokens: Optional[int],
    context_limit: Optional[int],
    token_source: str,
    status_meta: Dict[str, Any],
    args: argparse.Namespace,
    entry: Optional[Dict[str, Any]] = None,
) -> Tuple[List[str], Optional[Dict[str, Any]], Dict[str, Any], Optional[int]]:
    warnings: List[str] = []
    history = {} if args.no_history else load_history(args.history_json)
    previous = history.get(session_key) if isinstance(history.get(session_key), dict) else None

    source_trusted = context_tokens is not None and is_trusted_token_source(token_source)
    if context_tokens is None:
        warnings.append("⚠️ Context token unavailable：未取得可靠 runtime context，已拒絕猜測。")
    elif not source_trusted:
        warnings.append(f"⚠️ Context token source suspicious：目前來源是 {token_source}，請優先改用 runtime status。")
    if "cliContextConflict" in status_meta or "cliLimitConflict" in status_meta:
        warnings.append("⚠️ Context source conflict：CLI 與已驗證的 runtime 資料不一致，已採用 runtime 資料。")
    if "statusCompactionConflict" in status_meta:
        warnings.append("⚠️ Context segment changed：即時狀態與原生壓縮次數不同，未沿用該狀態的讀值。")
    if "nativeLimitConflict" in status_meta:
        warnings.append("⚠️ Context limit conflict：原生容量與即時 status 不一致，已保留 status 容量。")

    current_compactions = status_meta.get("compactions")
    current_model = status_meta.get("model") or args.model
    previous_compactions = parse_int(previous.get("compactions")) if previous else None
    current_session_id = str((entry or {}).get("sessionId") or "") or None
    previous_session_id = previous.get("sessionId") if previous else None
    session_changed = bool(previous_session_id and current_session_id and previous_session_id != current_session_id)
    compaction_changed = bool(
        previous_compactions is not None
        and current_compactions is not None
        and current_compactions != previous_compactions
    )

    if previous:
        prev_limit = parse_int(previous.get("contextLimit"))
        if prev_limit is not None and context_limit is not None and prev_limit != context_limit:
            # A confirmed native capacity update is informational, not a fault.
            # Keep the transition in JSON/audit; conflicting/unverified changes
            # retain the visible diagnostic rather than silently hiding it.
            verified = status_meta.get("verifiedContextLimit") == context_limit
            status_meta["contextLimitChange"] = {
                "previous": prev_limit, "current": context_limit, "verified": verified,
            }
            if not verified:
                hint = "可能是模型切換或 runtime 回報變動"
                warnings.append(f"⚠️ Context limit changed：{format_k_tokens(prev_limit)} → {format_k_tokens(context_limit)}（{hint}）。")

    reset_seq = (entry or {}).get("resetSeq")
    last_compaction_seq = (entry or {}).get("lastCompactionSeq")
    native_mode = (entry or {}).get("_metadataSource") == "gateway-sessions.describe"
    native_boundaries_known = all(
        type(value) is int and value >= -1 for value in (reset_seq, last_compaction_seq)
    )
    # An unavailable native snapshot is not a reset. Without verified event
    # boundaries, do not overwrite segment history using a status fallback.
    event_boundary_changed = bool(previous and (not native_mode or native_boundaries_known) and (
        previous.get("resetSeq") != reset_seq or
        previous.get("lastCompactionSeq") != last_compaction_seq
    ))
    previous_cumulative = None
    if previous and previous.get("trusted") is True and not session_changed and not compaction_changed and not event_boundary_changed:
        previous_cumulative = parse_int(previous.get("cumulativeContextTokens"))
        if previous_cumulative is None:
            previous_cumulative = parse_int(previous.get("contextTokens"))

    cumulative_context_tokens = context_tokens
    if context_tokens is not None and previous_cumulative is not None:
        cumulative_context_tokens = max(context_tokens, previous_cumulative)

    boundaries_known = bool(current_session_id and current_compactions is not None
                            and (not native_mode or native_boundaries_known))
    if not boundaries_known and not args.no_history:
        warnings.append("⚠️ Context segment unavailable：缺少 session identity／壓縮次數／原生 reset 或壓縮邊界，不更新累積值。")
    sample_trusted = bool(source_trusted and (args.no_history or boundaries_known))
    if not sample_trusted:
        cumulative_context_tokens = None
    current_record = {
        "time": int(time.time()),
        "sessionKey": session_key,
        "sessionId": current_session_id,
        "resetSeq": reset_seq,
        "lastCompactionSeq": last_compaction_seq,
        "observedContextTokens": context_tokens,
        "cumulativeContextTokens": cumulative_context_tokens,
        # Retain this field for compatibility with older history readers. It
        # now matches the user-visible cumulative value.
        "contextTokens": cumulative_context_tokens,
        "contextLimit": context_limit,
        "tokenSource": token_source,
        "model": current_model,
        "runtime": status_meta.get("runtime") or args.runtime,
        "contextLimitChange": status_meta.get("contextLimitChange"),
        "compactions": current_compactions,
        "trusted": sample_trusted,
        "historyUpdated": bool(sample_trusted and not args.no_history),
    }
    if not args.no_history and sample_trusted:
        history[session_key] = current_record
        save_history(args.history_json, history)
    return warnings, previous, current_record, cumulative_context_tokens


def build_payload(args: argparse.Namespace) -> Dict[str, Any]:
    data = load_footer_sessions(args)
    key, entry = find_session_entry(data, args.session_key, args.to, args.channel_id, args.allow_latest)

    context_tokens, context_limit, token_source, status_meta = resolve_context_tokens(args, entry)
    if status_meta.get("sessionKey") and status_meta["sessionKey"] != key:
        raise ValueError("runtime status belongs to a different session")

    session_file = entry.get("sessionFile")
    transcript_line = None
    size_bytes = None
    size_mb = None
    level = None
    stats = {}
    transcript_error = None
    transcript_diagnostic = None
    try:
        if entry.get("_metadataSource") == "gateway-sessions.describe":
            stats = native_transcript_stats(key, entry)
            size_bytes = stats["sizeBytes"]
        elif session_file:
            legacy = Path(os.path.expanduser(str(session_file)))
            info = legacy.lstat()
            if legacy.suffix != ".jsonl" or not stat.S_ISREG(info.st_mode):
                raise ValueError("INVALID_LEGACY_TRANSCRIPT")
            size_bytes = info.st_size
            stats = {"source": "legacy-jsonl-stat", "semantics": "file-bytes"}
        else:
            raise ValueError("TRANSCRIPT_UNAVAILABLE")
    except Exception as exc:
        # SDK safety refusals and unknown schemas fail closed, without noisy
        # retries, body reads, private paths, or a legacy/whole-DB-size fallback.
        code = str(exc)
        transcript_error = code if re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code) else "STATS_UNAVAILABLE"
        transcript_diagnostic = "📝 Transcript: unavailable（唯讀統計不可用）"
        if args.strict:
            raise ValueError("transcript size unavailable (" + transcript_error + ")") from None
    if size_bytes is not None:
        size_mb = size_bytes / (1024 * 1024)
        level = classify_transcript(size_mb)
        transcript_line = f"📝 Transcript: {size_mb:.2f} MB｜{level}"

    if stats.get("source") == "openclaw-public-sdk-readonly":
        entry["resetSeq"] = stats["resetSeq"]
        entry["lastCompactionSeq"] = stats["lastCompactionSeq"]
        entry["compactionCount"] = stats["compactionCount"]
        # This is the same versioned fresh context snapshot used by native /status,
        # not message usage.totalTokens and never summed across requests.
        runtime_model = str(status_meta.get("model") or args.model or "").split()[0:1]
        native_model = str(stats.get("contextModel") or "").split()[0:1]
        native_provider = stats.get("contextProvider")
        if not isinstance(native_provider, str):
            native_provider = ""
        native_harness = stats.get("contextHarness")
        if not isinstance(native_harness, str):
            native_harness = ""
        runtime_harness = status_meta.get("runtime") or args.runtime
        # Exact official display alias only; unknown labels remain mismatches.
        if runtime_harness == "OpenClaw Default":
            runtime_harness = "openclaw"
        owner_known = bool(native_model and isinstance(native_provider, str) and native_provider.strip()
                           and isinstance(native_harness, str) and native_harness.strip())
        model_matches = owner_known and (not runtime_model or runtime_model[0] ==
            (native_provider + "/" + native_model[0] if "/" in runtime_model[0] else native_model[0]))
        owner_matches = model_matches and (not runtime_harness or runtime_harness == native_harness)
        # A compaction can finish between session_status and the SDK snapshot.
        # Do not transplant the earlier sample into the newly verified segment.
        if status_meta.get("compactions") not in (None, stats["compactionCount"]):
            status_meta["statusCompactionConflict"] = status_meta["compactions"]
            status_meta.pop("contextTokens", None)
            status_meta.pop("contextLimit", None)
            context_tokens, context_limit, token_source = None, None, "unknown"
        runtime_limit = status_meta.get("contextLimit")
        known_empty = stats.get("contextKnownEmpty") is True and stats.get("currentContextTokens") == 0
        if stats.get("contextFresh") is True and (owner_matches or known_empty):
            context_tokens = stats["currentContextTokens"]
            token_source = "native-current-context"
            status_meta["contextTokens"] = context_tokens
            if owner_matches:
                status_meta["model"] = native_provider + "/" + native_model[0]
        if owner_matches and stats.get("contextLimitSource") in {"runtime", "resolved-v1"} and stats.get("contextLimit"):
            if runtime_limit is None:
                if context_limit is not None and context_limit != stats["contextLimit"]:
                    status_meta["cliLimitConflict"] = context_limit
                context_limit = stats["contextLimit"]
            elif runtime_limit != stats["contextLimit"]:
                status_meta["nativeLimitConflict"] = stats["contextLimit"]
        if (owner_matches and stats.get("contextLimitSource") in {"runtime", "resolved-v1"}
                and context_limit == stats.get("contextLimit")):
            status_meta["verifiedContextLimit"] = context_limit
        status_meta["compactions"] = stats["compactionCount"]
    explicit_compactions = parse_int(args.compactions)
    if args.compactions is not None and explicit_compactions is None:
        raise ValueError("compactions must be a nonnegative integer")
    if explicit_compactions is not None:
        if status_meta.get("compactions") is not None and status_meta["compactions"] != explicit_compactions:
            raise ValueError("runtime status and explicit compactions disagree")
        status_meta["compactions"] = explicit_compactions
    compactions, compaction_source = resolve_compactions(status_meta, entry)
    status_meta["compactions"] = compactions
    if stats.get("compactionSource"):
        compaction_source = stats["compactionSource"]
    status_meta["compactionSource"] = compaction_source
    compaction_line = f"🧹 對話壓縮：{compactions} 次" if compactions is not None else "🧹 對話壓縮：unknown（需即時 status）"
    # Routine context-capacity warnings are intentionally disabled. Native
    # compaction and handoff own continuity; the footer remains informational.
    # Preserve the JSON field for consumers that already parse it.
    alert_line = None
    warnings, previous, current_record, cumulative_context_tokens = anomaly_warnings(
        key,
        context_tokens,
        context_limit,
        token_source,
        status_meta,
        args,
        entry,
    )
    # Compact display requested by Jasper; exact observations stay in JSON/history.
    displayed_context_tokens = context_tokens if args.no_history else cumulative_context_tokens
    number = lambda n: (f"{n / 1000:.0f}K" if n >= 1000 else str(n)) if n is not None else "unknown"
    label = "本輪 Context" if args.no_history else "累積 Context"
    context_line = f"📊 {label}：{number(displayed_context_tokens)} / {number(context_limit)}"

    lines = []
    lines.extend(warnings)
    if transcript_line:
        lines.append(transcript_line)
    # Unsupported transcript size is not a runtime failure. Follow the
    # documented fallback: show trusted context/compactions, retaining the
    # missing-size reason in structured diagnostics and strict-mode errors.
    elif transcript_diagnostic and displayed_context_tokens is None:
        lines.append(transcript_diagnostic)
    lines.append(context_line)
    lines.append(compaction_line)

    payload = {
        "sessionKey": key,
        "sessionFile": session_file,
        "metadataSource": entry.get("_metadataSource", "legacy-json"),
        "transcriptDiagnostic": transcript_diagnostic,
        "transcriptError": transcript_error,
        "transcriptSource": stats.get("source"),
        "transcriptSemantics": stats.get("semantics"),
        "transcriptStorage": stats.get("storage"),
        "transcriptEvents": stats.get("eventCount"),
        "resetSeq": stats.get("resetSeq"),
        "lastCompactionSeq": stats.get("lastCompactionSeq"),
        "currentContextTokens": context_tokens,
        "sizeBytes": size_bytes,
        "sizeMb": round(size_mb, 2) if size_mb is not None else None,
        "level": level,
        "contextTokens": displayed_context_tokens,
        "observedContextTokens": context_tokens,
        "cumulativeContextTokens": cumulative_context_tokens,
        "contextLimit": context_limit,
        "tokenSource": token_source,
        "statusMeta": status_meta,
        "previous": previous,
        "warnings": warnings,
        "transcriptLine": transcript_line,
        "contextLine": context_line,
        "compactions": compactions,
        "compactionSource": compaction_source,
        "compactionLine": compaction_line,
        "alertLine": alert_line,
        "lines": lines,
    }
    append_audit(args.audit_log, current_record | {"warnings": warnings, "sizeBytes": size_bytes})
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate an OpenClaw transcript/context footer.")
    parser.add_argument("--sessions-json", help="Explicit legacy index; default uses official sessions.describe")
    parser.add_argument("--compactions", help="Exact compaction count from fresh selected-session status")
    parser.add_argument("--session-key")
    parser.add_argument("--to")
    parser.add_argument("--channel-id")
    parser.add_argument("--context-tokens", help="Current context tokens from runtime/session status")
    parser.add_argument("--context-limit", help="Context window limit from runtime/session status")
    parser.add_argument("--token-source", help="Override token source label when passing explicit context values")
    parser.add_argument("--status-text", help="Raw runtime/session status text containing '📚 Context: used/limit'")
    parser.add_argument("--status-file", help="File containing raw runtime/session status text")
    parser.add_argument("--model", help="Active model label for anomaly diagnostics")
    parser.add_argument("--runtime", help="Runtime label for audit diagnostics")
    parser.add_argument("--history-json", default=DEFAULT_HISTORY_JSON, help="State file used to compare previous footer values")
    parser.add_argument("--no-history", action="store_true", help="Do not read/write previous footer state")
    parser.add_argument("--audit-log", help="Optional JSONL audit log path for diagnostics")
    parser.add_argument("--drop-ratio", type=float, default=0.5, help="Warn if tokens drop below this ratio of previous value")
    parser.add_argument("--drop-min-previous", type=int, default=20_000, help="Minimum previous context tokens before drop warning is enabled")
    parser.add_argument("--allow-latest", action="store_true", help="Allow fallback to most recently updated session")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="fail if exact transcript statistics cannot be inspected")
    args = parser.parse_args()

    try:
        payload = build_payload(args)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("\n".join(payload["lines"]))
        return 0
    except Exception as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"[session footer unavailable: {exc}]", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
