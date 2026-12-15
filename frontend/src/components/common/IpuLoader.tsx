import { useEffect, useRef, useState } from "react";

/**
 * The little 3D "IPU" that plays while the page waits.
 *
 * Rendered in Blender (see design/loader): the capital letters IPU are built
 * from 260 small maroon cubes, and the cubes move one by one through five
 * patterns. Orbit: the cubes peel off onto a ring that turns, rises and dips
 * in a wave and wobbles, with cubes leaping off it. Helix: the word unzips
 * into a turning double helix and zips back. Globe: the word curls into a
 * ball that spins and opens out again. Swarm: the cubes fly as one stream in
 * a loop. Build: the word bursts into a cloud and rebuilds row by row,
 * dropping into place. Every cube drifts on its own random path, a few pop
 * out before each pattern, and moving cubes leave soft trails. Each pattern
 * starts and ends on the same resting word, so they loop without a seam.
 * About 35 seconds at 60 fps.
 *
 * The clip is one H.264 video per theme (every browser plays it, and with this
 * many moving cubes it comes out smaller than VP9), drawn on the page colour.
 * A blend mode lets the page show through, so it sits on any surface without
 * a box around it.
 */

type Size = "xs" | "sm" | "md" | "lg";
type Theme = "light" | "dark";

/** Where each of the five patterns starts in the clip, in seconds. */
export const LOADER_SEGMENTS = [0, 7.7, 14.85, 21.572, 27.882] as const;

const BASE = "/loader/voxel";

function sources(theme: Theme) {
  return {
    mp4: `${BASE}-${theme}.mp4`,
    still: `${BASE}-${theme}-still.webp`,
  };
}

function currentTheme(): Theme {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

function useDocumentTheme(): Theme {
  const [theme, setTheme] = useState<Theme>(currentTheme);
  useEffect(() => {
    const observer = new MutationObserver(() => setTheme(currentTheme()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);
  return theme;
}

function useReducedMotion(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(
    () => typeof window.matchMedia === "function" && window.matchMedia(query).matches,
  );
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const media = window.matchMedia(query);
    const onChange = () => setReduced(media.matches);
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);
  return reduced;
}

// Each new wait opens on the next pattern, so short waits don't always show the same one.
let nextSegment = 0;

/** Warm the browser cache so the first wait already has the clip. */
export function preloadIpuLoader() {
  if (typeof window === "undefined" || typeof fetch !== "function") return;
  const run = () => {
    const src = sources(currentTheme()).mp4;
    fetch(src, { priority: "low" } as RequestInit).catch(() => undefined);
  };
  const idle = (window as Window & { requestIdleCallback?: (cb: () => void) => number }).requestIdleCallback;
  if (idle) idle(run);
  else window.setTimeout(run, 1500);
}

interface IpuLoaderProps {
  size?: Size;
  className?: string;
}

export default function IpuLoader({ size = "sm", className }: IpuLoaderProps) {
  const theme = useDocumentTheme();
  const reduced = useReducedMotion();
  const videoRef = useRef<HTMLVideoElement>(null);
  const src = sources(theme);
  const classes = ["ipu-loader", `is-${size}`, `is-${theme}`, className].filter(Boolean).join(" ");

  useEffect(() => {
    const video = videoRef.current;
    if (!video || reduced) return;
    video.muted = true;
    const start = LOADER_SEGMENTS[nextSegment % LOADER_SEGMENTS.length];
    nextSegment += 1;

    const begin = () => {
      try {
        video.currentTime = start;
      } catch {
        // Some browsers refuse a seek this early; starting at the top is fine too.
      }
      const playing = video.play();
      if (playing) playing.catch(() => undefined);
    };

    if (video.readyState >= 1) begin();
    else video.addEventListener("loadedmetadata", begin, { once: true });
    return () => video.removeEventListener("loadedmetadata", begin);
  }, [reduced, theme]);

  if (reduced) {
    return (
      <span aria-hidden="true" className={classes}>
        <img alt="" draggable={false} src={src.still} />
      </span>
    );
  }

  return (
    <span aria-hidden="true" className={classes}>
      <video
        disablePictureInPicture
        key={theme}
        loop
        muted
        playsInline
        poster={src.still}
        preload="auto"
        ref={videoRef}
        tabIndex={-1}
      >
        <source src={src.mp4} type="video/mp4" />
      </video>
    </span>
  );
}
