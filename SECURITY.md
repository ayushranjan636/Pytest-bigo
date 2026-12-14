# Security policy

## Supported versions

| Version | Supported |
|---|---|
| 1.x | ✅ |
| < 1.0 | ❌ |

## Reporting a vulnerability

Please **do not** open a public issue. Use GitHub's private reporting instead: **Security → Report a vulnerability** on this repository. You'll get a response within 7 days.

## Scope notes

pytest-bigo runs code you give it, the same as pytest itself. The `bigo` CLI imports the `module:function` you name from the current directory. Only run it on code you trust. It makes no network connections and writes only the files you ask for (the baseline and reports).
