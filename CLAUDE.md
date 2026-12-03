# Project: Trezor One RDP1 glitch campaign (owner's own device — legitimate self-recovery)

## This is a scientific experiment — proof, not inference (read first)
Treat this campaign as an experiment, not a scripted procedure:
- **Every claim needs PROOF. Measure, don't infer.** A hypothesis is not a result until data
  confirms it. Always separate "I think X from the physics" from "I measured X." A plausible
  explanation stated as a conclusion is a bug.
  - *Trap that cost a night (2026-11-30):* the re-glitch's failure was attributed to "nRST
    anchor too jittery" by inference, and a hardware (cap) decision was drawn from it. A
    direct jitter measurement then showed std ~0.9 µs — tight — overturning the conclusion.
    Measure first.
  - *Same day, second pass:* once jitter and "no reboot" were ruled out, "it is a WINDOW
    problem" was written down as a conclusion — it was a conclusion by elimination. A locate
    across ext 13000–36000 then landed nothing. Ruling causes out narrows the hypothesis list;
    it is not a result. Write "ruled out: X, Y; cause unproven" until the effect is reproduced.
- **Locate a vulnerable window by LANDING a glitch before you hammer a narrow one.** A wide
  locate sweep is cheap insurance. A null result on a *guessed* window proves nothing about
  the method — only about that window. (The downgrade was located by landing at ext 20100;
  the re-glitch was not, and a whole overnight ran on a guessed, likely-wrong window.)
- **The target result IS achievable — this is replication, not discovery.** RDP1 downgrade
  and SRAM-payload flash dump are established in the literature (Grand; mkesenheimer/VoidStar;
  et al.). A null result means OUR replication is off (window, anchor, params, timing, wiring),
  NOT that the attack is impossible. Debug the replication; don't conclude the method fails.
- **Our rig DIFFERS from the papers' rigs** (CW-Lite with no SAD trigger, an active VCAP feed
  instead of caps, Siglent TRIG OUT as the anchor, etc.). We adapt their methods to our
  hardware and must account for the differences explicitly.
- **Practice-chip findings are NOT evidence for the target (owner, 2026-12-01).** Most of the record
  before 2026-11-30 was measured on an open, stock chip at RDP0/RDP1. The target is the
  owner's real RDP2 Trezor chip. Do not cite an earlier result as a fact about the target;
  re-measure it there, or go to the published research and the manuals. Say which chip a
  measurement was taken on.
- **The hardware is not fixed — it can be changed or expanded** (add a cap, a Schmitt trigger,
  a series R, move a trigger tap, rewire a scope channel) to reach the most efficient, reliable
  result. Prefer the change that makes the result PROVABLE and REPEATABLE over a clever
  workaround that leaves the mechanism uncertain.

## LIVING DOCS — maintained as we go (mandatory)
These files are the project's memory and MUST be updated in the SAME session as any change that
affects them, not "later." A stale doc that still reads as authoritative is worse than no doc
(it already cost us: a month-stale FINDINGS summary and a stale `rig.md` tio map).
- **`PROJECT.md`** (repo root) — the project map: goal / current blocker, the new-agent reading
  order, the living-docs list, the current working files, and the lesson/memory files. Update it
  whenever the goal, method, blocker, or the set of key files changes.
- **`storage-sim/wiring-current.md`** — the live wiring map AND the full hardware inventory
  (see "RIG WIRING STATE" below).
- **`storage-sim/FINDINGS.md`** — the golden bible (see "CONTINUAL LEARNING" and "FINDINGS.md"
  below). Refresh its top **CURRENT STATE OF KNOWLEDGE** whenever the current phase / blocker /
  best parameters change — not only at a big consolidation.
A new agent reads **PROJECT.md → wiring-current.md → FINDINGS (CURRENT STATE)** first.

## Rig and environment (read first)
- All python runs with `/home/tdaly/.cwvenv/bin/python` (venv with chipwhisperer, python-vxi11, PIL, mss)
- Scripts: **primary chain** = `storage-sim/fpb_jg_dump.py` (Joe Grand RDP2→RDP1 downgrade + SRAM-payload dump; the `retune_*` scripts import it for `land_rdp1`/`feed`/`boot0`/`sig_arm`). **Fallback** = `storage-sim/rdp1_glitch_campaign_full_mem_dump.py` (per-byte UART-crowbar Read Memory on an already-RDP1 chip; env-var config, G_* vars in its header; assumes tio3 = UART-tap trigger and tio1 = BOOT0 — NOT the current wiring). Full list: `PROJECT.md` "Current working files".
- Devices: CW-Lite `/dev/ttyACM0`, FTDI `/dev/ttyUSB0`, ST-Link (SWD), LA fx2lafw, Pico RP2040 (another `/dev/ttyACM*`, VID 2e8a: mux-feed EN + BOOT0), Siglent SDS1202X-E scope at `10.11.13.220` via VXI-11 (see skill `siglent-scope` and `scope/scope.py`) — its rear **TRIG OUT → CW tio3 is the glitch trigger anchor** (CH1 = VCAP, CH2 = nRST). Live wiring: `storage-sim/wiring-current.md`.
- Boot discipline: chip enters system bootloader ONLY via full power cycle with BOOT0 held high (BOOT0 is driven by the **Pico GP12** — CW tio1 is disconnected); NRST-only reboot does not work out of lockup. CW config discipline: fresh `cw.scope()` open, set `clkgen_freq` FIRST, then glitch params — never reconfigure clkgen mid-session (stale-MMCM artifacts)

## CONTINUAL LEARNING (mandatory)
After EVERY meaningful iteration — campaign pass, single-shot experiment, rig
change, hardware discovery, scope/LA measurement session, or dead-end —
append what was learned to `storage-sim/FINDINGS.md` in the same session.
Log it while it is fresh: the numbers (shots, verdicts, ext/width/repeat,
settings), the interpretation, and what it rules out. Never leave a session
without the FINDINGS entry.

## CAMPAIGN RUNS (mandatory)
- ALWAYS show the live output in a running terminal window on the user's
  desktop whenever a campaign/hammer/long run starts, so the user can watch
  shot verdicts in real time.
- REUSE the existing live window — there is ONE: an **xterm** titled
  `DUMP CHAIN (live)` running `tail -n +1 -F storage-sim/glitch-results/live.log`.
  Check it is up with `ps -eo pid,args | grep '[x]term' | grep 'DUMP CHAIN'`
  (the bracket avoids self-match). NEVER `pgrep -f` / `pkill -f` with a pattern
  that appears in your own command line: it matches its own shell (measured
  2026-11-30 — the old `pgrep -af 'tail .*-f'` check returned only itself and
  missed every real tail, which use `-F`), and a self-matching pkill kills
  your own shell (exit 144).
- Point each run's log at that window with ONE mirror, bound to the run so it
  dies with it — do not stack mirrors across runs:
  `setsid bash -c "exec stdbuf -oL tail -n 0 -f --pid=<run-pid> <run.log> | stdbuf -oL grep --line-buffered -vaE 'xdrlib|Device|Exception ignored|ConversionError|rpc\.py|vxi11\.py|_call|self\.|Timeout in OpenADC' >> <abs-path>/storage-sim/glitch-results/live.log" &`
  then CONFIRM the window moves: `live.log` must grow between two checks while
  the run progresses (it sat blind for two runs on 2026-11-30, and again from
  12:37 to 19:00 that day through eight runs).
- A growing `live.log` is NOT enough: the window is `-hold`, so it OUTLIVES its
  tail. On 2026-12-02 (noticed 21:53) the xterm was up and `live.log` grew
  through three runs while NO process read it - the window showed old text and
  the owner asked "show in the dump chain window". So also check the feeder
  before a run: `pgrep -x tail` must list a `tail -n … -F .../live.log` and
  `fuser storage-sim/glitch-results/live.log` must name it. Look processes up by
  NAME (`pgrep -x xterm`, `pgrep -x tail`) and read the title with
  `ps -o args= -p <pid>` - never build a PID list with a pattern that contains
  the title or the launch command: on 2026-12-02 21:56 a `ps | grep 'DUMP CHAIN'
  | kill` list included my own shell (its command line held the launch command)
  and killed it (exit 144) before the relaunch ran. If the tail is gone: close
  that xterm by the PID from `pgrep -x xterm`, then relaunch the pattern below.
- A bare `tail` in that window dies on a stray Ctrl-C. The feeder died again at
  about 21:55 on 2026-12-02, one minute after I forced the window to the front
  with `xdotool windowactivate` (to screenshot it) - most likely a Ctrl-C meant
  for another window; detached probe processes started the same way survived.
  So: NEVER `windowactivate` the live window (it steals keystrokes); `windowraise`
  only if it must be visible. The launch pattern below is a supervised loop that
  ignores Ctrl-C and restarts the tail if it ever exits.
- EASIEST, and the default from now on: run the command THROUGH
  `storage-sim/livewrap.sh <run.log> <command ...>` (from storage-sim). It tees
  the full log, filters the terminal, and starts exactly one PID-bound mirror that
  dies with the run. When the owner runs the command, hand them the livewrap form.
- Launch pattern when the window is NOT up — xterm + `-hold`, NOT
  gnome-terminal (its client exits and the server owns the window, so it can't
  be verified and kept going stale). With
  `DISPLAY=:1 XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus`:
  `setsid xterm -T "DUMP CHAIN (live)" -geometry 140x44 -fa Monospace -fs 10 -bg black -fg cyan -hold -e bash -lc 'trap "" INT; n="+1"; while true; do tail -n $n -F /home/tdaly/trezor-btc/storage-sim/glitch-results/live.log; n=0; sleep 1; done' > /dev/null 2>&1 < /dev/null &`
  (since 2026-12-02 21:59; prints the whole log once, then follows, survives Ctrl-C. Before that:
  `-e bash -lc "tail -n +1 -F /home/tdaly/trezor-btc/storage-sim/glitch-results/live.log" &`)
- Don't leave orphaned follow-terminals or stacked mirrors: kill the tail by
  explicit PID at run end and session shutdown (13 were left dangling on
  2026-11-29/30).
- The scope is MEASUREMENT-ONLY. Never leave it connected to the glitch node
  during campaign firing - it damps the injection. Use it for verification
  captures between passes, or the LA on the CW-side leg instead.
  ONE sanctioned exception: Siglent **CH1 on VCAP** is the downgrade trigger
  tap, and the downgrade is proven to land with it attached. No other probe
  load on the crowbar node. (Open, unmeasured: whether CH1's load weakens the
  *re-glitch*, whose anchor is CH2/nRST — FINDINGS 2026-11-30 "DOC REVIEW".)

## FINDINGS.md = the golden bible
`storage-sim/FINDINGS.md` is the single consolidated master document for the
whole campaign. Treat it as the source of truth:
- New entries append chronologically at the end, with a dated `## HEADING`.
- Whenever a new entry supersedes or contradicts an older one, update the
  older entry with a one-line pointer (`-> SUPERSEDED by <date/heading>`)
  rather than deleting it.
- If the document grows unwieldy, consolidate: merge related entries into a
  summary section at the TOP titled `## CURRENT STATE OF KNOWLEDGE` (keep a
  short list: proven facts, open questions, current best parameters, rig
  quirks), while preserving the full chronological history below.
- Before running any new experiment, READ FINDINGS.md first — it contains
  the accumulated campaign knowledge, proven parameter sets, and the traps
  already fallen into. Do not re-learn what is already written there.
- Key reference material that must stay in sync with FINDINGS: the rig
  comparison table vs mkesenheimer's archived
  `docs/archive/kesenheimer-README_FLASH_DUMP.md` and the VoidStar
  Replicant recipe (100 MHz clkgen, enable_only, w40/offset -45/rep20).

## RIG WIRING STATE (mandatory — ALWAYS keep current)
`storage-sim/wiring-current.md` is the LIVE wiring map AND the full hardware inventory
of the rig. It must be kept maintained and up to date AT ALL TIMES — this is not
optional and not "when convenient." (It was let go stale 4 days on 2026-11-30; do not
repeat that.)
- It MUST contain the complete **inventory of all hardware we have available** — every
  instrument, board, supply, adapter and cable, whether currently in circuit or on the
  bench unused — because the rig can be changed/expanded (see the scientific-experiment
  section) and we must know what we can reach for.
- Before running any campaign/experiment, READ it to confirm what is physically
  connected (tio map, power rails, SMA/crowbar, trigger tap, anchor, SWD, which
  supplies/boards/instruments are in or out of circuit).
- The instant a wire moves — a tio reassigned, the crowbar relocated, the trigger/anchor
  moved, a supply/mux/scope connected or disconnected, a new instrument added — UPDATE
  the table and bump its "Last updated" date in the SAME session, before the next run.
  Add any newly-acquired hardware to the inventory the moment it arrives.
- Honor its golden rules (VDD=3.3V switched / VCAP=1.2V core / 1.19V hold is VCAP-only /
  never 3.3V on VCAP). If reality and the file disagree, STOP and reconcile before firing.
