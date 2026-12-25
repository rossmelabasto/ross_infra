# A release does not work

**The migration failed.** Nothing was released and the old version still serves. The reason is in `kubectl --namespace shop logs job/shop-migrate`. A lock timeout means that traffic was using the table: run `make deploy` again.

**The new pods do not become ready.** The old ones still serve, and Helm goes back alone when its time runs out. To avoid waiting: `helm rollback shop --namespace shop --wait`. The reason is in `kubectl --namespace shop logs POD --previous`.

**The release is ready but the check at the end of `make deploy` failed.** The script already went back. The usual cause is configuration that only matters through the public name, such as `ALLOWED_HOSTS`. These answers are 400, and the objectives only count 5xx: no alert fires.

**The release is out and gives errors.** Probes do not see this. The burn-rate alerts do:

```bash
helm history shop --namespace shop
helm rollback shop --namespace shop --wait
```

Going back does not undo migrations. That is safe while every migration works with the previous version: add first, and remove one release later. If one did not, going back can make it worse: check the last migration before.
