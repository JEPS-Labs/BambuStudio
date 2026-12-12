#!/usr/bin/env python3
"""Standalone Linux regression test for the opt-in startup trace.

Compiles the real PerfTrace.cpp and Log.hpp, with an inert log sink. No wxGTK,
networking plugin, printer, or Bambu Studio build dependencies are required.
"""
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = r'''
#include "libslic3r/PerfTrace.hpp"
#include "libslic3r/Log.hpp"

// The ordinary log sink is not initialized in this test.
namespace Slic3r {
void flush_logs() {}
namespace log_detail {
bool log_enabled(LogLevel) { return false; }
LogStream::LogStream(LogLevel level, const char *, int, const char *) : m_level(level) {}
LogStream::~LogStream() = default;
void write_failed(std::ostream &) noexcept {}
}
}

int main() {
    Slic3r::perf_startup_begin("startup.cli_run");
    Slic3r::perf_mark("startup.preset_bundle.lists path=/home/private/test");
    Slic3r::perf_mark("read archive /home/private/test.3mf");
    Slic3r::perf_mark("startup.invalid/path");
    {
        Slic3r::PerfTimer scope("startup.linux.webview.create");
        Slic3r::PerfTimer disabled("startup.disabled", false);
        Slic3r::PerfTimer private_scope("write archive /home/private/test.3mf");
    }
    Slic3r::perf_mark("startup.finished");
}
'''


def main():
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp, "test.cpp")
        binary = Path(tmp, "test")
        source.write_text(HARNESS)
        subprocess.run(
            [
                os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                "-I", str(ROOT / "src"), str(ROOT / "src/libslic3r/PerfTrace.cpp"),
                str(source), "-o", str(binary),
            ], check=True,
        )
        env = os.environ.copy()
        env.pop("BAMBU_STABILITY_TRACE", None)
        for flag in (None, "0", "true"):
            if flag is not None:
                env["BAMBU_STABILITY_TRACE"] = flag
            result = subprocess.run([binary], env=env, check=True, capture_output=True, text=True)
            assert result.stderr == "", (flag, result.stderr)
        env["BAMBU_STABILITY_TRACE"] = "1"
        result = subprocess.run([binary], env=env, check=True, capture_output=True, text=True)
        lines = result.stderr.splitlines()
        expected = [
            r"startup\.cli_run begin",
            r"startup\.preset_bundle\.lists mark",
            r"startup\.linux\.webview\.create begin",
            r"startup\.linux\.webview\.create cost \d+ms",
            r"startup\.finished mark",
        ]
        assert len(lines) == len(expected), lines
        elapsed = []
        for line, pattern in zip(lines, expected):
            match = re.fullmatch(r"\[bambu-stability\] \+(\d+)ms " + pattern, line)
            assert match, line
            elapsed.append(int(match[1]))
        assert elapsed == sorted(elapsed), elapsed
        assert not result.stdout
    print("PASS: trace opt-in, stage order, duration, disabled scopes, and sensitive-label filtering")


if __name__ == "__main__":
    main()
