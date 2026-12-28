# /quenching-git release — step 1, read where the release stands

**The conducting spec**: `spec:<id>` of the input; else the `window.spec` of
`git_read(verb="window_show")` under the integration flow; else the one `openReleases` lists in a
`release_status` with no `spec=` (the read below); ask if several. `openReleases: null` → report
`openReleasesError` and stop: a release may be open.

```text
git_read(verb="release_status", spec=<id>, remote="<remote>")   # no spec= when there is none
```

- **Exit 0** → show one line per stage (`done`, `open` or `off`, with its `why`) and go to the step of
  `next`; `next: null` → the release is over: report it and stop.
- **Exit 1** → the same, and the `findings` name a stage the configuration asks for and cannot have.
  Report them once.
- **Exit 2** → stop with the `message` and the `remedy`.

`signal` holds what each stage left; `settings` holds the declared `testIndex`, `executorRoot`, `run`
and `workItemType`. `test` on with no spec, under `promotion: merge` → step 2 first: the release
carries the whole inventory.

`vulnerabilityCheck: true` → before the stage of `next`, check the commit being released,
`vulnerabilityCommit`; no sheet, no upgrade is chosen:

```text
.agents/quenching/bin/cq toolchain outdated --rev <vulnerabilityCommit>   # its dependencies and its policy
```

Exit 1 or 2 stops the release: show what the verb lists, and for an `unchecked` dependency its reason
and the way out (fix it and run again, or add it with its reason to
`specs.release.uncheckedExceptions`). A run step 2 made for this stage counts only when its `commit`
is that sha. Name the `commit` judged with the result.

A `publish` signal with `unpushed` or `pending` → read step 5's opening
first.
