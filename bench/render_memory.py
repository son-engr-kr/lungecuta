"""What a render takes of the machine's memory, and how long, by how many comp frames it makes at once.

Usage: uv run python bench/render_memory.py PROJECT COMP[:WORKERS]...

Every render (`web-h264`, the picture made anew) is a process of its own. `/usr/bin/time -l` says the most
memory it had ("peak memory footprint"; what ffmpeg takes beside it is not in it) and `vm_stat` what the
machine wrote to its swap meanwhile. `said` is what `compose.holding` says the comp's heaviest frame takes;
without WORKERS a render makes as many at once as it does by default. Renders of one comp are checked to
have the same decoded picture.
"""
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

from lungecuta.comp import load_comp, resolve
from lungecuta.compose import holding
from lungecuta.media import Project
from lungecuta.tools import tool


def swapped() -> float:
    """What has been written to swap since the machine started, in GB."""
    said = subprocess.run(["vm_stat"], capture_output=True, text=True, check=True).stdout
    return int(re.search(r"page size of (\d+)", said)[1]) * int(re.search(r"Swapouts:\s+(\d+)", said)[1]) / 1e9


def picture(file: Path) -> str:
    """The MD5 of the decoded frames."""
    digest = hashlib.md5()
    with subprocess.Popen([tool("ffmpeg"), "-v", "error", "-i", str(file), "-map", "0:v:0", "-f", "rawvideo", "-"],
                          stdout=subprocess.PIPE) as decoded:
        while block := decoded.stdout.read(1 << 24):
            digest.update(block)
    assert decoded.returncode == 0
    return digest.hexdigest()


project = Project.load(Path(sys.argv[1]))
out = project.directory / "cache" / "lungecuta" / "render" / "bench.mp4"
seen: dict[str, str] = {}
for job in sys.argv[2:]:
    comp, _, workers = job.partition(":")
    resolved = resolve(project, load_comp(project, comp))
    command = ["render", comp, "--project", str(project.directory), "--preset", "web-h264", "--again", "--out", str(out)]
    before, began = swapped(), time.perf_counter()
    done = subprocess.run(["/usr/bin/time", "-l", sys.executable, "-c", "from lungecuta.cli import main; main()", *command,
                           *(["--workers", workers] if workers else [])], capture_output=True, text=True)
    took = time.perf_counter() - began
    assert done.returncode == 0, done.stderr[-2000:]
    md5 = picture(out)
    assert seen.setdefault(comp, md5) == md5, f"{job} made another picture"
    print(json.dumps({"comp": comp, "at_once": workers or "default", "seconds": round(took, 1),
                      "peak_gb": round(int(re.search(r"(\d+)\s+peak memory footprint", done.stderr)[1]) / 1e9, 1),
                      "swapped_gb": round(swapped() - before, 1), "frames": json.loads(done.stdout)["frames"],
                      "said_gb": round(max(map(holding(project, resolved), range(resolved.end))) / 1e9, 2)}), flush=True)
    out.unlink()
    out.with_name(out.name + ".manifest.json").unlink()
