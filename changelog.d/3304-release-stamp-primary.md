- Under `shared.git.promotion: selective`, `cq specs record <id> released` (and `specs_write`) no longer accepts any id: a new or changed `date` is refused, writing nothing, while the inventory lists the spec as missing from the primary or in doubt (`sp-released-not-on-primary`) or when it cannot be read (`sp-released-unread`). The stamp now fetches `origin` first. Adding `version` to a stored date, the `merge` promotion and the trunk flow are unchanged (3304). No upgrade action.

Targets: deploy
