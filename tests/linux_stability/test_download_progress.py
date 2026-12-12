#!/usr/bin/env python3
"""Regression test for a download worker that exits without an HTTP callback."""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = r'''
#include "slic3r/GUI/Jobs/DownloadProgressState.hpp"
#include <cassert>
#include <stdexcept>
#include <string>
#include <thread>

using State = Slic3r::GUI::DownloadProgressState<std::string>;

int main() {
    // No network agent / invalid extension: worker returns before any callback.
    State early;
    std::thread worker([&] {
        State::FinishGuard done(early);
        early.set_message("unsupported file");
        return;
    });
    worker.join();
    assert(!early.active());
    assert(early.snapshot().message == "unsupported file");

    // The worker unwinds even when an operation throws.
    State failure;
    try {
        State::FinishGuard done(failure);
        throw std::runtime_error("fixture");
    } catch (const std::runtime_error &) {}
    assert(!failure.active());

    // Concurrent UI snapshots never see mismatched progress/message pairs.
    State progress;
    progress.update(0, "0");
    std::thread downloader([&] {
        State::FinishGuard done(progress);
        for (int i = 1; i <= 10000 && progress.active(); ++i)
            progress.update(i, std::to_string(i));
    });
    while (progress.active()) {
        const auto snapshot = progress.snapshot();
        assert(snapshot.message == std::to_string(snapshot.percent));
        std::this_thread::yield();
    }
    downloader.join();

    // UI cancellation is visible to the worker, not a race on a plain bool.
    State canceled;
    std::thread cancel_waiter([&] {
        State::FinishGuard done(canceled);
        while (canceled.active())
            std::this_thread::yield();
    });
    canceled.stop();
    cancel_waiter.join();
    assert(!canceled.active());
}
'''


def main():
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory, "download_progress.cpp")
        binary = Path(directory, "test")
        source.write_text(HARNESS)
        subprocess.run([
            os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
            "-pthread", "-I", str(ROOT / "src"), str(source), "-o", str(binary),
        ], check=True)
        subprocess.run([binary], check=True, timeout=10)
    print("PASS: download worker early return, exception, progress snapshots, and UI cancellation")


if __name__ == "__main__":
    main()
