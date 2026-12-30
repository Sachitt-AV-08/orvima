/** Files on the person's own computer, opened by this page itself. They go nowhere unless the person asks
 *  Orvima about one. Some browsers can save straight back to the file; in the others, saving downloads a copy. */

export type Doc = {
  id: string;
  name: string;
  /** What is saved, and what is on the page now. */
  saved: string;
  now: string;
  /** Windows line ends and a hidden first mark are taken off to edit, and put back to save. */
  crlf: boolean;
  bom: boolean;
  seen: number;
  handle?: FileSystemFileHandle;
  sample?: boolean;
};

export type Item = { id: string; name: string; folder: boolean; handle?: FileSystemHandle; file?: File; inside?: Item[]; doc?: Doc; /** The folder it is in, when this page may write there. */ up?: Item };

type Picking = {
  showDirectoryPicker?: (o: { mode: string }) => Promise<FileSystemDirectoryHandle>;
  showOpenFilePicker?: (o: { multiple: boolean }) => Promise<FileSystemFileHandle[]>;
};
const picking = () => window as unknown as Picking;
export const savesInPlace = () => Boolean(picking().showDirectoryPicker);

const SKIP = new Set(["node_modules", ".git", "__pycache__", ".venv", "venv", ".next", ".gradle", ".idea", ".mypy_cache", ".pytest_cache", ".ruff_cache"]);
/** Made by programs, so not searched or listed when they are inside an opened folder. */
const BUILT = new Set(["dist", "build", "out", "target", "coverage", "obj"]);
const BIGGEST = 1_000_000;

const order = (a: Item, b: Item) => Number(b.folder) - Number(a.folder) || a.name.localeCompare(b.name, undefined, { numeric: true });

export async function look(folder: Item, most = 800): Promise<Item[]> {
  if (folder.inside) return folder.inside;
  const found: Item[] = [];
  const dir = folder.handle as unknown as { values(): AsyncIterable<FileSystemHandle> };
  for await (const h of dir.values()) {
    if (SKIP.has(h.name)) continue;
    found.push({ id: `${folder.id}/${h.name}`, name: h.name, folder: h.kind === "directory", handle: h, up: folder });
    if (found.length >= most) break;
  }
  return found.sort(order);
}

export async function pickFolder(): Promise<Item | null> {
  const dir = await picking().showDirectoryPicker?.({ mode: "readwrite" });
  return dir ? { id: dir.name, name: dir.name, folder: true, handle: dir } : null;
}

export async function pickFiles(): Promise<Item[]> {
  const files = (await picking().showOpenFilePicker?.({ multiple: true })) || [];
  return files.map((h) => ({ id: `file:${h.name}`, name: h.name, folder: false, handle: h }));
}

/** From a plain file box, for browsers that can't open a folder for writing. */
export function fromList(list: FileList): Item[] {
  const top: Item[] = [];
  for (const file of Array.from(list).slice(0, 4000)) {
    const path = (file.webkitRelativePath || file.name).split("/");
    if (path.some((p) => SKIP.has(p))) continue;
    let level = top;
    path.forEach((name, i) => {
      const id = path.slice(0, i + 1).join("/");
      const folder = i < path.length - 1;
      let item = level.find((x) => x.name === name && x.folder === folder);
      if (!item) level.push((item = folder ? { id, name, folder, inside: [] } : { id, name, folder, file }));
      if (item.inside) level = item.inside;
    });
  }
  const tidy = (items: Item[]) => items.sort(order).forEach((x) => x.inside && tidy(x.inside));
  tidy(top);
  return top;
}

export class Unreadable extends Error {}

async function read(file: File) {
  if (file.size > BIGGEST) throw new Unreadable("That file is too big to edit here. The limit is 1 MB.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
  } catch {
    throw new Unreadable("That isn’t a text file, so it can’t be edited here.");
  }
  if (text.includes("\0")) throw new Unreadable("That isn’t a text file, so it can’t be edited here.");
  const bom = text.startsWith("\ufeff");
  const crlf = /\r\n/.test(text) && !/[^\r]\n/.test(text);
  const now = (bom ? text.slice(1) : text).replace(/\r\n?/g, "\n");
  return { saved: now, now, crlf, bom, seen: file.lastModified };
}

export async function open(item: Item): Promise<Doc> {
  if (item.doc) return item.doc;
  const handle = item.handle as FileSystemFileHandle | undefined;
  const file = handle ? await handle.getFile() : item.file!;
  return { id: item.id, name: item.name, handle, ...(await read(file)) };
}

/* ---- new, renamed and deleted files ---- */

const dirOf = (folder: Item) => folder.handle as FileSystemDirectoryHandle;

/** Goes on only when nothing in the folder has this name, so nothing is ever written over. */
async function free(folder: Item, name: string) {
  if (SKIP.has(name)) throw new Unreadable("Folders with that name stay hidden here. Pick another name.");
  try {
    await dirOf(folder).getFileHandle(name);
  } catch (e) {
    const why = (e as Error).name;
    if (why === "NotFoundError") return;
    if (why === "TypeError") throw new Unreadable("That name can’t be used. Try letters, numbers, dots and dashes.");
    if (why !== "TypeMismatchError") throw e;
  }
  throw new Unreadable(`There’s already something called ${name} here.`);
}

export async function make(folder: Item, name: string, kind: "file" | "folder"): Promise<Item> {
  await free(folder, name);
  const handle = kind === "file" ? await dirOf(folder).getFileHandle(name, { create: true }) : await dirOf(folder).getDirectoryHandle(name, { create: true });
  return { id: `${folder.id}/${name}`, name, folder: kind === "folder", handle, up: folder };
}

/** Browsers can't rename a file everywhere yet, so it is copied, checked, and only then is the old one taken away. */
export async function rename(item: Item, name: string): Promise<{ item: Item; was: number; seen: number }> {
  const folder = item.up!;
  await free(folder, name);
  const old = await (item.handle as FileSystemFileHandle).getFile();
  const next = await make(folder, name, "file");
  const handle = next.handle as FileSystemFileHandle;
  try {
    const to = await handle.createWritable();
    await to.write(old);
    await to.close();
    if ((await handle.getFile()).size !== old.size) throw new Error("The copy is not whole");
  } catch (e) {
    await dirOf(folder).removeEntry(name).catch(() => undefined);
    throw e;
  }
  try {
    await remove(item);
  } catch {
    throw new Unreadable(`${name} was made, but ${item.name} couldn’t be taken away, so you have both.`);
  }
  return { item: next, was: old.lastModified, seen: (await handle.getFile()).lastModified };
}

export const remove = (item: Item) => dirOf(item.up!).removeEntry(item.name);

/* ---- looking through a whole folder ---- */

/** Where a file is, as a person would write it. */
export const pathOf = (id: string) => id.replace(/^[^:]*:(file:)?/, "");

/** Calls back for every file, folder by folder, until told to stop. */
export async function walk(items: Item[], signal: AbortSignal, each: (x: Item) => unknown): Promise<void> {
  for (const x of items) {
    if (signal.aborted) return;
    if (!x.folder) await each(x);
    else await walk((await look(x, Infinity).catch(() => [])).filter((k) => !k.folder || !BUILT.has(k.name)), signal, each);
  }
}

export type Hit = { item: Item; line: number; at: number; col: number; text: string };
export const HITS = 200;

/** Lines with these words in them. Files are read a few at a time, with a breath between, so typing never waits. */
export async function find(items: Item[], words: string, docs: Record<string, Doc>, signal: AbortSignal, found: (hits: Hit[]) => void): Promise<void> {
  const like = new RegExp(words.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
  const hits: Hit[] = [];
  const own = new AbortController();
  const end = () => own.abort();
  signal.addEventListener("abort", end);
  let some: Item[] = [];
  const read = async () => {
    const now = some;
    some = [];
    // What is on the page counts, even before it is saved.
    const texts = await Promise.all(now.map((x) => Promise.resolve(docs[x.id] || open(x)).then((d) => d.now, () => "")));
    await new Promise((r) => window.setTimeout(r));
    if (own.signal.aborted) return;
    const before = hits.length;
    now.forEach((item, i) => {
      const text = texts[i];
      let line = 1;
      let from = 0;
      like.lastIndex = 0;
      for (let m = like.exec(text); m && hits.length < HITS; m = like.exec(text)) {
        for (let n = text.indexOf("\n", from); n >= 0 && n < m.index; n = text.indexOf("\n", from)) {
          line++;
          from = n + 1;
        }
        const stop = text.indexOf("\n", m.index);
        hits.push({ item, line, at: m.index, col: m.index - from, text: text.slice(Math.max(from, m.index - 30), Math.min(stop < 0 ? text.length : stop, m.index + 120)).trim() });
        // One line is listed once.
        if (stop < 0) break;
        like.lastIndex = stop;
      }
    });
    if (hits.length > before) found(hits.slice());
    if (hits.length >= HITS) end();
  };
  await walk(items, own.signal, (x) => (secret(x.name) || some.push(x) < 8 ? undefined : read()));
  if (!own.signal.aborted) await read();
  signal.removeEventListener("abort", end);
}

/** The files in an answer about several. Null when it was cut off or doesn't add up, so half a file is never used. */
export function parts(said: string): { name: string; text: string }[] | null {
  const found = Array.from(said.matchAll(/^<file name="([^"\n]+)">[ \t]*\n([\s\S]*?)\n?^<\/file>[ \t]*$/gm));
  const tags = said.match(/^<(file name=|\/file>)/gm) || [];
  const last = found[found.length - 1];
  if (!last || tags.length !== found.length * 2 || !/^\W*END\W*$/m.test(said.slice(last.index! + last[0].length))) return null;
  const all = found.map((m) => ({ name: m[1].trim().replace(/\\/g, "/").replace(/^\.\//, ""), text: m[2] }));
  return new Set(all.map((x) => x.name)).size === all.length ? all : null;
}

/** Takes the file as it is on the computer now. */
export async function again(doc: Doc): Promise<Doc> {
  return doc.handle ? { ...doc, ...(await read(await doc.handle.getFile())) } : doc;
}

/** "clash": another program changed the file since it was opened, so nothing was written. */
export async function save(doc: Doc, over = false): Promise<Doc | "clash"> {
  const text = (doc.bom ? "\ufeff" : "") + (doc.crlf ? doc.now.replace(/\n/g, "\r\n") : doc.now);
  if (doc.handle) {
    if (!over && (await doc.handle.getFile()).lastModified !== doc.seen) return "clash";
    const to = await doc.handle.createWritable();
    await to.write(text);
    await to.close();
    return { ...doc, saved: doc.now, seen: (await doc.handle.getFile()).lastModified };
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  a.download = doc.name;
  document.body.append(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  return { ...doc, saved: doc.now };
}

/** Files that usually hold passwords or keys. These are never sent to an AI from here. */
export const secret = (name: string) => /^\.env|\.(pem|key|pfx|p12|jks|keystore)$|^id_(rsa|ed25519|ecdsa)|(^|[._-])(credentials?|secrets?|passwords?|tokens?)([._-]|$)/i.test(name);

/* ---- colours for the code ---- */

const esc = (s: string) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]!);
const WORDS =
  "abstract|and|as|async|await|break|case|catch|class|const|continue|def|default|del|do|elif|else|enum|except|export|extends|extern|final|finally|fn|for|from|fun|func|function|global|go|if|impl|implements|import|in|interface|is|lambda|let|match|mod|mut|namespace|new|not|or|override|package|pass|private|protected|public|pub|raise|return|self|static|struct|super|switch|this|throw|trait|try|type|typeof|use|using|val|var|void|when|where|while|with|yield|true|false|null|None|True|False|undefined|nil|pipe|box|cylinder|sphere";
const QUOTED = `"(?:\\\\.|[^"\\\\\\n])*"|'(?:\\\\.|[^'\\\\\\n])*'`;
const code = (comment: string) => new RegExp(`("""[\\s\\S]*?"""|'''[\\s\\S]*?'''|${comment}|\`(?:\\\\.|[^\`\\\\])*\`|${QUOTED}|\\b(?:${WORDS})\\b|\\b\\d[\\w.]*\\b)`);
const HASH = code("#[^\\n]*");
const SLASH = code("\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/");
const DASH = code("--[^\\n]*");
const TAGS = new RegExp(`(<!--[\\s\\S]*?-->|<\\/?[A-Za-z][\\w:-]*|\\/?>|${QUOTED})`);
const PLAIN = /\.(md|txt|log|csv|tsv|rst)$/i;

export function paint(name: string, text: string): string {
  if (text.length > 150_000 || PLAIN.test(name)) return esc(text);
  const by = /\.(html?|xml|svg|vue)$/i.test(name) ? TAGS : /\.(py|rb|sh|ya?ml|toml|ini|cfg|ps1|r|forma|env)$|^(Dockerfile|Makefile|\.gitignore)$/i.test(name) ? HASH : /\.(sql|lua|hs)$/i.test(name) ? DASH : SLASH;
  return text
    .split(by)
    .map((x, i) => {
      if (i % 2 === 0) return esc(x);
      const kind = /^(#|\/\/|\/\*|--|<!--)/.test(x) ? "c" : /^["'`]/.test(x) ? "s" : /^\d/.test(x) ? "n" : "k";
      return `<span class="${kind}_">${esc(x)}</span>`;
    })
    .join("");
}

/* ---- what changed ---- */

export type Hunk = { at: number; was: string[]; is: string[] };

/** The changed lines, grouped. Lines that stayed the same are left out. */
export function changes(before: string, after: string): Hunk[] {
  const a = before.split("\n");
  const b = after.split("\n");
  let top = 0;
  while (top < a.length && top < b.length && a[top] === b[top]) top++;
  let end = 0;
  while (end < a.length - top && end < b.length - top && a[a.length - 1 - end] === b[b.length - 1 - end]) end++;
  const x = a.slice(top, a.length - end);
  const y = b.slice(top, b.length - end);
  if (!x.length && !y.length) return [];
  if (x.length * y.length > 400_000) return [{ at: top + 1, was: x, is: y }];
  const w = y.length + 1;
  const best = new Uint32Array((x.length + 1) * w);
  for (let i = x.length - 1; i >= 0; i--)
    for (let j = y.length - 1; j >= 0; j--)
      best[i * w + j] = x[i] === y[j] ? best[(i + 1) * w + j + 1] + 1 : Math.max(best[(i + 1) * w + j], best[i * w + j + 1]);
  const out: Hunk[] = [];
  let hunk: Hunk | null = null;
  for (let i = 0, j = 0; i < x.length || j < y.length; ) {
    if (i < x.length && j < y.length && x[i] === y[j]) {
      hunk = null;
      i++;
      j++;
      continue;
    }
    if (!hunk) out.push((hunk = { at: top + i + 1, was: [], is: [] }));
    if (j >= y.length || (i < x.length && best[(i + 1) * w + j] >= best[i * w + j + 1])) hunk.was.push(x[i++]);
    else hunk.is.push(y[j++]);
  }
  return out;
}

/** The one stretch of text to swap, so that Ctrl+Z can take it back. */
export function swap(before: string, after: string) {
  let from = 0;
  while (from < before.length && from < after.length && before[from] === after[from]) from++;
  let end = 0;
  while (end < before.length - from && end < after.length - from && before[before.length - 1 - end] === after[after.length - 1 - end]) end++;
  return { from, to: before.length - end, put: after.slice(from, after.length - end) };
}

/* ---- something to start with ---- */

const sample = (name: string, text: string): Item => ({
  id: `sample:${name}`,
  name,
  folder: false,
  doc: { id: `sample:${name}`, name, saved: text, now: text, crlf: false, bom: false, seen: 0, sample: true },
});

export const samples = (): Item[] => [
  sample(
    "timer.html",
    `<!doctype html>
<style>
  body { display: grid; place-items: center; min-height: 90vh; margin: 0; background: #fff3dc; font-family: system-ui }
  h1 { font-size: 64px; margin: 0; color: #17383c }
  button { font: inherit; font-size: 18px; padding: 12px 22px; border: 0; border-radius: 14px; background: #0d4a50; color: #fff }
</style>
<main>
  <h1 id="left">25:00</h1>
  <button id="go">Start</button>
</main>
<script>
  let seconds = 25 * 60, timer
  const left = document.getElementById("left")
  const go = document.getElementById("go")
  const show = () => {
    left.textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0")
  }
  go.onclick = () => {
    if (timer) { clearInterval(timer); timer = 0; go.textContent = "Start"; return }
    go.textContent = "Pause"
    timer = setInterval(() => { if (seconds) seconds--; show() }, 1000)
  }
</script>
`
  ),
  sample("flange.forma", "flange = pipe(20, 6, 8)\n"),
  sample(
    "invoice.py",
    `# Works out what a customer owes.
from dataclasses import dataclass


@dataclass
class Line:
    name: str
    boxes: int
    price: int

    def total(self) -> int:
        return self.boxes * self.price


lines = [Line("Gift box", 14, 120)]
print("Total:", sum(x.total() for x in lines))
`
  ),
];
