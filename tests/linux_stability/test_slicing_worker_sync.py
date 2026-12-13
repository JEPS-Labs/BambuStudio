#!/usr/bin/env python3
"""Fault-injection regression tests for the production slicing sync primitives."""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = r'''
#include "slic3r/GUI/SlicingWorkerSync.hpp"
#include <cassert>
#include <chrono>
#include <memory>
#include <stdexcept>
#include <thread>

using namespace Slic3r::SlicingWorkerSync;
using namespace std::chrono_literals;

int main() {
    // Simulate uninterruptible print work beyond two deadline warnings. The
    // cancellation waiter must not return until that work releases ownership.
    std::mutex mutex;
    std::condition_variable cv;
    std::condition_variable warning_cv;
    bool stopped = false;
    int warnings = 0;
    std::thread worker([&] {
        std::unique_lock<std::mutex> lock(mutex);
        warning_cv.wait(lock, [&] { return warnings >= 2; });
        stopped = true;
        cv.notify_all();
    });
    {
        std::unique_lock<std::mutex> lock(mutex);
        wait_until_stopped(cv, lock, 5ms, [&] { return stopped; }, [&] {
            ++warnings;
            warning_cv.notify_one();
            throw std::runtime_error("logging failed");
        });
        assert(stopped && warnings >= 2);
    }
    worker.join();

    // A queued callback canceled before execution cannot run later.
    UITask queued;
    queued.cancel();
    queued.run([] { assert(false); });
    assert(!queued.wait());

    // Successful callbacks transfer the result via the wait synchronization.
    UITask success;
    int result = 0;
    std::thread ui([&] { success.run([&] { result = 42; }); });
    assert(success.wait());
    assert(result == 42);
    ui.join();
    success.cancel();
    assert(success.wait()); // completion cannot be overwritten by late cancel

    // Callback exceptions reach the worker instead of leaving it blocked.
    UITask failure;
    std::thread throwing_ui([&] { failure.run([] { throw std::runtime_error("render failed"); }); });
    bool threw = false;
    try { failure.wait(); } catch (const std::runtime_error &) { threw = true; }
    assert(threw);
    throwing_ui.join();

    // Reentrant cancellation can release the worker while the GUI callback
    // still runs, so callback inputs/results must have independent ownership.
    auto callback = std::make_shared<UITask>();
    auto value = std::make_shared<int>(0);
    auto weak = std::weak_ptr<int>(value);
    std::mutex gate;
    std::condition_variable gate_cv;
    bool worker_returned = false;
    std::thread reentrant_ui([ctx = callback, owned = value, &gate, &gate_cv, &worker_returned] {
        ctx->run([&] {
            ctx->cancel();
            std::unique_lock<std::mutex> lock(gate);
            gate_cv.wait(lock, [&] { return worker_returned; });
            *owned = 7;
        });
    });
    assert(!callback->wait());
    callback.reset();
    value.reset();
    {
        std::lock_guard<std::mutex> lock(gate);
        assert(!weak.expired());
        worker_returned = true;
    }
    gate_cv.notify_one();
    reentrant_ui.join();
    assert(weak.expired());
}
'''


def main():
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory, "slicing_sync.cpp")
        binary = Path(directory, "test")
        source.write_text(HARNESS)
        subprocess.run([
            os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
            "-pthread", "-I", str(ROOT / "src"), str(source), "-o", str(binary),
        ], check=True)
        for _ in range(25):
            subprocess.run([binary], check=True, timeout=5)
    print("PASS: delayed stop, callback completion/error/cancellation, and shared lifetime (25 repetitions)")


if __name__ == "__main__":
    main()
