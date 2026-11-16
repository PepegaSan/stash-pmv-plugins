"""Exercise the real Pepega UI and decoder with synthetic media and a local Stash fixture."""
import array
import json
import math
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright, expect

sys.stdout.reconfigure(encoding='utf-8')
root = pathlib.Path(__file__).resolve().parents[1]
app = root / 'plugins' / 'pepega-pmvGenerator' / 'app'
(root / '.test-data').mkdir(exist_ok=True)
data = pathlib.Path(tempfile.mkdtemp(prefix='pepega-', dir=root / '.test-data'))
background = Image.new('RGB', (320, 180), '#444444')
draw = ImageDraw.Draw(background)
for x in range(0, 320, 8):
    for y in range(0, 180, 8):
        draw.rectangle((x, y, x+3, y+3), fill=(80+(x%20), 80+(y%20), 80))
background.save(data / 'background.png')
block = Image.new('RGB', (80, 80), 'white')
draw = ImageDraw.Draw(block)
for x in range(0, 80, 8):
    for y in range(0, 80, 8):
        draw.rectangle((x, y, x+3, y+3), fill='#ff5544')
block.save(data / 'block.png')
for name, period in [('slow', 2), ('beat', 1), ('fast', 0.5)]:
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                    '-loop', '1', '-framerate', '60', '-i', str(data/'background.png'),
                    '-loop', '1', '-framerate', '60', '-i', str(data/'block.png'),
                    '-filter_complex', f'[0:v][1:v]overlay=x=120+90*sin(2*PI*t/{period}):y=50:shortest=1',
                    '-t', '12', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(data/f'{name}.mp4')], check=True)
samples = array.array('h')
for i in range(44100*30):
    t = i/44100
    samples.append(int(18000 * math.exp(-((t % 0.5)*28)) * math.sin(2*math.pi*110*t)))
with wave.open(str(data/'song.wav'), 'wb') as out:
    out.setparams((1, 2, 44100, 0, 'NONE', 'not compressed'))
    out.writeframes(samples.tobytes())

preview_requests = []
queries = []
media_requests = []
scenes = [dict(id=str(i), title=f'Fixture {i}', interactive=False, performers=[], tags=[], scene_markers=[],
               paths=dict(stream=f'/media/{i}.mp4', preview='/should-not-fetch-preview', sprite=None, vtt=None),
               files=[dict(width=320, height=180, duration=12, basename=f'fixture-{i}.mp4')]) for i in range(1, 19)]

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(app), **kwargs)

    def log_message(self, *args):
        pass

    def json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
        query, variables = body.get('query', ''), body.get('variables') or {}
        queries.append(query)
        items = scenes
        ids = variables.get('ids')
        if ids:
            items = [s for s in scenes if s['id'] in ids][::-1]
        functions = {
            'findScenes': {'count': len(items), 'scenes': items},
            'findImages': {'count': 0, 'images': []},
            'findSceneMarkers': {'count': 0, 'scene_markers': []},
            'findTags': {'count': 0, 'tags': []},
            'findPerformers': {'count': 0, 'performers': []},
            'findFolders': {'count': 0, 'folders': []},
            'configuration': {'interface': {'language': 'de'}, 'plugins': {}, 'general': {'previewSegments': 12, 'previewSegmentDuration': 0.75, 'previewExcludeStart': '0', 'previewExcludeEnd': '0'}},
            'stats': {'scene_count': 18, 'image_count': 0, 'performer_count': 0, 'tag_count': 0},
            'allPlugins': [], '__type': {'fields': []},
        }
        result = {k: v for k, v in functions.items() if re.search(r'\b'+k+r'\b', query)}
        for alias, field in re.findall(r'(\w+)\s*:\s*(\w+)\s*(?:\(|\{)', query):
            if field in functions:
                result[alias] = functions[field]
        self.json({'data': result})

    def do_GET(self):
        if self.path.startswith('/should-not-fetch-preview'):
            preview_requests.append(self.path)
            self.send_error(404)
            return
        if self.path.startswith('/media/'):
            media_requests.append(self.path)
            number = int(re.search(r'/media/(\d+)', self.path)[1])
            name = ['beat', 'slow', 'fast'][(number-1) % 3]
            payload = (data/f'{name}.mp4').read_bytes()
            start, end = 0, len(payload)-1
            match = re.match(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
            if match:
                start = int(match[1])
                end = min(end, int(match[2])) if match[2] else end
            time.sleep(0.08)  # Non-zero media latency, independent of the browser cache.
            self.send_response(206 if match else 200)
            self.send_header('Content-Type', 'video/mp4')
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(end-start+1))
            if match:
                self.send_header('Content-Range', f'bytes {start}-{end}/{len(payload)}')
            self.end_headers()
            try:
                self.wfile.write(payload[start:end+1])
            except ConnectionError:
                pass
            return
        if self.path.startswith('/js/views/pmvgen.js'):
            # Test-only exports; the installed plugin exposes no extra API.
            payload = ((app/'js/views/pmvgen.js').read_text(encoding='utf-8') + '\nexport { Generator };').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        super().do_GET()

server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
origin = f'http://127.0.0.1:{server.server_port}'
errors = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True, args=['--autoplay-policy=no-user-gesture-required'])
        for pace, beat, throttle in [(True, False, False), (False, True, False), (True, True, False), (True, True, True)]:
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            settings = dict(paceMatch=pace, beatSync=beat, bestSpots=False, cleanCuts=False, smartCrop=False, matchCut=False,
                            record=False, minBeats=1, maxBeats=2, skipHead=1, skipTail=1, variety=True, soft=False,
                            layouts=dict(full=True, kaleido=False, duo=False, trim=False, tri=False, quad=False),
                            fx={k:False for k in ['flash','zoom','shake','glitch','stutter','hue','rgb','echo','tunnel','invert','whip','zoomin','speed','voice','vhs','strobe','text','kenburns','lines']})
            page.add_init_script(f"localStorage.setItem('stashui.lang', 'de'); localStorage.setItem('stashui.pmvgen', {json.dumps(json.dumps(settings))});")
            if throttle:
                # Simulate sparse decoded frames at 2x. At 1x callbacks work normally.
                page.add_init_script("""(() => {
                  const proto = HTMLVideoElement.prototype;
                  const request = proto.requestVideoFrameCallback;
                  const cancel = proto.cancelVideoFrameCallback;
                  const pending = new Map(), delivered = new WeakMap();
                  let next = 100000;
                  window.normalPreparedFrames = 0;
                  proto.requestVideoFrameCallback = function(fn) {
                    const id = ++next, video = this;
                    const frame = (now, meta) => {
                      if (!pending.has(id)) return;
                      if (video.playbackRate > 1.5 && meta.mediaTime >= (delivered.get(video) || 0) && meta.mediaTime - (delivered.get(video) || 0) < 0.09) {
                        pending.set(id, request.call(video, frame));
                        return;
                      }
                      pending.delete(id);
                      delivered.set(video, meta.mediaTime);
                      const g = document.querySelector('.kb-pmvg-stage')?.pmvGen?.();
                      if (video.playbackRate === 1 && video.dataset.key && !g?.groups.some(m => m?.el === video)) window.normalPreparedFrames++;
                      fn(now, meta);
                    };
                    pending.set(id, request.call(video, frame));
                    return id;
                  };
                  proto.cancelVideoFrameCallback = function(id) {
                    if (pending.has(id)) cancel.call(this, pending.get(id));
                    pending.delete(id);
                  };
                })();""")
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(origin, wait_until='networkidle')
            awaitable = """async () => {
              const { Generator } = await import('./js/views/pmvgen.js');
              const prepare = Generator.prototype.prepareFrom;
              window.preparedClips = [];
              Generator.prototype.prepareFrom = async function(...args) {
                const clip = await prepare.apply(this, args);
                window.preparedClips.push({ speed: clip.speed, tempo: clip.tempo });
                return clip;
              };
            }"""
            page.evaluate(awaitable)
            expect(page.locator('[data-start]')).to_be_visible()
            page.locator('[data-file]').set_input_files(str(data/'song.wav'))
            expect(page.locator('[data-start]')).to_be_enabled(timeout=30000)
            page.locator('[data-start]').click()
            page.wait_for_function("document.querySelector('.kb-pmvg-stage')?.pmvLog?.().filter(e => e.type === 'cut').length >= 8", timeout=45000)
            result = page.evaluate("""() => {
              const g = document.querySelector('.kb-pmvg-stage').pmvGen();
              const clips = window.preparedClips;
              return { cuts: g.log.filter(e => e.type === 'cut').length, shown: g.shown.size,
                       measured: clips.filter(m => m.speed != null).length,
                       synced: clips.filter(m => m.tempo != null).length, normalPreparedFrames: window.normalPreparedFrames || 0,
                       failures: g.failed || [], ready: g.ready.length };
            }""")
            print(json.dumps({'pace': pace, 'beat': beat, 'throttled': throttle, **result}), flush=True)
            assert result['shown'] >= 5, result
            assert not result['failures'], result
            if pace:
                assert result['measured'] > 0, result
            if beat:
                assert result['synced'] > 0, result
            if throttle:
                assert page.evaluate('window.normalPreparedFrames') >= 30, 'Sparse sampling must retry at normal speed'
            page.screenshot(path=str(data/f'pace-{pace}-beat-{beat}-throttle-{throttle}.png'))
            page.close()
        assert not preview_requests, preview_requests
        assert not any('previewSegments' in q for q in queries), 'Direct mode must not query preview settings'
        assert not errors, errors
        browser.close()
    print('BROWSER PASS: both modes separately/together, direct measurements, beat fits, variety, delayed media, sparse-frame retry, no preview decoding')
    print('Test artifacts:', data)
finally:
    server.shutdown()
    server.server_close()
