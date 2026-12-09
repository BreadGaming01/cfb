/* One live camera QR scanner used by every payment surface. */
(function () {
  "use strict";

  const state = {
    stream: null,
    raf: null,
    active: false,
    modal: null,
    video: null,
    canvas: null,
    devices: [],
    onResult: null,
    mode: "recipient",
    resolveUrl: "/api/pay/resolve",
    pendingValue: null,
    pendingRecipient: null,
  };

  function el(tag, attrs, html) {
    const node = document.createElement(tag);
    Object.keys(attrs || {}).forEach((key) => {
      if (key === "class") node.className = attrs[key];
      else if (key === "text") node.textContent = attrs[key];
      else node.setAttribute(key, attrs[key]);
    });
    if (html) node.innerHTML = html;
    return node;
  }

  function buildModal() {
    if (state.modal) return state.modal;
    const modal = el("div", { id: "cfbQrModal", class: "cfb-qr-modal", role: "dialog", "aria-modal": "true" });
    modal.innerHTML = `
      <div class="cfb-qr-dialog">
        <div class="cfb-qr-head">
          <div><strong data-qr-title><i class="bi bi-qr-code-scan"></i> Scan a payment QR</strong>
            <div class="small text-muted">Point the camera at a CFB card or account QR.</div></div>
          <button type="button" class="btn-close btn-close-white" data-qr-close aria-label="Close"></button>
        </div>
        <div class="cfb-qr-camera-wrap">
          <video data-qr-video playsinline muted autoplay></video>
          <div class="cfb-qr-frame" aria-hidden="true"></div>
          <div class="cfb-qr-status" data-qr-status>Starting camera…</div>
        </div>
        <div class="cfb-qr-controls">
          <select class="form-select form-select-sm" data-qr-camera aria-label="Camera"></select>
          <button type="button" class="btn btn-sm btn-outline-light" data-qr-switch><i class="bi bi-camera-video"></i> Switch camera</button>
          <button type="button" class="btn btn-sm btn-outline-light" data-qr-upload><i class="bi bi-image"></i> Upload QR image</button>
          <button type="button" class="btn btn-sm btn-outline-danger" data-qr-stop>Stop</button>
          <input type="file" accept="image/*" capture="environment" data-qr-file class="d-none">
        </div>
        <div class="cfb-qr-result d-none" data-qr-result>
          <div class="small text-muted" data-qr-result-label>Recipient</div>
          <div class="cfb-qr-recipient" data-qr-recipient></div>
          <div class="small text-muted" data-qr-detail></div>
          <button type="button" class="btn btn-success w-100 mt-2" data-qr-use><i class="bi bi-check2-circle"></i> Use this recipient</button>
        </div>
        <div class="cfb-qr-error d-none" data-qr-error></div>
        <div class="small text-muted mt-2">Camera access needs HTTPS or localhost. If your browser blocks it, upload a QR photo instead.</div>
      </div>`;
    document.body.appendChild(modal);
    state.modal = modal;
    state.video = modal.querySelector("[data-qr-video]");
    state.canvas = document.createElement("canvas");

    modal.querySelector("[data-qr-close]").addEventListener("click", close);
    modal.querySelector("[data-qr-stop]").addEventListener("click", stopCamera);
    modal.querySelector("[data-qr-upload]").addEventListener("click", () => modal.querySelector("[data-qr-file]").click());
    modal.querySelector("[data-qr-file]").addEventListener("change", onFile);
    modal.querySelector("[data-qr-switch]").addEventListener("click", switchCamera);
    modal.querySelector("[data-qr-camera]").addEventListener("change", switchCamera);
    modal.querySelector("[data-qr-use]").addEventListener("click", useRecipient);
    modal.addEventListener("click", (event) => { if (event.target === modal) close(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape" && state.active) close(); });
    return modal;
  }

  function showError(message) {
    const box = state.modal.querySelector("[data-qr-error]");
    box.textContent = message || "";
    box.classList.toggle("d-none", !message);
  }

  function setStatus(message) {
    const status = state.modal.querySelector("[data-qr-status]");
    if (status) status.textContent = message || "";
  }

  function stopCamera() {
    state.active = false;
    if (state.raf) cancelAnimationFrame(state.raf);
    state.raf = null;
    if (state.stream) {
      state.stream.getTracks().forEach((track) => track.stop());
      state.stream = null;
    }
    if (state.video) state.video.srcObject = null;
  }

  function close() {
    stopCamera();
    if (state.modal) state.modal.classList.remove("open");
    document.body.classList.remove("cfb-qr-lock");
    state.pendingValue = null;
    state.pendingRecipient = null;
    state.onResult = null;
  }

  async function listCameras() {
    const select = state.modal.querySelector("[data-qr-camera]");
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      state.devices = devices.filter((d) => d.kind === "videoinput");
      select.innerHTML = "";
      state.devices.forEach((device, index) => {
        const option = document.createElement("option");
        option.value = device.deviceId;
        option.textContent = device.label || ("Camera " + (index + 1));
        select.appendChild(option);
      });
      select.classList.toggle("d-none", state.devices.length < 2);
      state.modal.querySelector("[data-qr-switch]").classList.toggle("d-none", state.devices.length < 2);
    } catch (error) {
      console.warn("Could not list cameras", error);
    }
  }

  async function startCamera(deviceId) {
    stopCamera();
    showError("");
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setStatus("Camera is not available here. Upload a QR image instead.");
      showError("Live camera needs HTTPS or localhost.");
      return;
    }
    const constraints = deviceId
      ? { video: { deviceId: { exact: deviceId } }, audio: false }
      : { video: { facingMode: { ideal: "environment" } }, audio: false };
    try {
      state.stream = await navigator.mediaDevices.getUserMedia(constraints);
      state.video.srcObject = state.stream;
      await state.video.play();
      state.active = true;
      setStatus("Scanning… hold the QR inside the frame.");
      await listCameras();
      const track = state.stream.getVideoTracks()[0];
      const settings = track && track.getSettings ? track.getSettings() : {};
      const select = state.modal.querySelector("[data-qr-camera]");
      if (settings.deviceId && select) select.value = settings.deviceId;
      scanLoop();
    } catch (error) {
      state.active = false;
      const message = error && error.name === "NotAllowedError"
        ? "Camera permission was denied. Allow it in the browser or upload a QR image."
        : "Camera could not start. Upload a QR image instead.";
      setStatus("Camera unavailable.");
      showError(message);
    }
  }

  function scanLoop() {
    if (!state.active) return;
    const video = state.video;
    if (video && video.readyState >= video.HAVE_ENOUGH_DATA && typeof window.jsQR === "function") {
      state.canvas.width = video.videoWidth || 640;
      state.canvas.height = video.videoHeight || 480;
      const ctx = state.canvas.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(video, 0, 0, state.canvas.width, state.canvas.height);
      const code = window.jsQR(ctx.getImageData(0, 0, state.canvas.width, state.canvas.height).data,
        state.canvas.width, state.canvas.height, { inversionAttempts: "dontInvert" });
      if (code && code.data) {
        handleCode(code.data);
        return;
      }
    }
    state.raf = requestAnimationFrame(scanLoop);
  }

  async function handleCode(value) {
    if (!value) return;
    stopCamera();
    setStatus("QR found. Checking recipient…");
    showError("");
    try {
      const response = await fetch(state.resolveUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ qr_data: value }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.success) {
        setStatus("Not a valid payment QR. Try again.");
        showError(data.error || "Recipient not found.");
        startCamera(state.modal.querySelector("[data-qr-camera]").value || null);
        return;
      }
      const recipient = data.recipient || {};
      state.pendingValue = value;
      state.pendingRecipient = recipient;
      state.modal.querySelector("[data-qr-recipient]").textContent =
        recipient.display_name || recipient.holder_name || recipient.username || "Recipient";
      const detail = [];
      if (recipient.card_number) detail.push("Card " + recipient.card_number);
      if (recipient.account_number) detail.push("Account " + recipient.account_number);
      if (recipient.card_type) detail.push(recipient.card_type.toUpperCase() + " card");
      state.modal.querySelector("[data-qr-detail]").textContent = detail.join(" · ");
      state.modal.querySelector("[data-qr-result]").classList.remove("d-none");
      setStatus(state.mode === "source"
        ? "Card verified. Confirm to use it as the funding card."
        : "Recipient verified. Confirm to use it.");
    } catch (error) {
      setStatus("Could not verify that QR.");
      showError("Network error while checking the QR. Try again.");
      startCamera(state.modal.querySelector("[data-qr-camera]").value || null);
    }
  }

  function useRecipient() {
    if (!state.pendingValue) return;
    const value = state.pendingValue;
    const recipient = state.pendingRecipient;
    const callback = state.onResult;
    close();
    if (callback) callback(value, recipient);
  }

  function onFile(event) {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      showError("Choose an image file containing a QR code.");
      return;
    }
    const image = new Image();
    const url = URL.createObjectURL(file);
    image.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(image, 0, 0);
      URL.revokeObjectURL(url);
      const code = typeof window.jsQR === "function"
        ? window.jsQR(ctx.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height)
        : null;
      if (code && code.data) handleCode(code.data);
      else {
        showError("No QR code was found in that image.");
        setStatus("Try another image or use the camera.");
      }
    };
    image.onerror = () => {
      URL.revokeObjectURL(url);
      showError("That image could not be read.");
    };
    image.src = url;
  }

  async function switchCamera() {
    const select = state.modal.querySelector("[data-qr-camera]");
    const deviceId = select.value || null;
    if (!deviceId) return;
    await startCamera(deviceId);
  }

  async function open(options) {
    buildModal();
    state.mode = (options && options.mode) || "recipient";
    state.resolveUrl = (options && options.resolveUrl) || "/api/pay/resolve";
    state.onResult = options && options.onResult;
    const sourceMode = state.mode === "source";
    state.modal.querySelector("[data-qr-title]").innerHTML = sourceMode
      ? '<i class="bi bi-upc-scan"></i> Scan a card to pay from'
      : '<i class="bi bi-qr-code-scan"></i> Scan a payment QR';
    state.modal.querySelector("[data-qr-result-label]").textContent =
      sourceMode ? "Funding card" : "Recipient";
    state.modal.querySelector("[data-qr-use]").innerHTML = sourceMode
      ? '<i class="bi bi-check2-circle"></i> Use this card'
      : '<i class="bi bi-check2-circle"></i> Use this recipient';
    state.pendingValue = null;
    state.pendingRecipient = null;
    state.modal.querySelector("[data-qr-result]").classList.add("d-none");
    showError("");
    state.modal.classList.add("open");
    document.body.classList.add("cfb-qr-lock");
    await startCamera(null);
  }

  window.CFBQRScanner = { open: open, close: close };
})();
