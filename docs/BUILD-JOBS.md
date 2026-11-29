# Durable placement jobs

Use these Minecraft MCP tools for ordered block placement that needs a checkpoint and a restart path. The job runs in the background while the same MCP connection can answer status, ping and cancel requests.

| Tool | What it does |
| --- | --- |
| `job_start` | Saves the plan and starts a worker. Returns a job ID. |
| `job_status` | Reports the state, saved command count, in-flight range and whether ticket cleanup is pending. |
| `job_list` | Finds the 20 most recent jobs after reconnecting to the same server directory. |
| `job_cancel` | Requests cancellation at a command boundary. It can also clean up the tickets left by an interrupted worker. |
| `job_resume` | Checks the original world, recovers pending tickets and starts at the stored checkpoint. |

Example arguments for `job_start`. The first operation fills an inclusive region and the second places a single block.

```json
{
  "operations": [
    {"from": [0, 80, 0], "to": [31, 80, 31], "block": "minecraft:quartz_block"},
    {"from": [7, 81, 9], "block": "minecraft:quartz_stairs[facing=north,half=bottom]"}
  ]
}
```

Use absolute Overworld coordinates. A plan supports block IDs and block states. It uses Java Edition strict placement so repeated commands can set the same geometry without firing block and shape updates. This behavior is available from Java Edition 1.21.5. [Minecraft Java Edition release notes](https://feedback.minecraft.net/hc/en-us/articles/35298208390797-Minecraft-Java-Edition-1-21-5-Spring-to-Life)

## Cancellation and recovery

- Poll until `cancelled` appears. The durable request is visible across processes. The worker checks before each batch and each fill. During consecutive single-block writes it polls again after four commands or at the next command boundary once 5 ms have elapsed, whichever comes first. A command already in flight can finish. The worker saves the placed prefix and releases its tickets before reporting cancellation.
- On reconnect, `interrupted` means the previous worker exited without finishing, or the RCON link was lost. Start Minecraft on the same world and call `job_resume` to recover and continue. Use `job_cancel` to recover tickets and leave the current blocks in place.
- `checkpoint` counts placement commands acknowledged and flushed to disk. Commands are split at chunk boundaries and the Vanilla fill limit. Each batch has up to 64 commands. `pending_until` gives the end of a batch with possible unconfirmed work, counted from the start of the plan. Resume can reapply that unconfirmed range.
- The worker records new chunk tickets before requesting them. Every checkpoint follows a block flush and confirmed, persisted cleanup of tickets it releases. It can carry a ticket into the next batch when that batch starts in the same ready chunk. `ticket_cleanup_pending` may therefore be true at a saved checkpoint. Completion, cancellation and restart recovery release the worker's remaining tickets and preserve tickets that predate the job.
- One authenticated RCON connection serves placement and checkpointing across batches for the life of the worker. If placement loses the link, restore RCON and call `job_resume` to settle the held tickets and continue from the saved checkpoint.
- Job state lives in `.mcb-jobs/jobs.sqlite3` in the configured server directory. Recovery binds the plan to its original world directory and identity. Work cooperates with MCB’s world lock. Avoid gameplay and direct RCON edits to job regions, ticket state and save settings while a job is active or awaiting recovery. Complete ticket recovery before copying a world for handoff.

Existing synchronous calls such as `fill` and `mc.place_array` remain available. Submit placement operations through the job tools, or use the [NumPy batch CLI](../lab/README.md#启停和接管) with `--durable`.

## Lost links and lost power

A transport failure is not a placement failure. RCON problems that lose the connection — a refused or reset socket, a closed stream, a read timeout — raise `RconLinkError`, and the job stops in `interrupted` with its lease and checkpoint intact. A command the server answered but rejected still ends in `failed`. Both states keep reporting `ticket_cleanup_pending` until a resume or cancel confirms the ticket state.

Recovery replays from the checkpoint, so an interruption repeats commands but never skips them. Java Edition strict placement makes the repeat idempotent.

An abrupt server loss (no shutdown hook, no final save) leaves the world at the last `save-all flush`. Blocks written after that flush are gone. So is every force-load ticket issued after it: 26.3 keeps the force-load set in the world's `chunk_tickets.dat`, and the restart after a mid-batch kill reported only the three tickets that predated the job. Resume reopens the missing tickets, replays the unconfirmed batch and finishes. A loss between the block flush and the ticket removal is the harder case, because the ticket set did reach disk and has to be removed before placement continues.

`python lab/job_outage_probe.py` measured all three cases on a disposable Minecraft 26.3 world:

| Case | Acknowledged | Checkpoint | Durable on disk | Resume |
| --- | ---: | ---: | ---: | ---: |
| Hard kill mid-batch | 73 | 64 | 64 operations, batch tickets lost | 96 commands |
| Hard kill after the block flush, before ticket removal | 128 | 64 | 128 operations, batch tickets persisted | 96 commands |
| RCON link cut under a live server | 70 | 64 | 70 operations unflushed, tickets held | 96 commands |

Each case ended with every planned cell verified from the saved world and the force-load ticket set back to its three pre-existing entries. A further hard kill with no job running left no tickets behind, and `job_list` reported all three jobs completed with no pending cleanup.

## Live acceptance

Run `python lab/job_recovery_probe.py` from the repository. It uses a newly created world and dynamic loopback ports, with an installed server JAR and an already accepted EULA file. Results and command receipts go to `mcserver/maintainer-audit/jobs-*/`. Options `--java`, `--jar` and `--eula` let the probe use other installed paths.

The Minecraft 26.3 test used two 160-command plans. During the cancellation scenario, the MCP process answered a ping and accepted cancel while the worker was stopped at a confirmed game response. The job stopped at checkpoint 70 and resumed with 90 commands. In the crash scenario the test forced its own MCP process to exit after the 73rd response while checkpoint 64 was durable. The test restarted Minecraft with the orphan tickets still present. Resume replayed nine previously applied commands, then finished the remaining work. Each plan checked 214 cells. The final ticket set contained the three pre-existing tickets and persisted through another Minecraft restart.
