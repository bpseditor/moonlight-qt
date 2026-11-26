#!/usr/bin/env python3
"""Streaming profile for AMD Vega 8 on XFCE/X11: 1080p60 over a VPN."""
import argparse
import fcntl
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]


def compositor_value():
    result = subprocess.run(
        ['xfconf-query', '-c', 'xfwm4', '-p', '/general/use_compositing'],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def set_compositor(value):
    subprocess.run(
        ['xfconf-query', '-c', 'xfwm4', '-p', '/general/use_compositing', '-s', value],
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True, help='Streaming host name or IP address')
    parser.add_argument('--app', default='Desktop')
    parser.add_argument('--bitrate', type=int, default=10000, help='Kbit/s; default: 10000')
    parser.add_argument('--codec', choices=['HEVC', 'H.264'], default='H.264')
    parser.add_argument('--keep-compositor', action='store_true', help='Leave XFCE composition enabled for comparison')
    parser.add_argument('--mouse-smoothing', type=int, choices=range(0, 13), default=4, metavar='0..12', help='Relative mouse smoothing window in ms; 0 disables')
    parser.add_argument('--check', action='store_true', help='Print the launch profile without starting a stream or changing XFCE')
    args = parser.parse_args()
    if not 500 <= args.bitrate <= 500000:
        parser.error('--bitrate must be between 500 and 500000 Kbit/s')
    binary = ROOT / 'app/moonlight'
    command = [
        str(binary), 'stream', args.host, args.app,
        '--1080', '--fps', '60', '--bitrate', str(args.bitrate),
        '--packet-size', '1200', '--video-codec', args.codec,
        '--video-decoder', 'hardware', '--display-mode', 'fullscreen',
        '--no-vsync', '--no-frame-pacing', '--no-hdr', '--no-yuv444',
        '--performance-overlay',
    ]
    env = os.environ.copy()
    env.update({
        'LIBVA_DRIVER_NAME': 'radeonsi',
        'FORCE_VAAPI': '1',
        'MOONLIGHT_MOUSE_SMOOTHING_MS': str(args.mouse_smoothing),
        'SDL_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR': '1',
    })
    print('Vega 8 / X11: 1920x1080 at 60 FPS, hardware decode,', args.codec, flush=True)
    print('Bitrate:', args.bitrate, 'Kbit/s; video packets: 1200 bytes', flush=True)
    print('Relative mouse smoothing:', args.mouse_smoothing, 'ms', flush=True)
    print(shlex.join(command), flush=True)
    if args.check:
        return 0
    if env.get('XDG_SESSION_TYPE') != 'x11':
        parser.error('This profile requires an X11 session')
    if not os.access(binary, os.X_OK):
        parser.error('Build app/moonlight first')

    # Do not let two profile instances restore each other's compositor state.
    cache = Path(env.get('XDG_CACHE_HOME', str(Path.home() / '.cache'))) / 'moonlight-vega8'
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (cache / 'session.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error('This streaming profile is already running')
        log = cache / datetime.now().strftime('stream-%Y%m%d-%H%M%S.log')
        process = None
        previous_compositor = None
        old_handlers = {}

        def stop(signum, _frame):
            if process is not None:
                process.send_signal(signum)
            else:
                raise KeyboardInterrupt

        try:
            for signum in (signal.SIGINT, signal.SIGTERM):
                old_handlers[signum] = signal.signal(signum, stop)
            if not args.keep_compositor:
                previous_compositor = compositor_value()
                if previous_compositor == 'true':
                    set_compositor('false')
            print('Session log:', log, flush=True)
            with log.open('w') as output:
                output.write(shlex.join(command) + '\n')
                output.flush()
                # Give the child its own signal group: a terminal Ctrl+C must not
                # reach Moonlight both directly and through our forwarding handler.
                process = subprocess.Popen(command, env=env, stdout=output,
                                           stderr=subprocess.STDOUT, start_new_session=True)
                return process.wait()
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            if previous_compositor == 'true':
                try:
                    set_compositor('true')
                except (OSError, subprocess.CalledProcessError) as error:
                    print('Could not restore XFCE compositor:', error, file=sys.stderr)
            for signum, handler in old_handlers.items():
                signal.signal(signum, handler)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
