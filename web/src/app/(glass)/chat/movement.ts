/** How the chat moves. Everything here is a finish on top of a page that already works without it:
 *  with movement off, or in a browser that can't do it, things simply appear and go. */

export const STORAGE_MOVE = "orvima-move";

/** Nothing moves: the person chose so here, or their device asks for it and they haven't said otherwise. */
export const still = () => document.documentElement.classList.contains("still");

export function setStill(choice: string | null) {
  const less = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.documentElement.classList.toggle("still", choice === "off" || (choice !== "on" && less));
}

const OUT = "cubic-bezier(.2,.9,.2,1)";
const AWAY = "cubic-bezier(.5,0,.8,.3)";
const SPRING =
  typeof CSS !== "undefined" && CSS.supports?.("transition-timing-function", "linear(0,1)")
    ? "linear(0,.32 9%,.77 22%,1.02 35%,1.06 44%,1.02 60%,.995 76%,1)"
    : OUT;

function play(el: Element, frames: Keyframe[], ms: number, more: KeyframeAnimationOptions = {}) {
  if (still()) return null;
  try {
    return el.animate(frames, { duration: ms, easing: OUT, fill: "backwards", ...more });
  } catch {
    return null; // an older browser: it just appears
  }
}

type Spot = { x: number; y: number; w: number; h: number };
const spots = new WeakMap<Element, Spot>();

/** The highlight slides to the new choice. It is the ::before of whatever is chosen. */
export function slide(box: Element | null, chosen: string) {
  const to = box?.querySelector<HTMLElement>(chosen);
  if (!box || !to || !to.offsetWidth) {
    if (box) spots.delete(box);
    return;
  }
  const a = box.getBoundingClientRect();
  const b = to.getBoundingClientRect();
  const now = { x: b.left - a.left + box.scrollLeft, y: b.top - a.top + box.scrollTop, w: b.width, h: b.height };
  const was = spots.get(box);
  spots.set(box, now);
  if (!was || (Math.abs(was.x - now.x) < 1 && Math.abs(was.y - now.y) < 1)) return;
  play(
    to,
    [
      { transform: `translate(${was.x - now.x}px,${was.y - now.y}px)`, width: `${was.w}px`, height: `${was.h}px` },
      { transform: "none", width: `${now.w}px`, height: `${now.h}px` },
    ],
    320,
    { easing: SPRING, pseudoElement: "::before" }
  );
}

const tops = new WeakMap<Element, number>();

/** The rows of a list close a gap, or make room, instead of jumping. */
export function settle(list: Element | null) {
  if (!list) return;
  const from = list.getBoundingClientRect().top - list.scrollTop;
  list.querySelectorAll(".th").forEach((row) => {
    const now = row.getBoundingClientRect().top - from;
    const was = tops.get(row);
    tops.set(row, now);
    if (was === undefined ? tops.has(list) : Math.abs(was - now) > 1)
      play(
        row,
        was === undefined
          ? [{ opacity: 0, transform: "translateX(-24px)" }, { opacity: 1, transform: "none" }]
          : [{ transform: `translateY(${was - now}px)` }, { transform: "none" }],
        280
      );
  });
  tops.set(list, 0);
}

/** Another chat comes in from the side it is on in the list. */
export function arrive(log: Element | null, down: boolean) {
  const seen = log?.getBoundingClientRect();
  if (!log || !seen) return;
  Array.from(log.firstElementChild?.children || [])
    .filter((e) => {
      const r = e.getBoundingClientRect();
      return r.bottom > seen.top && r.top < seen.bottom;
    })
    .slice(0, 8)
    .forEach((e, i) =>
      play(e, [{ opacity: 0, transform: `translateY(${down ? 16 : -16}px)` }, { opacity: 1, transform: "none" }], 280, { delay: i * 35 })
    );
}

/** A message lifts out of the box it was typed in. */
export function lift(el: Element | null | undefined) {
  if (el) play(el, [{ opacity: 0.3, transform: "translateY(84px) scale(.97)" }, { opacity: 1, offset: 0.4 }, { opacity: 1, transform: "none" }], 420);
}

export function rise(el: Element | null | undefined) {
  if (el) play(el, [{ opacity: 0, transform: "translateY(12px)" }, { opacity: 1, transform: "none" }], 320, { delay: 120 });
}

/** An answer flows in from the top. It is all there from the start for a screen reader. */
export function flow(el: HTMLElement | null | undefined) {
  if (!el || still() || !CSS.supports("mask-image", "linear-gradient(#000,#0000)")) return;
  const run = play(el, [{ "--flow": "0px" }, { "--flow": `${el.offsetHeight + 90}px` }], Math.min(850, 260 + el.offsetHeight), { easing: "ease-out" });
  if (!run) return;
  el.classList.add("flow");
  const end = () => el.classList.remove("flow");
  run.finished.then(end, end);
}

/** React has already let go of it, so what leaves the screen is a picture of it. */
function leave(el: HTMLElement, frames: Keyframe[], ms: number) {
  if (still() || document.hidden || !el.isConnected) return;
  const r = el.getBoundingClientRect();
  if (!r.width || !r.height) return;
  const ghost = el.cloneNode(true) as HTMLElement;
  ghost.setAttribute("aria-hidden", "true");
  ghost.setAttribute("inert", "");
  ghost.removeAttribute("role");
  ghost.querySelectorAll("[id]").forEach((e) => e.removeAttribute("id"));
  ghost.classList.add("leaving");
  Object.assign(ghost.style, { left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px` });
  document.body.append(ghost);
  const run = play(ghost, frames, ms, { easing: AWAY, fill: "both" });
  const end = () => ghost.remove();
  if (run) run.finished.then(end, end);
  else end();
}

/** A ref for something that comes and goes: `enter` when it appears, `exit` as it is taken away. */
function comes(enter: Keyframe | null, exit: (el: HTMLElement) => [Keyframe, number], ms = 380) {
  let node: HTMLElement | null = null;
  return (el: HTMLElement | null) => {
    if (el) {
      node = el;
      if (enter) play(el, [{ opacity: 0, ...enter }, { opacity: 1, transform: "none" }], ms, { easing: SPRING });
    } else if (node) {
      const [to, time] = exit(node);
      leave(node, [{ opacity: 1, transform: "none" }, { opacity: 0, ...to }], time);
      node = null;
    }
  };
}

export const toastRef = comes(null, () => [{ transform: "translateY(16px) scale(.96)" }, 160]);
export const callRef = comes(null, () => [{ transform: "scale(.98)" }, 220]);
/** A yes sends the question up and away; a no puts it back down. */
export const holdRef = comes({ transform: "translateY(44px) scale(.94)" }, (el) => {
  const yes = Number(el.querySelector<HTMLElement>(".go")?.style.getPropertyValue("--p")) > 0.9;
  return [{ transform: yes ? "translateY(-34px) scale(.88)" : "translateY(36px) scale(.97)" }, yes ? 210 : 180];
}, 460);

const rowRefs = new Map<string, (el: HTMLElement | null) => void>();
/** A deleted chat slips away to the side. */
export function rowRef(id: string) {
  let ref = rowRefs.get(id);
  if (!ref) rowRefs.set(id, (ref = comes(null, () => [{ transform: "translateX(-26px) scale(.96)" }, 170])));
  return ref;
}

/** A menu opens out of its button and goes back into it. */
export function unfold(menu: HTMLElement, from: DOMRect) {
  const r = menu.getBoundingClientRect();
  const at = `${from.left + from.width / 2 - r.left}px ${from.top > r.top ? r.height : 0}px`;
  menu.style.transformOrigin = at;
  play(menu, [{ opacity: 0, transform: "scale(.88)" }, { opacity: 1, transform: "none" }], 280, { easing: SPRING });
  let done = false;
  return () => {
    if (!done) leave(menu, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: "scale(.92)" }], 140);
    done = true;
  };
}

/** Where the last press was, so a preview can grow out of the card that opened it. */
export function watchPresses() {
  const note = (e: PointerEvent) => {
    const stage = document.querySelector<HTMLElement>(".stage");
    if (!stage || stage.contains(e.target as Node)) return;
    const wide = window.innerWidth > 1180;
    const w = wide ? Math.max(380, window.innerWidth * 0.33) : stage.offsetWidth || Math.min(480, window.innerWidth);
    stage.style.transformOrigin = `${Math.round(e.clientX - (window.innerWidth - 14 - w))}px ${Math.round(e.clientY - 14)}px`;
  };
  document.addEventListener("pointerdown", note, { passive: true });
  return () => document.removeEventListener("pointerdown", note);
}
