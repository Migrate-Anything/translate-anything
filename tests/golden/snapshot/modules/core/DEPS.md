# Third-party dependencies — decisions of this run (every unit follows them)

0 source packages, 0 facades, 0 crates. Mode: review.

## Rules

1. Manifests may only depend on the crates in the table below, ROOT `extra_packages`, and workspace path
   dependencies. `tak verify` rejects anything else.
2. A crate marked *facade-only* may be used only inside its facade module (`deps.<package>`).
   All other code calls the facade's public API, never the crate.
3. Facades with I/O read their base URL / keys from the listed env vars, so tests can point them at a stub.
4. Follow the conventions below for frameworks, the async runtime and errors.

## Packages

| package | category | strategy | crates | facade | io | note |
|---|---|---|---|---|---|---|

## Allowed crates

| crate | version | features | used for | facade-only in |
|---|---|---|---|---|

## Conventions


Per-facade specs: `<ws>/.tak/modules/core/deps/specs/<package>.md`.
