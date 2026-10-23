(() => {
  let leaving = false;
  const pause = HTMLMediaElement.prototype.pause;
  const load = HTMLMediaElement.prototype.load;

  function stopMedia(media, release) {
    try {
      pause.call(media);
      if (release) {
        if (media.srcObject instanceof MediaStream) {
          media.srcObject.getTracks().forEach((track) => track.stop());
        }
        media.srcObject = null;
        media.removeAttribute("src");
        media.querySelectorAll("source").forEach((source) => source.removeAttribute("src"));
        load.call(media);
      }
    } catch {
      // A frame may already be detached during navigation.
    }
  }

  function stopAll(release) {
    document.querySelectorAll("video, audio").forEach((media) => stopMedia(media, release));
  }

  window.addEventListener("pagehide", () => {
    leaving = true;
    stopAll(true);
  }, {capture: true});
  window.addEventListener("pageshow", () => { leaving = false; }, {capture: true});
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopAll(false);
  }, {capture: true});
  document.addEventListener("play", (event) => {
    if (leaving || document.hidden) stopMedia(event.target, leaving);
  }, {capture: true});
  chrome.runtime.onMessage.addListener((message) => {
    if (message.type === "stop-media") {
      leaving = true;
      stopAll(true);
    }
  });
})();
