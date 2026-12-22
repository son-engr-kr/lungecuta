"""macOS's frameworks from many threads at once, as a render's workers reach them."""
import subprocess
import sys


def test_workers_starting_together_all_find_what_they_need():
    """In a new process, where nothing has been looked up yet: PyObjC breaks when two
    threads ask for one name first at the same moment."""
    script = """
import threading, numpy as np
from concurrent.futures import ThreadPoolExecutor
from lungecuta import color, flow, mattes
from lungecuta.project import DEFAULT_COLOR as c
fold = flow.Fold(color.cpu_processor(c.config, c.working, c.linear), color.cpu_processor(c.config, c.linear, c.working))
start = threading.Barrier(12)
codes = np.random.default_rng(0).random((72, 128, 3)).astype(np.float32)
def work(k):
    start.wait()
    if k % 2:
        return next(flow.between(codes, codes[::-1].copy(), [0.5], fold))
    return mattes.find("subject" if k % 4 else "person", codes)
with ThreadPoolExecutor(12) as pool:
    done = [f.result() for f in [pool.submit(work, k) for k in range(12)]]
assert all(np.abs(done[1] - other).max() <= 2 ** -10 for other in done[3::2])  # a half float's step
print(len(done))
"""
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout.strip() == "12", done.stderr[-2000:]
