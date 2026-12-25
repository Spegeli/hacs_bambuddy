// BamBuddy's print queue for the printer, as the integration's Queue sensor
// lists it: a chip and a Status block "Up next" that open one dialog. In the
// dialog the jobs in BamBuddy's order, each with what this printer may do
// with it -- release it, or print a job for any printer of its model (or for
// none) here -- and cancel; with Manage Queue a handle moves a job, by
// pointer or by the arrow keys. Without Manage Queue the dialog only shows.
import { html, nothing, type TemplateResult } from "lit";
import { repeat } from "lit/directives/repeat.js";

import { formatDuration, formatEndTime, formatNumber, hasValue, stateOf } from "./format";
import { t, type TextKey } from "./i18n";
import { icon } from "./icons";
import { whereOf } from "./inventory-dialog";
import { compactWords, dialogError, dialogNote, plateToClear, printerTitle, type CardContext } from "./parts";
import type { Hass } from "./types";

export type QueueWaiting = "release" | "filament" | "scheduled" | "printer" | "turn_next" | "turn_later";
export type QueueOffer = "release" | "print_here" | "none";

/** A job as the Queue sensor lists it. */
export interface QueueJob {
  id: number;
  name: string;
  /** Seconds. */
  printTime?: number;
  grams?: number;
  material?: string;
  /** "RRGGBB". */
  color?: string;
  waiting: QueueWaiting;
  scheduledTime?: string;
  offer: QueueOffer;
  /** The model a job for any printer of it names. */
  anyModel?: string;
  unassigned: boolean;
  /** Files for several models: BamBuddy picks the printer. */
  picksPrinter: boolean;
  /** The picture's address in Home Assistant. */
  thumbnail?: string;
}

export interface Queue {
  jobs: QueueJob[];
  canManage: boolean;
}

/** One line of BamBuddy's "not enough filament": the slot where it names one. */
export interface QueueDeficit {
  amsId: number | null;
  trayId: number | null;
  type: string;
  required: number | null;
  remaining: number | null;
}

export interface QueueDialog {
  kind: "queue";
  /** A question in a job's row: cancel it, or release it despite the filament. */
  asking?: { job: number; what: "cancel" | "filament" | "missing"; deficit?: QueueDeficit[]; missing?: string[] };
  /** A job being dragged, and the place (0-based) it would go to. */
  dragging?: { job: number; to: number };
  error?: string;
  /** Said to a screen reader: a job released or moved. */
  said?: string;
}

export interface QueueActions {
  /** Releases a job, or prints it here; `anyway`: despite BamBuddy's filament check. */
  releaseJob: (id: number, anyway?: boolean) => void;
  askCancel: (id: number | undefined) => void;
  cancelJob: (id: number) => void;
  /** Moves a job to a place in this printer's list (1 = first). */
  moveJob: (id: number, place: number) => void;
  /** A drag under way: the place it would go to; undefined ends it. */
  dragJob: (drag: { job: number; to: number } | undefined) => void;
}

const WAITING: readonly QueueWaiting[] = ["release", "filament", "scheduled", "printer", "turn_next", "turn_later"];
const OFFERS: readonly QueueOffer[] = ["release", "print_here", "none"];

const num = (value: unknown): number | undefined => (typeof value === "number" && Number.isFinite(value) ? value : undefined);
const str = (value: unknown): string | undefined => (typeof value === "string" && value ? value : undefined);

function jobOf(item: unknown): QueueJob | undefined {
  if (typeof item !== "object" || item === null) return undefined;
  const job = item as Record<string, unknown>;
  const id = num(job["id"]);
  if (id === undefined) return undefined;
  const waiting = WAITING.find((value) => value === job["waiting"]) ?? "turn_later";
  const offer = OFFERS.find((value) => value === job["offer"]) ?? "none";
  const optional = {
    printTime: num(job["print_time"]),
    grams: num(job["grams"]),
    // BamBuddy joins several as "PLA,PETG".
    material: str(job["material"])?.replace(/\s*,\s*/g, ", "),
    color: str(job["color"]),
    scheduledTime: str(job["scheduled_time"]),
    anyModel: str(job["any_model"]),
    thumbnail: str(job["thumbnail"]),
  };
  return {
    id,
    name: str(job["name"]) ?? `#${id}`,
    waiting,
    offer,
    unassigned: job["unassigned"] === true,
    picksPrinter: job["picks_printer"] === true,
    ...Object.fromEntries(Object.entries(optional).filter(([, value]) => value !== undefined)),
  };
}

/** The jobs the Queue sensor lists. */
export function listedJobs(hass: Hass, entityId: string | undefined): QueueJob[] {
  const listed = stateOf(hass, entityId)?.attributes["jobs"];
  return (Array.isArray(listed) ? (listed as unknown[]) : []).map(jobOf).filter((job): job is QueueJob => job !== undefined);
}

/** The printer's queue while the integration reads it; none without its sensor or an answer. */
export function queueOf(ctx: CardContext): Queue | undefined {
  const state = stateOf(ctx.hass, ctx.refs.queue);
  if (!state || ctx.unreachable || !hasValue(ctx.hass, ctx.refs.queue)) return undefined;
  return { jobs: listedJobs(ctx.hass, ctx.refs.queue), canManage: state.attributes["can_manage"] === true && !ctx.settings.readOnly };
}

// --- Pictures: fetched with the user's sign-in, kept as blob addresses --------

const pictures = new Map<string, string>();
const KEPT_PICTURES = 40;
/** A picture that did not load is asked again after this long (BamBuddy restarting, say). */
const PICTURE_RETRY_MS = 60_000;

/** The job's picture, once loaded; `redraw` draws it when it comes. */
export function pictureOf(hass: Hass, path: string | undefined, redraw: () => void): string | undefined {
  if (!path || !hass.fetchWithAuth) return undefined;
  const known = pictures.get(path);
  if (known === "loading") return undefined;
  if (known?.startsWith("failed:")) {
    if (Date.now() - Number(known.slice(7)) < PICTURE_RETRY_MS) return undefined;
  } else if (known) return known;
  pictures.set(path, "loading");
  void hass
    .fetchWithAuth(path)
    .then(async (response) => {
      if (!response.ok) throw new Error(String(response.status));
      pictures.set(path, URL.createObjectURL(await response.blob()));
      // A long queue: the oldest picture goes.
      while (pictures.size > KEPT_PICTURES) {
        const [oldest, url] = pictures.entries().next().value as [string, string];
        pictures.delete(oldest);
        if (url.startsWith("blob:")) URL.revokeObjectURL(url);
      }
      redraw();
    })
    .catch(() => pictures.set(path, `failed:${Date.now()}`));
  return undefined;
}

/** Forgets every picture (tests). */
export function forgetPictures(): void {
  for (const url of pictures.values()) if (url.startsWith("blob:")) URL.revokeObjectURL(url);
  pictures.clear();
}

// --- Texts --------------------------------------------------------------------

const WAITING_TEXT: Record<QueueWaiting, TextKey> = {
  release: "queue_wait_release",
  filament: "queue_wait_filament",
  scheduled: "queue_wait_scheduled",
  printer: "queue_wait_printer",
  turn_next: "queue_wait_next",
  turn_later: "queue_wait_later",
};

/** A job's waiting line. The next job pinned here waits for the plate where
 * BamBuddy waits for it; a job for any printer of a model, or one BamBuddy
 * gives a printer itself, may start on another printer meanwhile. */
function waitingText(ctx: Pick<CardContext, "hass" | "refs" | "status">, job: QueueJob): string {
  const { hass } = ctx;
  if (job.waiting === "turn_next" && !job.anyModel && !job.picksPrinter && plateToClear(ctx)) return t(hass, "queue_wait_plate");
  const time = job.waiting === "scheduled" && job.scheduledTime ? formatEndTime(hass, job.scheduledTime) : undefined;
  return t(hass, WAITING_TEXT[job.waiting], { time: time ?? "" });
}

/** The job BamBuddy starts next: the first that waits for nothing. While
 * every job waits for something, the first of the list. */
export function nextJob(jobs: readonly QueueJob[]): QueueJob | undefined {
  return jobs.find((job) => job.waiting === "turn_next") ?? jobs[0];
}

/** Jobs that wait for the user: for a release, or held by BamBuddy for too little filament. */
const HELD: ReadonlySet<QueueWaiting> = new Set(["release", "filament"]);

/** "2 h 14 min · 48 g · PLA · for any X1C" -- the parts it has. */
function facts(hass: Hass, job: QueueJob): string {
  return [
    job.printTime !== undefined ? formatDuration(hass, Math.round(job.printTime / 60)) : undefined,
    job.grams !== undefined ? `${formatNumber(hass, Math.round(job.grams))} g` : undefined,
    job.material,
    job.anyModel ? t(hass, "queue_any_model", { model: job.anyModel }) : undefined,
    job.unassigned ? t(hass, "queue_unassigned") : undefined,
  ]
    .filter(Boolean)
    .join(" · ");
}

const OFFER_TEXT: Record<"release" | "release_now" | "print_here", TextKey> = {
  release: "queue_release",
  release_now: "queue_release_now",
  print_here: "queue_print_here",
};

/** The button a job's offer gives, if any: "Release now" for a job waiting for its time. */
function offerKey(job: QueueJob): keyof typeof OFFER_TEXT | undefined {
  if (job.offer === "print_here") return "print_here";
  if (job.offer === "release") return job.waiting === "scheduled" ? "release_now" : "release";
  return undefined;
}

/** A slot of this printer as the card names it elsewhere: "AMS A, slot 2", "external spool (left)", "External 3". */
export function slotName(ctx: Pick<CardContext, "hass" | "refs">, amsId: number | null, trayId: number | null): string | undefined {
  if (amsId === null || trayId === null) return undefined;
  return whereOf(ctx, { here: false, printerId: 0, printerName: "", amsId, trayId, samePrinter: true }).at;
}

export function deficitLine(ctx: Pick<CardContext, "hass" | "refs">, line: QueueDeficit): string {
  const { hass } = ctx;
  const slot = slotName(ctx, line.amsId, line.trayId);
  const what = slot ? t(hass, "queue_short_slot", { slot, type: line.type }) : line.type;
  const need = formatNumber(hass, Math.round(line.required ?? 0));
  return line.remaining === null
    ? t(hass, "queue_short_line_unknown", { what, need })
    : t(hass, "queue_short_line", { what, need, left: formatNumber(hass, Math.round(line.remaining)) });
}

/** BamBuddy's deficit as the integration passes it on. */
export function deficitOf(text: string | undefined): QueueDeficit[] {
  try {
    const rows = JSON.parse(text ?? "[]") as unknown;
    return (Array.isArray(rows) ? (rows as unknown[]) : [])
      .filter((row): row is Record<string, unknown> => typeof row === "object" && row !== null)
      .map((row) => ({
        amsId: num(row["ams_id"]) ?? null,
        trayId: num(row["tray_id"]) ?? null,
        type: str(row["type"]) ?? "",
        required: num(row["required"]) ?? null,
        remaining: num(row["remaining"]) ?? null,
      }));
  } catch {
    return [];
  }
}

/** The materials BamBuddy found in no slot, as the integration passes them on. */
export function missingOf(text: string | undefined): string[] {
  try {
    const items = JSON.parse(text ?? "[]") as unknown;
    return Array.isArray(items) ? items.filter((item): item is string => typeof item === "string") : [];
  } catch {
    return [];
  }
}

// --- Chip and block ---------------------------------------------------------

export function queueChip(ctx: CardContext, open: () => void): TemplateResult | typeof nothing {
  const queue = queueOf(ctx);
  if (!queue?.jobs.length) return nothing;
  const { hass } = ctx;
  const n = queue.jobs.length;
  const label = t(hass, "queue_count", { n });
  const shown = ctx.settings.compactChips ? compactWords(String(n), label) : html`<span>${t(hass, "queue_chip", { n })}</span>`;
  return html`<button class="pill queue-chip tone-info" aria-label=${label} title=${label} aria-haspopup="dialog" @click=${open}>
    ${icon("layers")}${shown}
  </button>`;
}

function picture(ctx: CardContext, job: QueueJob): TemplateResult {
  const url = pictureOf(ctx.hass, job.thumbnail, ctx.redraw);
  return url
    ? html`<img class="q-pic" src=${url} alt="" aria-hidden="true" />`
    : html`<span class="q-pic none" aria-hidden="true">3MF</span>`;
}

function colorDot(job: QueueJob): TemplateResult | typeof nothing {
  return job.color ? html`<span class="q-dot" style="background:#${job.color}" aria-hidden="true"></span>` : nothing;
}

/** A job's button: in the dialog's row, or in the Status block (its name has no id there). */
function offerButton(ctx: CardContext, job: QueueJob, release: () => void, where: "row" | "block" = "row"): TemplateResult | typeof nothing {
  const key = offerKey(job);
  if (!key) return nothing;
  const busy = ctx.queueBusy(job.id);
  return html`<button
    class="btn tonal q-release ${busy ? "pending" : ""}"
    data-job=${job.id}
    aria-describedby=${where === "row" ? `q-name-${job.id}` : nothing}
    data-focus-next=${where === "row" ? `.q-row[data-job="${job.id}"] .q-cancel` : ".q-next .q-release, .queue-open"}
    aria-busy=${busy ? "true" : "false"}
    aria-disabled=${busy ? "true" : nothing}
    @click=${busy ? nothing : release}
  >
    ${icon("play")}<span>${t(ctx.hass, OFFER_TEXT[key])}</span>
  </button>`;
}

/** The Status block: the next job, its button where the key may, how many
 * more, and the dialog. Nothing while no job waits. */
export function queueBlock(ctx: CardContext): TemplateResult | typeof nothing {
  const queue = queueOf(ctx);
  const first = queue ? nextJob(queue.jobs) : undefined;
  if (!queue || !first) return nothing;
  const { hass } = ctx;
  const more = queue.jobs.length - 1;
  const held = queue.jobs.filter((job) => job !== first && HELD.has(job.waiting)).length;
  return html`<section class="queue" aria-labelledby="queue-title">
    <div class="queue-head">
      <span class="section-label" id="queue-title">${icon("layers")}${t(hass, "block_queue")}</span>
      <span class="queue-count">${t(hass, "queue_count", { n: queue.jobs.length })}</span>
    </div>
    <div class="q-next">
      ${picture(ctx, first)}
      <div class="q-text">
        <span class="q-name">${first.name}</span>
        <span class="q-facts">${colorDot(first)}${facts(hass, first)}</span>
        <span class="q-wait tone-${first.waiting === "filament" ? "warn" : "info"}">${waitingText(ctx, first)}</span>
      </div>
      ${queue.canManage ? offerButton(ctx, first, () => ctx.releaseJob(first.id), "block") : nothing}
    </div>
    <div class="queue-foot">
      ${more > 0
        ? html`<span class="queue-more"
            >${t(hass, "queue_more", { n: more })}${held
              ? html` <span class="queue-held">${t(hass, held === 1 ? "queue_held_one" : "queue_held", { n: held })}</span>`
              : nothing}</span
          >`
        : html`<span></span>`}
      <button class="btn plain queue-open" aria-haspopup="dialog" @click=${() => ctx.openQueue()}>${t(hass, "queue_open")}</button>
    </div>
  </section>`;
}

// --- The dialog ---------------------------------------------------------------

/** The rows in the order shown: a dragged job at its place. */
function shownOrder(jobs: QueueJob[], dialog: QueueDialog): QueueJob[] {
  const drag = dialog.dragging;
  const moved = drag ? jobs.find((job) => job.id === drag.job) : undefined;
  if (!drag || !moved) return jobs;
  const rest = jobs.filter((job) => job.id !== drag.job);
  rest.splice(Math.max(0, Math.min(drag.to, rest.length)), 0, moved);
  return rest;
}

function handleKey(event: KeyboardEvent, jobs: QueueJob[], job: QueueJob, actions: QueueActions): void {
  const place = jobs.findIndex((item) => item.id === job.id);
  const to = event.key === "ArrowUp" ? place - 1 : event.key === "ArrowDown" ? place + 1 : event.key === "Home" ? 0 : event.key === "End" ? jobs.length - 1 : undefined;
  if (to === undefined) return;
  event.preventDefault();
  if (to < 0 || to >= jobs.length || to === place) return;
  actions.moveJob(job.id, to + 1);
}

/** A pointer drag on a handle: the rows' middles say the place under the pointer. */
function startDrag(event: PointerEvent, jobs: QueueJob[], job: QueueJob, actions: QueueActions): void {
  if (event.button !== 0) return;
  const handle = event.currentTarget as HTMLElement;
  const list = handle.closest(".q-list");
  if (!list) return;
  event.preventDefault();
  handle.setPointerCapture?.(event.pointerId);
  const from = jobs.findIndex((item) => item.id === job.id);
  let to = from;
  const placeAt = (y: number): number => {
    const middles = [...list.querySelectorAll(".q-row")].map((row) => {
      const box = row.getBoundingClientRect();
      return box.top + box.height / 2;
    });
    const below = middles.findIndex((middle) => y < middle);
    return below === -1 ? jobs.length - 1 : below;
  };
  const move = (moved: PointerEvent): void => {
    const next = placeAt(moved.clientY);
    if (next !== to) {
      to = next;
      actions.dragJob({ job: job.id, to });
    }
  };
  // On the window: re-sorting the rows moves the dragged one, and a moved
  // element loses the pointer's capture.
  const stop = (): void => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", drop);
    window.removeEventListener("pointercancel", abort);
    window.removeEventListener("keydown", key, true);
    actions.dragJob(undefined);
  };
  const drop = (): void => {
    stop();
    if (to !== from) actions.moveJob(job.id, to + 1);
  };
  const abort = (): void => stop();
  const key = (pressed: KeyboardEvent): void => {
    if (pressed.key !== "Escape") return;
    // Escape ends the drag, not the dialog.
    pressed.preventDefault();
    pressed.stopPropagation();
    stop();
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", drop);
  window.addEventListener("pointercancel", abort);
  window.addEventListener("keydown", key, true);
  actions.dragJob({ job: job.id, to });
}

function question(ctx: CardContext, job: QueueJob, dialog: QueueDialog, actions: QueueActions): TemplateResult | typeof nothing {
  const { hass } = ctx;
  const asking = dialog.asking;
  if (asking?.job !== job.id) return nothing;
  if (asking.what === "cancel") {
    return html`<div class="q-ask" role="group" aria-label=${job.name} aria-describedby="q-ask-${job.id}">
      <span id="q-ask-${job.id}">${t(hass, "queue_cancel_ask", { job: job.name })}</span>
      <span class="q-ask-actions">
        <button class="btn plain q-back" @click=${() => actions.askCancel(undefined)}>${t(hass, "queue_back")}</button>
        <button class="btn danger q-cancel-yes" @click=${() => actions.cancelJob(job.id)}>${t(hass, "queue_cancel_yes")}</button>
      </span>
    </div>`;
  }
  const short = [t(hass, "queue_short_title"), ...(asking.deficit ?? []).map((line) => deficitLine(ctx, line))];
  const lines = [
    ...(asking.what === "missing"
      ? [t(hass, "queue_missing_line", { materials: (asking.missing ?? []).join(", ") }), ...(asking.deficit?.length ? short : [])]
      : short),
    t(hass, "queue_short_ask"),
  ];
  return html`<div class="q-ask warn" role="group" aria-label=${job.name} aria-describedby="q-ask-${job.id}">
    <span id="q-ask-${job.id}" class="q-ask-text">${lines.map((line) => html`<span class="q-ask-line">${line}</span>`)}</span>
    <span class="q-ask-actions">
      <button class="btn plain q-back" @click=${() => actions.askCancel(undefined)}>${t(hass, "queue_back")}</button>
      <button class="btn primary q-anyway" @click=${() => actions.releaseJob(job.id, true)}>${t(hass, "queue_anyway")}</button>
    </span>
  </div>`;
}

function row(ctx: CardContext, jobs: QueueJob[], job: QueueJob, place: number, dialog: QueueDialog, actions: QueueActions, canManage: boolean): TemplateResult {
  const { hass } = ctx;
  const asking = dialog.asking?.job === job.id;
  const dragged = dialog.dragging?.job === job.id;
  return html`<li class="q-row ${dragged ? "dragging" : ""}" data-job=${job.id}>
    <div class="q-line">
      ${canManage
        ? html`<button
            class="q-handle"
            aria-label=${t(hass, "queue_handle", { job: job.name, pos: place + 1, n: jobs.length })}
            title=${t(hass, "queue_handle", { job: job.name, pos: place + 1, n: jobs.length })}
            @keydown=${(event: KeyboardEvent) => handleKey(event, jobs, job, actions)}
            @pointerdown=${(event: PointerEvent) => startDrag(event, jobs, job, actions)}
          >
            ${icon("dragHandle")}
          </button>`
        : nothing}
      ${picture(ctx, job)}
      <div class="q-text">
        <span class="q-name" id="q-name-${job.id}">${job.name}</span>
        <span class="q-facts">${colorDot(job)}${facts(hass, job)}</span>
        <span class="q-wait tone-${job.waiting === "filament" ? "warn" : "info"}">${waitingText(ctx, job)}</span>
        ${job.picksPrinter ? html`<span class="q-note">${t(hass, "queue_picks_printer")}</span>` : nothing}
      </div>
    </div>
    ${canManage && !asking
      ? html`<div class="q-actions">
          ${offerButton(ctx, job, () => actions.releaseJob(job.id))}
          <button class="btn plain q-cancel" data-job=${job.id} aria-describedby="q-name-${job.id}" @click=${() => actions.askCancel(job.id)}>${t(hass, "queue_cancel")}</button>
        </div>`
      : nothing}
    ${question(ctx, job, dialog, actions)}
  </li>`;
}

export function queueContent(ctx: CardContext, dialog: QueueDialog, actions: QueueActions): TemplateResult {
  const { hass } = ctx;
  const queue = queueOf(ctx);
  const jobs = queue?.jobs ?? [];
  const canManage = queue?.canManage ?? false;
  const shown = shownOrder(jobs, dialog);
  return html`<h2 id="dlg-title">${t(hass, "queue_title", { printer: printerTitle(ctx) })}</h2>
    ${queue && !canManage && !ctx.settings.readOnly ? dialogNote(t(hass, "queue_view_only"), "warning") : nothing}
    ${shown.length
      ? html`<ol class="q-list">
          ${repeat(shown, (job) => job.id, (job, place) => row(ctx, shown, job, place, dialog, actions, canManage))}
        </ol>`
      : html`<p class="hms-empty">${t(hass, "queue_none")}</p>`}
    ${dialog.error ? dialogError(dialog.error) : nothing}
    <p class="q-said sr-only" role="status">${dialog.said ?? ""}</p>
    ${shown.length ? html`<p class="q-foot">${t(hass, canManage ? "queue_foot" : "queue_foot_view")}</p>` : nothing}`;
}
