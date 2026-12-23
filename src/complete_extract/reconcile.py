"""Compare what the API returned with what your own records say was there."""


def reconcile(remote: dict[int, dict], local: dict[int, dict], fields: tuple[str, ...] = ("status", "depot")) -> dict:
    both = remote.keys() & local.keys()
    return {
        "matched": sum(all(remote[i][f] == local[i][f] for f in fields) for i in both),
        "only_remote": sorted(remote.keys() - local.keys()),
        "only_local": sorted(local.keys() - remote.keys()),
        "differs": {i: diff for i in sorted(both) if (diff := [f for f in fields if remote[i][f] != local[i][f]])},
    }
