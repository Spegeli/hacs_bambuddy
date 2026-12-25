# Print queue

See the jobs waiting in BamBuddy's print queue for a printer, and release, move or cancel them from Home Assistant.

[← Documentation](README.md)

**Needs:** Read Status to see the queue; a key with **Manage Queue** to release, move and cancel ([which permission opens what](configuration.md#what-each-permission-opens)). Jobs are added in BamBuddy: Home Assistant does not add any.

## Which jobs a printer shows

BamBuddy queues a job for one printer, for any printer of a model (optionally at one location), or for no printer. A printer's card and its *Queue* sensor show:

| Job | Shown on |
|---|---|
| For this printer | This printer only |
| For any printer of a model | Every printer of that model (at its location, where the job names one) whose loaded filament the job needs, as BamBuddy's own printer card does |
| For no printer | Every printer whose model the file was sliced for and whose loaded filament it needs |

Jobs without a printer come from BamBuddy's API, a webhook or a virtual printer; BamBuddy's own print dialog always names a printer or a model. BamBuddy never starts such a job by itself.

The order is BamBuddy's. BamBuddy passes by the jobs that wait for a release or for their time, and starts the first one that waits for nothing: the card's *Up next* shows that one, and says how many jobs wait for a release. A job's release is its own setting in BamBuddy: moving it does not change it. With BamBuddy's setting that starts the shortest job first, BamBuddy may pick another job than the one shown.

## What you can do with a job

| Button | What it does |
|---|---|
| **Release** | The job waits for a release in BamBuddy: it may start now. BamBuddy starts it as soon as the printer is free. |
| **Release now** | The job waits for its time: it may start now instead. |
| **Print on this printer** | A job for any printer of a model, or for none: it becomes this printer's job, and BamBuddy starts it here as soon as the printer is free – never on another one. |
| **Cancel job** | The job leaves the queue and stays in BamBuddy's history, where it can be deleted or queued again. |

**Print on this printer** keeps a slot assignment chosen for the job in BamBuddy. Only a job BamBuddy had given another printer (held there for too little filament) loses the slots chosen for that printer; BamBuddy assigns this printer's slots before it starts. A file sliced for another model family is not offered, also when the job is pinned to this printer: BamBuddy would send it as it is.

**Print on this printer** and **Release now** change the job before BamBuddy's filament check answers. Should that check stop the release and you answer **Back**, the job stays pinned here, or without its time, and waits for a release.

A job with files for several models keeps BamBuddy's choice of printer: it shows *BamBuddy picks the printer itself.* and can only be released.

**Moving** a job: drag its handle ⠿ (Escape ends a drag without a move), or focus the handle and use the arrow keys (Home and End for the ends). It moves within this printer's jobs: jobs only another printer shows keep their places. A job for any printer of a model, or for none, also shows on other printers, and moves there with it.

Without **Manage Queue** the card shows the queue without handles or buttons, and says which permission is missing. **Hide controls** on the card hides them too.

## Not enough filament

Before it starts a job, BamBuddy checks the filament it needs against the spools whose remainder it knows: those of its [spool inventory](spool-inventory.md) with a weight, or Spoolman's. When the release meets that check, the card asks:

> Not enough filament for this job:
> AMS A, slot 2 (PLA): 48 g needed, 20 g left.
> Release anyway?

**Release anyway** releases it without the check, as BamBuddy's own *Print anyway* does.

From BamBuddy 1.3.2 the check also finds a filament the job needs that is loaded in no slot. The card names it first, such as *Loaded in no slot: PETG.* With BamBuddy 1.4.1 and newer the same question lists the spools that are too short as well, because **Release anyway** skips both checks. An older BamBuddy reports only one of the two at a time, and **Release anyway** then skips the other check without asking.

- Spools BamBuddy has no remainder for (not in its inventory) are not counted: they never warn, and they do not help either.
- With the printer's [filament backup](ams-and-filament.md#filament-backup) on, BamBuddy adds up spools of the same Bambu Studio profile and the same color. A backup spool it has no remainder for adds nothing, so the warning can come although the printer would switch to it.
- With BamBuddy 1.2.5.7 the A1, A1 mini, P1S and P1P do not report their filament backup: BamBuddy adds nothing up there.
- A job without chosen slots is checked only just before it starts. When the filament is short then, BamBuddy holds it: it shows *Not enough filament* with **Release**.

## When a job waits

| The card says | Meaning |
|---|---|
| *Waiting for release* | Set in BamBuddy to wait for a release |
| *Not enough filament* | BamBuddy held it for too little filament |
| *Scheduled from 14:00* | It may start from that time |
| *Waiting for a printer* | A job for no printer: BamBuddy starts it only once it has one (**Print on this printer**) |
| *Next in line* | The first job that waits for nothing: BamBuddy starts it once the printer is free |
| *Starts once the plate is cleared* | The next job for this printer: BamBuddy waits until the plate is confirmed clear |
| *Later in line* | Waits for the jobs before it |

After a failed print, BamBuddy skips the jobs set to start only after a successful print until they are resumed in BamBuddy.

## See also

- [Dashboard card](dashboard-card.md)
- [`bambuddy.release_queue_job`](actions.md#bambuddyrelease_queue_job)
- [Print queue entities](entities.md#print-queue)
