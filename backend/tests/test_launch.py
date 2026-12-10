"""Launch helpers: UI build decisions, opening the browser, readiness wait."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from localrag import __main__ as cli
from localrag import launch
from localrag.config import Config
from localrag.launch import (
    LaunchError,
    ensure_ui_built,
    find_app_browser,
    open_when_ready,
    open_window,
    ui_needs_build,
)


def make_web(tmp: Path, *, built: bool, modules: bool = True) -> Path:
    web = tmp / "web"
    (web / "src").mkdir(parents=True)
    (web / "src" / "main.tsx").write_text("x")
    (web / "package.json").write_text("{}")
    if modules:
        (web / "node_modules").mkdir()
    if built:
        (web / "dist").mkdir()
        (web / "dist" / "index.html").write_text("<html>")
        later = time.time() + 10
        os.utime(web / "dist" / "index.html", (later, later))
    return web


def touch_later(path: Path, seconds: float = 20) -> None:
    t = time.time() + seconds
    os.utime(path, (t, t))


class Runner:
    def __init__(self, code: int = 0):
        self.calls: list[list[str]] = []
        self.code = code

    def __call__(self, cmd, cwd):
        self.calls.append(cmd[1:])
        return subprocess.CompletedProcess(cmd, self.code)


def test_needs_build_when_dist_missing_or_stale(tmp_path):
    web = make_web(tmp_path, built=False)
    assert ui_needs_build(web)
    (web / "dist").mkdir()
    (web / "dist" / "index.html").write_text("<html>")
    touch_later(web / "dist" / "index.html")
    assert not ui_needs_build(web)
    touch_later(web / "src" / "main.tsx", 60)
    assert ui_needs_build(web)


def test_up_to_date_build_runs_nothing(tmp_path):
    run = Runner()
    ensure_ui_built(make_web(tmp_path, built=True), run=run, which=lambda _: "npm", log=print)
    assert run.calls == []


def test_builds_with_npm_ci_first_on_a_fresh_clone(tmp_path):
    run = Runner()
    web = make_web(tmp_path, built=False, modules=False)
    ensure_ui_built(web, run=run, which=lambda _: "npm", log=lambda _: None)
    assert run.calls == [["ci"], ["run", "build"]]


def test_skips_npm_ci_when_modules_exist(tmp_path):
    run = Runner()
    ensure_ui_built(
        make_web(tmp_path, built=False), run=run, which=lambda _: "npm", log=lambda _: None
    )
    assert run.calls == [["run", "build"]]


def test_failed_build_raises(tmp_path):
    with pytest.raises(LaunchError, match="npm run build"):
        ensure_ui_built(
            make_web(tmp_path, built=False),
            run=Runner(1),
            which=lambda _: "npm",
            log=lambda _: None,
        )


def test_missing_npm_without_build_is_an_error(tmp_path):
    with pytest.raises(LaunchError, match="Node.js"):
        ensure_ui_built(make_web(tmp_path, built=False), run=Runner(), which=lambda _: None)


def test_missing_npm_with_stale_build_warns_and_continues(tmp_path):
    web = make_web(tmp_path, built=True)
    touch_later(web / "src" / "main.tsx", 60)
    logs: list[str] = []
    ensure_ui_built(web, run=Runner(), which=lambda _: None, log=logs.append)
    assert "npm was not found" in logs[0]


def test_open_window_uses_the_default_browser():
    opened: list[str] = []

    def must_not_lookup() -> str | None:
        raise AssertionError("browser lookup must not run when app_window is False")

    open_window("http://x/", opener=opened.append, find_browser=must_not_lookup)
    assert opened == ["http://x/"]


def test_open_window_app_mode_spawns_browser_with_separate_profile(tmp_path: Path):
    opened: list[str] = []
    started: list[list[str]] = []
    open_window(
        "http://127.0.0.1:8765/",
        app_window=True,
        data_dir=tmp_path,
        opener=opened.append,
        find_browser=lambda: "/usr/bin/chromium",
        spawn=started.append,
    )
    assert opened == []
    assert started == [
        [
            "/usr/bin/chromium",
            "--app=http://127.0.0.1:8765/",
            f"--user-data-dir={tmp_path / 'app-window-profile'}",
        ]
    ]


def test_open_window_app_mode_falls_back_when_no_browser_found(tmp_path: Path):
    opened: list[str] = []
    started: list[list[str]] = []
    logs: list[str] = []
    open_window(
        "http://127.0.0.1:8765/",
        app_window=True,
        data_dir=tmp_path,
        opener=opened.append,
        find_browser=lambda: None,
        spawn=started.append,
        log=logs.append,
    )
    assert started == []
    assert opened == ["http://127.0.0.1:8765/"]
    assert len(logs) == 1
    assert "default browser" in logs[0]


def test_find_app_browser_windows_prefers_edge_then_chrome_case_insensitive(tmp_path: Path):
    pf86 = tmp_path / "pf86"
    pf = tmp_path / "pf"
    edge = pf86 / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    chrome = pf / "Google" / "Chrome" / "Application" / "chrome.exe"
    edge.parent.mkdir(parents=True)
    chrome.parent.mkdir(parents=True)
    edge.write_text("")
    chrome.write_text("")
    env = {"PROGRAMFILES(X86)": str(pf86), "PROGRAMFILES": str(pf)}

    assert find_app_browser(platform="win32", env=env) == str(edge)
    edge.unlink()
    assert find_app_browser(platform="win32", env=env) == str(chrome)
    assert find_app_browser(platform="win32", env={}) is None


def test_find_app_browser_linux_checks_path_in_order():
    found = find_app_browser(
        platform="linux",
        which=lambda name: "/usr/bin/google-chrome" if name == "google-chrome" else None,
    )
    assert found == "/usr/bin/google-chrome"
    assert find_app_browser(platform="linux", which=lambda _: None) is None


@pytest.mark.parametrize(
    ("cfg_value", "flags", "expected"),
    [
        (False, ["--app"], False),
        (False, ["--app", "--app-window"], True),
        (True, ["--app"], True),
        (True, ["--app", "--no-app-window"], False),
    ],
)
def test_cli_app_window_flag_overrides_config(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cfg_value: bool,
    flags: list[str],
    expected: bool,
):
    calls: list[tuple[str, bool, Path | None]] = []

    def fake_open(url: str, *, app_window: bool = False, data_dir: Path | None = None) -> None:
        calls.append((url, app_window, data_dir))

    monkeypatch.setattr(cli, "load_config", lambda: Config(data_dir=tmp_path, app_window=cfg_value))
    monkeypatch.setattr(cli, "is_running", lambda _: True)
    monkeypatch.setattr(cli, "open_window", fake_open)

    assert cli.main(flags) == 0
    assert calls == [("http://127.0.0.1:8765/", expected, tmp_path)]


def test_open_when_ready_waits_for_the_server():
    answers = iter([False, False, True])
    opened: list[str] = []
    t = open_when_ready(
        "http://h:1", timeout=5, check=lambda _: next(answers), opener=opened.append
    )
    t.join(5)
    assert opened == ["http://h:1/"]


def test_open_when_ready_gives_up():
    logs: list[str] = []
    t = open_when_ready(
        "http://h:1", timeout=0.3, check=lambda _: False, opener=lambda _: None, log=logs.append
    )
    t.join(2)
    assert "didn't answer" in logs[0]


def test_is_running_false_when_nothing_listens():
    assert not launch.is_running("http://127.0.0.1:9", timeout=0.5)
