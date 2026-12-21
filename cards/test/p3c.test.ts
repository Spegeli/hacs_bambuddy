// The P3C and its AMS 3P: seven PrintTools in its rack (five fitted from
// the factory), seven slots the printer loads by hand feed, BamBuddy loads
// and unloads nothing else while the AMS 3P is reported.
import { describe, expect, it } from "vitest";

import "../src/index";
import { globalTray, unitName } from "../src/inventory-dialog";

import { P3C_INPUTS, P3C_SLOTS, makeHass, mountCard, p3c, type SlotSpec, type ToolSpec } from "./fixtures";
import { find, findAll, NBSP, showView, styleText, text } from "./helpers";
import { confirmDialog, useCardPage } from "./card-helpers";
import { menuItem } from "./feature-helpers";

useCardPage();

type Devices = ReturnType<typeof p3c>;

async function p3cCard(devices: Devices = p3c(), language = "de") {
  const hass = makeHass({ devices, language });
  const card = await mountCard(hass, { printer: "dev-p3c" });
  return { card, hass };
}

const tools = (change: (tool: ToolSpec, number: number) => ToolSpec | null): (ToolSpec | null)[] =>
  [2.4, 0.8, 1.6, 0, 0.5, null, null].map((hours, index) =>
    hours === null ? null : change({ hours, hasFilament: index < 3, fedBy: "ams" }, index + 1),
  );
const slotAction = (row: Element | undefined): string => text(row?.querySelector(".btn:not(.edit)") ?? null) || text(row?.querySelector(".slot-hint") ?? null);

describe("the P3C's PrintTools", () => {
  it("seven tool tiles and no eighth", async () => {
    const { card } = await p3cCard();
    expect(findAll(card, ".tool-tile").map((each) => text(each.querySelector(".tool-number")))).toEqual(["1", "2", "3", "4", "5", "6", "7"]);
    // Places 6 and 7 hold no PrintTool from the factory.
    expect(findAll(card, ".tool-tile.missing").map((each) => each.getAttribute("title"))).toEqual(["Druckwerkzeug 6 · nicht gemeldet", "Druckwerkzeug 7 · nicht gemeldet"]);
    expect(find(card, ".tool-tiles")?.classList.contains("seven")).toBe(true);
    // Seven a row, four and three on a narrow card.
    expect(styleText()).toMatch(/\.tool-tiles\.seven \{\s*grid-template-columns: repeat\(7, minmax\(0, 1fr\)\);/);
    expect(styleText()).toMatch(/@container \(max-width: 260px\) \{[^@]*\.tool-tiles\.seven \{\s*grid-template-columns: repeat\(4, minmax\(0, 1fr\)\);/);
  });

  it("runs a rack the card does not know to its highest tool", async () => {
    // A later rack printer: its six tool sensors, the fifth not reported.
    const six = tools((tool) => tool).slice(0, 6);
    const { card } = await p3cCard(p3c({ model: "P4X", tools: [...six.slice(0, 4), null, { hours: 1, hasFilament: false }] }));
    expect(findAll(card, ".tool-tile").map((each) => text(each.querySelector(".tool-number")))).toEqual(["1", "2", "3", "4", "5", "6"]);
    expect(find(card, ".tool-tiles")?.classList.contains("seven")).toBe(false);
  });

  it("tool 2's dialog says AMS 3P, Fach 2", async () => {
    const { card } = await p3cCard();
    find<HTMLButtonElement>(card, '.tool-tile[data-tool="2"]')?.click();
    await card.updateComplete;
    expect(findAll(card, "dialog .spec-row").map(text)).toContain("Gespeist vonAMS 3P, Fach 2");
  });

  it("the nozzle row reads 5 × …", async () => {
    const { card } = await p3cCard();
    (await menuItem(card, "Druckerinformationen")).click();
    await card.updateComplete;
    expect(text(findAll(card, "dialog .spec-row").find((each) => text(each).startsWith("Düsen")) ?? null)).toBe(`Düsen 5 × 0,4${NBSP}mm · Gehärteter Stahl · 1,75${NBSP}mm`);
  });
});

describe("the P3C's AMS 3P", () => {
  it("the AMS 3P shows its seven slots in one row at 400 px", async () => {
    const { card } = await p3cCard();
    const slots = find(card, ".ams-column .ams-slots");
    expect(slots?.classList.contains("seven")).toBe(true);
    expect(slots?.classList.contains("nine")).toBe(false);
    expect(findAll(card, ".ams-column .ams-slot")).toHaveLength(7);
    // Four and three a row; seven in one row where the card has room.
    expect(styleText()).toMatch(/\.ams-slots\.seven \{\s*display: grid;\s*grid-template-columns: repeat\(4, auto\);/);
    // From 320 px: the layout scan measured the seven inside the strip's content box, clear of
    // the chevron's room, from 318 px, with short or long material names alike.
    expect(styleText()).toMatch(/@container \(min-width: 320px\) \{\s*\.ams-slots\.seven \{\s*grid-template-columns: repeat\(7, auto\);\s*column-gap: 6px;/);
    // Under 200 px three a row, as the AMS 3H's nine.
    expect(styleText()).toMatch(/@container \(max-width: 200px\) \{[^@]*\.ams-slots\.nine,\s*\.ams-slots\.seven \{\s*grid-template-columns: repeat\(3, auto\);/);
  });

  it("slot 4 offers Load with the hand-feed text", async () => {
    const { card, hass } = await p3cCard();
    await showView(card, "Filament");
    const row = findAll(card, ".unit .slot")[3];
    expect(slotAction(row)).toBe("Laden");
    row?.querySelector<HTMLButtonElement>(".btn:not(.edit)")?.click();
    await card.updateComplete;
    expect(text(find(card, "dialog #dlg-text"))).toBe(
      "Der Drucker holt Druckwerkzeug 4 und bittet dich dann am Bildschirm, das Filament von Hand in Fach 4 zu schieben.",
    );
    await confirmDialog(card);
    expect(hass.calls.at(-1)).toMatchObject({ service: "load_filament", data: { entity_id: expect.stringContaining("ams_33_slot_4") } });
  });

  it("slot 2 offers Unload", async () => {
    const { card, hass } = await p3cCard();
    await showView(card, "Filament");
    const row = findAll(card, ".unit .slot")[1];
    expect(slotAction(row)).toBe("Entladen");
    row?.querySelector<HTMLButtonElement>(".btn:not(.edit)")?.click();
    await card.updateComplete;
    expect(text(find(card, "dialog #dlg-text"))).toBe("Der Drucker holt Druckwerkzeug 2, heizt es auf und schneidet das Filament ab. Danach ziehst du es oben am AMS von Hand heraus.");
    await confirmDialog(card);
    expect(hass.calls.at(-1)).toMatchObject({ service: "unload_filament", data: { entity_id: expect.stringContaining("ams_33_slot_2") } });
  });

  it("slot 6 with a spool but no tool offers nothing", async () => {
    const { card } = await p3cCard();
    await showView(card, "Filament");
    const rows = findAll(card, ".unit .slot");
    expect(text(rows[5]?.querySelector(".slot-name") ?? null)).toBe("PLA Basic");
    expect(slotAction(rows[5])).toBe("");
    expect(slotAction(rows[6])).toBe("");
  });

  it("shows no external inputs beside the AMS 3P, also one in use", async () => {
    const inputs = P3C_INPUTS.map((input) => (input.trayId === 255 ? { name: "Generic PLA", type: "PLA", color: "#FFFFFF", remaining: null, active: true, trayId: 255 } : input));
    const { card } = await p3cCard(p3c({ externalSpools: inputs }));
    await showView(card, "Filament");
    expect(findAll(card, ".unit")).toHaveLength(1);
  });
});

describe("a P3C's other units beside its AMS 3P", () => {
  const ht: SlotSpec = { name: "PA6-CF", type: "PA6-CF", color: "#2B2B2B", remaining: 55, trayId: 128, drying: [80, 10] };

  it("an AMS HT beside the AMS 3P has no Load and carries the note", async () => {
    const { card } = await p3cCard(p3c({}, { ht }));
    await showView(card, "Filament");
    const units = findAll(card, ".unit");
    expect(units).toHaveLength(2);
    const other = units[1];
    expect(slotAction(other?.querySelector(".slot") ?? undefined)).toBe("");
    expect(text(other?.querySelector(".note") ?? null)).toBe("Laden und Entladen gehen bei dieser Einheit nur am Drucker.");
    // Below its head, in its body.
    expect(other?.querySelector(".unit-head .note")).toBeNull();
    // The AMS 3P carries no note.
    expect(units[0]?.querySelector(".note")).toBeNull();
  });

  it("an AMS HT's slot in use offers no Unload beside the AMS 3P", async () => {
    const { card } = await p3cCard(p3c({}, { ht: { ...ht, active: true } }));
    await showView(card, "Filament");
    expect(slotAction(findAll(card, ".unit")[1]?.querySelector(".slot") ?? undefined)).toBe("");
  });

  it("hides the note while the unit is folded", async () => {
    const hass = makeHass({ devices: p3c({}, { ht }), language: "de" });
    const card = await mountCard(hass, { printer: "dev-p3c", ams_folding: "folded" });
    await showView(card, "Filament");
    expect(find(card, ".unit .note")).toBeNull();
  });

  it("an AMS HT's empty slot shows nothing of an input", async () => {
    // Input 255 feeds tool 1 and holds a spool; the AMS HT's slot 1 is empty.
    const inputs = P3C_INPUTS.map((input) => (input.trayId === 255 ? { name: "Generic PLA", type: "PLA", color: "#FFFFFF", remaining: null, trayId: 255 } : input));
    const { card } = await p3cCard(p3c({ externalSpools: inputs }, { ht: { trayId: 128 } }));
    await showView(card, "Filament");
    expect(text(findAll(card, ".unit")[1]?.querySelector(".slot-name") ?? null)).toBe("Leer");
  });

  it("loads and unloads the AMS HT where no AMS 3P is reported", async () => {
    const { card } = await p3cCard(p3c({}, { withAms: false, ht }));
    await showView(card, "Filament");
    const unit = findAll(card, ".unit")[0];
    expect(slotAction(unit?.querySelector(".slot") ?? undefined)).toBe("Laden");
    expect(unit?.querySelector(".note")).toBeNull();
  });
});

describe("an empty rack slot whose spool sits on its tool's input", () => {
  // TPU through tool 5's bypass inlet: slot 5 reads empty, input 251 holds it.
  const inputs = P3C_INPUTS.map((input) => (input.trayId === 251 ? { name: "Generic TPU", type: "TPU", color: "#FF00FF", remaining: null, trayId: 251 } : input));
  const slots = P3C_SLOTS.map((slot, index) => (index === 4 ? { trayId: slot.trayId } : slot));

  it("an empty slot shows its input's spool", async () => {
    const { card } = await p3cCard(p3c({ externalSpools: inputs }, { slots }));
    await showView(card, "Filament");
    const row = findAll(card, ".unit .slot")[4];
    expect(text(row?.querySelector(".slot-name") ?? null)).toBe("Generic TPU");
    // Its tool holds nothing: no Load either -- the filament goes in at the printer.
    expect(slotAction(row)).toBe("");
    await showView(card, "Status");
    expect(findAll(card, ".ams-column .ams-slot .swatch")[4]?.getAttribute("style")).toContain("#FF00FF");
  });

  it("unloads the rack slot, not the input", async () => {
    const { card, hass } = await p3cCard(p3c({ externalSpools: inputs, tools: tools((tool, number) => (number === 5 ? { ...tool, hasFilament: true } : tool)) }, { slots }));
    await showView(card, "Filament");
    const row = findAll(card, ".unit .slot")[4];
    expect(slotAction(row)).toBe("Entladen");
    row?.querySelector<HTMLButtonElement>(".btn:not(.edit)")?.click();
    await card.updateComplete;
    await confirmDialog(card);
    expect(hass.calls.at(-1)).toMatchObject({ service: "unload_filament", data: { entity_id: expect.stringContaining("ams_33_slot_5") } });
  });

  it("offers nothing while a paused print feeds from the input", async () => {
    // Tool 3 holds the filament of input 253, the print feeds from it, slot 3 reads empty.
    const fed = P3C_INPUTS.map((input) => (input.trayId === 253 ? { name: "Generic PLA", type: "PLA", color: "#FFFFFF", remaining: null, trayId: 253, active: true } : input));
    const empty3 = P3C_SLOTS.map((slot, index) => (index === 2 ? { trayId: slot.trayId } : slot));
    const { card } = await p3cCard(p3c({ status: "paused", externalSpools: fed }, { slots: empty3 }));
    await showView(card, "Filament");
    const row = findAll(card, ".unit .slot")[2];
    expect(text(row?.querySelector(".slot-name") ?? null)).toBe("Generic PLA");
    // The device's Unload sends no slot, which BamBuddy refuses on a rack printer.
    expect(slotAction(row)).toBe("");
  });
});

describe("BamBuddy's places of the AMS 3P", () => {
  it("the inventory names place 33 AMS 3P and tray 37 + k", () => {
    expect(unitName(33)).toBe("AMS 3P");
    expect([globalTray(33, 0), globalTray(33, 6)]).toEqual([37, 43]);
  });
});
