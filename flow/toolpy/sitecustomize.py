"""Loaded by the tools' embedded Python when flow/harden.sh puts flow/toolpy on
PYTHONPATH (only if the installed OpenROAD needs it).

Workaround: OpenROAD 26Q3 does not write the `-metrics FILE` JSON when it runs a
script with `-python`, so every LibreLane Odb.* step loses its metrics (e.g.
ApplyDEFTemplate dies with KeyError 'design__die__bbox'). Flush the metrics with
utl.close_metrics(FILE) at interpreter exit if OpenROAD has not written FILE.
"""
import atexit
import os


def _install():
    try:
        with open("/proc/self/cmdline", "rb") as f:
            args = [a.decode(errors="replace") for a in f.read().split(b"\0")]
    except OSError:
        return
    if "-python" not in args or "-metrics" not in args:
        return
    i = args.index("-metrics")
    if i + 1 >= len(args):
        return
    path = args[i + 1]

    def _flush():
        if os.path.exists(path):
            return
        try:
            import utl

            utl.close_metrics(path)
        except Exception:
            pass

    atexit.register(_flush)


def _chain():
    """Run the sitecustomize this module shadows (e.g. Nix's NIX_PYTHONPATH hook)."""
    import sys

    here = os.path.dirname(os.path.abspath(__file__))
    for d in sys.path:
        if not d or os.path.abspath(d) == here:
            continue
        p = os.path.join(d, "sitecustomize.py")
        if os.path.isfile(p):
            with open(p) as f:
                code = compile(f.read(), p, "exec")
            exec(code, {"__name__": "_chained_sitecustomize", "__file__": p})
            return


_install()
_chain()
