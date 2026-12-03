
let socket = null;
let audioCtx = null;
let micStream = null;
let processor = null;
let source = null;
let silentGain = null;
let startAt = 0;
let timer = null;
let playbackTime = 0;
let lastUserAt = 0;
let responseMeasured = false;
let liveReady = false;          // only stream mic audio once Gemini is connected
let openBubble = null;          // transcript bubble currently being appended to
const activeSources = new Set(); // scheduled audio, so barge-in can cancel it

const $ = id => document.getElementById(id);

function setStatus(text, connected = false) {
  $('connection').textContent = text;
  $('dot').parentElement.classList.toggle('connected', connected);
}

function addBubble(role, text) {
  if (role === 'user') {
    lastUserAt = performance.now();
    responseMeasured = false;
  }

  const box = $('transcript');
  const empty = box.querySelector('.empty');

  if (empty) empty.remove();

  const bubble = document.createElement('div');
  bubble.className = 'bubble ' + role;

  const label = document.createElement('label');
  label.textContent = role === 'user' ? 'Customer' : 'SevaVoice';

  const body = document.createElement('span');
  body.textContent = text;

  bubble.append(label, body);
  box.append(bubble);
  box.scrollTop = box.scrollHeight;

  return { role, body };
}

// Gemini streams transcripts in fragments: keep extending the current bubble
// until the speaker changes or the turn ends.
function appendTranscript(role, text) {
  if (openBubble && openBubble.role === role) {
    openBubble.body.textContent += text;
    $('transcript').scrollTop = $('transcript').scrollHeight;
  } else {
    openBubble = addBubble(role, text);
  }
}

// Stop everything already scheduled (used on barge-in and on session end).
function stopPlayback() {
  activeSources.forEach(node => {
    node.onended = null;
    try { node.stop(); } catch (_) { /* already stopped */ }
  });
  activeSources.clear();
  playbackTime = 0;
  $('orb').classList.remove('speaking');
}

function addAction(action) {
  const box = $('actions');
  const empty = box.querySelector('.empty');

  if (empty) empty.remove();

  const div = document.createElement('div');
  div.className = 'action';

  const title = document.createElement('b');
  title.textContent = action.name.replaceAll('_', ' ');

  const code = document.createElement('code');
  code.textContent = JSON.stringify(action.result);

  div.append(title, code);
  box.prepend(div);

  $('toolLatency').textContent = (action.latency_ms ?? 0) + ' ms';

  refreshData();
}

function downsample(buffer, inputRate, outputRate) {
  if (outputRate === inputRate) {
    const same = new Int16Array(buffer.length);
    for (let i = 0; i < buffer.length; i++) {
      same[i] = Math.max(-1, Math.min(1, buffer[i])) * 32767;
    }
    return same;
  }

  const ratio = inputRate / outputRate;
  const length = Math.round(buffer.length / ratio);
  const output = new Int16Array(length);

  for (let i = 0; i < length; i++) {
    let sum = 0;
    let count = 0;

    const start = Math.floor(i * ratio);
    const end = Math.min(Math.floor((i + 1) * ratio), buffer.length);

    for (let j = start; j < end; j++) {
      sum += buffer[j];
      count++;
    }

    const sample = count ? sum / count : 0;
    output[i] = Math.max(-1, Math.min(1, sample)) * 32767;
  }

  return output;
}

function pcmBase64(int16) {
  const bytes = new Uint8Array(int16.buffer);
  let binary = '';

  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }

  return btoa(binary);
}

function playPCM(base64) {
  if (lastUserAt && !responseMeasured) {
    $('latency').textContent =
      Math.round(performance.now() - lastUserAt) + ' ms';

    responseMeasured = true;
  }

  const raw = atob(base64);
  const bytes = new Uint8Array(raw.length);

  for (let i = 0; i < raw.length; i++) {
    bytes[i] = raw.charCodeAt(i);
  }

  const pcm = new Int16Array(bytes.buffer);
  const buffer = audioCtx.createBuffer(1, pcm.length, 24000);
  const channel = buffer.getChannelData(0);

  for (let i = 0; i < pcm.length; i++) {
    channel[i] = pcm[i] / 32768;
  }

  const node = audioCtx.createBufferSource();
  node.buffer = buffer;
  node.connect(audioCtx.destination);
  activeSources.add(node);

  const now = audioCtx.currentTime;
  playbackTime = Math.max(playbackTime, now);

  node.start(playbackTime);
  playbackTime += buffer.duration;

  $('orb').classList.add('speaking');

  node.onended = () => {
    activeSources.delete(node);
    if (audioCtx && audioCtx.currentTime >= playbackTime - 0.05) {
      $('orb').classList.remove('speaking');
    }
  };
}

async function start() {
  try {
    const health = await fetch('/api/health').then(r => r.json());

    if (!health.vertex_ai_configured) {
      throw new Error(
        'Vertex AI is not configured. Set GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_LOCATION.'
      );
    }

    if (health.warning) {
      addBubble('assistant', 'System: ' + health.warning);
    }

    micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true
      }
    });

    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    await audioCtx.resume();

    socket = new WebSocket(
      (location.protocol === 'https:' ? 'wss://' : 'ws://') +
      location.host +
      '/ws/live'
    );

    socket.onopen = () => {
      setStatus('Connecting to Vertex AI…', true);
      $('voice-state').textContent = 'Connecting…';
    };

    socket.onmessage = async event => {
      const message = JSON.parse(event.data);

      if (message.type === 'status') {
        liveReady = true;
        setStatus('Gemini Live connected via Vertex AI', true);
        $('voice-state').textContent = 'Listening — speak naturally';
        $('orb').classList.add('active');

        $('start').disabled = true;
        $('stop').disabled = false;

        startAt = Date.now();

        timer = setInterval(() => {
          $('sessionTime').textContent =
            new Date(Date.now() - startAt).toISOString().slice(14, 19);
        }, 500);

      } else if (message.type === 'audio') {
        playPCM(message.data);

      } else if (message.type === 'transcript') {
        appendTranscript(message.role, message.text);

      } else if (message.type === 'turn_complete') {
        openBubble = null;

      } else if (message.type === 'action') {
        addAction(message);

      } else if (message.type === 'interrupted') {
        $('voice-state').textContent = 'You interrupted — listening';
        stopPlayback();
        openBubble = null;

      } else if (message.type === 'error') {
        addBubble('assistant', 'System: ' + message.message);
        setStatus('Error');
      }
    };

    socket.onerror = () => {
      setStatus('Connection error');
    };

    socket.onclose = () => cleanup();

    source = audioCtx.createMediaStreamSource(micStream);
    processor = audioCtx.createScriptProcessor(4096, 1, 1);

    silentGain = audioCtx.createGain();
    silentGain.gain.value = 0;

    processor.onaudioprocess = event => {
      if (!liveReady || socket?.readyState !== WebSocket.OPEN) return;

      const pcm = downsample(
        event.inputBuffer.getChannelData(0),
        audioCtx.sampleRate,
        16000
      );

      socket.send(JSON.stringify({
        type: 'audio',
        data: pcmBase64(pcm)
      }));
    };

    source.connect(processor);
    processor.connect(silentGain);
    silentGain.connect(audioCtx.destination);

  } catch (error) {
    alert(error.message);
    cleanup();
  }
}

function cleanup() {
  liveReady = false;
  openBubble = null;
  stopPlayback();

  if (timer) {
    clearInterval(timer);
    timer = null;
  }

  if (processor) {
    processor.disconnect();
    processor = null;
  }

  if (silentGain) {
    silentGain.disconnect();
    silentGain = null;
  }

  if (source) {
    source.disconnect();
    source = null;
  }

  if (micStream) {
    micStream.getTracks().forEach(track => track.stop());
    micStream = null;
  }

  if (socket && socket.readyState < 2) {
    const currentSocket = socket;
    socket = null;
    currentSocket.close();
  }

  if (audioCtx) {
    audioCtx.close();
    audioCtx = null;
  }

  setStatus('Disconnected');

  $('voice-state').textContent = 'Ready to listen';
  $('orb').classList.remove('active', 'speaking');
  $('start').disabled = false;
  $('stop').disabled = true;
}

// Voice session controls
$('start').addEventListener('click', start);
$('stop').addEventListener('click', cleanup);

// Text message submission
$('textForm').addEventListener('submit', event => {
  event.preventDefault();

  const input = $('textInput');
  const message = input.value.trim();

  if (!message) return;

  if (!socket || socket.readyState !== WebSocket.OPEN) {
    addBubble(
      'assistant',
      'System: Start a voice session before sending a text message.'
    );
    return;
  }

  socket.send(JSON.stringify({
    type: 'text',
    text: message
  }));

  openBubble = null;
  addBubble('user', message);

  input.value = '';
  input.focus();
});

// Operations dashboard
async function refreshData() {
  try {
    const [metrics, bookings, handoffs] = await Promise.all(
      ['/api/metrics', '/api/bookings', '/api/handoffs'].map(url =>
        fetch(url).then(response => response.json())
      )
    );

    $('bookings').textContent = metrics.bookings;
    $('handoffs').textContent = metrics.handoffs;
    $('events').textContent = metrics.events;

    const assumptions = metrics.assumptions;

    $('savings').textContent =
      '₹' +
      Math.round(
        assumptions.monthly_interactions *
        assumptions.containment_rate *
        (assumptions.human_cost_inr - assumptions.agent_cost_inr)
      ).toLocaleString('en-IN');

    $('bookingList').innerHTML = bookings.length
      ? bookings.map(booking => `
          <div class="data-row">
            <b>#${booking.id} · ${escapeHtml(booking.patient_name)}</b>
            ${escapeHtml(booking.service)} ·
            ${escapeHtml(booking.appointment_date)} ·
            ${escapeHtml(booking.slot)}
          </div>
        `).join('')
      : 'No bookings yet.';

    $('handoffList').innerHTML = handoffs.length
      ? handoffs.map(handoff => `
          <div class="data-row">
            <b>#${handoff.id} · ${escapeHtml(handoff.priority)} · ${escapeHtml(handoff.reason)}</b>
            ${escapeHtml(handoff.summary)}
          </div>
        `).join('')
      : 'No handoffs yet.';

  } catch (error) {
    console.error('Dashboard refresh failed:', error);
  }
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, character => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  }[character]));
}

$('refresh').addEventListener('click', refreshData);

refreshData();
