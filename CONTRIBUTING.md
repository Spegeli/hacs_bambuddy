# Contributing

Thanks for your interest in improving this integration. This is a small personal project, so the process is deliberately light.

By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Ways to contribute

- **Report a security vulnerability** — privately, never as a public issue: see the [security policy](SECURITY.md).
- **Report a bug** — [open a bug report](https://github.com/Spegeli/hacs_bambuddy/issues/new?template=bug_report.yml). The versions of the integration, BamBuddy and Home Assistant, the diagnostics and a debug log help most.
- **Suggest a feature** — [open a feature request](https://github.com/Spegeli/hacs_bambuddy/issues/new?template=feature_request.yml).
- **Improve translations** — corrections and new languages are welcome, see [Translations](#translations).
- **Submit a change** — see [Pull requests](#pull-requests).

Problems with BamBuddy itself — its web interface, its printer connection — belong to [BamBuddy's issue tracker](https://github.com/maziggy/bambuddy/issues).

## Branches

- **`main`** holds the released code. It changes only through the pull request from `dev` and through a release's version commit, and it merges only with a green **Validation result** (see [Continuous integration](#continuous-integration)).
- **`dev`** is where work comes together; betas are released from it.
- **Topic branches** start from `dev` and go back into it.

## Pull requests

1. Fork the repository and branch from `dev`.
2. Keep the change focused — one topic per pull request.
3. Write the commit messages as [Conventional Commits](https://www.conventionalcommits.org) — see [Commit messages](#commit-messages).
4. Open the pull request against `dev` and fill in the template.
5. Validate checks it automatically (see [Continuous integration](#continuous-integration)); it is merged once its **Validation summary** is green. A first-time contributor's run waits for the maintainer's approval, so run the tests and mypy yourself first (see [Tests and typing](#tests-and-typing)), and for a change to the card its checks (see [Dashboard card](#dashboard-card)): you get the answer sooner.

**Do not bump the version in `manifest.json`.** The Create Release workflow sets it (see [Releases](#releases)).

## Development setup

The integration needs no build step and no dependencies beyond Home Assistant itself: the dashboard card's bundle is committed, built from `cards/` (see [Dashboard card](#dashboard-card)).

1. Fork and clone the repository.
2. Copy `custom_components/bambuddy/` into your Home Assistant `config/custom_components/` directory — or symlink it, so edits apply without copying again.
3. Restart Home Assistant.
4. Add the integration: **Settings → Devices & services → Add integration → BamBuddy**.

You need a BamBuddy server and an API key with Read Status, Control Printer and Manage Maintenance (see the README's [Create an API key](README.md#create-an-api-key)): the integration refuses any other. For the spool inventory, give the key Manage Inventory too; it is optional. Test with BamBuddy's authentication on, so that BamBuddy enforces the permissions too. **Try the print controls only on a printer that is not printing**: pause, stop and the other commands act on the real printer.

To see what the integration is doing, enable debug logging in `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.bambuddy: debug
```

### Tests and typing

Tests use `pytest-homeassistant-custom-component`, whose harness does not run on Windows. Each of its releases pins one Home Assistant release; the suite runs against the newest stable Home Assistant that has one, never a beta, as CI does (see [Continuous integration](#continuous-integration)). `python .github/scripts/ha_version.py` names that release and its package release (as `home_assistant=` and `plugin=` lines a shell can `eval`), `--plugin` the package release alone. `tests/requirements.txt` pins mypy and sets lower bounds for the rest; the install takes Home Assistant's own pins of that release as constraints (its `package_constraints.txt`), so a package it pulls in without a bound stays at the release Home Assistant was tested with. Install mypy from that file too, never with a bare `pip install mypy`: another mypy release can report errors CI does not, or miss ones it does. The tests and mypy need Python 3.14; the integration itself must still run on 3.13 (see [Things that are easy to get wrong](#things-that-are-easy-to-get-wrong)). On Linux or macOS, with Python 3.14:

```bash
eval "$(python .github/scripts/ha_version.py)"
pip install -r tests/requirements.txt "pytest-homeassistant-custom-component==${plugin}" --constraint "https://raw.githubusercontent.com/home-assistant/core/${home_assistant}/homeassistant/package_constraints.txt"
python -m pytest tests/ -q --cov=custom_components.bambuddy --cov-report=term-missing --cov-fail-under=95
python -m mypy --strict
```

`pytest` runs the suite and reports the line coverage of each file, and fails under 95 % overall, as CI does; `mypy` checks the types of the integration and of the scripts in `.github/scripts` in strict mode, as `pyproject.toml` configures it — the tests are not type-checked.

The same in Docker, on any system, with the Python version and the requirements CI uses; each run installs them afresh, which takes a few minutes. On Windows, run it from PowerShell: Git Bash rewrites the mount path.

```bash
docker run --rm -v "${PWD}:/workspace" -w /workspace python:3.14 sh -c 'git config --global --add safe.directory /workspace && eval "$(python .github/scripts/ha_version.py)" && pip install -q -r tests/requirements.txt "pytest-homeassistant-custom-component==${plugin}" --constraint "https://raw.githubusercontent.com/home-assistant/core/${home_assistant}/homeassistant/package_constraints.txt" && python -m pytest tests/ -q --cov=custom_components.bambuddy --cov-report=term-missing --cov-fail-under=95 && python -m mypy --strict'
```

On the minimum Home Assistant in `hacs.json`, as CI's second test job runs it (no coverage gate):

```bash
docker run --rm -v "${PWD}:/workspace" -w /workspace python:3.13 sh -c 'git config --global --add safe.directory /workspace && pip install -q -r tests/requirements-floor.txt && python -m pytest tests/ -q'
```

CI runs both (see [Continuous integration](#continuous-integration)): the suite must pass on both Home Assistant releases, with at least 95 % line coverage on the newest, and `mypy --strict` must report no error. `config_flow.py` stays at 100 %, and every test that shows an error in a dialog goes on to finish that dialog.

The suite has two layers. `tests/test_api.py` (and the camera's stream in `tests/test_camera.py`) checks what each `BamBuddyClient` method sends and makes of BamBuddy's answer, against Home Assistant's HTTP mock. Most other tests set the integration up in Home Assistant with the client's methods replaced by mocks — the fixture `bambuddy_api` in `tests/conftest.py`, answering from `tests/fixtures/` (BamBuddy's shapes, invented values) — and finds an entity by its unique ID, not by its entity ID. Some tests read the repository's documents and pin texts in them (`tests/test_readme.py`, `tests/test_documentation.py`, `tests/test_contributing.py`, `tests/test_strings.py` …): a change there goes with its test. Pure functions are tested directly (`test_models.py`, `test_inventory_fits.py` …), and the filament list's generator against a cut-down Bambu Studio tree in `tests/fixtures/bambu_studio/`.

## Dashboard card

The dashboard card, BamBuddy printer, is TypeScript and Lit in `cards/`. esbuild bundles it into one file, `custom_components/bambuddy/frontend/bambuddy-card.js`, because the Marketplace and HACS install only the integration's folder; the integration serves that file and adds it to every dashboard. With Node 24, in `cards/`:

```bash
npm ci              # exactly the packages package-lock.json locks
npm run typecheck   # tsc --noEmit, strict
npm test            # Vitest with coverage; fails under 95 % of lines, branches, functions or statements
npm run build       # writes the bundle
```

To see a change in Home Assistant, run `npm run build`, restart Home Assistant and reload the page: the integration reads the bundle's hash for its URL once per run (`cards.py`), and a page left open keeps the bundle it loaded under the old URL.

The card finds a printer's entities by their translation keys, and its AMS units and smart plugs as the devices connected through the printer (`cards/src/discovery.ts`). A translation key, a state or an attribute the card reads is an interface: change the card in the same pull request. Its editor (`cards/src/editor.ts`) shows Home Assistant's own form with the fields of `cards/src/forms.ts`, filled with the defaults, and writes back only what the user changed. In the editor's preview, a section with nothing to show now shows as a faded example (`sample`, `cards/src/parts.ts`); the card knows that preview by Home Assistant's dialog `hui-dialog-edit-card` around it, because Home Assistant sets `preview` on every card of a dashboard in edit mode too. Its texts are English and German, `cards/src/translations/en.ts` as the source and `de.ts`, with the same keys and placeholders (`cards/test/i18n.test.ts`); entity states come translated from the integration.

The card's modules, in `cards/src/`:

| Module | What it holds |
|---|---|
| `card.ts` | The element: the three tabs, opening the dialogs and calling the actions; the editor's preview |
| `card-dialogs.ts` | The dialogs' own flows: drying set to the loaded spools, the print's objects to skip, maintenance tasks marked done, the connection check and its seconds, "Copied" |
| `drafts.ts` | Targets, switches and the print speed tapped: shown before their entities report them, a stepper's taps sent once they stop |
| `menu.ts` | The ⋮ menu, and the keyboard's place kept when a press takes its control away |
| `filament-session.ts` | The slot dialog's data: what it opens with and the answers it waits for (Bambu Studio's offer, the K profiles, the inventory's spools), each into the dialog of its own open |
| `live.ts` | The live view: the camera's stream through Home Assistant's proxy, and the picture full screen (the browser's own, or the window where it has none) |
| `status-view.ts`, `control-view.ts`, `filament-view.ts` | The three tabs; `filament-view.ts` also places each slot's ✏️ |
| `heating.ts` | Heating and ventilating |
| `tools.ts` | The PrintTools of the H3C and the P3C: the Status block, a tool's dialog, the tool an AMS 3H or AMS 3P slot feeds and its nozzle in words |
| `detection.ts` | The print options |
| `power.ts` | Smart plugs and the switch-off after the print |
| `maintenance.ts`, `check.ts` | Maintenance; the connection check |
| `queue.ts` | BamBuddy's print queue: the chip, the Status block "Up next" and the dialog with its handles, buttons and questions; the jobs' pictures through Home Assistant |
| `header.ts` | The head: name and chips, and what the printer's dialogs read of the printer |
| `dialogs.ts` | Every dialog's element and button row; the confirmation, drying, the objects to skip, the camera's frame rate |
| `filament-dialog.ts` | The slot dialog's way of setting a filament: vendor and filament, colour, K profile, the slot's tools, the nozzle that feeds it |
| `inventory-dialog.ts` | The slot dialog's tab From the inventory: the spool assigned, the list with its filters and search, the scan's camera area, what Assign warns of |
| `printer-dialogs.ts` | What the chips and the menu open about the printer: the HMS messages, the storage, the firmware, the printer information |
| `scan-session.ts` | A label scan in the slot dialog as it runs (the camera, the app's scanner, a photo), and the dialog handed to the new card of the printer when Home Assistant rebuilds the dashboard after the camera app |
| `scan.ts` | Scanning a BamBuddy spool label in the tab From the inventory: the Home Assistant app's own scanner, the browser's camera or a photo; reading the QR code (the browser's own reader where it has one, else jsQR) |
| `actions.ts` | Calling the actions and reading their responses (`get_spools`, `get_filaments`, `get_k_profiles` …); failures in the viewer's language |
| `parts.ts` | Shared pieces; a slot as its sensor tells it, its inventory spool included |
| `discovery.ts` | Entities by translation key, devices by `via_device_id` |
| `forms.ts`, `editor.ts` | The options and the card's editor |
| `format.ts` | Numbers, units, times |
| `i18n.ts`, `translations/` | The texts |
| `icons.ts` | The icons, inline |
| `styles.ts` | Styles, theme colors, container queries |
| `types.ts` | Shared types |
| `register.ts`, `index.ts` | The element's definition and the card picker's entry |

`cards/test/setup.ts` waits for every real timer before a file ends; fixtures and helpers are in `cards/test/fixtures.ts`, `helpers.ts`, `card-helpers.ts`, `feature-helpers.ts` and `header-helpers.ts`.

Every change that can alter the build — under `cards/src`, or to `build.mjs`, `tsconfig.json` or `package-lock.json` — commits the rebuilt bundle with it, and nothing else ever changes the bundle: the check "Repository / Cards" rebuilds it and fails when the committed file differs. Pin every package to an exact version. Two go into the bundle: Lit, and jsQR (Apache License 2.0), which reads a QR code where the browser has no reader of its own.

## Project layout

The integration lives in `custom_components/bambuddy/`; the dashboard card's sources live in `cards/` (see [Dashboard card](#dashboard-card)):

| File | Responsibility |
|---|---|
| `__init__.py` | Setup and unload: the key's check, BamBuddy's printers, the devices, one coordinator per printer added in the options, and the instance's, the smart plugs' and the spool inventory's, a repair issue for a printer BamBuddy no longer lists; the actions and the card, once per run; Configure's live update settings taken by the running entry (any other change of the entry reloads it); migrating older entries; deleting a device from its device page (not the instance's, nor a smart plug BamBuddy still links, nor an AMS unit its printer still reports) |
| `api.py` | `BamBuddyClient` — every HTTP call to BamBuddy, and its errors; `normalise_url` for the address |
| `key.py` | The API key while the entry runs: checked every ten minutes and whenever BamBuddy refuses a request; the only place that starts a reauthentication (a 401 confirmed a minute later, never for an unreachable BamBuddy), and ends it once a check finds the key fine again |
| `auto_off.py` | The switch-off after the print: Home Assistant's own, for the printer's own plug — BamBuddy's pick among the plugs that power it (waits for the nozzles, the AMS, a target; never beside BamBuddy's own auto off) |
| `binary_sensor.py` | BamBuddy's connection; per printer online, door, build plate, SD card (a USB drive on the P2S, X2D, H2 series, H3C and P3C), developer mode, wired network, timelapse; per AMS unit drying; a plug's state where no switch shows it |
| `brand/` | Icon and logo for Home Assistant's brands proxy |
| `button.py` | Pause, resume, stop, plate cleared, clear HMS errors, refresh status; a script plug's Run; "Don't turn off this time" |
| `camera.py` | MJPEG stream and snapshot through BamBuddy's camera proxy, with a stream token kept for 55 minutes |
| `cards.py` | Serves the dashboard card's bundle and adds it to every dashboard |
| `chamber.py` | The chamber's three locks side by side: ventilating, a chamber target and the airduct's mode, each refused while another rules it out, what was just sent counted as done |
| `config_flow.py` | Setup (address, API key, certificate check, printers), reauthentication, reconfiguration (a new address, its printers matched by serial number), and the options (Configure): Manage printers (add and remove them) and Settings (the live updates, with a test of the connection) |
| `const.py` | Domain, config keys, the permissions the key needs (`REQUIRED_SCOPES`) and those it may have (`OPTIONAL_PERMISSIONS`), intervals, the live updates' defaults, the minimum BamBuddy version, print speed modes |
| `coordinator.py` | One coordinator per printer (`/printers/{id}/status` every 10 seconds, when BamBuddy's live connection tells of a change, and twice after a command; BamBuddy's name and details and the AMS units' names in BamBuddy (`/printers/{id}/ams-labels`) once a minute, and the device names after them; its maintenance and print hours (`/maintenance/printers/{id}`, `total_print_hours`) every 10 minutes and after a print), the instance's (`/archives/stats` every minute, `/system/info` every 5 minutes) and the update checks' (`/updates/check`, `/firmware/updates` every 6 hours) |
| `diagnostics.py` | Entry and device diagnostics: redacted (`TO_REDACT`), smart plugs only by an allowlist of fields, the spool inventory as counts and numbers only |
| `entity.py` | Device infos; the base entities — availability, unique IDs and entity IDs; `async_run_command`, how a command reaches a printer |
| `fan.py` | Part cooling, auxiliary (on the X2D the left one), chamber or exhaust, and left (on the X2D right) auxiliary fan, in tens; the ventilation of a printer with an airduct (the airduct on cooling and the fans that bring the air through, `models.ventilation_fans`) |
| `fan_ids.py` | The X2D's two auxiliary fans: their entity IDs from 2.0.0-beta.2 renamed after their side in the setup |
| `filament_types.py` | BamBuddy's reduction of a spool's material to the type a slot carries ("PLA+" → PLA), ported from BamBuddy's `utils/filament_types.py`: the inventory judges a spool without a slicer profile by it |
| `filaments.py` | Bambu Studio's filament profiles: a slot's name by its profile, what Bambu Studio offers a slot (per printer model, nozzle diameter, nozzle and slot) and why it refuses a filament there |
| `filaments.json` | Bambu Studio's filament list, made by `.github/scripts/bambu_filaments.py --fetch` from Bambu Studio's profiles — never edited by hand |
| `frontend/bambuddy-card.js` | The dashboard card, built from `cards/` — never edited by hand |
| `frontend/jsqr-LICENSE.txt` | The licence of jsQR, which the card's bundle carries (copied from `cards/node_modules/jsqr/LICENSE`) |
| `icons.json` | Entity and action icons |
| `image.py` | The cover image of the current print job |
| `inventory.py` | BamBuddy's spool inventory, one coordinator per entry: which spool sits in which slot, read once a minute and at once on BamBuddy's spool events; while Spoolman keeps the spools BamBuddy's Spoolman inventory instead (`/spoolman/inventory/...`, its rows naming the spool by `spoolman_spool_id`); also whether a spool fits a slot as Bambu Studio's list says (`spool_fit`), and the slot sensors' `inventory_*` attributes; its reads need only optional permissions, so a refusal shows no inventory and never reaches the key guard |
| `light.py` | Chamber light |
| `live.py` | BamBuddy's live connection (its WebSocket), one per entry: a printer's change reads its status at once (`BamBuddyPrinterCoordinator.async_pushed`, at most once per the gap set under Configure → Settings → Live updates, a second by default), switched off and on there without a reload; between two attempts only a timer runs, never a task; a spool event reads the inventory (`BamBuddyInventoryCoordinator.async_pushed`) |
| `manifest.json` | The integration's manifest: keys in alphabetical order after `domain` and `name`, no package under `requirements` that Home Assistant ships (hassfest refuses it); its `version` is set by Create Release, never by hand |
| `models.py` | What BamBuddy's printer status means, independent of entities: print status and stage, what each model has, AMS units and slots, names and keys |
| `number.py` | Target temperatures; the camera's frame rate; the switch-off's temperature |
| `plug_coordinator.py` | The smart plugs' coordinator: BamBuddy's list every minute, each plug's state every 15 seconds; a plug moved to another printer or changed in role reloads the entry |
| `plug_history.py` | The statistics of a smart plug's entities that went, in the integration's own store: an entity ID no entity has taken again for 10 days loses its long-term statistics (its recorded states are the recorder's); a plug swapped, created again or switched back meanwhile keeps its history |
| `plug_identity.py` | How a smart plug is known: its entities by what it switches (an HMAC of the Tasmota's address, the Home Assistant entity or the MQTT topic with the path BamBuddy reads there, keyed with a secret of this installation; a REST plug by its record), its device by BamBuddy's number and when BamBuddy created it |
| `plugs.py` | A smart plug BamBuddy links to a printer: its kind (switch, script, monitor), its role, its device name |
| `queue.py` | BamBuddy's print queue, one coordinator per entry: every waiting job read once a minute, at a print's start and end and once more 35 s after a release; which jobs each printer shows and what each offers, after BamBuddy's own rules (`jobs_for`, `offer`, `waiting`), the body that pins a job to this printer (`patch_for`) and the positions of a move (`positions_after_move`); its reads need only optional permissions, so a refusal shows no queue and never reaches the key guard |
| `queue_actions.py` | A printer's queue as the sensor, the button, the actions and the card know it (`queue_view`), and the writes -- release, print here, cancel, move -- with BamBuddy's refusals in words (`queue_failure`) |
| `queue_view.py` | `/api/bambuddy/queue/{entry_id}/{job_id}/thumbnail`: a job's picture for a signed-in user, fetched with the entry's key in a header |
| `rekey.py` | An AMS unit that got its serial: its device and entities move from its place to it in the setup, the stand-in entity IDs are renamed |
| `renames.py` | The renamed AMS entity IDs in the integration's own store, and their notice under Repairs, one per printer |
| `repairs.py` | The repairs: removing a printer BamBuddy no longer lists; confirming the AMS entity IDs that followed their unit's serial |
| `schema.py` | `form_schema`, the schema of a form, for the config flow and the repairs |
| `select.py` | Print speed, airduct mode, active nozzle |
| `sensor.py` | BamBuddy's figures; per printer status, job, temperatures, filament, maintenance and diagnostics; on the H3C and P3C their external inputs, their PrintTools (print time, nozzle, filament) and the one on the toolhead; per AMS unit slots (with the inventory spool BamBuddy assigns them), humidity, temperature and drying time; a plug's power and energy |
| `services.py`, `services.yaml` | The actions — among them `assign_spool`, `unassign_spool` and `get_spools`, which judge a spool against the slot and the other printers before BamBuddy is asked |
| `storage.py` | `async_load_once`: the integration's own stores (the plugs' secret and history, the renamed AMS entity IDs), each loaded once a run under a lock |
| `strings.json`, `translations/` | UI strings, two languages (see [Translations](#translations)) |
| `switch.py` | AMS filament backup (with an AMS unit, also one plugged in later), AI detection; a plug's switch; the switch-off after the print and its *Repeat after every print* |
| `timers.py` | `async_call_later_until_stop`: a timer Home Assistant's stop ends (its own `async_call_later` keeps running then) — the reads after a command, the live connection's next attempt |
| `update.py` | New BamBuddy releases and printer firmware |

## Things that are easy to get wrong

**Not every endpoint takes the key.** All are under `/api/v1`, and all but five need the `X-API-Key` header: `/updates/version` and `/auth/status` take none, the camera's stream and snapshot a camera token as `?token=` instead, and the live connection (`/ws`) a token of its own from `/auth/ws-token`, also as `?token=` — which is why a request's query is never logged, nor the text of the live connection's errors (`open_socket`, `api.py`).

**BamBuddy's field names are not always the obvious ones.** The current layer is `layer_num`, not `current_layer`; `remaining_time` is in minutes; the print speed is `speed_level` (1 Silent, 2 Standard, 3 Sport, 4 Ludicrous); the auxiliary and chamber fans are `big_fan1_speed` (the X2D's left auxiliary fan) and `big_fan2_speed` (the exhaust fan on the P2S, the X2D, the H2 series, the H3C and the P3C), in percent of the printer's fifteenths (so 47 or 53 for a fan set to 50 %); the second auxiliary fan — the X2D's right one, the P2S's left one — is `left_aux_fan_speed`, in whole percent.

**Some reads write.** BamBuddy's maintenance routes (`/maintenance/printers/{id}`) add missing default tasks to its database when they read: read them rarely.

**BamBuddy 1.2.5.7 reads the AMS filament backup only from the printer's `cfg`,** which the A1 and P1 series do not send: `ams_filament_backup` is `null` there (BamBuddy 1.3.0 reads it from `home_flag`), so the switch exists with an AMS and may be unknown.

**Two nozzles are counted both ways.** In `temperatures`, `nozzle` is the left nozzle and `nozzle_2` the right; in `nozzles`, the nozzle setpoint and `select-extruder`, 0 is the right (or only) nozzle and 1 the left. The entities are keyed like the temperatures (`nozzle_…`, `nozzle_2_…`).

**Rack printers come from one table.** `models.RACK_PLACES` holds the places of each printer with a rack of PrintTools (the H3C nine, the P3C seven), and `models.RACK_AMS` its own unit (AMS 3H, AMS 3P), found by its place, type or module (`models.is_rack_ams`). The PrintTool and input sensors, the card's tool block, the inventory's place names and the load and unload rules all follow them: a new rack printer is a row in each. While its own unit is reported, or no unit at all, BamBuddy loads and unloads only that unit's slots, and so do the card and the actions (`models.rack_only`).

**Printers without a chamber sensor report `temperatures.chamber` as `null`** — the A1 Mini, for one. The *Chamber temperature* sensor is created only when the printer reports a value at setup.

**An offline printer answers with its last values:** BamBuddy reports `connected: false` beside stale data. So a printer's entities are unavailable while it is offline, except those that tell about the connection or hold what BamBuddy keeps itself (`available_when_offline`), and the camera's frame rate, a setting of Home Assistant's own.

**BamBuddy's control routes do not check the printer's state** (only skipping objects and clearing the plate do). `async_run_command` (`entity.py`) refuses what the printer cannot take now: offline, a job under way (`idle_only`, `paused_ok`), a filament change, or the entity's own `allowed` and `check` (the chamber's heating and ventilation locks, for one).

**Serial numbers are the identity, not BamBuddy's printer numbers**, which a new BamBuddy or a restored database changes: device identifiers `<entry>_printer_<serial>`, unique IDs `<entry>_p<serial>_<key>`, AMS units by their own serials. A new entity's ID is set from the model, the serial number and the English translation key (`suggest_entity_id`, `entity.py`); an AMS unit's from its own model and serial, or the printer's key and the place's letter (none for the A2L's AMS Lite, the AMS 3H and the AMS 3P) while BamBuddy reports no serial — a serial of "N/A" counts as none (`models.ams_object_id`, `models.NO_SERIAL`). A unit known by its place that then reports its serial is held by the running entry and moved to it in the next setup, before the platforms load (`rekey.py`); the renamed IDs wait in the integration's own store for the user's confirmation (`renames.py`). **Smart plugs are known by what they switch, not by BamBuddy's numbers**, which every BamBuddy hands out from 1 and SQLite gives again: a plug's entities by an HMAC of its source and its rank among the entry's plugs with that source (`<entry>_plugsrc_<16 hex>_<rank>_<key>`; entity IDs `bambuddy_smart_plug_<6 hex>` for its switch or state, `…_<key>` for the rest), its device by BamBuddy's number and `created_at` (`<entry>_plug_<number>_<epoch>`); the source never leaves Home Assistant in plain text (`plug_identity.py`). A changed key leaves the users' entities and their history behind; a changed translation key changes the entity's name and a new installation's entity ID, and breaks the card, which finds entities by it.

**Never set `model_id` on a device:** Home Assistant then shows the model twice. A printer's model is BamBuddy's model string, its manufacturer Bambu Lab.

**The key needs three permissions.** The integration asks `/auth/me` at every setup, in the flows and every ten minutes, whatever BamBuddy's authentication setting: a key lacking Read Status, Control Printer or Manage Maintenance is refused (`const.REQUIRED_SCOPES`; `tests/test_key_scopes_table.py` ties every client call that sends the key to one of them, except the calls of the optional permissions below, which it lists in `OPTIONAL`). BamBuddy itself enforces them only with its authentication on, so a route's refusal shows only then. Before BamBuddy 1.2.5.7, `/auth/me` claims every permission for any key — hence that minimum.

**Some permissions are optional.** The live connection's token (`websocket:connect`), the spool inventory's reads and writes (`inventory:read`, `inventory:view_assignments`, `filaments:read`, `inventory:update`) and the print queue's (`queue:read_all`, `archives:read_all`, `queue:update_all`) are in `const.OPTIONAL_PERMISSIONS`, never in `REQUIRED_SCOPES`: the key check keeps which of them the key holds (`KeyScopes.optional`), but they change neither what is missing nor the marks, and a refusal of the inventory's or the queue's routes never reaches the key guard: the inventory or the queue is then not shown (`inventory.py`, `queue.py`), and their actions refuse in words (`services.py`). The live connection's token is the one exception: a 401 there goes to the key guard once per run, which checks the key (`live.py`); a 403 does not. `tests/test_key_scopes_table.py` lists each such call in `OPTIONAL`.

**Home Assistant 2025.5 is the floor** (`homeassistant` in `hacs.json`), and only APIs that exist there may be used. Home Assistant 2025.5 runs on Python 3.13, so the integration must run on 3.13 too, although the tests and mypy run on 3.14: use no syntax and no standard-library API newer than 3.13 (such as `except A, B:` without parentheses), and keep `from __future__ import annotations` at the top of every module. 3.13 evaluates annotations as it defines a class or function, so without that line a name defined further down the module fails the import there, while 3.14 evaluates them only when asked. CI compiles the integration with Python 3.13, checks that every module keeps `from __future__ import annotations`, and runs the suite on 2025.5; what the tests do not reach is for review.

## The filament list

`custom_components/bambuddy/filaments.json` is Bambu Studio's list of filament profiles: what the card's slot dialog and `bambuddy.set_filament` offer, per printer model, nozzle diameter, nozzle and AMS type. It is made from Bambu Studio's profiles, never edited by hand. From the repository's root:

```bash
python .github/scripts/bambu_filaments.py --fetch
```

- `--fetch` fetches only what the script reads (`resources/profiles/BBL` and `resources/printers`) into `.bambu-studio/`: a sparse clone in Bambu Studio's own layout, which git ignores and the next run brings up to date — a file changed there by hand goes back to Bambu Studio's, and a folder that is no clone of Bambu Studio is refused. It needs git. `--ref` makes the list of a given commit (its full id) or tag; a checkout of your own works with `<checkout> --commit <sha>`.
- Make it anew when Bambu Studio's profiles change (the `version` in `resources/profiles/BBL.json`), and name the change in the commit.
- The script writes no list while Bambu's filament blacklist holds a prohibition that `filaments.py` does not check as the script's `CHECKED_RULES` read, that the list does not hold by itself (`COVERED_RULES`, kept so by `check_covered`) and that `IGNORED_RULES` does not leave out with its reason, while the list no longer holds a rule of `COVERED_RULES`, or while a filament names a printer in a form the script cannot read or one without a machine preset of that name: decide, then change `filaments.py` and the script together.
- The `filament` choices of `set_filament` in `services.yaml` are written by hand from the list (by vendor, then type, then name); `tests/test_card_tables.py` names any it lacks or holds too many.
- A printer whose own screen lists otherwise than Bambu Studio is corrected in the script's `MODEL_CORRECTIONS` and `EXTRA_FILAMENTS`, never in the JSON.

## User documentation

The README is short on purpose: what the integration does, how to install and set it up, and the way on. Everything else stands on the pages under `documentation/`, and a user-facing change goes where a reader looks for it, most often on a page.

- **The README** links with full addresses, to `main`: the Marketplace shows it away from the repository. There a link to one of its own sections does nothing, so a sentence must read without it. `tests/test_documentation.py` keeps it under its word limit and keeps four headings that links out of our reach lead to: the card's, the upgrade's, the troubleshooting's and the API key's.
- **The Marketplace** shows the README of the installed release, or of the latest stable release before an install (cached until **Refresh information**), all of it: the badges, the HACS steps and the manual steps too. The HACS steps are the README's one fold.
- **The pages** link each other relatively. Each starts with its title, one line on what it is for, and the link back to the overview, and none has a fold. Interface words are bold and spelled as the card and `strings.json` spell them.
- **A new action** gets its heading and its row in `actions.md`, **a new entity** its name in `entities.md`, **a new card option** its row under Options in `dashboard-card.md`: tests hold them to it.

A change to the README or the pages alone needs the document tests only: `tests/test_readme.py`, `tests/test_documentation.py`, `tests/test_local_notes.py`.

## Translations

The integration ships two languages under `translations/`: English (`en`) and German (`de`). Corrections and new languages by native speakers are welcome.

`strings.json` is the source of truth, and `translations/en.json` mirrors it exactly. **Changing a text means changing it in every translation file**: edit `strings.json`, copy it to `translations/en.json`, and change the same key in `translations/de.json` in the same pull request. A new key goes into every file.

A new language is a new file: `translations/<code>.json` with every key of `strings.json`, and the language added to `test_the_shipped_languages` in `tests/test_strings.py`. For the card, copy `cards/src/translations/en.ts` to `<code>.ts`, translate it, name it in `LANGUAGES` (`cards/src/i18n.ts`) and commit the rebuilt bundle (see [Dashboard card](#dashboard-card)).

Every entity takes its name — and an enum sensor's or a select's states — from its translation key under `entity`. The dashboard card's own texts live in `cards/src/translations/` (see [Dashboard card](#dashboard-card)).

Which language a text is shown in depends on who writes it out:

- **Home Assistant's frontend**, in each user's profile language: the setup, options and repair dialogs, entity states, the actions' descriptions, an action's error (by its key under `exceptions`) — and the card's texts.
- **Home Assistant's backend**: entity names in its system language; the integration's error messages (`exceptions`) in English, as the log and an automation's trace show them. The card shows an error its own commands get in the viewer's language.

Write the files as UTF-8 without a BOM, formatted like the others (`json.dumps(..., indent=2, ensure_ascii=False)`).

## Code style

Follow the [Home Assistant developer guidelines](https://developers.home-assistant.io/docs/development_guidelines). In short:

- Complete type hints: `mypy --strict` must pass (see [Tests and typing](#tests-and-typing)).
- Docstrings on modules and classes, and on public functions whose name does not say it.
- `async`/`await` for anything touching the network.
- Constants that several modules share in `const.py`, not inline.

## Continuous integration

One workflow, **Validate** (`.github/workflows/validate.yml`), checks every change. The checks themselves live in three groups, each a workflow of its own, which a release runs as well: **Newest HA** (`.github/workflows/_validate_newest.yml`), **Minimum HA** (`_validate_minimum.yml`) and **Repository** (`_validate_repository.yml`). GitHub names each check after its group:

| Check | What it runs |
|---|---|
| Newest HA / Hassfest | Home Assistant's own checks of the integration (`hassfest`), as the Home Assistant release below |
| Newest HA / Tests | the suite on Python 3.14, as under [Tests and typing](#tests-and-typing); fails under 95 % line coverage |
| Newest HA / Strict typing | `python -m mypy --strict` on Python 3.14 |
| Minimum HA / Python 3.13 | a compile of the integration with Python 3.13, the Python of the 2025.5 floor, and a check that every module keeps `from __future__ import annotations` |
| Minimum HA / Tests | the suite on Python 3.13 against the minimum release in `hacs.json` (`tests/requirements-floor.txt`), after a check that the installed release is that one |
| Repository / HACS validation | HACS's checks of the repository |
| Repository / Release script | a compile of `.github/scripts/release.py` with Python 3.12 — the release runs it on the runner's own Python — and a stable release planned from the whole history |
| Repository / Cards | the dashboard card on Node 24: `npm ci`, the type check, the tests with their coverage gate, a build, and a comparison of the committed bundle with that build (see [Dashboard card](#dashboard-card)) |

**Which Home Assistant.** Hassfest, the tests and mypy check against one release: the newest stable Home Assistant that `pytest-homeassistant-custom-component` has been released for, never a beta. Each of the three jobs finds it first with `.github/scripts/ha_version.py` and names it in its log. So a new stable release reaches CI without a change in this repository, and it can turn a run red although nothing changed here: then the integration needs an update for that release, before the next release goes out. The tests also run against the minimum Home Assistant release in `hacs.json` (`tests/requirements-floor.txt`): raise both together. That job can turn red without a change here as well: the dependencies of the minimum's packages are not all pinned. HACS validation depends on no Home Assistant release: it checks the repository against HACS's own rules.

When Validate runs:

- **A push to any branch but `main`** — all eight checks.
- **A pull request to `main` or `dev`** — all eight checks.
- **By hand** — all eight checks as well: Actions → Validate → Run workflow, on any branch.

A push to `main` starts no run: changes reach it only through a validated pull request, or as a release's version commit, validated just before. A newer push to the same branch, or a new commit in the same pull request, cancels the run it makes obsolete. A run started by hand and a push's run on the same branch cancel each other as well, whichever starts later cancelling the other: start one by hand only after the push's run has finished, or that run is cancelled and its Validation summary turns red.

One last check sums up each run: green when every check passed, red when one failed or the run was cancelled. A pull request to `main` calls it **Validation result**, the check `main` requires: a pull request to `main` merges only when it is green. Every other run — a pull request to `dev`, a push, a run by hand — calls it **Validation summary**: GitHub counts a required check by its name on a commit, so only the run that validates the merge into `main` may answer for it. A pull request to `dev` is merged once its Validation summary is green.

A pull request from a fork, to `dev` or to `main`, runs the same checks, with a read-only token and no secrets: Validate uses `pull_request`, never `pull_request_target`. A first-time contributor's run waits for the maintainer's approval. In your own fork, Validate works as it is: it needs no secrets.

## Commit messages

A release computes its version from the commit messages and writes its release notes from their subjects (see [Releases](#releases)), so a commit's type decides where the change shows up:

| Type | Release notes section |
|---|---|
| `feat` | ✨ New Features |
| `perf` | ⚡ Improvements |
| `fix` | 🐛 Bug Fixes |
| `refactor`, `style` | ♻️ Refactor & Code Quality |
| `docs` — user-facing documentation, the README and `documentation/` | 📝 Documentation |
| `test`, `ci`, `build`, `chore` | not listed — unless breaking or scoped `security` (below) |

- **A change to CI, the tests or the release tooling alone is `ci:`, `test:`, `build:` or `chore:`** — also when it fixes or adds something there. **So is a change to the contributor documentation alone** — this file, the issue and pull request templates: `chore:`. `docs:` is for what the people who run the integration read, the README and the pages under `documentation/`. The notes are for them: a `fix:` for a workflow would show up among their bug fixes, a `docs:` for this file among their documentation.
- A breaking change — a `!` after the type or the scope (`feat!:`, `fix(scope)!:`, `ci!:`), or a line that starts with `BREAKING CHANGE:` in the message body — makes the next version a major one on **any** type, `ci`, `test`, `build` and `chore` included, and is listed under 💥 Breaking Changes, and only there. So mark only what breaks an installation as breaking.
- The scope `security`, with any type — `chore` and `build` included — lists the change under 🔒 Security.
- Write the description for the people who run the integration, in the imperative: the notes print it with a capital first letter, the scope in bold before it — `fix(camera): renew …` becomes "**camera:** Renew …". Within a section, a description whose first word is `add` (or `adds`, `added`, `adding`) comes first, then everything else, then the forms of `fix`, then the forms of `remove`, `drop` and `delete`.

## Releases

The maintainer releases with the **Create Release** workflow (`.github/workflows/release.yml`); nobody bumps the version in `manifest.json` by hand. A release is one of two types, chosen under "Release type":

| | Stable (`stable`) | Pre-release (`prerelease`), a beta |
|---|---|---|
| Runs on | `main` | `dev` |
| Version and tag | `X.Y.Z`, tag `vX.Y.Z` | `X.Y.Z-beta.N`, tag `vX.Y.Z-beta.N` |
| Version commit | pushed to `main`, then tagged | only in its tag: `dev` stays as it is |
| GitHub release | published at once and marked latest — or a draft, when asked for | published at once, marked as a pre-release, never latest |
| The Marketplace and HACS offer it | to everyone | only to installations that switched pre-releases on (see [Beta versions](documentation/updating.md#beta-versions)) |
| Release notes list | the changes since the previous stable release | the changes since the previous release of either type |

**Versions** follow [Semantic Versioning](https://semver.org). The next stable version is the last stable one plus a bump the commits since then call for (see [Commit messages](#commit-messages)): major when one of them is a breaking change, else minor when one is a `feat`, else patch. "Version bump" overrides that with major, minor or patch. A beta carries the stable version it leads to: after `2.0.0`, a `feat` on `dev` makes the betas `2.1.0-beta.1`, `2.1.0-beta.2`, and then the stable `2.1.0`. `manifest.json` gets the version without the `v`. A forced bump holds for its own run only — every run computes the version again. So force the same bump for every beta of a version and for its stable release: `major` for `3.0.0` and each of its betas. A later run on "auto" could plan `2.1.0`, which ranks below the `3.0.0` betas already out, so HACS offers it to none of their installations.

**The date versions and `v2.0.0_redesign`.** The date versions (`2026.05.17` and older) are the 1.x line. The first Semantic Versioning stable, `2.0.0`, carried the one-time tag `v2.0.0_redesign`; the release script still counts it as a stable release, and every later tag is plain. Without any Semantic Versioning stable, a run would count from `1.0.0` and stop at a first version that is no major with "No Semantic Versioning release exists yet", before it commits anything. The early tags `v0.0.1b1` and `v0.0.1b2` count as neither: the release script ignores them.

**Release notes** are generated from the commit subjects (see [Commit messages](#commit-messages)), in sections in this order, empty ones left out: 💥 Breaking Changes, ✨ New Features, ⚡ Improvements, 🐛 Bug Fixes, 🔒 Security, ♻️ Refactor & Code Quality, 📝 Documentation. For notes written by hand — as for every stable release so far — tick "Create a stable release as a draft, to write its notes by hand": the draft carries the generated notes, to be replaced before it is published. A pre-release cannot be a draft: HACS does not see drafts. A draft's tag is pushed already, and it counts as released: it decides the next version and the notes' range. So to withdraw a draft, delete the draft **and its tag** before the next run. The version commit on `main` can stay: a next run with the same settings finds the version in `manifest.json` and commits nothing. With the tag kept, the next run stops with "Nothing to release"; once more was merged, it plans past the tag.

To release: Actions → Create Release → Run workflow, on `main` for a stable release or on `dev` for a pre-release. Whenever something in the release path has changed since the last release — the workflow, the release script, the deploy key, `main`'s ruleset — tick "Dry run: validate, compute the version, tag and notes; push and publish nothing" first. The workflow

1. fails at once unless a stable release runs on `main`, and a pre-release on `dev` and not as a draft ("Check branch and type");
2. runs the complete validation: every check under [Continuous integration](#continuous-integration), in the same three groups ("Newest HA", "Minimum HA", "Repository");
3. computes the version, its tag and the release notes with `.github/scripts/release.py`, sets the version in `manifest.json`, stops unless the file then carries exactly that version, and commits it as `github-actions[bot]` (`chore: bump version to <version>`), on top of exactly the commit it validated ("Set version and tag");
4. pushes with the deploy key whose private key is the secret `RELEASE_DEPLOY_KEY`: a stable release pushes the commit to `main` — the one direct push `main`'s ruleset lets through — and then the tag; a pre-release pushes only the tag, which takes the commit along. The job that holds the key runs no third-party action, only `actions/checkout`, shell and the release script: a tampered action could read the key;
5. creates the GitHub release, titled `v<version>`, with the generated notes, in a job of its own that gets neither a checkout nor the key ("Publish release").

A dry run goes through steps 1–3, the commit staying in the runner: it shows the version, the tag, the previous release, the version commit and the notes, checks that the deploy key reaches the repository (when the secret is set), and stops — it pushes, tags and publishes nothing. It cannot tell whether the key may push past `main`'s ruleset; only a real release shows that.

When a release fails:

- **`main` refuses the push** (step 4): either `main` moved while the release ran — a pull request merged meanwhile, a state that was never validated — or the deploy key cannot push to `main`: it lacks write access, or it is missing from the ruleset's bypass list. Nothing is tagged or published. Fix the key or the ruleset if that was the cause, then start a **new** run (Actions → Create Release → Run workflow). "Re-run jobs" would repeat the failed run on its original commit, which `main` refuses again once it has moved. A new run right after a stable release finds nothing to release and stops at its plan (the last case below).
- **The secret `RELEASE_DEPLOY_KEY` is missing**: the release stops with an error before it commits anything.
- **The tag's push fails after `main` took the commit**: start a new run on `main` with the same settings — not "Re-run jobs", whose commit `main` now refuses. The new run computes the same version, finds it in `manifest.json` already and commits nothing, then tags and publishes.
- **Publishing fails after the tag was pushed** (step 5): the tag exists, without a release. Use **Re-run failed jobs**: only "Publish release" runs again, with the same tag, title and notes, because GitHub reuses the outputs of the jobs that succeeded. Never use **Re-run all jobs**, and do not start a new run: both stop at their plan with "Nothing to release" (below), and then only a release by hand is left; once more was merged, a new run releases the next version instead, and this tag stays without a release. If "Publish release" fails again, create the release from the tag by hand (Releases → Draft a new release → choose the tag), titled `v<version>`, marked as a pre-release for a beta, with the notes the "Set version and tag" job printed in its log.
- **The plan stops with "Nothing to release"** (step 3), before anything is committed: no commit came after the previous release — the same release was started a second time, "Re-run all jobs" came after its tag was pushed, or a new run came right after a stable release. If the previous release is published, there is nothing to do; if its tag has no GitHub release yet, create the release from the tag by hand, as under "Publishing fails" — or, for a draft you withdrew, delete the tag.

After a stable release, merge `main` into `dev`, so the version commit reaches `dev` too: `git switch dev`, `git pull`, `git merge origin/main`, `git push`. A pre-release leaves nothing to merge.

## After merging

- A change on `dev` reaches `main` with the next pull request from `dev`.
- Installations get it with the next release: a beta from `dev` brings it to those that switched pre-releases on (see [Beta versions](documentation/updating.md#beta-versions)), a stable release to everyone.

## License

Contributions are licensed under the repository's [MIT License](LICENSE).
