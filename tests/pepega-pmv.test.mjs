import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import { captureFrames, enoughMotionFrames } from '../plugins/pepega-pmvGenerator/app/js/motion-capture.js';

// Run the actual generator methods without creating a player or importing its UI.
const source = await readFile(new URL('../plugins/pepega-pmvGenerator/app/js/views/pmvgen.js', import.meta.url), 'utf8');
function declaration(prefix) {
  const from = source.indexOf(prefix);
  assert.ok(from >= 0, prefix);
  return source.slice(from, source.indexOf('\n}', from) + 2);
}
function generator(context = {}) {
  return vm.runInNewContext(`${declaration('function seededShuffle(')}\n(${declaration('class Generator {')})`, { ...context });
}

class Video extends EventTarget {
  currentTime = 0;
  playbackRate = 1;
  videoWidth = 320;
  videoHeight = 180;
  callbacks = new Map();
  next = 0;
  paused = true;
  requestVideoFrameCallback(fn) { const id = ++this.next; this.callbacks.set(id, fn); return id; }
  cancelVideoFrameCallback(id) { this.callbacks.delete(id); }
  play() { this.paused = false; return Promise.resolve(); }
  pause() { this.paused = true; }
  frame(t) {
    this.currentTime = t;
    const callbacks = [...this.callbacks.values()];
    this.callbacks.clear();
    callbacks.forEach(fn => fn(0, { mediaTime: t }));
  }
}

test('a stalled capture cancels callbacks before the clip is reused', async () => {
  const video = new Video();
  let measured = 0;
  const frames = await captureFrames(video, 1.8, 2, () => { measured++; return { gray: [1] }; }, 10);
  assert.equal(frames.length, 0);
  assert.equal(video.callbacks.size, 0);
  video.frame(0.5);
  assert.equal(measured, 0);
  assert.equal(video.playbackRate, 1);
  assert.equal(video.paused, true);
});

test('decoder error and source changes finish captures promptly', async () => {
  for (const event of ['error', 'emptied']) {
    const video = new Video();
    const job = captureFrames(video, 1.8, 2, () => ({ gray: [1] }));
    await Promise.resolve();
    video.dispatchEvent(new Event(event));
    await job;
    assert.equal(video.callbacks.size, 0);
    assert.equal(video.paused, true);
  }
});

test('frame capture finishes and identifies insufficient rhythm samples', async () => {
  const video = new Video();
  const job = captureFrames(video, 1.8, 2, () => ({ gray: [1] }));
  for (let i = 0; i <= 60; i++) {
    video.frame(i / 30);
    await new Promise(resolve => setImmediate(resolve));
  }
  const frames = await job;
  assert.equal(enoughMotionFrames(frames), true);
  assert.equal(enoughMotionFrames(frames.slice(0, 20)), false);
  assert.equal(video.callbacks.size, 0);
});

test('parallel preparations reserve sources before selecting the next one', async () => {
  const G = generator();
  const g = Object.create(G.prototype);
  Object.assign(g, { S: { paceMatch: false }, sourceQueue: Promise.resolve(), prepKeys: [], ready: [], used: new Set() });
  const sources = ['a', 'b', 'c'].map(key => ({ key }));
  g.nextSource = async () => sources.find(s => !g.isRecent(s));
  g.prepareFrom = async s => { await new Promise(resolve => setTimeout(resolve, 10)); return s; };
  g.noteFail = (_, e) => { throw e; };
  const prepared = await Promise.all([g.prepareOne(), g.prepareOne(), g.prepareOne()]);
  assert.deepEqual(prepared.map(s => s.key), ['a', 'b', 'c']);
  assert.equal(g.prepKeys.length, 0);
});

test('shape selection advances through the shuffled page', async () => {
  const G = generator();
  const g = Object.create(G.prototype);
  Object.assign(g, { S: { variety: true }, prepKeys: [], ready: [], used: new Set(), recent: [] });
  const P = { sources: ['a', 'b', 'c'].map(key => ({ key, w: 320, h: 180 })), srcIdx: 0 };
  const selected = [];
  for (let i = 0; i < 3; i++) selected.push((await g.nextFrom(P, 0, 'landscape')).key);
  assert.deepEqual(selected, ['a', 'b', 'c']);
  assert.equal(P.srcIdx, 3);
});

test('Pepega template motion still controls the requested pace', () => {
  const G = generator();
  const g = Object.create(G.prototype);
  g.tplSpeed = [{ t: 0, speed: 0.1 }, { t: 4, speed: 0.9 }];
  assert.equal(g.paceAt(1), 0.1);
  assert.equal(g.paceAt(5), 0.9);
});

test('explicit scene IDs are shuffled, paginated once and restored from unordered Stash results', async () => {
  const ids = Array.from({ length: 125 }, (_, i) => String(i + 1));
  const requests = [];
  const G = generator({
    clipSpec: async () => ({ kinds: ['scene'], ids, filter: () => ({}) }),
    gql: async (_, vars) => {
      requests.push([...vars.ids]);
      return { r: { count: ids.length, scenes: [...vars.ids].reverse().map(id => ({ id, paths: { stream: '/video/' + id }, files: [{ duration: 10 }], performers: [] })) } };
    },
  });
  const g = Object.create(G.prototype);
  Object.assign(g, { S: { paceMatch: false }, nStages: 1 });
  const P = { page: { scene: 1, image: 1, marker: 1 }, seed: 123, sources: [], srcIdx: 0 };
  const selected = [];
  for (let i = 0; i < 3; i++) {
    await g.fetchSources(P, 0);
    assert.deepEqual(Array.from(P.sources, s => s.id), requests[i]);
    selected.push(...P.sources.map(s => s.id));
  }
  assert.deepEqual(requests.map(x => x.length), [60, 60, 5]);
  assert.equal(new Set(selected).size, 125);
  assert.notDeepEqual(selected, ids);
  assert.equal(P.page.scene, 1);
});
