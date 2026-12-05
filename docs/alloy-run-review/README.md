# Alloy run review for PID Payloads

This document records the original design. The implemented desktop tab follows VS Code. [Actual desktop pane with a measured bench run](desktop-run.png) · [Installation, checks and live MCP workflow](../../desktop/README.md#test-the-selected-robot-and-get-alloy-feedback)

Add **Alloy run review** as the third tab beside Simulation and Component library. Run a repeatable test on the local MuJoCo runner, score it from timestamped samples, then let the engineer ask Alloy about a selected recording. A finding should open the samples that support it.

On the reviewed `josh-improve-ui` tip (`84414be`), the shared catalogue opens in a separate window backed by the parts API. The desktop owns the assembly, the firmware process and the run files, so it can connect directly with the engineer's Alloy identity. Routing recordings or OAuth tokens through the catalogue would add a second service to operate. [Parts API scope](../../webapp/README.md)

**Start with browser upload plus an MCP client inside the desktop app.** This delivers the whole review loop using the existing Python environment. The first account-specific milestone is to sign in, read one existing mission and follow one piece of evidence back to it. The designs use a real local capture and an illustrative Alloy reply. An authenticated Alloy session, upload and agent response still need verification with the team's organisation.

[Open the interactive prototype](index.html) · [Test setup](test-setup.png) · [Telemetry](telemetry.png) · [Feedback](feedback.png)

## How the pane would work

1. **Configure and run.** Choose a test against a snapshot of the current assembly. The first preset moves the sensor-bench target from far to near and back. Set the response-time budget before starting. Show elapsed simulation time and allow cancellation. Assign a stable ID to each execution, including repeats.
2. **Measure.** Open the selected run on a shared time axis for distance and PWM. Show each check, the observed value and the target. Selecting an event zooms the timeline or opens timestamped samples. Keep a run selector when the workspace contains multiple recordings.
3. **Connect and link.** Use browser OAuth to connect the organisation. Offer an existing mission picker immediately. For a new run, offer its MCAP and metadata folder plus the Alloy web upload destination. Once ingested, match the stable run ID, show the candidate recording and confirm the link. Retain local results while upload or indexing is pending.
4. **Get feedback.** Ask a bounded question such as “Why did run 001 take 44 ms to switch low?” Include the selected mission, signal names, time window and test specification. Display the observation, possible explanation, next test and evidence links separately. Clicking a citation selects the local log window when its recording and clock match, or opens Alloy's supplied Inspect/Replay link. A user can repeat the test and compare the same metric under the same preset.

## Can this app connect to Alloy MCP?

Yes. The Tk desktop app can act as an MCP client itself. The organisation's sign-in origin plus `/mcp` is the endpoint, for example `https://aus.usealloy.ai/mcp`. Alloy supports Streamable HTTP with browser OAuth and organisation selection. The official Python MCP SDK supports this transport, OAuth discovery, client registration, PKCE and refresh. Installing Alloy into a developer's editor would connect that editor only. A native client puts the same tools behind this pane's controls. [Alloy MCP setup](https://docs.usealloy.ai/docs/integrations/coding-agents) · [Python MCP OAuth client](https://py.sdk.modelcontextprotocol.io/client/oauth-clients/)

| Connection option | Best use here | Trade-off |
| --- | --- | --- |
| **Native MCP client + web upload** | First release. Select an existing mission or upload one run's MCAP in Alloy, then read it and request feedback from the desktop. | Manual upload for new recordings. Tools and agent hand-off depend on the organisation. |
| **Native MCP client + Alloy Storage SDK** | One-click upload once repeated manual uploads become burdensome. MCP continues to provide mission context and feedback. | The upload SDK needs a separate Storage API key and Python 3.12. This checkout's verified app environment uses Python 3.14.7. Package an optional 3.12 upload helper if needed. |
| **Alloy Edge folder sync** | A shared test rig producing many MCAP files unattended. | Device enrolment and folder configuration add setup on every rig. |
| **Open in Alloy** | A working fallback for replay and investigation if a team has no agent hand-off tool. | Review crosses into a browser and feedback does not automatically return to the pane. |

Alloy documents web, SDK and Edge ingestion. With Storage and Agent Platform enabled, new Storage MCAPs can become missions according to the organisation's grouping, delay and exclusion settings. Track the Storage object and the mission separately. Resolve by run metadata and file identity, since the newest mission may belong to someone else. [Storage overview](https://docs.usealloy.ai/docs/storage/overview) · [Upload paths](https://docs.usealloy.ai/docs/storage/getting-started) · [Storage SDK prerequisites](https://docs.usealloy.ai/docs/storage/sdk/quickstart)

### Client and capability discovery

- Start an async MCP session off the Tk thread. Use the SDK's browser redirect and loopback callback. Store OAuth tokens and registration data in the OS credential store, keyed by Alloy origin and account/organisation. Keep SQLite for run metadata. Reconnect on expiry, and clear account-specific links from view when switching organisations.
- Initialise the session, enumerate all pages of `tools/list`, and inspect input schemas. If advertised, call `whoami` to display the organisation. Bind UI actions to the capabilities available in that session. Examples from the released catalogue include `list_missions`, `get_mission_summary`, `list_mesh_tables`, `query_mesh_storage` and `get_mesh_replay_url`. Pin the adapter against the team's actual discovery response. [Released MCP catalogue](https://github.com/alloyrobotics/alloy-mcp) · [Alloy setup and identity check](https://aus.usealloy.ai/agent-setup.md)
- **Storage only:** show a bounded, file-scoped query and replay/inspect links once available. Compute checks locally. **Agent Platform:** use a discovered mission/report read tool, or the agent hand-off advertised by the server for a user-requested investigation. An existing report can supply feedback even without hand-off. The older public catalogue names the hand-off `alloy_request`. Validate its live schema and result lifecycle before binding the button. A dedicated chat model or API key is unnecessary for this proposed path. [Alloy capabilities by product](https://docs.usealloy.ai/docs/get-started/alloy-for-agents)
- **Failure and recovery:** sign-in cancellation returns to local review. A 401 prompts reconnect, a missing entitlement explains which action is unavailable, and an ingest failure preserves the local recording for retry. Poll long-running investigations only as supported by the advertised tool and keep partial evidence visible. Persist source IDs, run-relative timestamps and returned URLs with the finding. Leave a finding without a resolvable citation visibly unverified.

## Changes in this repository

| Area | Existing behaviour | Proposed change |
| --- | --- | --- |
| [Window and notebook](../../desktop/app.py) | `Library` owns two tabs. Leaving Simulation closes the native viewer. | Add a lazy `RunReviewPanel` with setup, telemetry, sample log and feedback views. Use the [existing theme](../../desktop/theme.py). Keep native-viewer ownership in Simulation. |
| [Simulation preview](../../desktop/simulation.py) | `tick()` advances only while the widget is mapped. `refresh_stats()` formats live values. | Run tests in a separate headless process using a snapshot from [Workspace.export](../../desktop/core.py). Tab switching, camera changes and rendering speed should have no effect on a test. |
| [Headless runner](../../desktop/runtime/run_sim.py) and [physics bridge](../../desktop/bridge.py) | The runner has `--headless` and `--seconds`, accepts an extracted project and emits a final JSON summary. The near/far target is currently driven by viewer keys. | Add optional test schedule and recording destinations. Apply each target command on its nominated tick via `move_target`. Capture alongside `physics_tick(runtime.advance)`. Preserve final stdout JSON for existing callers. Ship the updated runner in packaged exports. |
| [Workspace storage](../../desktop/core.py) | SQLite holds library state and bindings. | Add run rows keyed by UUID, a run directory outside source control, and a separate organisation-scoped remote mapping. Store samples in MCAP. Finalise with a temporary file and atomic rename. Record interrupted runs as incomplete. |

**Recording contract.** Put the run ID, scenario version, scene and firmware hashes, bindings, simulator version, timestep, wall-clock start and check thresholds in each run's metadata. Record the target event before stepping. Store the actual sensor input delivered to the MCU, measured PWM duty, actuator command and cumulative trigger/echo counts per physics interval. Preserve invalid/no-return readings explicitly. Define interval start/end and units in the channel schema. Use integer simulation time for scoring, and map it to a documented MCAP epoch origin for replay. Only downsample for rendering. Validate the chosen MCAP channel encoding with a one-run ingest and field query before freezing the format. [Alloy supported log formats](https://docs.usealloy.ai/docs/integrations/log-formats)

**Runner lifecycle.** Validate the target, sensor and firmware bindings before launch. Bound the duration and emit progress through a queue that the panel drains with `after()`. Finish the recorder and close the MCU child before marking a run complete. On cancellation, failure or app restart, retain the partial result with its status. Disable verdicts that require missing samples. Deduplicate remote linking by organisation, run ID and artifact digest so retries cannot attach a different run.

## Worked example behind the mockups

The fixture uses `Workspace.load_example("bench")`, the exported scene, `RobotBridge` and `UnoRuntime` at commit `1063827`. Starting from a fresh export, call `move_target` with 0.47, 0.10 and 0.47 metres in order. After each command, step 200 times at 2 ms with `bridge.physics_tick(runtime.advance)`. The 600 rows in [the capture](trace.js) contain interval end time, range, PWM, triggers and echoes. The firmware is the bundled [RangeControl sketch](../../desktop/examples/RangeControl/RangeControl.ino) and compiled HEX. The 30 ms budget is an illustrative test requirement.

| Check | Definition | Measured result |
| --- | --- | --- |
| Near-step response | Near command at 400 ms to the end of the first of three consecutive intervals at ≤ 5% PWM. The next two samples confirm the crossing. | **44 ms**. The samples ending at 444, 446 and 448 ms were all low. Fails a 30 ms budget by 14 ms. |
| Near steady state | Mean duty in the last 100 ms of the near phase, using interval ends in (700, 800] ms. Limit ≤ 5%. | **0.00%**, pass. |
| Far steady state | Mean duty over (300, 400] and (1100, 1200] ms. Each mean must be within 59–67%. | **62.76%** in each window, pass. |

The range was already 10 cm at 402 ms. PWM was still 64.0% at 442 ms. That establishes the ordering. The sketch waits 60 ms between range checks, which suggests varying the near-command offset as the next experiment. One recording cannot establish how much of the delay comes from that wait. Changing the budget to 50 ms in the mock re-scores the same data.

## Delivery order and acceptance

1. **Prove the organisation connection.** Use a minimal Python MCP client with a known team mission. Complete browser sign-in, show the verified organisation and capabilities, fetch the selected mission or Storage file and open one evidence link. Test a cancelled sign-in and an account without hand-off. This is the first live dependency to settle.
2. **Ship local recording and checks.** Add the scheduled headless test, MCAP recorder, run index and Tk views. A far/near/far run finishes while another tab is selected, reopens offline, and reproduces the three metrics from raw samples. Verify cancellation cleans up the worker and a plain robot without a rangefinder reports the missing prerequisite.
3. **Close the feedback loop.** Upload one MCAP via Alloy's web UI, wait for ingestion, verify field values and match the correct run. The pane should fetch evidence for the 400–448 ms window, show the returned finding and jump back to that same window. Test a second run with a similar name, an expired session, missing channels and Storage-only access.
4. **Streamline repeated runs.** Add same-preset baseline selection and display metric deltas alongside firmware/scene differences. If the team needs automatic ingestion, choose the separately packaged SDK uploader for desktops or Edge for a shared rig. Test recovery after an interrupted upload before enabling one-click retry.
