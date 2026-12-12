# Linux stability audit — 2.9.2.65

## Scope and baseline

- Upstream tag: `v02.09.02.65`, commit `7aff212e8ab491fb29065973e65de5e5fe0918b8`.
- The Flathub packaging manifest at commit `337f0327e57bdbb2cb6793200c70afbbeeef7fea` pins that exact commit and GNOME Platform 51; confirm the deployed package's revision before declaring a reproduction exact.
- The source inventory contains 12,478 tracked paths, including 886 desktop GUI paths, 722 embedded DeviceWeb paths, 89 GUI utility/networking paths, 545 slicing engine paths, 209 test paths, and other source/dependencies/resources. These are path counts, not a completed line-by-line audit.
- Goal: isolate and fix Linux startup hangs, UI freezes, and crashes without changing the released build or sending diagnostic print jobs. Preserve slicing behavior and profile compatibility.

## Initial findings (source inspection, not yet causal)

| Area | Source / finding | Status |
|---|---|---|
| Linux initialization | `src/BambuStudio.cpp`: forces GDK X11 and defaults WebKit compositing off before XInitThreads | Existing behavior; a generic X11/compositing workaround is not a new fix |
| Flatpak launch | Flathub entrypoint disables WebKit DMA-BUF when NVIDIA extension is detected; AMD/Intel are not covered by that rule | A/B hypothesis only |
| Splash | `GUI_App.cpp`: weak-reference guard after wxYield protects a dismissed splash screen (upstream c328d99) | Already present |
| Linux file handoff | `InstanceCheck.cpp`: D-Bus path uses valid slash-separated segments (upstream b3a27f6) | Already present |
| OpenGL | `GUI_App.cpp`: startup has separate deferred canvas, GL context, first-frame and thaw markers | Trace to identify incomplete stage |
| WebKit | `Widgets/WebView.cpp`: native creation, script handler setup and nested event loop are distinct potentially blocking steps | More precise tracing added |
| Public logs | `GUI_App.cpp::s_get_log_enc_opts`: public builds use AES-CBC logging; existing PerfTrace logs may be inaccessible or buffered | Opt-in, stage-only local stderr trace added |
| Printer connectivity | README and `NetworkAgent.cpp`: optional binary networking plugin is not fully available as open source | Isolate plugin contribution; do not claim full-source visibility into proprietary code |
| Slicing | `BackgroundSlicingProcess.cpp`, `PlaterWorker.cpp`, `src/libslic3r` | Pending targeted responsiveness audit |
| Cross-thread GUI access | Upstream master 58a3638 fixes worker-thread UI changes in LAN IP/access-code handling; it is not evidence of the reported Linux freeze | Evaluate against reproduction; do not indiscriminately merge unrelated changes |

## First diagnostic changes

- `BAMBU_STABILITY_TRACE=1` mirrors narrowly scoped startup stage names and elapsed time to stderr on Linux. It is off by default. Filename-bearing non-startup labels are excluded; extra label fields are discarded. Ordinary logging remains in place.
- Trace entry and return around Linux Xlib initialization, native WebView creation, and WebView message handler registration. An entry without a return is a useful localization signal, not proof of causation.
- `scripts/linux_stability_launch.sh` starts a *distinct development binary or AppImage* with a new private HOME, XDG directories and explicit data directory per run. Run one diagnostic instance at a time; keep the regular installation separate. This is profile isolation, not a security sandbox. The desktop session and display are shared, so a compositor-level hang could still affect the desktop.
- The script retains the vendor renderer behavior for the baseline and changes only one extra rendering switch per comparison. No source renderer setting or slicing algorithm has been changed.

## Validation completed

```sh
python3 tests/linux_stability/test_perf_trace.py
python3 tests/linux_stability/test_launch.py
bash -n scripts/linux_stability_launch.sh
git diff --check
```

The trace test compiles the actual C++ source against repository headers using a stub ordinary logging sink, checks stderr opt-in and ordering, and confirms excluded labels and disabled scopes stay out. The launcher test uses a dummy executable; it does not launch Bambu Studio or touch a printer. A complete application build and Linux GUI tests are **pending**.

## Build and runtime plan

1. Use an isolated Ubuntu 24.04 build machine or runner with the dependencies required by upstream's `BuildLinux.sh`. The upstream script requires at least 10 GiB available RAM and 10 GiB free disk; allocate additional disk for compilation and package artifacts. Build dependencies separately and cache them across iterations. Do not install or replace anything on the normal desktop during this phase.
2. Produce a distinct, symbol-enabled release diagnostic build (e.g. RelWithDebInfo) and retain the matching debug symbols. Prefer the same Flatpak GNOME Runtime 51 packaging for an exact reproduction; a native AppImage is an additional controlled comparison, not identical to Flatpak.
3. Launch one diagnostic build at a time, with no printer account signed in or live print jobs. Example for a separately built native executable/AppImage:

   ```sh
   bash scripts/linux_stability_launch.sh /absolute/path/to/dev-bambu-studio baseline
   bash scripts/linux_stability_launch.sh /absolute/path/to/dev-bambu-studio no-dmabuf
   bash scripts/linux_stability_launch.sh /absolute/path/to/dev-bambu-studio software-gl
   ```

   Close each diagnostic instance before launching the next. A fresh isolated profile may mask an issue triggered by existing preferences; later use a sanitized copy of the relevant test preferences, never write into the released application's profile. Keep raw stderr private; share only reviewed lines matching `[bambu-stability]`.

4. Reproduce repeated clean starts, opening a 3MF, switching Home/Prepare/Preview/Device, interacting with tooltips, arranging/rotating parts, slicing, exporting, and closing. Measure time to an interactive UI, incomplete trace stage, crashes and freezes.
5. Capture symbolized thread backtraces for a frozen diagnostic process only. Examine synchronous main-thread calls, worker joins/locks, nested GUI event loops, WebKit responsiveness, GL driver behavior, dependency/runtime version differences, and networking plugin contribution. Investigate the highest-signal failure before changing behavior.
6. Write a focused regression test for each confirmed defect, patch the smallest responsible code path, rebuild and repeat the matrix. Compare generated G-code and preset behavior with the unchanged release on representative projects; no live printer tests until the isolated build is stable.

## Completion criteria

- Source-level review and runtime evidence for each observed failure mode.
- GUI stability verified on the target Linux hardware using repeated workflows, not simply on a build host.
- No regression in import, slicing, saving, exporting, and printer-profile handling.
- Separate development distribution and rollback path; the production installation remains unchanged.

This is the initial audit and instrumentation checkpoint, not a confirmed fix or a completed full-application review.
