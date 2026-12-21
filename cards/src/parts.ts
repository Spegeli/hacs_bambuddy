// Pieces the views are built from, and what they need from the card: its
// hass and entities, its state, and its actions. A tap opens Home
// Assistant's more-info dialog where the card sets nothing itself; every
// tappable piece is a button, so it works by keyboard.
import { html, nothing, type TemplateResult } from "lit";

import { BUSY, filamentColor, formatGrams, formatNumber, formatPercent, formatState, hasValue, needsOutline, numberAttribute, numericState, stateOf, textOrUndefined } from "./format";
import { icon, type IconName } from "./icons";
import { placesOf, spoolBasics, type SpoolPlace } from "./actions";
import { LANGUAGES, t, type TextKey } from "./i18n";
import type { Settings } from "./forms";
import type { AmsRefs, Hass, HassEntityState, Heater, PrinterRefs, View } from "./types";

export interface Confirmation {
  title: string;
  text: string;
  confirm: string;
  /** The safe button's label: what stays as it is. "Cancel" when left out. */
  keep?: string;
  /** A line below the text: what else to know. */
  note?: string;
  /** A warning rather than a tip. */
  noteTone?: "info" | "warning";
  danger?: boolean;
  /** The action the confirmation sends: domain, service, data. */
  action: [string, string, Record<string, unknown>];
  key: string;
}

/** The question before a print is stopped -- the card's Stop and the HMS
 * answer that does it ask alike; the safe button keeps the print. */
export const stopQuestion = (hass: Hass, action: Confirmation["action"], key: string): Confirmation => ({
  title: t(hass, "stop_title"),
  text: t(hass, "stop_text"),
  confirm: t(hass, "stop_confirm"),
  keep: t(hass, "stop_keep"),
  danger: true,
  action,
  key,
});

/** What a view needs from the card. */
/** BamBuddy waits for the plate to be cleared before it starts the next
 * queued print -- not while a job runs: BamBuddy may not have reset its flag yet. */
export function plateToClear(ctx: Pick<CardContext, "hass" | "refs" | "status">): boolean {
  return stateOf(ctx.hass, ctx.refs.plateClearNeeded)?.state === "on" && !BUSY.has(ctx.status);
}

export interface CardContext {
  hass: Hass;
  /** The configuration with its defaults filled in. */
  settings: Settings;
  refs: PrinterRefs;
  /** The AMS units shown now: without one unplugged while the printer is online. */
  ams: AmsRefs[];
  status: string;
  online: boolean;
  /** No data from BamBuddy -- it does not answer, or refuses the key: the
   * printer may be fine, its state is unknown. */
  unreachable: boolean;
  /** No data because BamBuddy no longer lists the printer: the integration
   * names it (it waits under Settings → Repairs). Implies `unreachable`. */
  missing: boolean;
  /** No data yet, within the card's wait for it: Home Assistant starting,
   * the entry reloading -- the neutral text instead of the no-data one.
   * Implies `unreachable`. */
  waiting: boolean;
  /** A print job is on the printer: moving waits. */
  busy: boolean;
  /** A print runs, not paused: loading and unloading wait too. */
  running: boolean;
  /** The AMS changes filament: moving, loading, unloading and cooling wait. */
  changing: boolean;
  /** The card offers controls: the API key may control the printer (the
   * integration made its controls) and the card does not hide them. */
  canControl: boolean;
  /** Hide controls with a key that may control: the controls' states show,
   * as text, and nothing can be set from the card. */
  viewOnly: boolean;
  /** The card editor's preview shows the card: a part with nothing to
   * show now shows an example. */
  examples: boolean;
  /** The card has a control view: it may control, the tab is not off, and
   * a section the user chose has something to show. */
  controlTab: boolean;
  /** The card has a filament view: the printer has an AMS unit or an
   * external spool, and the tab is not off. */
  filamentTab: boolean;
  /** Starts the live view; undefined while the camera cannot stream on a tap. */
  startLive?: () => void;
  /** The external spools the job on the printer fed from: shown till it
   * ends, wherever the card hides the external spool. */
  jobSpools?: ReadonlySet<string>;
  isPending: (key: string) => boolean;
  run: (key: string, domain: string, service: string, data: Record<string, unknown>) => void;
  confirm: (confirmation: Confirmation) => void;
  dry: (unit: AmsRefs) => void;
  /** Opens the dialog that sets a slot's material and colour, titled so;
   * `inventoryOnly`: the slot is empty, or a chip spool the running print
   * feeds -- only its inventory spool is offered. */
  openFilament: (slot: Slot, title: string, inventoryOnly?: boolean) => void;
  /** Opens the list of the running print's objects to skip some. */
  skip: () => void;
  /** A heater's target as the card shows it: the one being set, else its state. */
  targetOf: (entityId: string) => number | undefined;
  /** Sets a heater's target once the taps stop. */
  stepTarget: (entityId: string, value: number) => void;
  /** Sets targets at once: a power symbol's on or off. */
  setTargets: (targets: [string, number][]) => void;
  /** A switch as the card shows it: the state just set, else its own. */
  switchOn: (entityId: string) => boolean;
  /** Turns a switch on or off; the new state shows at once. */
  toggleSwitch: (entityId: string) => void;
  /** A select's option as the card shows it: the one just tapped, else its own. */
  chosenOption: (entityId: string) => string | undefined;
  /** Picks a select's option (`key`: what is pending meanwhile); it shows at once. */
  selectOption: (entityId: string, option: string, key: string) => void;
  /** The print options are open: folded at first. */
  optionsOpen: boolean;
  toggleOptions: () => void;
  /** Whether an AMS unit shows its slots in the filament view. */
  amsUnfolded: (unit: AmsRefs) => boolean;
  toggleAms: (unit: AmsRefs, open: boolean) => void;
  moreInfo: (entityId: string | undefined) => void;
  show: (view: View) => void;
  /** Opens the connection check, which runs at once. */
  checkConnection: () => void;
  /** Opens the switch-off's settings; opened from the plugs dialog, they go back to it. */
  openAutoOff: () => void;
  /** Opens one of a rack's PrintTools: what it is. */
  openTool: (number: number) => void;
  /** Opens BamBuddy's print queue for the printer. */
  openQueue: () => void;
  /** Releases a queue job (or prints it here); a question it raises opens the queue. */
  releaseJob: (id: number) => void;
  /** A queue job being released or cancelled. */
  queueBusy: (id: number) => boolean;
  /** Draws the card again: a picture came. */
  redraw: () => void;
}

/** A button with an icon and, unless `iconOnly`, its label. While its
 * command runs it is marked, not disabled -- a disabled button drops the
 * keyboard's focus to the page -- and takes no press. */
export function actionButton(options: {
  label: string;
  iconName: IconName;
  onClick: () => void;
  kind?: "primary" | "danger" | "plain" | "tonal";
  disabled?: boolean;
  pending?: boolean;
  iconOnly?: boolean;
  aria?: string;
  className?: string;
  /** The element that says more about what the button does. */
  describedBy?: string;
  /** Which of several alike buttons this is: a question comes back to it. */
  answer?: string;
}): TemplateResult {
  const { label, iconName, onClick, kind = "tonal", disabled = false, pending = false, iconOnly = false, aria, className = "", describedBy, answer } = options;
  return html`<button
    class="btn ${kind} ${iconOnly ? "icon-only" : ""} ${pending ? "pending" : ""} ${className}"
    ?disabled=${disabled}
    aria-disabled=${pending ? "true" : nothing}
    aria-busy=${pending ? "true" : "false"}
    aria-label=${aria ?? label}
    aria-describedby=${describedBy ?? nothing}
    data-answer=${answer ?? nothing}
    title=${aria ?? label}
    @click=${pending ? nothing : onClick}
  >
    ${icon(iconName)}${iconOnly ? nothing : html`<span>${label}</span>`}
  </button>`;
}

/** A select's options as radios: the current one checked, the tab stop
 * on it, all held while its command is on its way. */
export function radioOptions(options: {
  options: readonly string[];
  current: string;
  stop: number;
  pending: boolean;
  disabled: (option: string) => boolean;
  onPick: (option: string) => void;
  content: (option: string) => TemplateResult | string;
}): TemplateResult[] {
  const { current, stop, pending, disabled, onPick, content } = options;
  return options.options.map(
    (option, index) => html`<button
      role="radio"
      aria-checked=${option === current ? "true" : "false"}
      tabindex=${index === stop ? 0 : -1}
      aria-disabled=${pending ? "true" : nothing}
      ?disabled=${disabled(option)}
      @click=${() => onPick(option)}
    >
      ${content(option)}
    </button>`,
  );
}

/** A switch drawn as a toggle: its name, on or off, busy while its command
 * is on its way. `guardPending`: a tap meanwhile does nothing. */
export function switchButton(options: {
  label: string;
  on: boolean;
  pending: boolean;
  onClick: () => void;
  describedBy?: string;
  disabled?: boolean;
  guardPending?: boolean;
}): TemplateResult {
  const { label, on, pending, onClick, describedBy, disabled = false, guardPending = false } = options;
  return html`<button
    class="det-switch"
    role="switch"
    aria-label=${label}
    aria-describedby=${describedBy ?? nothing}
    aria-checked=${on ? "true" : "false"}
    aria-busy=${pending ? "true" : "false"}
    aria-disabled=${pending ? "true" : nothing}
    ?disabled=${disabled}
    @click=${guardPending && pending ? nothing : onClick}
  >
    <span class="toggle" aria-hidden="true"><span class="knob"></span></span>
  </button>`;
}

/** A switch's state in words: on, off, else unknown. */
export const stateWord = (hass: Hass, state: string | undefined): string => t(hass, state === "on" ? "on" : state === "off" ? "off" : "unknown");

/** Where a key of a roving focus moves: the arrows of its axes one on (or
 * back), Home and End to the ends, wrapping around; undefined for a key
 * that moves nothing. */
export function nextIndex(key: string, index: number, length: number, axes: "vertical" | "horizontal" | "both"): number | undefined {
  const vertical = axes !== "horizontal";
  const horizontal = axes !== "vertical";
  const on = (vertical && key === "ArrowDown") || (horizontal && key === "ArrowRight");
  const back = (vertical && key === "ArrowUp") || (horizontal && key === "ArrowLeft");
  const to = key === "Home" ? 0 : key === "End" ? length - 1 : on ? index + 1 : back ? index - 1 : undefined;
  return to === undefined ? undefined : (to + length) % length;
}

/** The arrow keys, Home and End move the focus through a group of radios
 * and choose nothing: in the card a choice sends a command. Space or Enter
 * -- a click -- chooses. */
export function radioKeys(event: KeyboardEvent): void {
  const radios = [...(event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>("[role=radio]")];
  const index = radios.indexOf(event.target as HTMLElement);
  const to = nextIndex(event.key, index, radios.length, "both");
  if (index < 0 || to === undefined) return;
  event.preventDefault();
  const next = radios[to];
  // Tab leaves the group from where the focus is.
  for (const radio of radios) radio.tabIndex = radio === next ? 0 : -1;
  next?.focus();
}

/** A group of radios the focus leaves: Tab comes back in on the chosen
 * option, else the first (the stop `radioKeys` moved goes back) -- one
 * that can be chosen; in a group locked as a whole, the chosen one, for
 * when the lock lifts. */
export function radioLeave(event: FocusEvent): void {
  const group = event.currentTarget as HTMLElement;
  if (event.relatedTarget instanceof Node && group.contains(event.relatedTarget)) return;
  const radios = [...group.querySelectorAll<HTMLElement>("[role=radio]")];
  // A button is locked by `disabled`, a row that is no button by `aria-disabled`.
  const open = radios.filter((radio) => !(radio as HTMLButtonElement).disabled && radio.getAttribute("aria-disabled") !== "true");
  const checked = (radio: HTMLElement): boolean => radio.getAttribute("aria-checked") === "true";
  const chosen = open.find(checked) ?? open[0] ?? radios.find(checked) ?? radios[0];
  for (const radio of radios) radio.tabIndex = radio === chosen ? 0 : -1;
}

/** The option of a group of radios the tab key stops at: the chosen one,
 * else the first. */
export const radioStop = <T>(options: readonly T[], chosen: T): number => Math.max(0, options.indexOf(chosen));

/** Why the card shows no printer state: BamBuddy does not answer, or the
 * printer is offline -- `offline` says that in the view's words. */
export function offlineText(ctx: CardContext, offline: TextKey): string {
  if (!ctx.unreachable) return t(ctx.hass, offline);
  if (ctx.waiting) return t(ctx.hass, "waiting_text");
  const user = ctx.hass.user?.is_admin === false;
  if (ctx.missing) return t(ctx.hass, user ? "missing_text_user" : "missing_text");
  return t(ctx.hass, user ? "unreachable_text_user" : "unreachable_text");
}

/** No data from BamBuddy, in a word: it does not answer -- or no longer
 * lists the printer. */
export const noData = (ctx: CardContext): TextKey => (ctx.waiting ? "waiting_text" : ctx.missing ? "missing_short" : "unreachable_short");

/** The connection in a word: the printer online, no data from BamBuddy,
 * or the printer offline. */
export const connection = (ctx: CardContext): TextKey => (ctx.online ? "online" : ctx.unreachable ? noData(ctx) : "offline");

/** The context as if the printer were online: for the preview's examples. */
export const asOnline = (ctx: CardContext): CardContext => ({ ...ctx, online: true, unreachable: false, missing: false, waiting: false });

/** When an example shows: during a print -- the print's own parts, or
 * any with the printer online --, once the printer is online, or once
 * BamBuddy answers. */
export const sampleKey = (ctx: CardContext, printOnly = false): TextKey =>
  printOnly || ctx.online ? "sample_job" : ctx.unreachable ? "sample_unreachable" : "sample_offline";

/** In the card editor's preview: parts with nothing to show now, as they
 * would look -- faded, not to be tapped, with a word on when they show. */
export function sample(ctx: CardContext, key: TextKey, body: TemplateResult | typeof nothing | readonly TemplateResult[]): TemplateResult {
  return html`<div class="sample">
    <span class="sample-note">${icon("info")}<span>${t(ctx.hass, key)}</span></span>
    <div class="sample-body" inert>${body}</div>
  </div>`;
}

/** A one-line note: why something is not available, or a hint. */
export function note(text: string, kind: "info" | "warning" = "info"): TemplateResult {
  return html`<div class="note ${kind}">${icon(kind === "info" ? "info" : "warning")}<span>${text}</span></div>`;
}

/** A notice with what to do about it beside it: the build plate to clear,
 * the filament to change in a paused print. */
export function callout(text: string, action: TemplateResult | typeof nothing = nothing): TemplateResult {
  return html`<div class="callout">${icon("info")}<span>${text}</span>${action}</div>`;
}

/** A note in a dialog: what else to know. */
export const dialogNote = (text: string, tone: "info" | "warning" = "info", id?: string): TemplateResult =>
  html`<p class="dlg-note ${tone}" id=${id ?? nothing}>${icon(tone)}<span>${text}</span></p>`;

/** An error inside a dialog, said as an alert. */
export const dialogError = (text: string): TemplateResult => html`<div class="dlg-error" role="alert">${icon("error")}<span>${text}</span></div>`;

/** A line that waits: a spinner and its text (`extra`: the line's own class). */
export const waitLine = (text: string, extra = ""): TemplateResult =>
  html`<div class="k-wait ${extra}"><span class="check-spinner" aria-hidden="true"></span><span>${text}</span></div>`;

/** A short confirmation over the card or a dialog -- "Sent", "Copied" --
 * in the wrapper that places it. */
export const snack = (wrapperClass: string, text: string): TemplateResult =>
  html`<div class=${wrapperClass}><div class="sent" role="status">${icon("check")}<span>${text}</span></div></div>`;

/** "Resume print": with the print controls, and where the filament of a
 * paused print is changed. It waits while the AMS changes filament: the
 * printer would resume in the middle of it. */
export function resumeButton(ctx: CardContext): TemplateResult {
  return actionButton({
    label: t(ctx.hass, "resume"),
    iconName: "play",
    kind: "primary",
    disabled: ctx.changing,
    pending: ctx.isPending("resume"),
    onClick: () => ctx.run("resume", "button", "press", { entity_id: ctx.refs.resume }),
  });
}

export type HeaterKind = "nozzle" | "bed" | "chamber";

/** The heaters in the order the card shows them -- the nozzles, left before
 * right, the bed, the chamber --, each with its label; `index` counts the
 * nozzles. */
export function heaters(ctx: CardContext): { label: string; heater: Heater; kind: HeaterKind; index: number }[] {
  const { hass, refs } = ctx;
  return [
    ...refs.nozzles.map((heater, index) => ({ label: t(hass, refs.dual ? `nozzle_${sideAt(index)}` : "nozzle"), heater, kind: "nozzle" as const, index })),
    { label: t(hass, "bed"), heater: refs.bed, kind: "bed", index: 0 },
    { label: t(hass, "chamber"), heater: refs.chamber, kind: "chamber", index: 0 },
  ];
}

/** A dialog's "− value +": its two buttons, and the value said to a screen
 * reader as it changes. */
export function stepControl(options: {
  lower: { label: string; disabled: boolean; onClick: () => void };
  raise: { label: string; disabled: boolean; onClick: () => void };
  value: TemplateResult | string;
  /** The element that names what the stepper changes: a group then. */
  labelledBy?: string;
  /** In the middle of its dialog, the text around it left. */
  centered?: boolean;
}): TemplateResult {
  const { lower, raise, value, labelledBy, centered } = options;
  return html`<div class="stepper${centered ? " centered" : ""}" role=${labelledBy ? "group" : nothing} aria-labelledby=${labelledBy ?? nothing}>
    ${actionButton({ ...lower, iconName: "minus", iconOnly: true })}
    <output class="step-value" aria-live="polite">${value}</output>
    ${actionButton({ ...raise, iconName: "plus", iconOnly: true })}
  </div>`;
}

/** The nozzle that reads hottest now: its temperature sensor, its figure
 * and its place (of two, 0 left). */
export function hottestNozzle(ctx: CardContext): { sensor: string; value: number; index: number } | undefined {
  return ctx.refs.nozzles
    .flatMap(({ sensor }, index) => {
      const value = numericState(ctx.hass, sensor);
      return sensor && value !== undefined ? [{ sensor, value, index }] : [];
    })
    .sort((a, b) => b.value - a.value)[0];
}

/** The most common reason why every command "does nothing": with developer
 * LAN mode off, BamBuddy takes commands and the printer ignores them. Only
 * "off" says so; an unknown mode (some printers never report it) does not. */
export function developerHint(ctx: CardContext): TemplateResult | typeof nothing {
  const { hass, refs } = ctx;
  if (!ctx.canControl || !ctx.online || stateOf(hass, refs.developerMode)?.state !== "off") return nothing;
  return note(t(hass, "developer_off"), "warning");
}

/** An entity's name in the card: the card's own text for it, in the
 * viewer's language -- Home Assistant names entities in the server's --,
 * unless the user renamed the entity; then their name, without the
 * printer's name in front where they typed it. The entity registry holds the
 * integration's own name where the user gave none: the card's text for it
 * in one of its languages, which are the integration's. */
export function entityName(ctx: CardContext, entityId: string, key: TextKey): string {
  const registered = ctx.hass.entities[entityId]?.name;
  if (!registered || Object.values(LANGUAGES).some((texts) => texts[key] === registered)) return t(ctx.hass, key);
  const prefix = `${ctx.refs.name} `;
  const rest = registered.startsWith(prefix) ? registered.slice(prefix.length).trim() : "";
  return rest || registered;
}

export const NOZZLE_SIDES = ["left", "right"];

/** The printer has an airduct: its chamber also keeps warm or is ventilated. */
export const hasAirduct = (refs: PrinterRefs): boolean => refs.airduct !== undefined || refs.ventilation !== undefined;

/** A nozzle's side by its place in the card's lists on a two-nozzle printer:
 * the left first (BamBuddy's own extruder 0 is the right one). */
export const sideAt = (index: number): "left" | "right" => (index === 0 ? "left" : "right");

/** "Left" for the first of two, "Right" for the second. */
export const sideName = (hass: Hass, index: number): string => t(hass, sideAt(index));

export const AMS_HT = "AMS HT";
export const AMS_2_PRO = "AMS 2 Pro";
export const AMS_LITE = "AMS Lite";
export const AMS_3H = "AMS 3H";
export const AMS_3P = "AMS 3P";

/** The AMS units that feed a tool rack's PrintTools, one per slot: the
 * H3C's AMS 3H and the P3C's AMS 3P. */
export const isRackAms = (model: string | undefined): boolean => model === AMS_3H || model === AMS_3P;

/** The places of a printer's tool rack, by model. */
export const RACK_SIZE: Readonly<Record<string, number>> = { H3C: 9, P3C: 7 };

/** A printer with a tool rack. */
export const isRackModel = (model: string | undefined): boolean => model !== undefined && model in RACK_SIZE;

/** BamBuddy loads and unloads only the rack AMS's slots on a rack printer,
 * while a rack AMS is reported or no unit at all: never another unit or an
 * external input then. */
export const rackOnly = (ctx: Pick<CardContext, "refs" | "ams">): boolean =>
  isRackModel(ctx.refs.model) && (ctx.ams.length === 0 || ctx.ams.some((unit) => isRackAms(unit.model)));

/** A rack printer's input number, the tool it feeds: its sensor's `slot` (the list
 * leaves out inputs the user disabled, so not their place in it). */
export const inputNumber = (hass: Hass, entityId: string): number => numberAttribute(hass, entityId, "slot") ?? 0;

/** A compact chip's words: the short ones on screen, the full ones for a
 * screen reader -- the chip row announces a change by its text, which may
 * pass over the button's name. An icon-only chip has no short words. */
export const compactWords = (short: string | undefined, full: string): TemplateResult =>
  html`${short === undefined ? nothing : html`<span aria-hidden="true">${short}</span>`}<span class="sr-only">${full}</span>`;

/** The model a unit's chip names: where its name does not say it, and on
 * every AMS where the printer has AMS units of two models -- "AMS A" beside
 * "AMS B" (AMS 2 Pro) says it is the first AMS. "AMS HT A" says its own. */
export function unitModel(ams: AmsRefs[], unit: AmsRefs): string | undefined {
  // An A2L's AMS Lite is named so: its name says it.
  if (!unit.model || unit.name === unit.model) return undefined;
  const models = new Set(ams.filter((item) => item.model && item.model !== AMS_HT).map((item) => item.model));
  return !unit.name.includes(unit.model) || (models.size > 1 && unit.model !== AMS_HT) ? unit.model : undefined;
}

/** The nozzle an AMS unit feeds on a two-nozzle printer, as its slots
 * say (the integration's `nozzle`); none on a printer with one. */
export function unitNozzle(hass: Hass, unit: AmsRefs): "left" | "right" | undefined {
  const value = stateOf(hass, unit.slots[0])?.attributes["nozzle"];
  return value === "left" || value === "right" ? value : undefined;
}

/** Which of two nozzles extrudes and loads -- 0 left, 1 right --, where the
 * printer says. */
export function activeNozzleIndex(ctx: CardContext): number | undefined {
  const side = NOZZLE_SIDES.indexOf(stateOf(ctx.hass, ctx.refs.activeNozzle)?.state ?? "");
  return ctx.refs.dual && side >= 0 ? side : undefined;
}

/** AMS states that need no line: it rests, it only assists a print (the
 * state through every print it feeds), or nothing is known. */
const AMS_RESTING = new Set(["idle", "assist", "unknown", "unavailable", ""]);

/** What the AMS does right now -- "AMS: Feeding" -- while it is not idle:
 * a filament change takes minutes, and this says it is under way. */
export function amsActivity(ctx: CardContext): string | undefined {
  const { hass, refs } = ctx;
  const state = stateOf(hass, refs.amsStatus)?.state;
  if (!ctx.online || state === undefined || AMS_RESTING.has(state)) return undefined;
  return t(hass, "ams_activity", { state: formatState(hass, refs.amsStatus) as string });
}

/** A spool of BamBuddy's inventory, as a slot sensor names it (its
 * `inventory_spool` attribute). */
export interface InventorySpool {
  id: number;
  name: string;
  colorName?: string;
  /** BamBuddy's RRGGBBAA. */
  rgba?: string;
  /** More colours of a multicolour spool, RRGGBB each. */
  extraColors: string[];
  remainingG: number;
  remainingPct?: number;
  storage?: string;
  /** BamBuddy linked it by the spool's chip. */
  rfid: boolean;
  /** The other slots it is assigned to: BamBuddy can hold a spool in two. */
  alsoAssigned: SpoolPlace[];
  /** Spoolman keeps it: unassigning takes it out of every slot. */
  spoolman: boolean;
  /** The colour (RRGGBBAA) and type BamBuddy matched the slot with; empty
   * where it was assigned to an empty slot. */
  assignedColor: string;
  assignedType: string;
  /** The slot types that match the spool for BamBuddy, upper case. */
  spoolTypes: string[];
  /** 1.75 or 2.85, from the spool's profile. */
  filamentMm?: number;
}

export interface Slot {
  entityId: string;
  name: string;
  type: string;
  color?: string;
  remaining?: number;
  active: boolean;
  empty: boolean;
  /** Home Assistant has no state for it: the printer is offline, say. */
  unknown: boolean;
  /** A Bambu spool's chip describes it: nobody sets its filament by hand. */
  rfid: boolean;
  /** A spool sits there, described or not. */
  present: boolean;
  /** The spool BamBuddy's inventory assigns to the slot. */
  inventory?: InventorySpool;
  /** Spools of the inventory may be assigned here (Manage Inventory). */
  assignable: boolean;
}

/** The slot sensor's `inventory_spool`, as the card reads it; undefined
 * for anything else. */
function inventorySpool(value: unknown): InventorySpool | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const spool = value as Record<string, unknown>;
  if (typeof spool["id"] !== "number" || typeof spool["name"] !== "string") return undefined;
  return {
    id: spool["id"],
    name: spool["name"],
    ...spoolBasics(spool),
    alsoAssigned: placesOf(spool["also_assigned"]),
    spoolman: spool["source"] === "spoolman",
    assignedColor: textOrUndefined(spool["assigned_color"]) ?? "",
    assignedType: textOrUndefined(spool["assigned_type"]) ?? "",
    spoolTypes: Array.isArray(spool["spool_types"]) ? spool["spool_types"].filter((item): item is string => typeof item === "string") : [],
  };
}

type Colored = Pick<InventorySpool, "rgba" | "extraColors">;
type Lined = Pick<InventorySpool, "id" | "colorName" | "remainingG" | "remainingPct" | "filamentMm">;

/** "2,85 mm" for a thick spool (the H3C's TPU tool); none for 1.75 mm, the usual. */
const thick = (hass: Hass, spool: { filamentMm?: number }): string | undefined =>
  spool.filamentMm === 2.85 ? `${formatNumber(hass, 2.85, 2)}\u00a0mm` : undefined;

/** An inventory spool's colours: its own first, then a multicolour
 * spool's others ("#RRGGBB"). */
function spoolColors(spool: Colored): string[] {
  const own = spool.rgba && /^[0-9a-f]{6}/i.test(spool.rgba) ? [`#${spool.rgba.slice(0, 6).toUpperCase()}`] : [];
  const more = spool.extraColors.filter((item) => /^[0-9a-f]{6}$/i.test(item)).map((item) => `#${item.toUpperCase()}`);
  return [...own, ...more];
}

/** A spool's colour as a dot; a multicolour spool's split into as many
 * segments as it has colours. */
export function spoolDot(spool: Colored): TemplateResult {
  const colors = spoolColors(spool);
  const step = 100 / Math.max(1, colors.length);
  const fill =
    colors.length > 1
      ? `conic-gradient(${colors.map((color, index) => `${color} ${index * step}% ${(index + 1) * step}%`).join(", ")})`
      : (colors[0] ?? "var(--bb-muted)");
  const outline = colors.some((color) => needsOutline(color));
  return html`<span class="spool-dot ${outline ? "outline" : ""}" style="--dot: ${fill}" data-colors=${colors.length} aria-hidden="true"></span>`;
}

/** A listed spool's line: "colour · 886 g (89 %) · No. 7". */
export function spoolLine(hass: Hass, spool: Lined): string {
  const grams = formatGrams(hass, spool.remainingG);
  return [
    spool.colorName ?? "",
    thick(hass, spool) ?? "",
    spool.remainingPct === undefined ? grams : `${grams} (${formatPercent(hass, spool.remainingPct)})`,
    t(hass, "inv_no", { id: spool.id }),
  ]
    .filter(Boolean)
    .join(" · ");
}

/** What is left of a slot's inventory spool: "89 % · 886 g". */
export function inventoryLine(hass: Hass, spool: InventorySpool): string {
  const grams = formatGrams(hass, spool.remainingG);
  // No line ends in the dot: it stays with what stands before it.
  const left = spool.remainingPct === undefined ? grams : `${formatPercent(hass, spool.remainingPct)}\u00a0·\u00a0${grams}`;
  const size = thick(hass, spool);
  return size ? `${size}\u00a0·\u00a0${left}` : left;
}

/** A slot's number in its unit: its own (the sensor's `slot`), the place
 * in the list only without one -- a slot whose sensor is disabled is not
 * in the list. */
function slotNumber(hass: Hass, entityId: string, index: number): number {
  const slot = stateOf(hass, entityId)?.attributes["slot"];
  return typeof slot === "number" && Number.isInteger(slot) && slot > 0 ? slot : index + 1;
}

/** "AMS A" and "AMS HT B" kept on one line in a text: a no-break space before the letter. */
export const unitLetterTogether = (name: string): string => name.replace(/\bAMS( HT)? ([A-H])\b/g, (_, ht: string | undefined, letter: string) => `AMS${ht ? "\u00a0HT" : ""}\u00a0${letter}`);

/** A slot's place by the names the dialogs and questions give it: "Slot 2 · AMS A"
 * (a name from BamBuddy's AMS labels as it is). */
export const slotPlace = (hass: Hass, unit: AmsRefs, entityId: string, index: number): string =>
  t(hass, "slot_label", { slot: slotNumber(hass, entityId, index), unit: unitLetterTogether(unit.name) });

/** A slot sensor's filament: state = its name or "empty"; the attributes
 * say the rest (the integration's slot attributes). Without a state the
 * contents are unknown, not empty. */
export function slotOf(hass: Hass, entityId: string): Slot {
  const state = stateOf(hass, entityId);
  const unknown = !hasValue(hass, entityId);
  const attributes = unknown ? {} : (state as HassEntityState).attributes;
  const text = (value: unknown): string => (typeof value === "string" ? value : "");
  const remaining = attributes["remaining"];
  const empty = !unknown && (attributes["empty"] === true || state?.state === "empty");
  const inventory = inventorySpool(attributes["inventory_spool"]);
  return {
    entityId,
    name: empty || unknown ? "" : text(attributes["name"]) || (state?.state ?? ""),
    type: text(attributes["type"]),
    color: filamentColor(attributes["color"]),
    ...(typeof remaining === "number" && remaining >= 0 ? { remaining } : {}),
    active: attributes["active"] === true,
    empty,
    unknown,
    rfid: attributes["rfid"] === true,
    present: attributes["present"] === true,
    ...(inventory ? { inventory } : {}),
    assignable: attributes["inventory_assignable"] === true,
  };
}

/** A filament's colour as a little spool: the true colour fills it as far
 * as filament is left (full while unknown), the rest stays neutral; a thin
 * outline keeps black and white visible on every theme. An empty slot is
 * dashed, one whose contents are unknown is the bare neutral spool, the
 * slot in use has a ring. */
export function swatch(slot: Slot, size: "small" | "large" = "small"): TemplateResult {
  const color = slot.color ?? "var(--bb-muted)";
  // An inventory spool says what is left of it; else the AMS's estimate.
  const fill = slot.inventory?.remainingPct ?? slot.remaining ?? 100;
  const outline = slot.color !== undefined && needsOutline(slot.color);
  const partial = !slot.empty && fill < 100;
  return html`<span
    class="swatch ${size} ${slot.empty ? "empty" : ""} ${slot.unknown ? "unknown" : ""} ${slot.active ? "active" : ""} ${outline ? "outline" : ""} ${partial ? "partial" : ""}"
    style="--c: ${color}; --fill: ${Math.max(6, Math.min(100, fill))}%"
    aria-hidden="true"
    ><span class="fill"></span
  ></span>`;
}

/** What an empty slot reads: a spool sits there that nobody described
 * yet -- every external spool before it is set --, or there is none. */
export const emptyText = (hass: Hass, slot: Slot): string => t(hass, slot.present ? "not_set" : "empty");

/** The slot's label: what the strip shows below a swatch. */
export function slotTitle(hass: Hass, slot: Slot): string {
  if (slot.unknown) return t(hass, "unknown");
  const spool = slot.inventory;
  if (spool) {
    return slot.empty ? t(hass, "inv_strip_waiting", { empty: emptyText(hass, slot), name: spool.name }) : `${spool.name} · ${inventoryLine(hass, spool)}`;
  }
  if (slot.empty) return emptyText(hass, slot);
  const left = slot.remaining === undefined ? "" : ` · ${formatPercent(hass, slot.remaining)}`;
  return `${slot.name || slot.type}${left}`;
}

/** The external spools the card shows: all, unless the card hides them on a
 * printer with an AMS -- then the one the printer feeds from, and those the
 * job on it fed from. */
export function shownExternalSpools(ctx: CardContext): string[] {
  const { hass, refs } = ctx;
  const feeds = (entityId: string): boolean => slotOf(hass, entityId).active || ctx.jobSpools?.has(entityId) === true;
  // A rack printer's inputs: beside its rack AMS none -- they keep what
  // they held while it was not detected --, else those that feed or hold a spool.
  if (refs.inputs) {
    // Beside a detected rack AMS none: its slots take the settings.
    if (ctx.ams.some((unit) => isRackAms(unit.model))) return [];
    return refs.externalSpools.filter((entityId) => feeds(entityId) || (ctx.ams.length === 0 && !slotOf(hass, entityId).empty));
  }
  if (ctx.settings.externalSpool || ctx.ams.length === 0) return refs.externalSpools;
  return refs.externalSpools.filter(feeds);
}

/** A text attribute, where it has one. */
export const textAttribute = (ctx: CardContext, entityId: string | undefined, name: string): string | undefined =>
  textOrUndefined(stateOf(ctx.hass, entityId)?.attributes[name]);

/** A device name without the " (model / serial)" the integration puts
 * after BamBuddy's name: "Workshop (X1C / 00M…)" -> "Workshop". A name
 * without BamBuddy's, "P1S (01P…)", stays whole: its serial tells it apart. */
const withoutModel = (name: string): string => /^(.+) \([^()]* \/ [^()]*\)$/.exec(name)?.[1] ?? name;

/** The printer's name in BamBuddy, else its device's -- the name the user
 * knows, also while BamBuddy does not answer and its name is gone. */
export const printerTitle = (ctx: CardContext): string => textAttribute(ctx, ctx.refs.status, "bambuddy_name") ?? withoutModel(ctx.refs.name);

/** The orange lines above the buttons, those that apply. */
export const warnings = (...lines: (string | undefined)[]): { warn?: string[] } => {
  const shown = lines.filter((line): line is string => line !== undefined);
  return shown.length ? { warn: shown } : {};
};

/** The AMS 3H's drying zone, "Slots 6 and 8", from its drying sensor; none
 * where BamBuddy reports no zone (every other AMS). */
export function dryingZone(hass: Hass, entityId: string | undefined): string | undefined {
  const slots = zoneSlots(hass, entityId);
  if (!slots) return undefined;
  if (slots.length === 1) return t(hass, "dry_zone_one", { slot: slots[0] as number });
  return t(hass, "dry_zone", { slots: slots.slice(0, -1).join(", "), last: slots.at(-1) as number });
}

/** The AMS 3H's drying zone: its slots (1-based), from the drying sensor. */
export function zoneSlots(hass: Hass, entityId: string | undefined): number[] | undefined {
  const zone = entityId ? stateOf(hass, entityId)?.attributes["zone_slots"] : undefined;
  if (!Array.isArray(zone) || !zone.length || !zone.every((slot) => typeof slot === "number")) return undefined;
  return zone as number[];
}

/** The drying zone's own humidity and temperature (°C), where reported. */
export function zoneReadings(hass: Hass, entityId: string | undefined): { humidity?: number; temperature?: number } {
  const attributes = entityId ? (stateOf(hass, entityId)?.attributes ?? {}) : {};
  const humidity = attributes["zone_humidity"];
  const temperature = attributes["zone_temperature"];
  return {
    ...(typeof humidity === "number" ? { humidity } : {}),
    ...(typeof temperature === "number" ? { temperature } : {}),
  };
}

/** The zone's slots while it dries: marked in the heat tone; none otherwise. */
export function dryingZoneSlots(hass: Hass, unit: AmsRefs): number[] {
  return stateOf(hass, unit.drying)?.state === "on" ? (zoneSlots(hass, unit.drying) ?? []) : [];
}
