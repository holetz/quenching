# /quenching-git release — step 5b, after the deploy

Follow [after-deploy.md](.agents/quenching/references/git/after-deploy.md), read whole, with the conducting
spec as `<id>` (none → no `spec=`) and this release's remote. It confirms the deploy, previews each pending
step, asks a person before any apply and records each result.

Stopped with a step pending → report the release as not finished, naming it, and do not go to step 6.
