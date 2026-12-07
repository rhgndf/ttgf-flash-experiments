#!/usr/bin/env python3
"""`python -m librelane` with a fallback for Pythons built without tkinter.

LibreLane evaluates the PDK's Tcl configuration (libs.tech/librelane/...) with
tkinter.Tcl() (librelane.common.tcl.TclUtils._eval_env). Some Python builds
(e.g. a source-built /usr/local/bin/python3 without tk-dev) have no _tkinter.
In that case this wrapper replaces _eval_env with an equivalent that runs the
script in `tclsh` and replays the recorded `set ::env(...)` / `dict set
::env(...)` commands, exactly like the original's Python callbacks.

usage: python flow/librelane_run.py <librelane CLI arguments>
"""
import os
import subprocess
import sys
import tempfile

_DRIVER = r"""
_orig_set _evf [open [lindex $argv 0] w]
fconfigure $_evf -encoding utf-8
proc _emit {kind args} {
    _orig_set line $kind
    foreach a $args { append line " " [binary encode hex [encoding convertto utf-8 $a]] }
    puts $::_evf $line
}
"""


def _eval_env_tclsh(env_in, tcl_in):
    from librelane.common.tcl import TclUtils, _env_rx

    with tempfile.TemporaryDirectory() as d:
        script, events = os.path.join(d, "run.tcl"), os.path.join(d, "events")
        user = os.path.join(d, "user.tcl")
        with open(user, "w", encoding="utf8") as f:
            f.write(tcl_in)
        lines = ["array unset ::env"]
        for k, v in env_in.items():
            lines.append(f"set ::env({k}) {TclUtils.escape(str(v))}")
        lines += [
            "rename set _orig_set",
            "rename dict _orig_dict",
            _DRIVER,
            "proc set args { _emit set {*}$args; tailcall _orig_set {*}$args }",
            "proc dict args { _emit dict {*}$args; tailcall _orig_dict {*}$args }",
            f"_orig_set _f [open {TclUtils.escape(user)} r]",
            "fconfigure $_f -encoding utf-8",
            "_orig_set _src [read $_f]",
            "close $_f",
            "eval $_src",
            "close $::_evf",
        ]
        with open(script, "w", encoding="utf8") as f:
            f.write("\n".join(lines) + "\n")
        p = subprocess.run(["tclsh", script, events], capture_output=True, text=True)
        if p.returncode != 0:
            raise RuntimeError(f"tclsh failed evaluating Tcl config:\n{p.stderr}")
        raw = open(events, encoding="utf8").read().splitlines()

    env_out = dict(env_in)
    for line in raw:
        kind, *hexargs = line.split(" ")
        args = [bytes.fromhex(h).decode("utf8") for h in hexargs]
        if kind == "set":
            if args and (m := _env_rx.fullmatch(args[0])) and len(args) > 1:
                env_out[m.group(1)] = args[1]
        elif kind == "dict":
            if len(args) >= 2 and args[0] == "set" and (m := _env_rx.fullmatch(args[1])):
                rest = args[2:]
                if len(rest) > 1:
                    value, keys = rest[-1], rest[:-1]
                    key = m.group(1)
                    if key not in env_out or env_out[key] == "":
                        env_out[key] = {}
                    cur = env_out[key]
                    for k in keys[:-1]:
                        cur = cur.setdefault(k, {})
                    cur[keys[-1]] = value
    return env_out


try:
    import tkinter  # noqa: F401
except ImportError:
    from librelane.common import tcl as _tcl

    _tcl.TclUtils._eval_env = staticmethod(_eval_env_tclsh)

if __name__ == "__main__":
    from librelane.__main__ import cli

    sys.argv[0] = "librelane"
    cli()
