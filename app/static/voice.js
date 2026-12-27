// Speaking instead of typing.
//
// The recording goes to our own server, which has it turned into text by Groq (see
// speech.py). The text is put in the message box and never sent by itself: the
// customer checks it first.
//
//   POST /transcriptions, with the recording as the body. Content-Type says its
//   format: audio/webm in most browsers, audio/mp4 on an iPhone.
//   Answer: { "text": "what the customer said" }

const MAX_RECORDING_SECONDS = 120;
const LEVEL_BARS = 24;
// Below this loudness (from 0 to 1) nobody spoke. Speech models invent words when
// they get silence, so such a recording is not sent.
const SILENCE = 0.005;

// state.voice is null, or { phase, seconds, loudest, ... }. The phases are:
// asking (for the microphone), recording, then writing (waiting for the text).

async function startVoice() {
  if (state.voice || state.pending !== null) return;
  state.error = null;
  state.notice = null;

  // Browsers hide the microphone from pages that are not on https or localhost.
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    console.error("No microphone here. Secure page (https or localhost):", window.isSecureContext);
    failVoice("voiceUnsupported");
    return;
  }

  const voice = { phase: "asking", seconds: 0, loudest: 0, abort: new AbortController() };
  state.voice = voice;
  render();
  $("voice-cancel").focus();

  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (error) {
    if (state.voice !== voice) return;
    failVoice({ NotAllowedError: "voiceBlocked", NotFoundError: "voiceNoMicrophone" }[error.name] ?? "voiceFailed");
    return;
  }
  voice.stream = stream;
  // The customer cancelled while the browser was asking.
  if (state.voice !== voice) {
    releaseMicrophone(voice);
    return;
  }

  const pieces = [];
  try {
    // 32 kbit/s is plenty for a voice: two minutes stay under 1 MB.
    voice.recorder = new MediaRecorder(stream, { audioBitsPerSecond: 32000 });
    voice.recorder.addEventListener("dataavailable", (event) => pieces.push(event.data));
    voice.recorder.addEventListener("stop", () => {
      releaseMicrophone(voice);
      if (state.voice === voice) transcribe(voice, new Blob(pieces, { type: voice.recorder.mimeType }));
    });
    voice.recorder.start();
  } catch (error) {
    console.error("Recording failed:", error);
    releaseMicrophone(voice);
    failVoice("voiceFailed");
    return;
  }

  voice.phase = "recording";
  $("voice-bars").replaceChildren(...Array.from({ length: LEVEL_BARS }, () => element("i")));
  watchLevel(voice);
  render();
  $("voice-done").focus();
}

// Ten times a second: measure the loudness, move the bars and the clock.
function watchLevel(voice) {
  voice.audio = new AudioContext();
  const analyser = voice.audio.createAnalyser();
  voice.audio.createMediaStreamSource(voice.stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  const start = performance.now();

  voice.timer = setInterval(() => {
    analyser.getFloatTimeDomainData(samples);
    const loudness = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
    voice.loudest = Math.max(voice.loudest, loudness);
    voice.seconds = (performance.now() - start) / 1000;

    const bars = $("voice-bars");
    bars.append(bars.firstElementChild); // The oldest bar becomes the newest.
    bars.lastElementChild.style.transform = `scaleY(${Math.min(0.1 + loudness * 6, 1)})`;
    renderClock(voice);

    if (voice.seconds >= MAX_RECORDING_SECONDS) finishRecording();
  }, 100);
}

function releaseMicrophone(voice) {
  clearInterval(voice.timer);
  // Without this, the browser keeps showing that the page is listening.
  voice.stream?.getTracks().forEach((track) => track.stop());
  if (voice.audio && voice.audio.state !== "closed") voice.audio.close();
}

function finishRecording() {
  if (state.voice?.recorder?.state === "recording") state.voice.recorder.stop();
}

// Forget the recording, whatever the phase.
function cancelVoice() {
  const voice = state.voice;
  if (!voice) return;
  state.voice = null;
  voice.abort.abort();
  releaseMicrophone(voice);
  if (voice.recorder?.state === "recording") voice.recorder.stop();
  render();
  $("speak").focus();
}

function failVoice(key) {
  state.voice = null;
  state.error = { key };
  render();
  messageBox.focus();
}

async function transcribe(voice, recording) {
  if (voice.loudest < SILENCE) {
    failVoice("voiceSilent");
    return;
  }

  voice.phase = "writing";
  render();
  $("voice-cancel").focus();

  let response = null;
  let data = null;
  try {
    response = await fetch("/transcriptions", {
      method: "POST",
      headers: { "Content-Type": recording.type },
      body: recording,
      signal: voice.abort.signal,
    });
    data = await response.json();
  } catch {
    // No connection, or an answer that is not JSON. "data" stays null.
  }
  if (state.voice !== voice) return; // Cancelled in the meantime.

  if (!response?.ok || typeof data?.text !== "string") {
    console.error("Transcription failed:", response?.status, data?.detail);
    // 404: this server is an older version, without /transcriptions.
    failVoice(response?.status === 404 ? "voiceNotReady" : "voiceFailedText");
    return;
  }
  if (!data.text.trim()) {
    failVoice("voiceSilent");
    return;
  }

  // Keep what was already typed.
  messageBox.value = [messageBox.value.trimEnd(), data.text.trim()].filter(Boolean).join(" ");
  state.voice = null;
  state.notice = "voiceCheck";
  render();
  messageBox.focus();
}

function renderVoice() {
  const { voice } = state;
  $("writing").hidden = voice !== null;
  $("voice").hidden = voice === null;
  $("speak").disabled = state.pending !== null;
  $("notice").textContent = state.notice ? t(state.notice) : "";
  if (!voice) return;

  $("voice").dataset.phase = voice.phase;
  $("voice-status").textContent = t(
    { asking: "voiceAsking", recording: "voiceRecording", writing: "voiceWriting" }[voice.phase],
  );
  renderClock(voice);
}

function renderClock({ seconds }) {
  const clock = (value) => `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, "0")}`;
  $("voice-clock").textContent = `${clock(seconds)} / ${clock(MAX_RECORDING_SECONDS)}`;
}
