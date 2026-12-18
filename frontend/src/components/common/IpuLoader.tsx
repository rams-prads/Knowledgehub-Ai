import { useEffect, useRef, useState } from "react";

import { LOADER_SRC as SRC } from "./loaderMedia";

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
 * The clip is one H.264 video (every browser plays it, and with this many
 * moving cubes it comes out smaller than VP9), drawn on the white page.
 * A blend mode lets the page show through, so it sits on any surface without
 * a box around it.
 */

type Size = "xs" | "sm" | "md" | "lg";

/** Where each of the five patterns starts in the clip, in seconds. */
const LOADER_SEGMENTS = [0, 7.7, 14.85, 21.572, 27.882] as const;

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

interface IpuLoaderProps {
  size?: Size;
  className?: string;
}

export default function IpuLoader({ size = "sm", className }: IpuLoaderProps) {
  const reduced = useReducedMotion();
  const videoRef = useRef<HTMLVideoElement>(null);
  const src = SRC;
  const classes = ["ipu-loader", `is-${size}`, "is-light", className].filter(Boolean).join(" ");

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
  }, [reduced]);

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
