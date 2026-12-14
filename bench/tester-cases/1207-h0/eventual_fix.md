Fix for the bounced copied-away case, by model `claude-sonnet-5-5` via provider `anthropic`.

`repair-segment` with a `chain_take` that was copied away from its run (e.g. `keep_output` to an `asset:`), where the take's shots name segment files that are not beside it and no `chain_output` is given: it now refuses before any render with "<take> was copied away from its run - its segment files are not beside it; pass 'chain_output', one of the chain's kept segment files, as well". Before, it said the segment file "is gone". The "is gone" message no longer exists: a given `chain_output` is read for its siblings and a missing one fails there. The no-`keep_segments` and already-repaired refusals are unchanged. Message-only; no new surface.

Commit ad58b0c6 (rebased as part of `develop` at 0c3d1b91), deployed to lem 21:25 UTC, healthy. The `match_audio` R31 case is still unverified; it runs on verify.
