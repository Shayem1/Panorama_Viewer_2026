"""End-to-end test of hugin_engine._child_peak_mb against a real nona run."""
import os, subprocess, sys, threading
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from pano_tiler import hugin_engine as he


def main():
    # point at an equirectangular source; default is a sample sitting at the repo root
    src = sys.argv[1] if len(sys.argv) > 1 \
        else os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'Medium sized panorama.JPG')
    workdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'probe_watch_tmp')
    os.makedirs(workdir, exist_ok=True)

    F = he.face_px(he.Image.open(src).size[0])
    pto_path = os.path.join(workdir, 'cubic.pto')
    with open(pto_path, 'w', encoding='utf-8') as fh:
        fh.write(he.build_pto(os.path.abspath(src), F))

    env = dict(os.environ)
    env['PATH'] = os.pathsep.join(he.DLL_DIRS + [env.get('PATH', '')])
    proc = subprocess.Popen([he.NONA_EXE, '-d', '-o', 'face', pto_path], cwd=workdir,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    result = {}

    def poller():
        try:
            result['peak'] = he._child_peak_mb(proc.pid)
        except Exception as e:
            result['error'] = repr(e)

    th = threading.Thread(target=poller, daemon=True)
    th.start()
    for line in iter(proc.stdout.readline, b''):
        pass
    proc.wait(timeout=300)
    th.join(timeout=15)
    print("nona rc:", proc.returncode, flush=True)
    if 'peak' in result:
        print("child peak MB: %.1f" % result['peak'], flush=True)
    else:
        print("watcher error or still running:", result.get('error', "no value yet"), flush=True)


if __name__ == '__main__':
    main()
