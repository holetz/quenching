# The leaked-secrets offer — `/quenching-align`, during Applicability

Not a front; this file is here only with the `security` module. Read
`leak-check` in `security_read(verb="audit")`:

- **`relaxed`** with `details.declared` — the project's own answer: offer nothing.
- **`relaxed`** — run `security_read(verb="leak", all=true, generic_only=true)`. Clean, offer to refuse a
  leak from now on, with
  `config_write(verb="set", key="shared.git.leakCheck", value="block", layer="project")`; with findings,
  name them and leave the warning.
- **`missing`** — name its `details.remedy`.

Both are the person's own choice, never covered by the batch OK, and neither breaks conformant.
