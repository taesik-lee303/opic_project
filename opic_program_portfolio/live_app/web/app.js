let session = null;
let socket = null;
let audioContext = null;
let mediaStream = null;
let processor = null;
let sourceNode = null;
let nextPlaybackTime = 0;
let transcript = "";

const el = (id) => document.getElementById(id);

function setStatus(text) {
  el("status").textContent = text;
}

function log(text) {
  const box = el("events");
  box.textContent += `${new Date().toLocaleTimeString()}  ${text}\n`;
  box.scrollTop = box.scrollHeight;
}

function updateSessionView() {
  if (!session) return;
  el("qmeta").textContent = `Q${session.q_num}/15 | ${session.topic} | ${session.question_type}`;
  el("question").textContent = session.question;
}

async function createSession() {
  setStatus("creating session");
  const res = await fetch("/sessions", { method: "POST" });
  session = await res.json();
  transcript = "";
  el("transcript").textContent = "";
  updateSessionView();
  el("connect").disabled = false;
  setStatus("session ready");
  log(`Session created: ${session.id}`);
}

async function connectLive() {
  if (!session) return;
  audioContext = new AudioContext({ sampleRate: 48000 });
  nextPlaybackTime = audioContext.currentTime;
  const wsUrl = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/sessions/${session.id}/live`;
  socket = new WebSocket(wsUrl);
  socket.binaryType = "arraybuffer";

  socket.onopen = () => {
    setStatus("live connected");
    el("mic").disabled = false;
    el("rescue").disabled = false;
    el("next").disabled = false;
  };
  socket.onmessage = (message) => {
    if (typeof message.data === "string") {
      handleEvent(JSON.parse(message.data));
    } else {
      playPcm24(message.data);
    }
  };
  socket.onclose = () => {
    setStatus("closed");
    el("mic").disabled = true;
    el("rescue").disabled = true;
    el("next").disabled = true;
  };
}

function handleEvent(event) {
  if (event.type === "session") {
    session = event;
    updateSessionView();
    log("Gemini is reading the question.");
  } else if (event.type === "live_ready") {
    log(`Live ready: ${event.model}`);
  } else if (event.type === "input_transcript") {
    appendTranscript(event.text);
  } else if (event.type === "output_transcript" || event.type === "model_text") {
    log(event.text);
  } else if (event.type === "rescue_started") {
    log(`Rescue hint requested: ${event.reason || "manual"}`);
  } else if (event.type === "rescue_hint") {
    log(`Hint (${event.reason || "auto"}):\n${event.text}`);
  } else if (event.type === "question_advancing") {
    setStatus("moving to next question");
    log("Moving to next question.");
  } else if (event.type === "turn_complete") {
    log("Turn complete.");
  } else if (event.type === "interrupted") {
    log("Interrupted.");
  } else if (event.type === "finished") {
    log(`Finished. Records: ${event.records.length}`);
    el("report").textContent = JSON.stringify(event.report || {}, null, 2);
    setStatus("finished");
  } else if (event.type === "live_error" || event.type === "error") {
    log(`Error: ${event.message}`);
  }
}

function appendTranscript(text) {
  if (!text || transcript.includes(text)) return;
  transcript = `${transcript} ${text}`.trim();
  el("transcript").textContent = transcript;
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: "transcript", text }));
  }
}

async function toggleMic() {
  if (processor) {
    stopMic();
    return;
  }

  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });

  sourceNode = audioContext.createMediaStreamSource(mediaStream);
  processor = audioContext.createScriptProcessor(4096, 1, 1);
  processor.onaudioprocess = (event) => {
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    const input = event.inputBuffer.getChannelData(0);
    const pcm16 = resampleToPcm16(input, audioContext.sampleRate, 16000);
    socket.send(pcm16);
  };
  sourceNode.connect(processor);
  processor.connect(audioContext.destination);
  el("mic").textContent = "Stop Mic";
  setStatus("mic streaming");
}

function stopMic() {
  if (processor) {
    processor.disconnect();
    processor = null;
  }
  if (sourceNode) {
    sourceNode.disconnect();
    sourceNode = null;
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach((track) => track.stop());
    mediaStream = null;
  }
  el("mic").textContent = "Start Mic";
  setStatus("live connected");
}

function resampleToPcm16(float32, fromRate, toRate) {
  const ratio = fromRate / toRate;
  const outLength = Math.floor(float32.length / ratio);
  const buffer = new ArrayBuffer(outLength * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < outLength; i++) {
    const idx = Math.floor(i * ratio);
    const sample = Math.max(-1, Math.min(1, float32[idx]));
    view.setInt16(i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
  }
  return buffer;
}

function playPcm24(arrayBuffer) {
  if (!audioContext) return;
  const int16 = new Int16Array(arrayBuffer);
  const audioBuffer = audioContext.createBuffer(1, int16.length, 24000);
  const channel = audioBuffer.getChannelData(0);
  for (let i = 0; i < int16.length; i++) {
    channel[i] = int16[i] / 32768;
  }
  const source = audioContext.createBufferSource();
  source.buffer = audioBuffer;
  source.connect(audioContext.destination);
  const startAt = Math.max(audioContext.currentTime, nextPlaybackTime);
  source.start(startAt);
  nextPlaybackTime = startAt + audioBuffer.duration;
}

function manualRescue() {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: "manual_rescue" }));
  }
}

function nextQuestion() {
  if (socket && socket.readyState === WebSocket.OPEN) {
    setStatus("moving to next question");
    log("Next Question clicked.");
    socket.send(JSON.stringify({ type: "next_question" }));
    transcript = "";
    el("transcript").textContent = "";
  } else {
    log("Socket is not connected. Click Connect Live first.");
  }
}

el("newSession").addEventListener("click", createSession);
el("connect").addEventListener("click", connectLive);
el("mic").addEventListener("click", toggleMic);
el("rescue").addEventListener("click", manualRescue);
el("next").addEventListener("click", nextQuestion);
