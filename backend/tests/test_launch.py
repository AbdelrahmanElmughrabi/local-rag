"""Launch helpers: UI build decisions, opening the browser, readiness wait."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from localrag import launch
from localrag.launch import (
    LaunchError,
    ensure_ui_built,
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
    open_window("http://x/", opener=opened.append)
    assert opened == ["http://x/"]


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
