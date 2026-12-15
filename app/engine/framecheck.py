"""Verify frame count before reusing a single encoded shot."""
import subprocess

def _has_frames(path, n):
    try:
        r = subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=nb_frames',
                            '-of','csv=p=0',path], timeout=8, capture_output=True, text=True)
        return r.returncode == 0 and int(r.stdout.strip()) == n
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return False
