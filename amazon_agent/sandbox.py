"""Sandbox for the worker process: guard rails that stay on until the process ends.

When the worker starts it switches these on, and nothing later in the process can switch them off
(Python audit hooks cannot be removed):

- Network: only api.anthropic.com (and a proxy if your PC uses one). Any other address is refused,
  including direct IP addresses. Connections to this PC itself (127.0.0.1) are allowed.
- Files: writing, deleting, renaming or creating folders only inside the agent's data folder (and the
  system temp folder some libraries use). Reading is allowed.
- Programs: starting any other program (cmd, PowerShell, a browser...) is refused.

This is a guard inside the agent's own process, not a virtual machine. It stops mistakes and stops any
library from sending data somewhere else. For full operating-system isolation, run the agent in Docker.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import os
import socket
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlparse

AI_HOSTS = {"api.anthropic.com"}
# Amazon SP-API hosts (read-only) are added only when the seller has connected Amazon: see spapi.sandbox_hosts().

_state = {"installed": False, "network": False, "files": False, "programs": False,
          "hosts": set(), "roots": [], "blocked": []}
_allowed_ips: set[str] = set()
_lock = threading.Lock()


class SandboxBlocked(PermissionError):
    pass


def _norm(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def _proxy_hosts() -> set[str]:
    hosts = set()
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        val = os.environ.get(var)
        if val:
            h = urlparse(val if "://" in val else "http://" + val).hostname
            if h:
                hosts.add(h.lower())
    return hosts


def _is_loopback(host) -> bool:
    if host in (None, "", "localhost", b"localhost"):
        return True
    try:
        h = host.decode() if isinstance(host, bytes) else str(host)
        return ipaddress.ip_address(h.split("%")[0]).is_loopback
    except ValueError:
        return False


def _record_block(what: str) -> None:
    with _lock:
        _state["blocked"].append(what)
        del _state["blocked"][:-50]


def _host_allowed(host) -> bool:
    if _is_loopback(host):
        return True
    h = (host.decode() if isinstance(host, bytes) else str(host)).lower().rstrip(".")
    if h in _state["hosts"] or h in _allowed_ips:
        return True
    return any("*" in pat and fnmatch.fnmatchcase(h, pat) for pat in _state["hosts"])


def _path_allowed(path) -> bool:
    if isinstance(path, int):
        return True
    try:
        p = _norm(os.fsdecode(path))
    except (TypeError, ValueError):
        return False
    return any(p == r or p.startswith(r + os.sep) for r in _state["roots"])


def _is_null_device(path) -> bool:
    """The 'throw away' device (nul on Windows, /dev/null elsewhere): writing there stores nothing."""
    try:
        p = os.fsdecode(path).strip().lower().replace("/", "\\")
    except (TypeError, ValueError):
        return False
    return p in ("nul", "\\\\.\\nul", "nul:") or os.fsdecode(path) == "/dev/null"


_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
_PROGRAM_EVENTS = {"subprocess.Popen", "os.system", "os.startfile", "os.exec", "os.spawn", "os.posix_spawn",
                   "os.fork", "os.forkpty", "pty.spawn", "webbrowser.open"}
_PATH_EVENTS = {"os.remove", "os.rmdir", "os.mkdir", "os.truncate", "shutil.rmtree", "os.chmod"}
_DEST_EVENTS = {"os.link", "os.symlink", "shutil.copyfile", "shutil.copytree", "shutil.move"}  # args[1] = target


def _hook(event: str, args) -> None:
    if _state["programs"] and event in _PROGRAM_EVENTS:
        _record_block(f"program: {event}")
        raise SandboxBlocked(f"Sandbox: starting other programs is not allowed ({event}).")
    if _state["network"]:
        if event == "socket.getaddrinfo":
            if not _host_allowed(args[0]):
                _record_block(f"network: {args[0]}")
                raise SandboxBlocked(f"Sandbox: connections to {args[0]!r} are not allowed.")
            return
        if event == "socket.connect":
            addr = args[1]
            if isinstance(addr, tuple) and addr:
                if not _host_allowed(addr[0]):
                    _record_block(f"network: {addr[0]}")
                    raise SandboxBlocked(f"Sandbox: connections to {addr[0]!r} are not allowed.")
            return
    if _state["files"]:
        if event == "open":
            path, mode, flags = args
            writes = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
                isinstance(flags, int) and flags & _WRITE_FLAGS)
            if writes and not _path_allowed(path) and not _is_null_device(path):
                _record_block(f"file: {path}")
                raise SandboxBlocked(f"Sandbox: writing outside the data folder is not allowed ({path}).")
            return
        if event == "os.rename":
            if not (_path_allowed(args[0]) and _path_allowed(args[1])):
                _record_block(f"file: {args[0]} -> {args[1]}")
                raise SandboxBlocked("Sandbox: moving files outside the data folder is not allowed.")
            return
        if event in _DEST_EVENTS and len(args) > 1 and not _path_allowed(args[1]):
            _record_block(f"file: {event} {args[1]}")
            raise SandboxBlocked(f"Sandbox: writing outside the data folder is not allowed ({event}).")
        if event in _PATH_EVENTS and args and not _path_allowed(args[0]):
            _record_block(f"file: {event} {args[0]}")
            raise SandboxBlocked(f"Sandbox: changing files outside the data folder is not allowed ({event}).")
        if event == "sqlite3.connect" and args and args[0] not in (":memory:", b":memory:", "") \
                and not _path_allowed(args[0]):
            _record_block(f"database: {args[0]}")
            raise SandboxBlocked("Sandbox: databases outside the data folder are not allowed.")


_real_getaddrinfo = socket.getaddrinfo


def _getaddrinfo(host, *args, **kwargs):
    """Remember the IP addresses of allowed hosts, so the connect check can accept them."""
    result = _real_getaddrinfo(host, *args, **kwargs)
    if _state["network"] and not _is_loopback(host):
        with _lock:
            for *_, sockaddr in result:
                _allowed_ips.add(str(sockaddr[0]).lower())
    return result


def install(*, data_dir: Path, network: bool = True, files: bool = True, programs: bool = True,
            extra_hosts: set[str] | None = None) -> dict:
    """Switch the guard rails on for this process. Once on, a guard stays on; calling again can add allowed
    hosts (used when the seller connects Amazon in the app), never remove a guard."""
    with _lock:
        _state["hosts"] = set(_state["hosts"]) | {h.lower() for h in (AI_HOSTS | _proxy_hosts() | set(extra_hosts or ()))}
        _state["roots"] = sorted({_norm(str(data_dir)), _norm(tempfile.gettempdir())})
        _state["network"] = _state["network"] or network
        _state["files"] = _state["files"] or files
        _state["programs"] = _state["programs"] or programs
        if not _state["installed"]:
            socket.getaddrinfo = _getaddrinfo
            sys.addaudithook(_hook)
            _state["installed"] = True
    return status()


def status() -> dict:
    return {
        "on": _state["installed"],
        "network": _state["network"],
        "files": _state["files"],
        "programs": _state["programs"],
        "allowed_hosts": sorted(_state["hosts"]),
        "write_folders": list(_state["roots"]),
        "blocked_recently": list(_state["blocked"][-10:]),
    }
