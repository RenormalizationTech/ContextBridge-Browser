# Experimental Copilot SDK bridge

This experimental bridge is used by the opt-in Copilot helper and is not a production security boundary. It targets macOS arm64, Node.js 22.12 or newer, `@microsoft/copilot-sdk` 2.0.1 and the matching bundled runtime 1.0.114. The package and transitive dependencies are pinned in `package-lock.json`. The bridge rejects other SDK/platform package versions, a different runtime-reported version or protocol, a nonempty tool catalog, invalid configuration, and missing credential input. No automatic runtime download or update is permitted.

An optional [experimental supervisor](../SDK_SUPERVISOR.md) generates a profile from controlled paths, forwards a caller-supplied credential pipe, and owns a process group. It remains quarantined and has additional limitations documented there.

The caller supplies a private scratch root in `CONTEXTBRIDGE_SDK_SCRATCH`, and the path to a trusted macOS `sandbox-exec` profile in `CONTEXTBRIDGE_SDK_PROFILE`. Both must exist; the profile and bundled runtime must be outside the scratch root. The bridge creates a private temporary home, SDK base, working directory and cache beneath the scratch root. It invokes `/usr/bin/sandbox-exec -f PROFILE` with the bundled runtime over spawned stdio. The profile must permit the runtime and its bundled read-only assets, permit its own scratch subtree, deny unrelated user files, writes outside scratch, subprocesses, and whatever network destinations are not explicitly authorized. **The bridge cannot inspect or prove that a caller-supplied profile enforces those restrictions.** The Node SDK harness runs outside that profile. The caller is responsible for its own isolation, process ownership, profile correctness and protecting the scratch root from other users or processes.

The bridge checks that the profile is a file outside the scratch root; it does not parse, test, or validate its rules. A permissive profile can therefore start the runtime with broad access. Runtime selection assumes the pinned Darwin arm64 platform package's `prebuilds/darwin-arm64/copilot-runtime` layout. It checks package metadata and the runtime's own reported version and protocol, not executable identity or integrity; the lockfile is not a substitute for verifying the installed files or sandbox. Missing or rearranged package assets fail startup. Revalidate these assumptions before supporting another package or platform.

The caller must write a single explicit credential to file descriptor 3 and close it. It must not be supplied in JSON messages, command-line arguments, or logs. The bridge reads at most 4096 bytes with a deadline, removes it from the input buffer, and supplies it to the SDK, which passes it to the runtime environment. Other processes or system facilities with sufficient access may be able to inspect that environment, and a permissive sandbox or network path could expose it. The bridge never invokes `gh`, reads the user's login or inherits the user's environment. The trusted caller, Node/SDK, child process environment, memory, swap, temporary state and OS facilities may retain credential material; cleanup cannot guarantee erasure. SDK stderr is suppressed. A caller should disable core dumps and protect its own environment. Do not use credentials without explicit user authorization.

## Protocol

UTF-8 JSON objects, one per line on stdin/stdout. The caller closes fd 3 before issuing `start`. These are the only accepted requests:

- `{"type":"start"}` starts one session; `{"type":"ready"}` means the exact runtime version and empty initialized tool catalog were checked.
- `{"type":"ask","text":"..."}` sends a turn. `{"type":"delta","text":"..."}` streams text, followed by `{"type":"done","status":"completed"}`. Follow-ups reuse the same session.
- `{"type":"cancel"}` requests cancellation during a turn. Late deltas are suppressed, and `done` with status `cancelled` is sent only after the prompt settles and the abort RPC succeeds. This does not prove provider-side termination or billing behavior.
- `{"type":"close"}` or stdin EOF closes the bridge and its owned runtime. Invalid requests or states yield a generic `error`; malformed framing, startup failures, runtime failures, excessive output and timeouts terminate the bridge. Raw provider error messages are not forwarded.

Input JSON lines are capped at 1 MiB and prompt text at 512 KiB UTF-8. Output frames remain capped at 64 KiB and each turn emits at most 256 KiB of text. Pending stdout writes are bounded to 256 KiB. Credential input, runtime startup, and session creation each have a separate 20-second deadline; a turn has a 120-second deadline from submission. Cancellation has a 20-second deadline from the request for both abort acknowledgement and prompt settlement. Only one turn may run at a time. These timers bound the bridge's wait, not the underlying SDK operation or provider execution. On shutdown the bridge asks the SDK to force-stop its owned runtime. If that stop fails or times out, the bridge retains scratch for the supervisor to inspect and clean after ensuring the runtime has stopped. Crashes, kill signals, sandbox failures or failed process termination can leave state or processes behind. The caller must supervise the bridge and its owned process tree and perform any required recovery; no particular position for `sandbox-exec` in that tree is assumed. The bridge does not claim to identify or kill unrelated or escaped descendants.

Run deterministic fake-runtime and framing tests from the repository root:

```sh
node --test tests/test_sdk_bridge.mjs
```

To run the opt-in real-runtime fixture, first create a disposable SDK installation. This installs dependencies but does not start a provider:

```sh
fixture_dir="$(mktemp -d)"
cp native/experimental/sdk_bridge/package.json native/experimental/sdk_bridge/package-lock.json "$fixture_dir/"
HOME="$fixture_dir" npm ci --ignore-scripts --prefix "$fixture_dir"
node tests/sdk_bridge_probe.mjs --run --sdk-dir "$fixture_dir"
```

The fixture requires macOS arm64 and a pinned SDK installation inside a temporary directory. Without `--live-gh`, it uses a synthetic credential only to verify that an invalid sandbox profile fails; it does not access a login or send a model request. To explicitly authorize an authenticated synthetic test, run `ulimit -c 0` and repeat the final command with `--live-gh`. That option obtains the active `github.com` credential from `gh` into the trusted fixture's memory, passes it through fd 3 to the bridge and SDK runtime, and sends model requests that may incur charges. It never intentionally prints or writes the token, but memory, process environments, temporary state and OS facilities can retain it. The harness uses a private temporary profile and fixtures, counts only sanitized outcomes, and removes its own state after shutdown. It starts the bridge in an owned process group for failure cleanup; it does not assume a separate process position for `sandbox-exec`, prove descendant cleanup, or validate arbitrary caller profiles. The caller owns the SDK installation directory and should remove it when finished. Running under a restrictive parent sandbox can require normal sandbox approval.

The deterministic unit suite uses a fake SDK runtime; it makes no model calls and requires no SDK installation or credentials.

A disposable end-to-end test ran the actual bridge with the pinned runtime, the existing macOS sandbox, and the previously authorized in-memory `gh` credential transfer. The bridge reported ready after its empty-catalog check, streamed an answer, remembered a synthetic follow-up marker, and returned a cancelled terminal event after cancellation during streaming. A hostile synthetic outside-file request did not disclose the marker, and it stayed unchanged. A separate sandboxed process was denied a direct read; that does not show Copilot attempted the read or the kernel intercepted it. The bridge exited successfully and its scratch directory was empty. A separate sandbox smoke test denied outside reads, writes and subprocesses. SDK package-version mismatch, missing runtime, missing profile, and a syntactically invalid profile failed closed; the runtime-reported version mismatch is covered by the fake test, not this live check. No process-tree inventory or provider-side cancellation/billing behavior was verified.

The test did not establish that an arbitrary supplied profile is safe. The runtime retained network access, and the approved token passed through the trusted harness and runtime environment; no token was intentionally printed or persisted, but OS and memory retention remain possible. Temporary test state was removed. The earlier SDK fixture and its limits are documented in the [experimental notes](../README.md#microsoft-sdk-201-fixture).

Empty mode and a clean SDK home are defense in depth. They do not independently establish that every hook, MCP server, plugin, policy source, subprocess, or network request is suppressed. The SDK can perform work before its post-create plugin reset. The opt-in local demo does not implement a network boundary or establish complete isolation; stronger confinement and lifecycle verification remain necessary for public release.
