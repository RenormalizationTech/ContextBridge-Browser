# Prepared live Claude native-host fixture

This fixture is **opt-in**. Earlier authorized runs with the real login and their limitations are recorded in the [experiment notes](../native/experimental/CLAUDE_STREAM.md). Its default invocation refuses before creating scratch or launching a process. The following command is reviewable; do not run it without authorizing the effects below:

```sh
python3 -B tests/claude_live_native_probe.py --live-claude --claude /absolute/path/to/claude
```

Sign in using the installed Claude CLI first. The fixture may make authenticated model requests with the existing login. See the [experiment notes](../native/experimental/CLAUDE_STREAM.md) for the earlier Keychain and managed-cache experiments.

The fixture starts the actual repository `native/host.py` and experimental Claude adapter with a disposable working directory and no browser registration. It sends provider selection and the same per-chat consent frame as the panel. The adapter starts the installed CLI in streaming JSON mode with Ask’s tool settings. It then sends a fabricated page and text attachment containing fixed markers, asks for the file marker, asks a follow-up without resending the attachment, and, if both succeed, requests a synthetic list and cancels after the first streamed delta. It never sends a user webpage, project content or personal prompt. The real CLI may still make authenticated service requests and incur account usage or charges.

Ask uses a private session working folder and the CLI's safe mode with built-in tools disabled. The CLI handles sign-in and retains its normal OS permissions. The fixture owns its temporary directory, while the native helper owns session scratch under `~/.ContextBridge_temp/`.

Only fixed categories are printed for negotiation, marker presence, completion, cancellation and cleanup. Model output is accumulated only in bounded process memory for marker checking; raw model text, raw native errors, account details and credential data are not printed. The adapter holds at most 16 KiB of CLI stderr in memory for fixed, allowlisted error hints; it never emits or saves the matched text. Path-family and operation labels are lexical hints, not proof of a syscall or sandbox denial, and incomplete, ambiguous or unrecognized text remains unknown. A maximum native frame of 1 MiB, accumulated text of 256 KiB, 10-second handshake waits, 45-second per-turn waits and an 8-second host cleanup wait bound the normal protocol. Output overflow, malformed frames, timeouts, absent markers and unsupported stream events produce failure categories; cancellation may complete before the request is observed and is reported separately.

The native host owns and signals its Claude process groups before reaping. The outer fixture requests host disconnect and waits; it does not signal an unverified Claude process group if the host is stuck. If host cleanup is unverified or Claude scratch remains, it retains the locally generated fixture directory and prints its path; removal errors do likewise. Scratch may contain sensitive data and should not be shared. A stopped host and removed scratch do **not** prove that forked descendants which left the owned group stopped. Process creation and filesystem operations can block outside these protocol deadlines; the fixture is not a complete process-tree supervisor or production isolation proof.

Run only the synthetic default-refusal, profile and protocol tests without a login or model call:

```sh
python3 -B -W error::ResourceWarning -m unittest discover -s tests -p 'test_claude_live_native_probe.py'
```
