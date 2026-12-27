const viewedVideos = (() => {
  const key = "kidPortalViewedVideos";
  const maxEntries = 48;

  function read() {
    try {
      const entries = JSON.parse(localStorage.getItem(key) || "[]");
      return Array.isArray(entries)
        ? entries.filter((entry) => entry && /^[A-Za-z0-9_-]{6,32}$/.test(entry.video_id))
        : [];
    } catch {
      return [];
    }
  }

  function update(video, changes) {
    const entries = read();
    const previous = entries.find((entry) => entry.video_id === video.video_id);
    const updated = { ...previous, ...video, ...changes };
    const next = [updated, ...entries.filter((entry) => entry.video_id !== video.video_id)];
    try {
      localStorage.setItem(key, JSON.stringify(next.slice(0, maxEntries)));
    } catch {
      // Playback can continue when browser storage is unavailable.
    }
    return updated;
  }

  return {
    find: (id) => read().find((entry) => entry.video_id === id),
    recent: () => read().filter((entry) => entry.watchedAt)
      .sort((a, b) => b.watchedAt - a.watchedAt).slice(0, 4),
    favorites: () => read().filter((entry) => entry.favoriteAt)
      .sort((a, b) => b.favoriteAt - a.favoriteAt),
    record: (video, position) => update(video, { position, watchedAt: Date.now() }),
    toggleFavorite: (video) => {
      const favorite = read().find((entry) => entry.video_id === video.video_id)?.favoriteAt;
      return Boolean(update(video, { favoriteAt: favorite ? null : Date.now() }).favoriteAt);
    },
  };
})();
