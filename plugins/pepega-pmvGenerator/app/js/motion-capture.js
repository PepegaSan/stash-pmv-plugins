// Capture decoded frames from the actual clip. A finished/timed-out measurement
// must not keep consuming frames after the video is reused or put on screen.
export async function captureFrames(video, seconds, speed, analyze, timeoutMs = (seconds / speed + 2) * 1000) {
  if (!video.requestVideoFrameCallback) return [];
  const from = video.currentTime;
  const jobs = [];
  let callback = null;
  let stopped = false;
  let pending = 0;
  let finish;
  let timer;
  const done = new Promise((resolve) => {
    finish = () => {
      if (stopped) return;
      stopped = true;
      clearTimeout(timer);
      if (callback != null) video.cancelVideoFrameCallback?.(callback);
      video.removeEventListener("error", finish);
      video.removeEventListener("emptied", finish);
      resolve();
    };
    const frame = (_, meta) => {
      if (stopped) return;
      const t = meta.mediaTime;
      if (t >= from + seconds || t < from - 0.1) return finish();
      // Bound work when the decoder produces frames faster than analysis can run.
      if (pending < 2) {
        pending++;
        jobs.push(Promise.resolve().then(() => analyze(video, video.videoWidth, video.videoHeight))
          .then((a) => ({ t, a }), () => null).finally(() => pending--));
      }
      callback = video.requestVideoFrameCallback(frame);
    };
    timer = setTimeout(finish, timeoutMs);
    video.addEventListener("error", finish, { once: true });
    video.addEventListener("emptied", finish, { once: true });
    video.playbackRate = speed;
    callback = video.requestVideoFrameCallback(frame);
    Promise.resolve().then(() => { if (!stopped) return video.play(); }).catch(finish);
  });
  await done;
  video.pause();
  video.playbackRate = 1;
  // A stalled worker must not hold the clip preparation queue forever either.
  let analysisTimer;
  const frames = await Promise.race([
    Promise.all(jobs),
    new Promise((resolve) => { analysisTimer = setTimeout(() => resolve([]), 1000); }),
  ]);
  clearTimeout(analysisTimer);
  return frames.filter((f) => f?.a?.gray).sort((a, b) => a.t - b.t);
}

export function enoughMotionFrames(frames) {
  return frames.length >= 36 && frames.at(-1).t - frames[0].t >= 1.35;
}
