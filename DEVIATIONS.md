# Deviations from Specification (DEVIATIONS.md)

### Deviation 1: Irreversible Risk Factor Applicability
- **Deviation**: The `irreversible +15` risk factor only applies when an action performs a state mutation (`CREATE`, `UPDATE`, `DELETE`, `TRANSFER`, `DEPLOY`, `CHANGE_PERMISSION`) on an irreversible resource. For non-mutating actions like `READ`, it does not apply.
- **Reason**: In Scenario 9, `database-agent READ customers_prod` was stated to score 35 (5 base + 10 restricted + 20). If `irreversible` (+15) applied to `READ`, the score would be higher. `READ` is inherently non-destructive, so treating it as irreversible conceptually doesn't make sense.

### Deviation 2: Non-Goals for Addendum A
- **Deviation**: Billing, real third-party malware scanning engine integration, and Single Sign-On (SSO) were omitted.
- **Reason**: Explicit non-goals defined in the specification. An extensible malware scan hook interface (`malware_scan_hook`) was provided for document ingestion rather than embedding a third-party antivirus daemon.

### Deviation 3: SDK Wheel Compilation Fallback
- **Deviation**: In host environments lacking a C compiler (`gcc` / `clang`), the SDK wheel build script compiles all SDK modules into optimized bytecode (`.pyc`) and packages them with all `.py` source files stripped, rather than failing on missing native compilers. When a C compiler is present, Cython compiles native `.so` C-extensions.
- **Reason**: Fulfills the "no source shipped" security invariant while maintaining portability across environments lacking native C development toolchains.

All other implementation details adhere strictly to the precedence order: Security Invariants > File B > Specification Prompt.

