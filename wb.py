"""Zero-PYTHONPATH cross-platform launcher for Agent Workbench CLI with Class 0 bootstrap guard.

Uses Python 3.4+ compatible syntax (no f-strings) so older interpreters emit a clean
Class 0 UNSUPPORTED_PYTHON_VERSION diagnostic instead of a SyntaxError.
For strict stdlib-shadowing resistance against hostile PYTHONPATH/CWD modules,
invoke with Python isolated mode: `python -I -B wb.py ...`.
"""
import importlib.util
import os
import stat
import sys

_MIN_PY = (3, 11)
_ROOT = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
_SRC_PATH = os.path.join(_ROOT, "src")


def _import_stdlib_json():
    """Import stdlib json while temporarily excluding script/CWD directories from sys.path."""
    saved = list(sys.path)
    cwd_real = os.path.normcase(os.path.realpath(os.getcwd()))
    root_real = os.path.normcase(_ROOT)
    try:
        sys.path[:] = [
            p for p in saved
            if p != "" and os.path.normcase(os.path.realpath(p)) not in (cwd_real, root_real)
        ]
        import json as _json
        return _json
    finally:
        sys.path[:] = saved


def _is_link_or_junction(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    is_junc = getattr(os.path, "isjunction", None)
    if callable(is_junc):
        try:
            if is_junc(path):
                return True
        except OSError:
            pass
    if getattr(st, "st_file_attributes", 0) & 0x400:
        return True
    return False


def _wants_json(argv):
    for tok in argv:
        if tok == "--":
            break
        if tok == "--json" or (tok.startswith("--j") and "--json".startswith(tok)):
            return True
        if not tok.startswith("-"):
            break
    return False


def _same_real_file(path_a, path_b):
    if not path_a or not path_b:
        return False
    return os.path.normcase(os.path.realpath(path_a)) == os.path.normcase(os.path.realpath(path_b))


def _emit_class0_error(code, summary, root_cause, recovery_steps):
    payload = {
        "status": "ERROR",
        "incident_class": "CLASS_0_BOOTSTRAP_ENV",
        "code": code,
        "resolution_authority": "LOCAL_OWNER_ACTION",
        "summary": summary,
        "root_cause_hint": root_cause,
        "recommended_recovery": recovery_steps,
        "preserves_progress": True,
    }
    if _wants_json(sys.argv[1:]):
        _json = _import_stdlib_json()
        sys.stdout.write(_json.dumps(payload, indent=2, ensure_ascii=True) + "\n")
    else:
        lines = [
            "[{0}] {1}".format(code, summary),
            "Root cause: {0}".format(root_cause),
            "Safe next steps (your workspaces and local settings are untouched):",
        ]
        for step in recovery_steps:
            lines.append("  - {0}".format(step))
        text = "\n".join(lines) + "\n"
        try:
            sys.stderr.write(text)
        except UnicodeEncodeError:
            sys.stderr.write(text.encode("ascii", "replace").decode("ascii"))
    return 2


def _check_bootstrap():
    if sys.version_info < _MIN_PY:
        ver = ".".join(str(x) for x in sys.version_info[:3])
        return _emit_class0_error(
            "UNSUPPORTED_PYTHON_VERSION",
            "Python {0} is not supported; ArborGraft requires Python 3.11-3.15.".format(ver),
            "Active Python interpreter predates stdlib tomllib and 3.11+ requirements.",
            [
                "Install or activate Python 3.11-3.15 (e.g. `py -3.13 wb.py --json doctor` on Windows or `python3.11 wb.py --json doctor`).",
                "Re-run `python -I -B wb.py --json verify-core --portable` once switched.",
            ],
        )
    pkg_dir = os.path.join(_SRC_PATH, "workbench_core")
    init_file = os.path.join(pkg_dir, "__init__.py")
    cli_file = os.path.join(pkg_dir, "cli.py")
    rogue_cli_dir = os.path.join(pkg_dir, "cli")
    if (
        _is_link_or_junction(_SRC_PATH)
        or _is_link_or_junction(pkg_dir)
        or not os.path.isdir(pkg_dir)
        or _is_link_or_junction(init_file)
        or not os.path.isfile(init_file)
        or _is_link_or_junction(cli_file)
        or not os.path.isfile(cli_file)
        or os.path.exists(rogue_cli_dir)
    ):
        return _emit_class0_error(
            "MISSING_OR_UNSAFE_CORE_SRC",
            "Core package files are missing, shadowed, or symlinked under {0}.".format(pkg_dir),
            "Incomplete ZIP extraction, moved launcher file, rogue cli/ directory, or symlink/junction at src/workbench_core.",
            [
                "Run `wb.py` inside a complete ArborGraft folder containing regular `src/workbench_core/__init__.py` and `cli.py` files.",
                "If upgrading via release ZIP, extract into a fresh sibling folder and copy only `workspaces/` and `config/*.local.json` (see UPGRADE.md).",
            ],
        )
    return 0


def _launch():
    rc = _check_bootstrap()
    if rc != 0:
        return rc
    pkg_dir = os.path.join(_SRC_PATH, "workbench_core")
    expected_init = os.path.realpath(os.path.join(pkg_dir, "__init__.py"))
    expected_cli = os.path.realpath(os.path.join(pkg_dir, "cli.py"))
    if sys.path[:1] != [_SRC_PATH]:
        sys.path[:] = [_SRC_PATH] + [entry for entry in sys.path if entry != _SRC_PATH]

    # Verify exact local module origins BEFORE executing module code
    try:
        pkg_spec = importlib.util.find_spec("workbench_core")
        if pkg_spec is None or not _same_real_file(pkg_spec.origin, expected_init):
            return _emit_class0_error(
                "CORE_IMPORT_SHADOWED",
                "Refusing to execute workbench_core resolved outside local checkout ({0}).".format(
                    getattr(pkg_spec, "origin", None)
                ),
                "External PYTHONPATH or installed package shadowed local src/workbench_core/__init__.py.",
                [
                    "Run `python -I -B wb.py --json doctor` from the ArborGraft checkout root.",
                ],
            )
        import workbench_core as _pkg
        cli_spec = importlib.util.find_spec("workbench_core.cli")
        if cli_spec is None or not _same_real_file(cli_spec.origin, expected_cli):
            return _emit_class0_error(
                "CORE_IMPORT_SHADOWED",
                "Refusing to execute workbench_core.cli resolved outside local checkout ({0}).".format(
                    getattr(cli_spec, "origin", None)
                ),
                "External package or shadowed path intercepted src/workbench_core/cli.py.",
                [
                    "Run `python -I -B wb.py --json doctor` from the ArborGraft checkout root.",
                ],
            )
        import workbench_core.cli as _cli
        if not callable(getattr(_cli, "main", None)):
            raise AttributeError("workbench_core.cli.main is missing or not callable")
        if not _same_real_file(getattr(_pkg, "__file__", None), expected_init) or not _same_real_file(
            getattr(_cli, "__file__", None), expected_cli
        ):
            return _emit_class0_error(
                "CORE_IMPORT_SHADOWED",
                "Loaded workbench_core module path did not match local checkout.",
                "Runtime import hook redirected module execution outside src/workbench_core/.",
                [
                    "Run `python -I -B wb.py --json doctor` from the ArborGraft checkout root.",
                ],
            )
    except Exception as exc:
        return _emit_class0_error(
            "CORE_IMPORT_FAILED",
            "Failed to initialize workbench_core.cli: {0}".format(exc),
            "Partial installation, missing repository layout markers, or broken file inside src/workbench_core/.",
            [
                "Inspect `git status` or re-extract the release ZIP into a fresh sibling folder per UPGRADE.md.",
                "Re-run `python -I -B wb.py --json doctor` after restoring `src/workbench_core/`.",
            ],
        )
    return int(_cli.main())


if __name__ == "__main__":
    raise SystemExit(_launch())
