# Label ownership

Issue Forms write only their exact `type:*` labels. The pull request labeler writes only `area:*`.
Human maintainers own priority, compatibility, release, and resolution decisions unless an accepted
governance record names one different writer.

Automation must update or create known labels idempotently and must not delete unknown labels
without an explicit reviewed prune operation. See [automation ownership](automation.md) and the
[documentation map](../README.md).
