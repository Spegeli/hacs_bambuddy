// BamBuddy's print queue in the card: the chip, the Status block "Up next"
// and the dialog -- release, print here, cancel, move, the filament question.
import { afterEach, describe, expect, it, vi } from "vitest";

import "../src/index";
import { deficitLine, deficitOf, forgetPictures, missingOf, slotName } from "../src/queue";
import { findPrinter } from "../src/discovery";
import type { PrinterRefs } from "../src/types";
import { makeHass, x1c, type FakeCard, type FakeHass } from "./fixtures";
import { declarations, find, findAll, root, settle, text } from "./helpers";
import { cardFor, keyPress, useCardPage } from "./card-helpers";

useCardPage();
afterEach(() => forgetPictures());

const JOBS: Record<string, unknown>[] = [
  {
    id: 1,
    name: "Halterung_Lampe_v3",
    print_time: 8040,
    grams: 48,
    material: "PLA",
    color: "FF0000",
    waiting: "release",
    scheduled_time: null,
    offer: "release",
    any_model: null,
    unassigned: false,
    picks_printer: false,
    thumbnail: "/api/bambuddy/queue/e1/1/thumbnail",
  },
  {
    id: 4,
    name: "Zahnrad_Satz",
    print_time: 2280,
    grams: 9,
    material: "PETG",
    color: null,
    waiting: "turn_next",
    offer: "print_here",
    any_model: "X1C",
    unassigned: false,
    picks_printer: false,
    thumbnail: "/api/bambuddy/queue/e1/4/thumbnail",
  },
  { id: 7, name: "Ersatzteil", waiting: "turn_later", offer: "print_here", unassigned: true, picks_printer: false },
  { id: 9, name: "Mehrere_Modelle", waiting: "scheduled", scheduled_time: "2026-12-05T14:00:00+00:00", offer: "release", picks_printer: true },
];

type Options = { canManage?: boolean; config?: Record<string, unknown>; language?: string; callService?: (call: { service: string; data?: Record<string, unknown> }) => Promise<unknown>; fetchWithAuth?: (path: string) => Promise<Response> };

async function card(options: Options = {}): Promise<{ card: FakeCard; hass: FakeHass }> {
  return cardFor("x1c", {
    printer: { queue: { jobs: JOBS, canManage: options.canManage ?? true } },
    config: { header_chips: ["queue"], ...(options.config ?? {}) },
    ...(options.language ? { language: options.language } : {}),
    ...(options.callService ? { callService: options.callService as never } : {}),
    ...(options.fetchWithAuth ? { fetchWithAuth: options.fetchWithAuth } : {}),
  });
}

async function openDialog(mounted: { card: FakeCard }): Promise<void> {
  tap(mounted.card, ".queue-chip");
  await mounted.card.updateComplete;
}

const rows = (c: FakeCard): string[] => findAll(c, ".q-row .q-name").map(text);
const plain = (value: string): string => value.replace(/ /g, " ");
const tap = (c: FakeCard, selector: string): void => (find(c, selector) as HTMLElement).click();
const refusal = (key: string, placeholders: Record<string, string>, message = "refused") =>
  Object.assign(new Error(message), { translation_domain: "bambuddy", translation_key: key, translation_placeholders: placeholders, message });

describe("the queue's chip and block", () => {
  it("shows a chip with the count and a block with the job BamBuddy starts next", async () => {
    const { card: c } = await card();
    expect(text(find(c, ".queue-chip"))).toBe("Queue 4");
    expect(find(c, ".queue-chip")?.getAttribute("aria-label")).toBe("4 in the queue");
    expect(text(find(c, ".queue .section-label"))).toBe("Up next");
    // The first job waits for its release: BamBuddy passes it by.
    expect(text(find(c, ".q-next .q-name"))).toBe("Zahnrad_Satz");
    expect(plain(text(find(c, ".q-next .q-facts")))).toBe("38 min · 9 g · PETG · for any X1C");
    expect(text(find(c, ".q-next .q-wait"))).toBe("Next in line");
    expect(text(find(c, ".q-next .q-release"))).toBe("Print on this printer");
    expect(text(find(c, ".queue-more"))).toBe("+ 3 more (1 waits for release)");
  });

  it("shows the first job with its button while every job waits for something", async () => {
    const { card: c } = await cardFor("x1c", { printer: { queue: { jobs: [JOBS[0] as Record<string, unknown>, JOBS[3] as Record<string, unknown>] } } });
    expect(text(find(c, ".q-next .q-name"))).toBe("Halterung_Lampe_v3");
    expect(text(find(c, ".q-next .q-wait"))).toBe("Waiting for release");
    expect(text(find(c, ".q-next .q-release"))).toBe("Release");
    // Only the shown job waits for a release: nothing in brackets.
    expect(text(find(c, ".queue-more"))).toBe("+ 1 more");
    expect(root(c).querySelector(".queue-held")).toBeNull();
  });

  it("counts the jobs that wait for a release beside the others, in German too, as text alone", async () => {
    const jobs = [JOBS[0], { id: 2, name: "Gehäuse", waiting: "filament", offer: "release" }, JOBS[1]] as Record<string, unknown>[];
    const { card: c } = await cardFor("x1c", { printer: { queue: { jobs } } });
    expect(text(find(c, ".queue-more"))).toBe("+ 2 more (2 wait for release)");
    // Only Open queue opens the dialog: the count is no button.
    expect(findAll(c, ".queue-foot button").map(text)).toEqual(["Open queue"]);
    const one = await cardFor("x1c", { printer: { queue: { jobs: [JOBS[0], JOBS[1]] as Record<string, unknown>[] } }, language: "de" });
    expect(text(find(one.card, ".queue-more"))).toBe("+ 1 weitere (1 wartet auf Freigabe)");
    const two = await cardFor("x1c", { printer: { queue: { jobs } }, language: "de" });
    expect(text(find(two.card, ".queue-more"))).toBe("+ 2 weitere (2 warten auf Freigabe)");
  });

  it("breaks the count before its bracket on a narrow card, with Open queue beside it", () => {
    // The text takes the room beside the button and wraps there; on a card
    // too narrow even for that, the button goes below and stays right.
    expect(declarations(".queue-more")).toEqual(expect.arrayContaining(["flex: 1 1 10em", "min-width: 0"]));
    expect(declarations(".queue-held")).toEqual(expect.arrayContaining(["white-space: nowrap"]));
    expect(declarations(".queue-open")).toEqual(expect.arrayContaining(["margin-left: auto"]));
  });

  it("says the next job starts once the plate is cleared, where BamBuddy waits for it here", async () => {
    const pinned = { id: 3, name: "Gehäuse_unten", waiting: "turn_next", offer: "none" };
    const mounted = await cardFor("x1c", { printer: { status: "finished", plateClearNeeded: true, queue: { jobs: [pinned] } }, config: { header_chips: ["queue"] } });
    expect(text(find(mounted.card, ".q-next .q-wait"))).toBe("Starts once the plate is cleared");
    await openDialog(mounted);
    expect(text(find(mounted.card, 'dialog .q-row[data-job="3"] .q-wait'))).toBe("Starts once the plate is cleared");
    // A job for any X1C may start on another one meanwhile.
    const model = await cardFor("x1c", { printer: { status: "finished", plateClearNeeded: true, queue: { jobs: [{ ...pinned, any_model: "X1C" }] } } });
    expect(text(find(model.card, ".q-next .q-wait"))).toBe("Next in line");
    // While a print runs, the flag may not be reset yet.
    const printing = await cardFor("x1c", { printer: { status: "printing", plateClearNeeded: true, queue: { jobs: [pinned] } } });
    expect(text(find(printing.card, ".q-next .q-wait"))).toBe("Next in line");
  });

  it("shows nothing while no job waits, and no button without Manage Queue", async () => {
    const empty = await cardFor("x1c", { printer: { queue: { jobs: [] } }, config: { header_chips: ["queue"] } });
    expect(root(empty.card).querySelector(".queue")).toBeNull();
    expect(root(empty.card).querySelector(".queue-chip")).toBeNull();
    const view = await card({ canManage: false });
    expect(root(view.card).querySelector(".q-next .q-release")).toBeNull();
    expect(root(view.card).querySelector(".queue-open")).not.toBeNull();
    const unavailable = await cardFor("x1c", { printer: { queue: "unavailable" }, config: { header_chips: ["queue"] } });
    expect(root(unavailable.card).querySelector(".queue")).toBeNull();
  });

  it("releases the next job from the block", async () => {
    const { card: c, hass } = await card();
    tap(c, ".q-next .q-release");
    await settle(c);
    expect(hass.calls.at(-1)).toMatchObject({ domain: "bambuddy", service: "release_queue_job", data: { device_id: "dev-x1c", job_id: 4 } });
  });

  it("keeps the focus on the block's button after a release from it", async () => {
    const { card: c } = await card();
    tap(c, ".q-next .q-release");
    await settle(c);
    expect(root(c).activeElement?.classList.contains("q-release")).toBe(true);
    expect(root(c).activeElement?.getAttribute("data-job")).toBe("4");
  });

  it("moves the focus to Open queue when the released job's button leaves the block", async () => {
    let c: FakeCard | undefined;
    const mounted = await card({
      callService: async () => {
        // The released job starts: the next one waits for its turn, no button.
        if (c) c.hass = mounted.hass.withState("sensor.x1c_queue", "1", { jobs: [{ id: 5, name: "Kabelclip", waiting: "turn_next", offer: "none" }], next_job: null, can_manage: true });
        return undefined;
      },
    });
    c = mounted.card;
    tap(c, ".q-next .q-release");
    await settle(c);
    expect(root(c).querySelector(".q-next .q-release")).toBeNull();
    expect(root(c).activeElement?.classList.contains("queue-open")).toBe(true);
  });

  it("keeps the keyboard in the block when the next read takes the released job's button away", async () => {
    const mounted = await card();
    const c = mounted.card;
    const button = find(c, ".q-next .q-release") as HTMLElement;
    button.focus();
    keyPress(button);
    button.click();
    await settle(c);
    // BamBuddy's answer: the job printed here is next in line, with no button.
    const pinned = { ...JOBS[1], offer: "none", any_model: null };
    c.hass = mounted.hass.withState("sensor.x1c_queue", "4", { jobs: [JOBS[0], pinned, ...JOBS.slice(2)], next_job: pinned, can_manage: true });
    await settle(c);
    expect(root(c).querySelector(".q-next .q-release")).toBeNull();
    expect(root(c).activeElement?.classList.contains("queue-open")).toBe(true);
  });

  it("keeps the keyboard in the job's row when the next read takes its release away", async () => {
    const mounted = await card();
    await openDialog(mounted);
    const c = mounted.card;
    const button = find(c, 'dialog .q-release[data-job="1"]') as HTMLElement;
    button.focus();
    keyPress(button);
    button.click();
    await settle(c);
    const released = { ...JOBS[0], waiting: "turn_next", offer: "none" };
    c.hass = mounted.hass.withState("sensor.x1c_queue", "4", { jobs: [released, ...JOBS.slice(1)], next_job: released, can_manage: true });
    await settle(c);
    expect(root(c).querySelector('dialog .q-release[data-job="1"]')).toBeNull();
    expect(root(c).activeElement?.classList.contains("q-cancel")).toBe(true);
    expect(root(c).activeElement?.getAttribute("data-job")).toBe("1");
  });

  it("writes BamBuddy's list of materials with a space after each comma", async () => {
    const { card: c } = await cardFor("x1c", {
      printer: { queue: { jobs: [{ id: 6, name: "Vase_spiral", grams: 60, material: "PLA,PETG", waiting: "filament", offer: "print_here" }] } },
    });
    expect(plain(text(find(c, ".q-next .q-facts")))).toBe("60 g · PLA, PETG");
  });

  it("opens the dialog with the filament question when the block's release meets it", async () => {
    const { card: c } = await card({
      callService: async () => {
        throw refusal("queue_filament_short", { deficit: JSON.stringify([{ ams_id: 0, tray_id: 1, type: "PLA", required: 48, remaining: 20 }]) });
      },
    });
    tap(c, ".q-next .q-release");
    await settle(c);
    expect(find(c, "dialog")).not.toBeNull();
    expect(findAll(c, ".q-ask-line").map(text).map(plain)).toEqual(["Not enough filament for this job:", "AMS A, slot 2 (PLA): 48 g needed, 20 g left.", "Release anyway?"]);
  });

  it("opens the dialog from the block", async () => {
    const { card: c } = await card({ config: { header_chips: [] } });
    tap(c, ".queue-open");
    await c.updateComplete;
    expect(text(find(c, "#dlg-title"))).toBe("Queue · Workshop");
  });
});

describe("the queue dialog", () => {
  it("lists the jobs with what each offers", async () => {
    const mounted = await card();
    await openDialog(mounted);
    const c = mounted.card;
    expect(rows(c)).toEqual(["Halterung_Lampe_v3", "Zahnrad_Satz", "Ersatzteil", "Mehrere_Modelle"]);
    expect(findAll(c, ".q-row").map((row) => text(row.querySelector(".q-release")))).toEqual(["Release", "Print on this printer", "Print on this printer", "Release now"]);
    expect(findAll(c, ".q-row .q-facts").map(text).map(plain)).toEqual(["2 h 14 min · 48 g · PLA", "38 min · 9 g · PETG · for any X1C", "no printer", ""]);
    expect(findAll(c, ".q-row .q-wait").map(text)[1]).toBe("Next in line");
    expect(text(find(c, ".q-row:last-child .q-note"))).toBe("BamBuddy picks the printer itself.");
    expect(text(find(c, ".q-foot"))).toBe("Drag the handle to reorder. BamBuddy starts released jobs as soon as the printer is free.");
    expect(findAll(c, ".q-handle")).toHaveLength(4);
    expect(find(c, ".q-handle")?.getAttribute("aria-label")).toBe("Move: Halterung_Lampe_v3, place 1 of 4");
  });

  it("only shows without Manage Queue, and says why", async () => {
    const mounted = await card({ canManage: false });
    await openDialog(mounted);
    const c = mounted.card;
    expect(findAll(c, ".q-handle")).toHaveLength(0);
    expect(findAll(c, ".q-release")).toHaveLength(0);
    expect(findAll(c, ".q-cancel")).toHaveLength(0);
    expect(text(find(c, ".dlg-note"))).toContain("You can only view the queue.");
    expect(text(find(c, ".q-foot"))).toBe("BamBuddy starts released jobs as soon as the printer is free.");
  });

  it("prints a job for any printer of its model here", async () => {
    const mounted = await card();
    await openDialog(mounted);
    findAll<HTMLButtonElement>(mounted.card, "dialog .q-release")[1]?.click();
    await settle(mounted.card);
    expect(mounted.hass.calls.at(-1)).toMatchObject({ service: "release_queue_job", data: { job_id: 4 } });
    expect(text(find(mounted.card, ".q-said"))).toBe("Released.");
  });

  it("asks before it cancels, and the question goes back with Back or Escape", async () => {
    const mounted = await card();
    await openDialog(mounted);
    const c = mounted.card;
    tap(c, '.q-cancel[data-job="4"]');
    await c.updateComplete;
    expect(text(find(c, ".q-ask"))).toBe("Cancel “Zahnrad_Satz”? It stays in BamBuddy's history. Back Cancel job");
    tap(c, ".q-ask .q-back");
    await c.updateComplete;
    expect(root(c).querySelector(".q-ask")).toBeNull();
    tap(c, '.q-cancel[data-job="4"]');
    await c.updateComplete;
    find(c, "dialog")?.dispatchEvent(new Event("cancel", { cancelable: true }));
    await c.updateComplete;
    expect(root(c).querySelector(".q-ask")).toBeNull();
    expect(find(c, "dialog")).not.toBeNull();
    tap(c, '.q-cancel[data-job="4"]');
    await c.updateComplete;
    tap(c, ".q-cancel-yes");
    await settle(c);
    expect(mounted.hass.calls.at(-1)).toMatchObject({ service: "cancel_queue_job", data: { device_id: "dev-x1c", job_id: 4 } });
  });

  it("moves a job by the arrow keys on its handle", async () => {
    const mounted = await card();
    await openDialog(mounted);
    const c = mounted.card;
    const handles = (): HTMLElement[] => findAll<HTMLElement>(c, ".q-handle");
    keyPress(handles()[2] as HTMLElement, "ArrowUp");
    await settle(c);
    expect(mounted.hass.calls.at(-1)).toMatchObject({ service: "move_queue_job", data: { job_id: 7, position: 2 } });
    expect(text(find(c, ".q-said"))).toBe("Ersatzteil now at place 2");
    keyPress(handles()[0] as HTMLElement, "End");
    await settle(c);
    expect(mounted.hass.calls.at(-1)).toMatchObject({ data: { job_id: 1, position: 4 } });
    const before = mounted.hass.calls.length;
    keyPress(handles()[0] as HTMLElement, "ArrowUp");
    keyPress(handles()[3] as HTMLElement, "ArrowDown");
    keyPress(handles()[1] as HTMLElement, "x");
    await settle(c);
    expect(mounted.hass.calls).toHaveLength(before);
  });

  it("moves a job by dragging its handle", async () => {
    const mounted = await card();
    await openDialog(mounted);
    const c = mounted.card;
    findAll<HTMLElement>(c, ".q-row").forEach((row, index) => {
      row.getBoundingClientRect = () => ({ top: index * 50, height: 50, bottom: index * 50 + 50, left: 0, right: 100, width: 100, x: 0, y: index * 50, toJSON: () => ({}) });
    });
    const handle = findAll<HTMLElement>(c, ".q-handle")[0] as HTMLElement;
    handle.dispatchEvent(new PointerEvent("pointerdown", { button: 0, pointerId: 1, bubbles: true }));
    await c.updateComplete;
    expect(find(c, ".q-row.dragging")).not.toBeNull();
    window.dispatchEvent(new PointerEvent("pointermove", { clientY: 120, pointerId: 1 }));
    await c.updateComplete;
    expect(rows(c)).toEqual(["Zahnrad_Satz", "Ersatzteil", "Halterung_Lampe_v3", "Mehrere_Modelle"]);
    window.dispatchEvent(new PointerEvent("pointerup", { pointerId: 1 }));
    await settle(c);
    expect(mounted.hass.calls.at(-1)).toMatchObject({ service: "move_queue_job", data: { job_id: 1, position: 3 } });
    expect(root(c).querySelector(".q-row.dragging")).toBeNull();
  });

  it("asks before a release despite BamBuddy's filament check, and releases anyway", async () => {
    let first = true;
    const mounted = await card({
      callService: async (call) => {
        if (call.service === "release_queue_job" && first) {
          first = false;
          throw refusal("queue_filament_short", {
            deficit: JSON.stringify([
              { ams_id: 0, tray_id: 1, type: "PLA", required: 48, remaining: 20 },
              { ams_id: null, tray_id: null, type: "PETG", required: 12.4, remaining: null },
            ]),
          });
        }
        return undefined;
      },
    });
    await openDialog(mounted);
    const c = mounted.card;
    tap(c, "dialog .q-release");
    await settle(c);
    expect(findAll(c, ".q-ask-line").map(text).map(plain)).toEqual([
      "Not enough filament for this job:",
      "AMS A, slot 2 (PLA): 48 g needed, 20 g left.",
      "PETG: 12 g needed.",
      "Release anyway?",
    ]);
    tap(c, ".q-anyway");
    await settle(c);
    expect(mounted.hass.calls.at(-1)).toMatchObject({ service: "release_queue_job", data: { job_id: 1, ignore_filament: true } });
    expect(root(c).querySelector(".q-ask")).toBeNull();
  });

  it("names the short spools beside a filament loaded in no slot, as BamBuddy 1.4.1 answers both at once", async () => {
    const mounted = await card({
      callService: async (call) => {
        if (call.service === "release_queue_job" && !call.data?.["ignore_filament"]) {
          throw refusal("queue_filament_missing_short", {
            missing: JSON.stringify(["PETG"]),
            deficit: JSON.stringify([{ ams_id: 0, tray_id: 1, type: "PLA", required: 48, remaining: 20 }]),
          });
        }
        return undefined;
      },
    });
    await openDialog(mounted);
    const c = mounted.card;
    tap(c, "dialog .q-release");
    await settle(c);
    expect(findAll(c, ".q-ask-line").map(text).map(plain)).toEqual([
      "Loaded in no slot: PETG.",
      "Not enough filament for this job:",
      "AMS A, slot 2 (PLA): 48 g needed, 20 g left.",
      "Release anyway?",
    ]);
    tap(c, ".q-anyway");
    await settle(c);
    expect(mounted.hass.calls.at(-1)).toMatchObject({ service: "release_queue_job", data: { job_id: 1, ignore_filament: true } });
    expect(root(c).querySelector(".q-ask")).toBeNull();
  });

  it("names a filament loaded in no slot, and says other refusals in the dialog", async () => {
    let answer: unknown = refusal("queue_filament_missing", { missing: JSON.stringify(["PETG", "TPU"]) });
    const mounted = await card({
      callService: async () => {
        throw answer;
      },
    });
    await openDialog(mounted);
    const c = mounted.card;
    tap(c, "dialog .q-release");
    await settle(c);
    expect(findAll(c, ".q-ask-line").map(text)).toEqual(["Loaded in no slot: PETG, TPU.", "Release anyway?"]);
    answer = { message: "BamBuddy refused: Budget exceeded" };
    tap(c, ".q-ask .q-back");
    await c.updateComplete;
    tap(c, "dialog .q-release");
    await settle(c);
    expect(text(find(c, ".dlg-error"))).toBe("BamBuddy refused: Budget exceeded");
  });

  it("loads the job's picture with the user's sign-in", async () => {
    const fetched: string[] = [];
    const created = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:picture-1");
    const mounted = await card({
      fetchWithAuth: async (path) => {
        fetched.push(path);
        return new Response(new Blob(["png"]), { status: 200 });
      },
    });
    await settle(mounted.card);
    // The block's job: the one BamBuddy starts next.
    expect(fetched).toEqual(["/api/bambuddy/queue/e1/4/thumbnail"]);
    expect(find<HTMLImageElement>(mounted.card, ".q-next img.q-pic")?.getAttribute("src")).toBe("blob:picture-1");
    created.mockRestore();
  });

  it("keeps the placeholder where the picture does not load", async () => {
    const mounted = await card({ fetchWithAuth: async () => new Response("", { status: 404 }) });
    await settle(mounted.card);
    expect(text(find(mounted.card, ".q-next .q-pic"))).toBe("3MF");
  });

  it("speaks German", async () => {
    const mounted = await card({ language: "de" });
    await openDialog(mounted);
    const c = mounted.card;
    expect(text(find(c, "#dlg-title"))).toBe("Warteschlange · Workshop");
    expect(findAll(c, ".q-row").map((row) => text(row.querySelector(".q-release")))).toEqual(["Freigeben", "Auf diesem Drucker drucken", "Auf diesem Drucker drucken", "Jetzt freigeben"]);
    expect(findAll(c, ".q-row .q-wait").map(text).slice(0, 3)).toEqual(["Wartet auf Freigabe", "Als Nächstes an der Reihe", "Danach an der Reihe"]);
  });
});

describe("the queue's edges", () => {
  it("reads only the jobs the sensor lists right, and falls back for an unknown state", async () => {
    const mounted = await cardFor("x1c", {
      printer: { queue: { jobs: [null, { name: "no id" }, { id: 5, waiting: "odd", offer: "odd" }] as unknown as Record<string, unknown>[] } },
      config: { header_chips: ["queue"] },
    });
    await openDialog(mounted);
    expect(rows(mounted.card)).toEqual(["#5"]);
    expect(text(find(mounted.card, ".q-row .q-wait"))).toBe("Later in line");
    expect(findAll(mounted.card, "dialog .q-release")).toHaveLength(0);
  });

  it("drags only with the main button, to the end when below every row, and sends nothing for no move", async () => {
    const mounted = await card();
    await openDialog(mounted);
    const c = mounted.card;
    findAll<HTMLElement>(c, ".q-row").forEach((row, index) => {
      row.getBoundingClientRect = () => ({ top: index * 50, height: 50, bottom: index * 50 + 50, left: 0, right: 100, width: 100, x: 0, y: index * 50, toJSON: () => ({}) });
    });
    const handle = (): HTMLElement => findAll<HTMLElement>(c, ".q-handle")[1] as HTMLElement;
    handle().dispatchEvent(new PointerEvent("pointerdown", { button: 2, pointerId: 1, bubbles: true }));
    await c.updateComplete;
    expect(root(c).querySelector(".q-row.dragging")).toBeNull();
    const before = mounted.hass.calls.length;
    handle().dispatchEvent(new PointerEvent("pointerdown", { button: 0, pointerId: 1, bubbles: true }));
    window.dispatchEvent(new PointerEvent("pointermove", { clientY: 60, pointerId: 1 }));
    window.dispatchEvent(new PointerEvent("pointercancel", { pointerId: 1 }));
    await settle(c);
    expect(mounted.hass.calls).toHaveLength(before);
    const moving = handle();
    moving.dispatchEvent(new PointerEvent("pointerdown", { button: 0, pointerId: 1, bubbles: true }));
    window.dispatchEvent(new PointerEvent("pointermove", { clientY: 900, pointerId: 1 }));
    window.dispatchEvent(new PointerEvent("pointerup", { pointerId: 1 }));
    await settle(c);
    expect(mounted.hass.calls.at(-1)).toMatchObject({ service: "move_queue_job", data: { job_id: 4, position: 4 } });
  });

  it("says a refusal that is no error object", async () => {
    const mounted = await card({
      callService: async () => {
        throw "boom";
      },
    });
    await openDialog(mounted);
    tap(mounted.card, "dialog .q-release");
    await settle(mounted.card);
    expect(find(mounted.card, ".dlg-error")).not.toBeNull();
  });

  it("sets a question apart from the job's lines above it", () => {
    expect(declarations(".q-ask")).toEqual(expect.arrayContaining(["border-top: 1px solid var(--bb-line)", "padding-top: 8px"]));
  });

  it("gives each line of the filament question its own line", () => {
    // One text for the screen reader, its lines stacked as before.
    expect(declarations(".q-ask-text")).toEqual(expect.arrayContaining(["display: flex", "flex-direction: column", "gap: 6px"]));
  });

  it("shows the empty dialog of a queue just emptied", async () => {
    const mounted = await card();
    await openDialog(mounted);
    mounted.card.hass = mounted.hass.withState("sensor.x1c_queue", "0", { jobs: [], next_job: null, can_manage: true });
    await mounted.card.updateComplete;
    expect(text(find(mounted.card, "dialog .hms-empty"))).toBe("No job is waiting.");
    // Nothing to drag or release: the foot note goes too.
    expect(root(mounted.card).querySelector("dialog .q-foot")).toBeNull();
  });

  it("offers nothing with Hide controls, and says nothing of the key", async () => {
    const mounted = await card({ config: { read_only: true } });
    await openDialog(mounted);
    expect(findAll(mounted.card, ".q-release")).toHaveLength(0);
    expect(findAll(mounted.card, ".q-handle")).toHaveLength(0);
    expect(root(mounted.card).querySelector(".dlg-note")).toBeNull();
  });

  it("says the count alone as a compact chip", async () => {
    const { card: c } = await card({ config: { compact_chips: true } });
    expect(text(find(c, ".queue-chip"))).toContain("4");
    expect(find(c, ".queue-chip")?.getAttribute("title")).toBe("4 in the queue");
  });

  it("sends one release while the first waits", async () => {
    let answer: () => void = () => undefined;
    const mounted = await card({ callService: () => new Promise((resolve) => (answer = () => resolve(undefined))) });
    tap(mounted.card, ".q-next .q-release");
    await mounted.card.updateComplete;
    // Waiting, as the card's other buttons wait: still focusable, a second press does nothing.
    const waiting = find(mounted.card, ".q-next .q-release");
    expect([waiting?.hasAttribute("disabled"), waiting?.getAttribute("aria-disabled")]).toEqual([false, "true"]);
    tap(mounted.card, ".q-next .q-release");
    answer();
    await settle(mounted.card);
    expect(mounted.hass.calls.filter((call) => call.service === "release_queue_job")).toHaveLength(1);
    // Released from the block: no dialog opens.
    expect(root(mounted.card).querySelector("dialog")).toBeNull();
  });

  it("says a refused cancel and a refused move in the dialog", async () => {
    const mounted = await card({
      callService: async () => {
        throw { message: "nope" };
      },
    });
    await openDialog(mounted);
    const c = mounted.card;
    tap(c, '.q-cancel[data-job="4"]');
    await c.updateComplete;
    tap(c, ".q-cancel-yes");
    await settle(c);
    expect(text(find(c, ".dlg-error"))).toBe("nope");
    keyPress(findAll<HTMLElement>(c, ".q-handle")[1] as HTMLElement, "Home");
    await settle(c);
    expect(text(find(c, ".dlg-error"))).toBe("nope");
    expect(mounted.hass.calls.at(-1)).toMatchObject({ service: "move_queue_job", data: { job_id: 4, position: 1 } });
  });
});

describe("the queue's waiting states, drags, names and focus", () => {
  it("says a job without a printer waits for one, and is never next", async () => {
    const mounted = await cardFor("x1c", {
      printer: { queue: { jobs: [{ id: 7, name: "Ersatzteil", waiting: "printer", offer: "print_here", unassigned: true }] } },
      config: { header_chips: ["queue"] },
    });
    expect(text(find(mounted.card, ".q-next .q-wait"))).toBe("Waiting for a printer");
  });

  it("ends a drag with Escape, sends no move, and keeps the dialog", async () => {
    const mounted = await card();
    await openDialog(mounted);
    const c = mounted.card;
    findAll<HTMLElement>(c, ".q-row").forEach((row, index) => {
      row.getBoundingClientRect = () => ({ top: index * 50, height: 50, bottom: index * 50 + 50, left: 0, right: 100, width: 100, x: 0, y: index * 50, toJSON: () => ({}) });
    });
    const before = mounted.hass.calls.length;
    (findAll<HTMLElement>(c, ".q-handle")[0] as HTMLElement).dispatchEvent(new PointerEvent("pointerdown", { button: 0, pointerId: 1, bubbles: true }));
    window.dispatchEvent(new PointerEvent("pointermove", { clientY: 120, pointerId: 1 }));
    const escape = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    window.dispatchEvent(escape);
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "a", bubbles: true }));
    window.dispatchEvent(new PointerEvent("pointerup", { pointerId: 1 }));
    await settle(c);
    expect(escape.defaultPrevented).toBe(true);
    expect(mounted.hass.calls).toHaveLength(before);
    expect(root(c).querySelector(".q-row.dragging")).toBeNull();
    expect(rows(c)[0]).toBe("Halterung_Lampe_v3");
    expect(find(c, "dialog")).not.toBeNull();
  });

  it("says the filament question with Back, and Escape goes back to the button that asked", async () => {
    const mounted = await card({
      callService: async () => {
        throw refusal("queue_filament_missing", { missing: JSON.stringify(["PETG"]) });
      },
    });
    await openDialog(mounted);
    const c = mounted.card;
    tap(c, 'dialog .q-release[data-job="4"]');
    await settle(c);
    expect(text(find(c, ".q-ask .q-back"))).toBe("Back");
    expect(find(c, ".q-ask")?.getAttribute("aria-describedby")).toBe("q-ask-4");
    find(c, "dialog")?.dispatchEvent(new Event("cancel", { cancelable: true }));
    await settle(c);
    expect(root(c).activeElement?.getAttribute("data-job")).toBe("4");
    expect(root(c).activeElement?.classList.contains("q-release")).toBe(true);
    expect(find(c, 'dialog .q-release[data-job="4"]')?.getAttribute("aria-describedby")).toBe("q-name-4");
  });

  it("closes the dialog with Escape when the job asked about has left", async () => {
    const mounted = await card();
    await openDialog(mounted);
    const c = mounted.card;
    tap(c, '.q-cancel[data-job="4"]');
    await c.updateComplete;
    c.hass = mounted.hass.withState("sensor.x1c_queue", "1", { jobs: [JOBS[0]], next_job: JOBS[0], can_manage: true });
    await c.updateComplete;
    find(c, "dialog")?.dispatchEvent(new Event("cancel", { cancelable: true }));
    await settle(c);
    expect(root(c).querySelector(".q-ask")).toBeNull();
  });

  it("asks a failed picture again after a minute", async () => {
    let calls = 0;
    const created = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:picture-2");
    const now = vi.spyOn(Date, "now");
    now.mockReturnValue(1_000_000);
    const mounted = await card({
      fetchWithAuth: async () => {
        calls += 1;
        return calls === 1 ? new Response("", { status: 502 }) : new Response(new Blob(["png"]), { status: 200 });
      },
    });
    await settle(mounted.card);
    mounted.card.hass = mounted.hass.withState("sensor.x1c_queue", "4", { jobs: JOBS, next_job: JOBS[0], can_manage: true, at: 1 });
    await settle(mounted.card);
    expect(calls).toBe(1);
    now.mockReturnValue(1_000_000 + 61_000);
    mounted.card.hass = mounted.hass.withState("sensor.x1c_queue", "4", { jobs: JOBS, next_job: JOBS[0], can_manage: true, at: 2 });
    await settle(mounted.card);
    expect(calls).toBe(2);
    expect(find<HTMLImageElement>(mounted.card, ".q-next img.q-pic")?.getAttribute("src")).toBe("blob:picture-2");
    now.mockRestore();
    created.mockRestore();
  });
});

describe("the queue's helpers", () => {
  const hass = makeHass({ devices: x1c() });
  const ctx = { hass, refs: findPrinter(hass, "dev-x1c") as PrinterRefs };
  it("names slots as the card does elsewhere", () => {
    expect(plain(slotName(ctx, 0, 1) ?? "")).toBe("AMS A, slot 2");
    expect(slotName(ctx, 255, 0)).toBe("external spool");
    expect(slotName(ctx, null, 0)).toBeUndefined();
  });

  it("reads the materials the integration passes on", () => {
    expect(missingOf(undefined)).toEqual([]);
    expect(missingOf("{")).toEqual([]);
    expect(missingOf(JSON.stringify({ a: 1 }))).toEqual([]);
    expect(missingOf(JSON.stringify(["PETG", 3]))).toEqual(["PETG"]);
  });

  it("reads the deficit the integration passes on", () => {
    expect(deficitOf("not json")).toEqual([]);
    expect(deficitOf(JSON.stringify([{ ams_id: 1, tray_id: 0, type: "PLA", required: 5, remaining: 1 }, "x"]))).toEqual([
      { amsId: 1, trayId: 0, type: "PLA", required: 5, remaining: 1 },
    ]);
    expect(plain(deficitLine(ctx, { amsId: 0, trayId: 0, type: "PLA", required: 5, remaining: 1 }))).toBe("AMS A, slot 1 (PLA): 5 g needed, 1 g left.");
  });
});
