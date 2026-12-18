/** The waiting animation's files (see IpuLoader). */
export const LOADER_SRC = {
  mp4: "/loader/voxel-light.mp4",
  still: "/loader/voxel-light-still.webp",
};

/** Warm the browser cache so the first wait already has the clip. */
export function preloadIpuLoader() {
  if (typeof window === "undefined" || typeof fetch !== "function") return;
  const run = () => {
    fetch(LOADER_SRC.mp4, { priority: "low" } as RequestInit).catch(() => undefined);
  };
  const idle = (window as Window & { requestIdleCallback?: (cb: () => void) => number }).requestIdleCallback;
  if (idle) idle(run);
  else window.setTimeout(run, 1500);
}
