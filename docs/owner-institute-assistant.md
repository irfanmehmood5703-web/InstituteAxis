# Ask InstituteAxis: full-catalogue Owner App assistant

This follows the contextual report work with an **open question → validated
plan → actual source** pipeline. It does not maintain a list of the specific
questions a customer happened to ask. It discovers the existing reports and
reviewed Help Center guides from the application's registries at runtime.
New registered report/guide titles become selectable without adding another
question. The index ranks all registered items and supplies the most relevant
subset to the optional model for speed. It can fetch multiple distinct datasets/reports for one question,
or answer with the steps from a verified guide. If it can't support all parts
of a combined question, it does not silently answer just one part. It asks
which result the user means when a later follow-up could refer to several.

The built-in mode serves the existing scoped reports, compound requests that
can be reliably interpreted, and software guides with no model or credentials.
Open phrasing across the catalogue uses an optional **on-server, offline
interpreter**. The interpreter accepts general Urdu, Roman Urdu, and English
questions and proposes at most three IDs, periods, and output layouts. It cannot
make a public HTTP request, read the database, run arbitrary SQL, post
payments/send messages, or make any change. The app revalidates every proposed
action using the current signed-in private owner, existing campus boundary,
allowed catalogue, date bounds and supported breakdown. It renders only the
school's real figures, existing report, or reviewed guide. It never renders
model-written figures or prose. The local process receives only the question
and static metadata plus minimal date context, not row results or credentials.
Do not put unusual private details into a help question unnecessarily.

## Model hosting and rollout

The optional interpreter is off by default; it does **not** use or reactivate
any previous cloud gateway key, credits, or external AI setting. Without an
installed, verified private model, do not claim that truly free-form questions
work at the same level as a model-enabled feature.

1. On an authorized server that can share a private filesystem socket with the
   web process, provision a suitable, reviewed multilingual GGUF instruct
   model file and llama-cpp-python runtime. An operator must validate model
   license, file checksum, memory, CPU and Urdu performance before rollout.
   Nothing in the app automatically downloads a model or installs dependencies.
2. Create the service-user runtime directory with mode 0700. Under the same
   service user run:
   `python scripts/owner_assistant_worker.py --model /approved/model.gguf --socket /run/instituteaxis/owner-questions.sock`.
3. Set the **internal** process variable
   `OWNER_ASSISTANT_SOCKET=/run/instituteaxis/owner-questions.sock`.
   This is an absolute local **Unix socket** path, never an HTTP hostname or URL.
   Require no internet access for the worker, run it separately with limited
   permissions and resources, and supervise it. No publicly reachable port.
4. Verify unknown phrasing, request combinations, campus/tenant limits, no-data
   and clarify states, source reconciliation and a real phone microphone
   against fictional records before making it available to schools. Verify
   server resources and application latency. Disable with the variable unset.
   If inference is down or times out, built-in reports and Help Center remain.
   There is no schema change and no paid or networked model is enabled here.

The ordinary data catalogue does not imply new hardware, banking or delivery
capabilities. Missing online provider or physical device results are not guessed,
and this owner-only UI does not create public access to school records.
### Release gate for a local language model

Run `python scripts/qualify_owner_assistant.py --model /absolute/path/to/verified.gguf` on the intended host, with the optional private inference dependencies installed. This uses in-memory SQLite, a fictional set of questions and the built-in catalogue. It runs the real model with constrained JSON and checks the validated plans against expected periods and actions. It also measures memory and latency. The default ceilings are 512 MiB and 15 seconds; use a lower memory ceiling for a shared 512 MiB instance, so the web server and normal traffic still fit. Treat this as a smoke gate, not a statistical accuracy guarantee.

Do not activate a candidate that fails the gate. A successful run is a prerequisite, not permission to activate it: also test different phrasing and scope restrictions on synthetic data, then test actual report links and the Owner App's Android entry point. Never send rows, customer credentials, report totals, or a raw database connection to the model. A local copy of openly licensed weights does not impose an inference subscription or expiration, but it still requires a capable computer running while the feature should be available.
