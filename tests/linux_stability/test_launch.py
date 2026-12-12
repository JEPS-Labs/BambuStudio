#!/usr/bin/env python3
"""Validate isolation with a dummy executable, never a real printer application."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCH = ROOT / "scripts/linux_stability_launch.sh"


def main():
    if os.geteuid() == 0:
        print("SKIP: launcher intentionally rejects root")
        return
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp, "home")
        home.mkdir()
        original = home / ".config" / "BambuStudio"
        original.mkdir(parents=True)
        sentinel = original / "preserve"
        sentinel.write_text("unchanged")
        dummy = Path(tmp, "dev-bambu-studio")
        dummy.write_text(
            '#!/usr/bin/env python3\n'
            'import os, sys, json\n'
            'keys = ["HOME","XDG_CONFIG_HOME","XDG_CACHE_HOME","XDG_DATA_HOME",'
            '"XDG_STATE_HOME","BAMBU_STABILITY_TRACE","WEBKIT_DISABLE_DMABUF_RENDERER",'
            '"LIBGL_ALWAYS_SOFTWARE"]\n'
            'print(json.dumps({"env":{k:os.environ.get(k) for k in keys},"args":sys.argv[1:]}),'
            'file=sys.stderr)\n'
        )
        dummy.chmod(0o700)
        env = os.environ.copy()
        env.update(HOME=str(home), WEBKIT_DISABLE_DMABUF_RENDERER="inherited",
                   LIBGL_ALWAYS_SOFTWARE="inherited")
        runs = set()
        for mode in ("baseline", "no-dmabuf", "software-gl"):
            result = subprocess.run(["bash", LAUNCH, dummy, mode], env=env,
                                    text=True, capture_output=True, check=True)
            directory = Path(next(line.split(": ", 1)[1] for line in result.stdout.splitlines()
                                  if line.startswith("Isolated run directory: ")))
            assert directory not in runs
            runs.add(directory)
            assert directory.is_relative_to(home / ".local/share/bambu-stability")
            data = json.loads((directory / "stderr.log").read_text())
            assert data["args"] == ["--datadir", str(directory / "profile")]
            expected = {"HOME": "home", "XDG_CONFIG_HOME": "config", "XDG_CACHE_HOME": "cache",
                        "XDG_DATA_HOME": "data", "XDG_STATE_HOME": "state"}
            for key, suffix in expected.items():
                assert data["env"][key] == str(directory / suffix)
            assert data["env"]["BAMBU_STABILITY_TRACE"] == "1"
            assert data["env"]["WEBKIT_DISABLE_DMABUF_RENDERER"] == ("1" if mode == "no-dmabuf" else None)
            assert data["env"]["LIBGL_ALWAYS_SOFTWARE"] == ("1" if mode == "software-gl" else None)
            assert sentinel.read_text() == "unchanged"
            assert directory.stat().st_mode & 0o077 == 0
        result = subprocess.run(["bash", LAUNCH, dummy, "invalid"], env=env, capture_output=True)
        assert result.returncode == 2
        result = subprocess.run(["bash", LAUNCH, "/usr/bin/true"], env=env, capture_output=True)
        assert result.returncode == 2
    print("PASS: isolated profiles/caches, private log directories, test modes, original config untouched")


if __name__ == "__main__":
    main()
