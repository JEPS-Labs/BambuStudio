# Independent source and stability audit — 02.09.02.65

**Baseline:** `7aff212e8ab491fb29065973e65de5e5fe0918b8` (upstream `v02.09.02.65`).
**Method:** repository-wide source inventory and targeted static code-path review. No issue tracker, community discussions, reviews, or anecdotes were used to establish or rank the findings below. This report deliberately distinguishes source-proven defects from plausible risks and from causes that require a runtime reproduction.

## Executive assessment

The application is not a single native program with a single failure domain: native wxWidgets/GTK, X11/OpenGL, embedded WebKit, a React device UI, native slicer workers, filesystem operations, networking and an optional binary plugin all share a desktop process. A frozen UI can therefore originate in several independent subsystems.

The strongest source-based concerns in this pass are worker cancellation/lifetime, unsynchronized cross-thread state, and synchronous operations on the GUI thread. There is insufficient evidence to identify any of these, or graphics, as the specific cause of a reported freeze on a particular machine. Do not weaken existing cancellation barriers, change slicing algorithms, or swap renderer defaults without controlled reproduction.

## Coverage and inventory

Counted tracked source-like paths (C/C++, headers, platform code, Python, shell, JS/TS and CMake), including vendor code and build dependency patches. Asset files and binary files are excluded from this table; counts are approximate physical lines, not complexity or unique code.

| Area | Source-like files | Physical lines | Review focus |
|---|---:|---:|---|
| Desktop UI | 884 | 517,977 | startup, event loop, jobs, project loading, rendering, teardown |
| Slicing engine | 543 | 310,362 | print ownership, cancellation, parallel work, presets, archive import/export |
| Application utilities / networking | 88 | 29,606 | HTTP limits, worker callbacks, binary plugin interface |
| Embedded device app | 431 | 66,619 | native bridge, React effects, timers, lifecycle |
| Web UI assets | 683 | 117,649 | embedded browser boundary, event delivery, legacy compatibility |
| Build dependencies / CI | 234 | 275,937 | dependency/runtime pinning, existing build and test workflows |
| Tests | 124 | 44,483 | existing native and web coverage, isolated regression additions |
| Other source / vendor | 1,771 | 553,750 | library boundaries, build exclusions, upstream/vendor code |
| Other scripts/assets | 40 | 14,979 | packaging and launch isolation |

The source-tree review located 81 matches for explicit thread joins/waits/sleeps, 15 detach matches (including one commented match), 17 synchronous HTTP calls, and 394 CallAfter calls within desktop GUI C++ files. Counts locate review candidates; they are **not** defect counts. Individual ownership/synchronization was examined for the highest-risk functions.

This is a broad first-pass engineering audit and a prioritized source inspection, not a claim that all ~1.9 million physical source-like lines were individually proven correct.

## Findings

### A-01 — P0 investigation: canceled slicing worker can keep mutating a newer slice

**Confidence: high, source-proven unsafe ownership path. Actual execution frequency and user-visible impact are unmeasured.**

- `src/slic3r/GUI/BackgroundSlicingProcess.cpp:578–680`: both `stop()` and `stop_internal()` move a timed-out thread into `m_orphaned_threads`, set state to INITIAL and call `m_print->restart()`, which clears the shared cancellation flag.
- `src/libslic3r/PrintBase.hpp:505–510`: the cancellation flag is attached to the print object, not to a per-worker generation.
- `BackgroundSlicingProcess.cpp:207–299, 330–395`: the old worker still accesses the same non-owned print, G-code result, plate and export fields; it checks the generation only after `call_process()` and `m_print->finalize()`. Processing/export/status side effects occur before that check.
- `BackgroundSlicingProcess.cpp:125–134`: destructor detaches remaining orphan workers, although their thread functions capture the process object's pointer.

This creates an explicit interleaving where two workers can operate on shared print state, and an orphan can use destroyed state. The generation check suppresses some final notifications but does not provide memory or output isolation. Potential consequences include crashes, corrupt/stale intermediate state and incorrect slice/export results. Do not deliberately trigger this on an active printer.

**Fix design:** make cancellation per-job and prohibit reuse/destruction of non-owned state while a worker still owns it; use an acknowledged cancellation transition. If a computation is noninterruptible, keep it quarantined and block new work on that state, while the UI remains explicitly responsive. A process-isolated worker would be a stronger long-term boundary. Add a deterministic barrier-controlled cancellation/restart/teardown test and a separate G-code consistency test before any production use.

**Implemented on the stability branch:** removed forced orphaning and detached destruction, replaced both timeouts with warning-only ownership barriers, and publish task completion after print finalization and cancellation reset. A timeout cannot authorize a new slice or deletion of the print. The standalone harness exercises an intentionally delayed acknowledgement past multiple warnings. **Tradeoff:** the synchronous GUI stop/apply contract can still block for noninterruptible work. This is an ownership correction, not a completed responsiveness fix. Changing this contract to asynchronous state handoff (or separate job/process-owned data) requires full application testing. Geometry computations and print output are unchanged.

### A-02 — High: background slicing status is read without synchronization

**Confidence: high, source-proven data race.**

- `BackgroundSlicingProcess.hpp:210–220, 292, 317` (baseline): `state()`, `idle()`, `running()` and `is_internal_cancelled()` read ordinary fields.
- `BackgroundSlicingProcess.cpp:338–394`: worker modifies those fields.
- `Plater.cpp:15597, 15748, 16688, 20805, 22649, 29167` (baseline): GUI calls status getters outside the worker mutex.

Concurrent plain reads/writes are undefined behavior in C++. The patch makes status/cancellation publication atomic and snapshots state once in `running()`, keeping existing mutex protection for compound transitions. This is a narrow correction; it does not make shared print/results access safe or resolve A-01. Full application compile and ThreadSanitizer (TSan) validation pending.

**Compile integration follow-up:** GitHub build #2 completed dependencies but failed in two Plater call sites passing the newly atomic state to Helio’s old non-const enum-reference signature. The Helio declarations and definitions now accept a read-only atomic reference and snapshot the state under the existing mutex. Because Helio shares the slicing condition variable with the GUI and worker, notifications now wake all waiters, and an exited slicer is no longer treated as an indefinitely pending Helio request. Added an atomic handoff/multiple-waiter regression; linked application verification remains pending.

### A-03 — High: download dialog can wait on an already exited worker

**Confidence: high, source-proven missing completion and shared-state race.**

- `Plater.cpp::import_model_id` (baseline lines 25235–25575): the worker returns on missing network agent or invalid file suffix without clearing `cont`.
- The GUI waits in `while (cont && cont_dlg)`; with an early worker return, nothing automatically leaves the loop. In addition, worker callbacks and GUI read/write ordinary bool, int and wxString values concurrently.
- `Http.cpp:93–95, 218–219`: default body allowance is 1 GiB. The import path checks advertised Content-Length but did not set the actual 500 MiB body bound, so unknown-length downloads bypass its intended threshold.

**Patch:** an explicit thread-safe progress state, a worker-scope completion guard, exception handling, atomic stop request, consistent message/percentage snapshots, and a hard 500 MiB HTTP body bound. Result fields are read by the GUI after joining the worker. Standalone tests cover early exit, exception, cancellation and concurrent snapshot consistency. Full GUI testing pending.

**Remaining risk:** the modal import path still sleeps/polls the GUI thread and joins synchronously; `Http.cpp:93–95` defaults to no total request timeout. Cancellation during a stalled transfer may still require redesign with an asynchronous completion event, bounded network operation and owner-lifetime guard. The patch does not claim to solve that case.

### A-04 — High: synchronous UI callback can strand a slicing worker

**Confidence: high that a failure path is missing; callback exception/reentrant cancellation occurrence unmeasured.**

`BackgroundSlicingProcess.cpp:682–733` queues a UI callback and waits indefinitely for the task state. The callback invokes `task()` before setting Finished or notifying; an escaping exception prevents both. The shared task pointer is assigned under `m_mutex` but read/reset by the worker outside that mutex; cancellation also reads it. The thumbnail callback at line 1006 captures worker locals by reference, so reentrant cancellation during UI execution requires special care.

**Next:** implement an exception-safe, ownership-aware queued task state machine with explicit Planned/Running/Completed/Failed/Canceled transitions and cancellation acknowledgement. Avoid a lock-order cycle or waking a worker while an executing UI callback still references its stack. Test throw, cancel before callback, cancel during callback, frame destruction and repeated preview/export.

**Implemented on the stability branch:** the shared task is published and cleared under the same mutex; all callback terminal states and exception propagation use a common synchronized helper. Thumbnail callbacks own parameters and result storage instead of referencing the worker stack. A deliberately reentrant cancellation can wake the worker without destroying those captures. The helper tests exercise queued cancellation, late cancellation, normal completion, render exception and owned capture lifetime. Native GL rendering, reentrant frame lifecycle and wx event delivery still need linked application testing.

### A-05 — High: detached preset-sync worker can outlive its owners

**Confidence: high for the unjoined path; runtime failure not yet reproduced.**

`GUI_App.cpp:7235–7400` starts a worker capturing `this` and invoking network and preset services. `stop_sync_user_preset()` at 7403–7415 clears a token and detaches on non-shutdown stops. A token only stops a future loop iteration; it cannot interrupt a call already in progress. OnExit calls the same stop function (3072) and immediately returns if the token was cleared previously, potentially leaving the previous detached worker unjoined when services are deleted.

**Next:** owned stop-token worker, cancellable or bounded operations, tracked thread lifetime, and shutdown barrier before deleting its dependencies. Test logout/login, repeated preset sync, language rebuild, shutdown while the callback is blocked, and absent networking plugin.

### A-06 — Medium/high: job-worker shutdown and initialization waits need bounded ownership

**Confidence: high for control-flow findings; exact impact depends on job behavior and Boost thread configuration.**

- `Jobs/BoostThreadWorker.cpp:94–121`: destructor attempts a timed idle wait and timed join, logs failure, then returns. Worker captures `this`; timeout does not by itself make run-loop state safe after destruction. Review other worker implementations and lifetime tokens.
- `BackgroundSlicingProcess.cpp:330–340, 511–561`: worker initializes before publishing IDLE; top-level exception logging does not publish failure. `start()` waits for IDLE without a failure branch or timeout.

**Partial patch:** slicing-worker C++ exceptions that escape initialization or finalization now publish EXITED and notify waiting callers; startup failure joins the exited worker and reports an error. Ordinary slicing errors retain the existing completion event. Application-level startup fault injection and the separate BoostThreadWorker shutdown path remain outstanding. Do not simply detach or shorten timeouts.

### A-07 — Medium: WebKit readiness watchdog cannot observe a stalled GUI event loop

**Confidence: high for limitation; not evidence that WebKit causes a freeze.**

`Widgets/WebViewWatcher.hpp:96` uses wxTimer and `WebViewWatcher.cpp:180–226` resets the timeout when timer delivery is substantially late. This can be appropriate for hidden windows/suspend, but the watchdog is not independent of the same GUI event loop being measured. `Widgets/WebView.cpp` makes synchronous native creation and script handler registration calls; its nested event processing requires careful lifetime guards.

**Next:** collect independent GUI responsiveness samples/stack traces, correlate with the narrow local trace. Compare Home/Device disabled or initialized, fresh/existing test profile, and package/runtime differences. Keep existing graphics defaults until evidence identifies the failing boundary.

### A-08 — Medium: synchronous startup/plugin/graphics work

**Confidence: code paths verified, attribution unknown.**

- `src/BambuStudio.cpp:1725–1749`: CLI forces the GTK backend to X11 and sets a default WebKit compositing switch. Those are current behavior, not remediation.
- `GUI_App.cpp:3779–3835, 4101–4198`: startup initializes network services/loads presets; optional native binary plugin operations include dlopen and agent start. Internal plugin source is not available in this checkout.
- `GUI_App.cpp::load_gl_resources_deferred`, `OpenGLManager.cpp:362–485` and `GLCanvas3D.cpp::set_current` (context usage): multiple stages require rendering/driver calls and an appropriate current GL context.
- `PresetBundle.cpp:6870–7080`: parallel preset loading includes dependency-cycle detection and a serialized commit, a positive existing design. Check exceptionally large or corrupt preset collections independently.

**Next:** cold/warm startup stage measurements and target-hardware fault isolation. A/B renderer flags are experiments, not default changes. Do not attribute slow startup to the GPU, WebKit, or the plugin without observing a failing stage.

### A-09 — Medium: validation gap between slicing correctness and desktop responsiveness

**Confidence: verified build configuration.**

`CMakeLists.txt:125, 894` defines native tests off by default; existing tests cover substantial slicing/preset behavior and web flows. The DeviceWeb package provides build/lint/Playwright commands, but the full native UI/hang/shutdown test matrix has not been executed here. A passing slicer test suite is not evidence of desktop responsiveness.

**Next:** build a debug-symbol Linux binary; run native CTest and existing web test suites; add startup, model import, tab switching, arrange, cancel/restart, shutdown and G-code output regression cases. Run repeated tests with timeout/fault injection on an isolated target environment. Capture hangs before termination.

## Positive patterns worth preserving

- Native profiling already separates preset, main-frame, WebView and OpenGL phases.
- Preset loading contains explicit dependency-cycle detection, not merely blind parallel waits.
- Config save (`AppConfig.cpp:839`) enforces main-thread use and uses a PID-specific intermediate file before replacement.
- Some detached work, e.g. `MainFrame::FileHistory::LoadThumbnailsAsync`, explicitly uses shared cancellation state and checks lifetime before publishing; not every detach indicates a defect.
- DeviceWeb effects examined in LiveView and print-queue code clean up registered intervals/event listeners. They still need performance and lifecycle testing as a whole.
- Existing G-code/format/geometry tests and the original slicer algorithms should remain intact.

## Test and deployment strategy

| Priority | Test | Pass condition |
|---|---|---|
| 1 | Isolated build and repeated fresh/warm launches | Interactive native UI; trace contains complete startup stages |
| 2 | Model import failure, malformed filename, unavailable plugin, cancellation | Worker completion always observed; no indefinite poll; no profile modification |
| 3 | Deterministic slicing cancellation and immediate second slice | No overlapping ownership or stale events/output; no use-after-free |
| 4 | Close/logout/reopen while work is blocked | All owned workers terminate before their dependencies are destroyed |
| 5 | Native UI callbacks (throw/cancel/recreate) | Every callback has a terminal transition; no worker wait or dangling capture |
| 6 | Home/Prepare/Preview/Device and complex scenes | Responsiveness and memory stable across repeated interaction |
| 7 | Reference model G-code output and presets | Same expected slice geometry, filament mapping, estimates and output; no printer commands during testing |

**Executed here:** source inventories/scans, targeted code inspection, `test_perf_trace.py`, `test_launch.py`, `test_download_progress.py`, and whitespace checks. The original three targeted tests passed. Added `test_slicing_worker_sync.py` (25 repeated runs of the production synchronization helpers); all four standalone tests passed. No full application build, linked wxGTK/WebKit test, real printer connection, TSan/ASan run, or target-hardware reproduction has been completed. The inspection environment lacks a configured GUI build toolchain and runtime. Do not call the production application fixed yet.

**Next engineering milestone:** establish a reproducible Ubuntu/Flatpak build/test environment, validate A-01/A-04 in the linked application and measure cancellation latency with representative models. The Boost Voronoi construction in `Geometry/Voronoi.cpp` has cancellation checks before and after an indivisible library call; a delayed cancellation there must not cause overlapping print access. Optimize cancellation checkpoints only where measured and keep geometry regression tests intact. Continue A-05/A-06 ownership audit and use stack traces and stage measurements to prioritize platform-specific changes. Keep the released installation untouched.
